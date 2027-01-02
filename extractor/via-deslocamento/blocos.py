# -*- coding: utf-8 -*-
"""Divide a área em blocos e distribui: no máximo N ao mesmo tempo, nunca vizinhos (encostar pelo canto já é ser vizinho).

    sem_janela.py blocos criar --plano <pasta> --grade grade.gpkg --campo nome [--so A01-1,A01-2] [--fora B03-1] [--escala 50000] [--simultaneos 4] [--imagem mosaico.tif] [--insumo banco.gpkg]
    sem_janela.py blocos ajustar --plano <pasta> --simultaneos 8   muda o máximo ao mesmo tempo, de 1 a 12, sem recomeçar
    sem_janela.py blocos proximo --plano <pasta> [--espera 90]     reserva o próximo bloco livre e diz a área e os vizinhos prontos
    sem_janela.py blocos pronto --plano <pasta> --bloco A01-1      o banco tem de ser <pasta>/A01-1/A01-1.gpkg
    sem_janela.py blocos falhou --plano <pasta> --bloco A01-1 --motivo "..."
    sem_janela.py blocos liberar --plano <pasta> --bloco A01-1     devolve à fila um bloco interrompido
    sem_janela.py blocos situacao --plano <pasta>
    sem_janela.py blocos juntar --plano <pasta> --saida banco.gpkg  junta os bancos prontos e costura linhas e áreas nas divisas

--insumo: banco com o que outras subfases já extraíram (vias, drenagem...). Cada bloco recebe só o pedaço dele, em insumos.gpkg, para
dois blocos não escreverem no mesmo arquivo. O banco original não é tocado.
O número de simultâneos é o máximo: se só restarem vizinhos dos que estão rodando, rodam menos.
Vários terminais podem pedir blocos ao mesmo tempo: a reserva é feita por um só de cada vez. "juntar" refaz o banco de saída
do zero (guarda cópia do anterior), então edição à mão se faz nos bancos dos blocos ou depois da última junção.
Este arquivo é igual em todos os agentes que extraem por área; só a tolerância da divisa (DIVISA_MM) é própria de cada um.
"""
import argparse
import collections
import contextlib
import glob
import json
import math
import os
import shutil
import sqlite3
import sys
import time

AQUI = os.path.dirname(os.path.abspath(__file__))
SIMULTANEOS = 4          # padrão; vai no plano
MAXIMO = 12              # a memória livre é conferida a cada sessão que abre
MOLDE = ("tipo", "revestimento", "nr_faixas", "nr_pistas", "jurisdicao", "administracao", "concessionaria", "canteiro_divisorio", "bitola", "eletrificada", "nr_linhas")
DIVISA_MM = 0.6          # na carta: pontas de blocos vizinhos mais perto que isso são a mesma feição
PROPRIOS = {"fid", "ogc_fid", "id", "geocodigo", "observacao", "geom", "length_otf", "area_otf", "data_modificacao", "usuario_criacao", "usuario_atualizacao"}


def _qgis():
    from qgis.core import QgsApplication
    if QgsApplication.instance() is None:
        if os.name != "nt" and sys.platform != "darwin" and not os.environ.get("DISPLAY"):
            os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        _qgis.app = QgsApplication([], False)
        _qgis.app.initQgis()


@contextlib.contextmanager
def _vez(pasta, limite=30):
    """Um por vez mexe no plano. mkdir é indivisível também no Windows."""
    d, t = os.path.join(pasta, "plano.trava"), time.time()
    while True:
        try:
            os.mkdir(d)
            break
        except OSError:
            if not os.path.isdir(pasta):
                raise SystemExit(f"Pasta do plano não encontrada: {pasta}")
            try:
                if time.time() - os.path.getmtime(d) > 60:  # quem travou morreu
                    os.rmdir(d)
                    continue
            except OSError:
                pass
            if time.time() - t > limite:
                raise SystemExit("O plano está em uso por outro terminal. Tente de novo.")
            time.sleep(0.05)
    try:
        yield
    finally:
        os.rmdir(d)


def _le(pasta):
    try:
        with open(os.path.join(pasta, "plano.json"), encoding="utf-8") as f:
            return json.load(f)
    except OSError:
        raise SystemExit(f"Não há plano.json em {pasta}. Chame antes: blocos criar")


def _grava(pasta, d):
    a = os.path.join(pasta, "plano.json")
    with open(a + ".tmp", "w", encoding="utf-8") as f:
        json.dump(d, f, ensure_ascii=False, indent=1)
    for k in range(20):
        try:
            return os.replace(a + ".tmp", a)
        except PermissionError:
            time.sleep(0.05)
    raise SystemExit("Não consegui gravar plano.json: feche o programa que o está usando.")


def banco(pasta, nome):
    return os.path.join(pasta, nome, nome + ".gpkg")


def _camada_nova(arq, nome, tipo, crs, campos, feicoes, novo=True):
    from qgis.core import QgsFeature, QgsGeometry, QgsProject, QgsVectorFileWriter, QgsVectorLayer
    m = QgsVectorLayer(f"{tipo}?crs={crs}" + "".join(f"&field={c}:string" for c in campos), nome, "memory")
    l = []
    for g, at in feicoes:
        f = QgsFeature(m.fields())
        f.setGeometry(QgsGeometry(g))
        f.setAttributes([str(x) for x in at])
        l.append(f)
    m.dataProvider().addFeatures(l)
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.layerName = "GPKG", nome
    if not novo:
        o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
    r = QgsVectorFileWriter.writeAsVectorFormatV3(m, arq, QgsProject.instance().transformContext(), o)
    if r[0] != 0:
        raise SystemExit(f"Não consegui escrever {arq}: {r[1]}")


def criar(pasta, grade, campo, so=None, fora=None, escala=25000, camada=None, simultaneos=SIMULTANEOS, imagem=(), insumo=()):
    from qgis.core import QgsGeometry, QgsVectorLayer
    if os.path.exists(os.path.join(pasta, "plano.json")):
        raise SystemExit("Já existe um plano nesta pasta. Use outra pasta, ou continue com: blocos proximo")
    c = QgsVectorLayer(grade + (f"|layername={camada}" if camada else ""), "grade", "ogr")
    if not c.isValid() or campo not in c.fields().names():
        raise SystemExit(f"Grade inválida ou sem o campo {campo}. Campos: {c.fields().names() if c.isValid() else 'nenhum'}")
    falta = [x for x in [*imagem, *insumo] if not os.path.exists(x)]
    if falta:
        raise SystemExit("Arquivo não encontrado: " + ", ".join(falta))
    so, fora = [x.strip() for x in (so or "").split(",") if x.strip()], {x.strip() for x in (fora or "").split(",") if x.strip()}
    por = collections.defaultdict(list)
    for f in c.getFeatures():
        por[str(f[campo])].append(QgsGeometry(f.geometry()))
    falta = [x for x in list(so) + sorted(fora) if x not in por]
    if falta:
        raise SystemExit("Não estão na grade: " + ", ".join(falta))
    nomes = [n for n in (so or por) if n not in fora]
    ruins = [n for n in nomes if any(x in n for x in '\\/:*?"<>|')]
    if ruins:
        raise SystemExit("Nome de bloco não serve para pasta: " + ", ".join(ruins))
    geo = {n: QgsGeometry.unaryUnion(por[n]) for n in nomes}   # nome repetido na grade vira um bloco só
    lado = max(max(g.boundingBox().width(), g.boundingBox().height()) for g in geo.values())
    perto = lado * 1e-4                                       # folga para arredondamento da grade
    viz = {n: [] for n in nomes}
    for i, a in enumerate(nomes):
        for b in nomes[i + 1:]:
            if geo[a].boundingBox().buffered(perto).intersects(geo[b].boundingBox()) and geo[a].distance(geo[b]) <= perto:
                viz[a].append(b)
                viz[b].append(a)
    os.makedirs(pasta, exist_ok=True)
    crs = c.crs().authid()
    for n in nomes:
        os.makedirs(os.path.join(pasta, n), exist_ok=True)
        a = os.path.join(pasta, n, "area.gpkg")
        if not os.path.exists(a):
            _camada_nova(a, "area_do_bloco", "Polygon" if not geo[n].isMultipart() else "MultiPolygon", crs, ["nome"], [(geo[n], [n])])
    _grava(pasta, dict(crs=crs, escala=escala, simultaneos=simultaneos, imagem=[os.path.abspath(x) for x in imagem], insumo=[os.path.abspath(x) for x in insumo], ordem=nomes,
                       blocos={n: dict(wkt=geo[n].asWkt(9), vizinhos=viz[n], situacao="livre") for n in nomes}))
    print(f"{len(nomes)} blocos em {pasta}. Até {simultaneos} ao mesmo tempo, nunca vizinhos.")
    return 0


def _pontas_vizinhas(pasta, d, nome):
    """Onde as linhas dos vizinhos prontos chegam à divisa deste bloco: [(ponto, bloco, camada, atributos)], no sistema da grade."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer
    borda = QgsGeometry.fromWkt(d["blocos"][nome]["wkt"])
    crs, out = QgsCoordinateReferenceSystem(d["crs"]), []
    m = 1 / _metros(crs, borda)
    linha = QgsGeometry(borda).convertToType(_tipo("Line"), True)
    for v in d["blocos"][nome]["vizinhos"]:
        if d["blocos"][v]["situacao"] != "pronto":
            continue
        for c in _linhas(banco(pasta, v)):
            if c.fields().indexOf("tipo") < 0 and c.fields().indexOf("nome") < 0:
                continue
            t = QgsCoordinateTransform(c.crs(), crs, QgsProject.instance())
            mostra = [k for k in ("nome", "sigla", "tipo", "revestimento", "nr_faixas", "nr_pistas") if k in c.fields().names()]
            for f in c.getFeatures():
                g = QgsGeometry(f.geometry())
                g.transform(t)
                for p in g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()]:
                    for q in ((p[0], p[-1]) if len(p) > 1 else ()):
                        if linha.distance(QgsGeometry.fromPointXY(QgsPointXY(q))) <= 2 * m:
                            out.append((q, v, c.name(), {k: f[k] for k in mostra if f[k] not in (None, "") and str(f[k]) != "NULL"}))
    return out


def _da_subfase():
    """Camadas que este agente mesmo produz: não entram como insumo, para não haver duas de mesmo nome na sessão."""
    out = {"infra_via_deslocamento_l"} if glob.glob(os.path.join(AQUI, "via_dsg")) else {"infra_ferrovia_l"} if glob.glob(os.path.join(AQUI, "ferrovia_dsg")) else set()
    for a in glob.glob(os.path.join(glob.escape(AQUI), "*_dsg", "dados", "modelo_*.json")):
        with open(a, encoding="utf-8") as f:
            for v in json.load(f).values():
                if isinstance(v, dict) and isinstance(v.get("camadas"), dict):
                    out |= set(v["camadas"])
    return out


def _recorta(pasta, d, nome):
    """O pedaço dos insumos que toca o bloco, com uma folga em volta."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsGeometry, QgsProject, QgsVectorFileWriter
    saida, minhas, feitas = os.path.join(pasta, nome, "insumos.gpkg"), _da_subfase(), []
    if os.path.exists(saida):                                 # bloco retomado: continua com o que já tinha
        return saida
    g, crs = QgsGeometry.fromWkt(d["blocos"][nome]["wkt"]), QgsCoordinateReferenceSystem(d["crs"])
    cx = g.boundingBox().buffered(d["escala"] * 0.02 / _metros(crs, g))
    for b in d["insumo"]:
        for c in _camadas(b):
            if not c.isSpatial() or c.name().startswith("aux_") or c.name() in minhas or c.name() in feitas or not c.featureCount():
                continue
            o = QgsVectorFileWriter.SaveVectorOptions()
            o.driverName, o.layerName = "GPKG", c.name()
            o.filterExtent = QgsCoordinateTransform(crs, c.crs(), QgsProject.instance()).transformBoundingBox(cx)
            if feitas:
                o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
            r = QgsVectorFileWriter.writeAsVectorFormatV3(c, saida, QgsProject.instance().transformContext(), o)
            if r[0] != 0:
                raise SystemExit(f"Não consegui recortar {c.name()}: {r[1]}")
            feitas.append(c.name())
    return saida if feitas else None


def _tipo(n):
    from qgis.core import QgsWkbTypes
    return getattr(QgsWkbTypes.GeometryType, n + "Geometry")


def _metros(crs, g):
    """Quantos metros no terreno vale uma unidade do sistema, ali."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsProject
    if crs.isGeographic():
        return 111320.0
    if crs.authid() == "EPSG:3857":
        p = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance()).transform(g.centroid().asPoint())
        return math.cos(math.radians(p.y()))
    return 1.0


def _camadas(arq):
    from qgis.core import QgsProject, QgsProviderRegistry
    out = []
    for s in QgsProviderRegistry.instance().querySublayers(arq):
        c = s.toLayer(type(s).LayerOptions(QgsProject.instance().transformContext()))
        if c and c.isValid():
            c.setName(s.name())
            out.append(c)
    return out


def _linhas(arq):
    return [c for c in _camadas(arq) if c.isSpatial() and c.geometryType() == _tipo("Line") and not c.name().startswith("aux_") and c.featureCount()]


def proximo(pasta, espera=90):
    t = time.time()
    while True:
        with _vez(pasta):
            d = _le(pasta)
            B = d["blocos"]
            rodando = [n for n in d["ordem"] if B[n]["situacao"] == "rodando"]
            livres = [n for n in d["ordem"] if B[n]["situacao"] == "livre"]
            if not livres:
                print("ACABOU: nenhum bloco livre." + (f" Ainda rodando: {', '.join(rodando)}." if rodando else ""))
                return 4
            pode = [n for n in livres if not set(rodando) & set(B[n]["vizinhos"])] if len(rodando) < d["simultaneos"] else []
            # quem tem mais vizinhos por fazer vai antes: assim não sobram só vizinhos no fim. Olha poucos à frente, para seguir a ordem do plano
            n = max(pode[:12], key=lambda n: sum(B[v]["situacao"] == "livre" for v in B[n]["vizinhos"]), default=None)
            if n:
                B[n].update(situacao="rodando", inicio=time.strftime("%Y-%m-%d %H:%M:%S"))
                _grava(pasta, d)
                break
        if time.time() - t > espera:
            print(f"ESPERE: rodando {', '.join(rodando)}. " + (f'O limite é de {d["simultaneos"]} ao mesmo tempo.' if len(rodando) >= d["simultaneos"] else "Os que faltam são vizinhos deles.") +
                  " Peça de novo daqui a pouco, ou libere o que foi interrompido.")
            return 2
        time.sleep(2)
    pts = _pontas_vizinhas(pasta, d, n)
    a = os.path.join(pasta, n, "area.gpkg")
    if pts:
        from qgis.core import QgsGeometry
        _camada_nova(a, "divisa_vizinhos", "Point", d["crs"], ["bloco", "camada", "atributos"],
                     [(QgsGeometry.fromPointXY(p), [v, c, json.dumps(at, ensure_ascii=False, default=str)]) for p, v, c, at in pts], novo=False)
    print(f"BLOCO {n}\nÁrea: {a} (camada area_do_bloco)\nBanco a criar: {banco(pasta, n)}\nEscala: 1:{d['escala']}")
    ins = _recorta(pasta, d, n) if d.get("insumo") else None
    if ins:
        print(f"Insumos: {ins}")
    if d.get("imagem"):
        print(f'Abrir: abrir --pasta "{os.path.join(pasta, n, "sessao")}"' + "".join(f' --camada "{x}"' for x in [*d["imagem"], a, *([ins] if ins else [])]))
    print(f"Faltam depois deste: {len(livres) - 1}. " + (f"Rodando junto: {', '.join(rodando)}." if rodando else ""))
    if pts:
        c = collections.Counter(v for _, v, _, _ in pts)
        print("Divisa com blocos prontos: " + ", ".join(f"{v} ({k} linhas chegam)" for v, k in c.items()) + '. Os pontos estão em area.gpkg, camada divisa_vizinhos: termine a linha ou a área neles.')
    return 0


def ajustar(pasta, simultaneos):
    with _vez(pasta):
        d = _le(pasta)
        d["simultaneos"] = simultaneos
        _grava(pasta, d)
    print(f"Até {simultaneos} blocos ao mesmo tempo, nunca vizinhos.")
    return 0


def _muda(pasta, nome, situacao, **mais):
    with _vez(pasta):
        d = _le(pasta)
        if nome not in d["blocos"]:
            raise SystemExit(f"Bloco {nome} não existe.")
        d["blocos"][nome].update(situacao=situacao, fim=time.strftime("%Y-%m-%d %H:%M:%S"), **mais)
        _grava(pasta, d)
    print(f"{nome}: {situacao}.")
    return 0


def pronto(pasta, nome):
    a = banco(pasta, nome)
    if not os.path.exists(a):
        raise SystemExit(f"Falta o banco {a}. Grave com salvar=True antes.")
    n = sum(c.featureCount() for c in _camadas(a) if c.isSpatial() and not c.name().startswith("aux_"))
    if not n:
        raise SystemExit(f"O banco {a} está vazio. Se o bloco não tem feição mesmo, use: blocos falhou --motivo \"sem feição\"")
    return _muda(pasta, nome, "pronto", feicoes=n)


def situacao(pasta):
    d = _le(pasta)
    por = collections.defaultdict(list)
    for n in d["ordem"]:
        b = d["blocos"][n]
        x = n
        if b["situacao"] == "rodando":
            x += f' (há {(time.time() - time.mktime(time.strptime(b["inicio"], "%Y-%m-%d %H:%M:%S"))) / 60:.0f} min)'
        if b.get("motivo") and b["situacao"] == "falhou":
            x += f' ({b["motivo"]})'
        por[b["situacao"]].append(x)
    for s, l in por.items():
        print(f"{s} ({len(l)}): " + ", ".join(l))
    return 0


# ================================================================= juntar
def _copia(de, para):
    a, b = sqlite3.connect(de, timeout=30), sqlite3.connect(para, timeout=30)
    try:
        a.backup(b)
    finally:
        a.close(), b.close()


def juntar(pasta, saida):
    """Junta os bancos prontos, camada a camada. Linha ou área cortada na divisa volta a ser uma, se os atributos forem iguais."""
    from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsSpatialIndex, QgsVectorLayer
    d = _le(pasta)
    prontos = [n for n in d["ordem"] if d["blocos"][n]["situacao"] == "pronto"]
    if not prontos:
        raise SystemExit("Nenhum bloco pronto.")
    if os.path.abspath(saida) in {os.path.abspath(banco(pasta, n)) for n in prontos}:
        raise SystemExit("A saída não pode ser o banco de um bloco.")
    tmp = saida + ".novo.gpkg"
    for x in glob.glob(glob.escape(tmp) + "*"):
        os.remove(x)
    _copia(banco(pasta, prontos[0]), tmp)                     # leva a estrutura e os domínios
    cam = {n: {c.name(): c for c in _camadas(banco(pasta, n))} for n in prontos}
    alvo = {c.name(): c for c in _camadas(tmp)}
    crs, resumo, soltas_t, avisos, centros = QgsCoordinateReferenceSystem(d["crs"]), {}, [], [], []
    for nome in sorted({x for n in prontos for x in cam[n]} - set(alvo)):
        avisos.append(f"camada {nome} só existe em alguns bancos e não entrou")
    area = {n: QgsGeometry.fromWkt(d["blocos"][n]["wkt"]) for n in prontos}
    for nome, c in alvo.items():
        if not c.isSpatial():
            continue
        dp, campos = c.dataProvider(), c.fields()
        dp.truncate()
        mm, ids, itens = [k for k, f in enumerate(campos) if f.name() not in PROPRIOS], set(), []
        for n in prontos:
            o = cam[n].get(nome)
            if o is None:
                avisos.append(f"{n} não tem a camada {nome}")
                continue
            t = QgsCoordinateTransform(o.crs(), c.crs(), QgsProject.instance())
            for f in o.getFeatures():
                g = QgsGeometry(f.geometry())
                if o.crs() != c.crs():
                    g.transform(t)
                at = [f[x.name()] if x.name() in o.fields().names() else None for x in campos]
                u = str(at[campos.indexOf("id")]) if campos.indexOf("id") >= 0 else None
                if u and u in ids:                            # a mesma feição nos dois bancos (tocava a divisa)
                    continue
                ids.add(u)
                itens.append([n, g, at])
        unidas = 0
        if c.geometryType() == _tipo("Line") and not nome.startswith("aux_") and itens:
            borda = {}
            t = QgsCoordinateTransform(crs, c.crs(), QgsProject.instance())
            for n, g in area.items():
                b = QgsGeometry(g)
                b.transform(t)
                borda[n] = b.convertToType(_tipo("Line"), True)
            um = 1 / _metros(c.crs(), itens[0][1])
            tol = d["escala"] * DIVISA_MM / 1000 * um
            itens, unidas, soltas = _costura(itens, borda, {n: d["blocos"][n]["vizinhos"] for n in prontos}, um, tol, mm)
            soltas_t += [(nome, *x) for x in soltas]
            avisos += _mudam(nome, itens, campos)
        elif c.geometryType() == _tipo("Polygon") and not nome.startswith("aux_") and len(itens) > 1:
            itens, unidas = _emenda_areas(itens, {n: d["blocos"][n]["vizinhos"] for n in prontos}, 1 / _metros(c.crs(), itens[0][1]), mm)
        elif nome.startswith("centroide_"):
            centros.append((nome, len(itens)))
        fs = []
        for n, g, at in itens:
            f = QgsFeature(campos)
            at = list(at)
            for k, x in enumerate(campos):
                if x.name() in ("fid", "ogc_fid"):
                    at[k] = None
            f.setAttributes(at)
            f.setGeometry(g)
            fs.append(f)
        ok = dp.addFeatures(fs)
        if not (ok[0] if isinstance(ok, tuple) else ok):
            raise SystemExit(f"Falha ao gravar {nome}: {dp.lastError()}")
        if fs:
            resumo[nome] = (len(fs), unidas)
    saida_crs = next(c.crs().authid() for c in alvo.values() if c.isSpatial())
    linhas = [f"{n}: {k} feições" + (f", {u} uniões na divisa" if u else "") for n, (k, u) in sorted(resumo.items())]
    del alvo, cam, c, dp
    import gc
    gc.collect()
    if os.path.exists(saida):
        cp = os.path.join(os.path.dirname(os.path.abspath(saida)), "copias")
        os.makedirs(cp, exist_ok=True)
        _copia(saida, os.path.join(cp, f'{os.path.splitext(os.path.basename(saida))[0]}_{time.strftime("%Y%m%d-%H%M%S")}.gpkg'))
    _copia(tmp, saida)                                        # por cima, mesmo com o banco aberto no QGIS (F5 atualiza)
    for x in glob.glob(glob.escape(tmp) + "*"):
        with contextlib.suppress(OSError):
            os.remove(x)
    with open(os.path.splitext(saida)[0] + "_divisas.csv", "w", encoding="utf-8-sig") as f:
        f.write("camada;bloco;x;y;sistema\n" + "".join(f"{a};{n};{x:.7f};{y:.7f};{saida_crs}\n" for a, n, x, y in soltas_t))
    print(f"{saida}: {len(prontos)} de {len(d['ordem'])} blocos.\n" + "\n".join(linhas))
    print(f"Pontas soltas nas divisas entre blocos prontos: {len(soltas_t)}" + (f" (lista em {os.path.splitext(saida)[0]}_divisas.csv)" if soltas_t else ""))
    if centros and any(u for n, (_, u) in resumo.items() if n.endswith("_a")):
        print("Área unida na divisa pode ter ficado com um centroide de cada bloco: " + ", ".join(n for n, _ in centros) + ". O agente de verificação final acerta.")
    for a in sorted(set(avisos)):
        print("AVISO:", a)
    return 0


def _mudam(nome, itens, campos):
    """A mesma rodovia ou ferrovia com valores diferentes de um bloco para outro: pode ser engano de um deles."""
    chave = next((campos.indexOf(x) for x in ("sigla", "nome") if campos.indexOf(x) >= 0), -1)
    if chave < 0 or not {"revestimento", "bitola"} & set(campos.names()):  # só via e ferrovia
        return []
    por = collections.defaultdict(lambda: collections.defaultdict(lambda: collections.defaultdict(set)))
    for n, _, at in itens:
        if at[chave] not in (None, "") and str(at[chave]) != "NULL":
            for x in MOLDE:
                k = campos.indexOf(x)
                if k >= 0:
                    por[str(at[chave])][x][str(at[k])].add(n)
    out = []
    for s, l in sorted(por.items()):
        m = [f"{x} " + " / ".join(f"{v} ({', '.join(sorted(b)[:4])}{'...' if len(b) > 4 else ''})" for v, b in sorted(q.items())) for x, q in l.items() if len(q) > 1 and len({frozenset(b) for b in q.values()}) > 1]
        if m:
            out.append(f"{nome}, {s} muda entre blocos, confira: " + "; ".join(m))
    return out


def _emenda_areas(itens, vizinhos, um, mm):
    """Une as áreas de blocos vizinhos que se encostam na divisa e têm os mesmos atributos."""
    from qgis.core import QgsGeometry, QgsSpatialIndex, QgsFeature
    ind, pai = QgsSpatialIndex(), list(range(len(itens)))
    for i, (_, g, _) in enumerate(itens):
        f = QgsFeature(i)
        f.setGeometry(g)
        ind.addFeature(f)

    def raiz(i):
        while pai[i] != i:
            pai[i] = pai[pai[i]]
            i = pai[i]
        return i
    for i, (n, g, at) in enumerate(itens):
        perto = g.buffer(0.05 * um, 2)
        for j in ind.intersects(perto.boundingBox()):
            m, h, bt = itens[j]
            if j > i and m in vizinhos[n] and all(str(at[k]) == str(bt[k]) for k in mm) and perto.intersection(h).length() > 4 * um:  # encostar num ponto não une
                pai[raiz(j)] = raiz(i)
    grupos = collections.defaultdict(list)
    for i in range(len(itens)):
        grupos[raiz(i)].append(i)
    out, unidas = [], 0
    for r, l in grupos.items():
        n, g, at = itens[r]
        if len(l) > 1:
            u = QgsGeometry.unaryUnion([itens[i][1].buffer(0.05 * um, 1, *_MITRA()) for i in l]).buffer(-0.05 * um, 1, *_MITRA())
            if u.isEmpty() or not u.isGeosValid() or u.isMultipart() and len(u.asGeometryCollection()) > 1:
                out += [itens[i] for i in l]
                continue
            multi = g.isMultipart()
            g = u.removeInteriorRings(0.5 * um * um)
            if multi:
                g.convertToMultiType()
            elif g.isMultipart():
                g.convertToSingleType()
            unidas += len(l) - 1
        out.append([n, g, at])
    return out, unidas


def _MITRA():
    from qgis.core import Qgis
    return Qgis.EndCapStyle.Flat, Qgis.JoinStyle.Miter, 5.0


def _costura(itens, borda, vizinhos, um, tol, mm):
    """Leva as pontas de blocos vizinhos ao mesmo ponto e emenda as linhas de atributos iguais que só se encontram ali."""
    from qgis.core import QgsGeometry, QgsPointXY
    multi = itens[0][1].isMultipart()
    L = [[n, [list(map(QgsPointXY, p)) for p in (g.asMultiPolyline() if g.isMultipart() else [g.asPolyline()])], at] for n, g, at in itens]
    pontas = []                                              # (item, lado, ponto, blocos vizinhos naquela divisa)
    for i, (n, ps, at) in enumerate(L):
        if len(ps) != 1 or len(ps[0]) < 2:
            continue
        for lado in (0, -1):
            q = ps[0][lado]
            g = QgsGeometry.fromPointXY(q)
            if borda[n].distance(g) <= 2 * um:
                viz = {v for v in vizinhos[n] if v in borda and borda[v].distance(g) <= 2 * um}
                if viz:
                    pontas.append((i, lado, q, viz))
    cel, pares, usado = collections.defaultdict(list), [], set()
    for k, (i, lado, q, viz) in enumerate(pontas):
        cel[(int(q.x() // tol), int(q.y() // tol))].append(k)
    for k, (i, lado, q, viz) in enumerate(pontas):
        for a in (-1, 0, 1):
            for b in (-1, 0, 1):
                for j in cel.get((int(q.x() // tol) + a, int(q.y() // tol) + b), ()):
                    if j > k and L[pontas[j][0]][0] in viz and q.distance(pontas[j][2]) <= tol:
                        igual = all(str(L[i][2][x]) == str(L[pontas[j][0]][2][x]) for x in mm)
                        pares.append((round(q.distance(pontas[j][2]) / um, 1) + (0 if igual else tol / um / 2), k, j, igual))
    une = collections.defaultdict(list)
    for _, k, j, igual in sorted(pares):
        if k in usado or j in usado:
            continue
        usado |= {k, j}
        (i, a, q, _), (m, b, q2, _) = pontas[k], pontas[j]
        L[m][1][0][b] = QgsPointXY(q)                         # o bloco que veio antes no plano manda
        grau = sum(1 for z in pontas if z[2].distance(q) <= 0.01 * um or z[2].distance(q2) <= 0.01 * um)
        if igual and grau == 2 and i != m:
            une[i].append((a, m, b))
            une[m].append((b, i, a))
    soltas = [(L[i][0], q.x(), q.y()) for k, (i, lado, q, viz) in enumerate(pontas)
              if k not in usado and not any(z != k and L[pontas[z][0]][0] != L[i][0] and pontas[z][2].distance(q) <= 0.01 * um for z in range(len(pontas)))]
    # emenda em cadeia: uma linha pode atravessar vários blocos
    fora, n_unidas = set(), 0
    for i in list(une):
        if i in fora:
            continue
        for lado in (0, -1):
            atual, saida = i, lado
            while True:
                x = next((x for x in une[atual] if x[0] == saida), None)
                if x is None or x[1] == i or x[1] in fora:
                    break
                _, m, b = x
                p, q = L[i][1][0], L[m][1][0]
                q = q if b == 0 else q[::-1]
                L[i][1][0] = p + q[1:] if lado == -1 else q[::-1] + p[1:]
                fora.add(m)
                n_unidas += 1
                atual, saida = m, -1 if b == 0 else 0
    out = []
    for k, (n, ps, at) in enumerate(L):
        if k not in fora:
            g = QgsGeometry.fromMultiPolylineXY(ps) if multi else QgsGeometry.fromPolylineXY(ps[0])
            out.append([n, g, at])
    return out, n_unidas, soltas


def main(args=None):
    a = argparse.ArgumentParser(prog="sem_janela.py blocos", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    a.add_argument("acao", choices=["criar", "ajustar", "proximo", "pronto", "falhou", "liberar", "situacao", "juntar"])
    a.add_argument("--plano", required=True)
    for x in ("grade", "campo", "camada", "so", "fora", "bloco", "motivo", "saida"):
        a.add_argument("--" + x)
    a.add_argument("--imagem", action="append", default=[])
    a.add_argument("--insumo", action="append", default=[])
    a.add_argument("--escala", type=int, default=25000)
    a.add_argument("--simultaneos", type=int, choices=range(1, MAXIMO + 1))
    a.add_argument("--espera", type=float, default=90)
    o = a.parse_args(args)
    pasta = os.path.abspath(o.plano)
    precisa = dict(criar=("grade", "campo"), ajustar=("simultaneos",), pronto=("bloco",), falhou=("bloco",), liberar=("bloco",), juntar=("saida",)).get(o.acao, ())
    falta = [x for x in precisa if not getattr(o, x)]
    if falta:
        a.error("falta " + ", ".join("--" + x for x in falta))
    if o.acao in ("criar", "proximo", "pronto", "juntar"):
        _qgis()
    if o.acao == "criar":
        r = criar(pasta, o.grade, o.campo, o.so, o.fora, o.escala, o.camada, o.simultaneos or SIMULTANEOS, o.imagem, o.insumo)
    elif o.acao == "ajustar":
        r = ajustar(pasta, o.simultaneos)
    elif o.acao == "proximo":
        r = proximo(pasta, o.espera)
    elif o.acao == "pronto":
        r = pronto(pasta, o.bloco)
    elif o.acao == "falhou":
        r = _muda(pasta, o.bloco, "falhou", motivo=o.motivo or "sem motivo informado")
    elif o.acao == "liberar":
        r = _muda(pasta, o.bloco, "livre")
    elif o.acao == "situacao":
        r = situacao(pasta)
    else:
        r = juntar(pasta, os.path.abspath(o.saida))
    sys.stdout.flush()
    return r


if __name__ == "__main__":
    for f in (sys.stdout, sys.stderr):
        if hasattr(f, "reconfigure"):
            f.reconfigure(encoding="utf-8", errors="replace")
    r = main()
    sys.stdout.flush()
    os._exit(r or 0)                                       # o fim do QGIS sem janela às vezes trava
