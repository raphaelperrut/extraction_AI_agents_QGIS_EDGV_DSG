# -*- coding: utf-8 -*-
"""Planta erros conhecidos numa CÓPIA de um banco de topônimos e confere, depois, quais o revisor achou.

    from erros_de_teste import plantar, conferir
    plantar("bom.gpkg", "teste.gpkg", "gabarito.json", area=[xmin, ymin, xmax, ymax])   # sorteia; não abra o gabarito
    ... rodar o revisor em teste.gpkg e salvar as flags ...
    conferir("gabarito.json", "teste.gpkg")

A área edificada e a hidrografia precisam estar abertas no projeto. O sorteio embaralha a ordem das feições, para o fid não denunciar o que foi mexido.
"""
import collections
import json
import math
import os
import random
import re
import sqlite3
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qgis.core import NULL, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer  # noqa: E402
from topo_rev import Revisor  # noqa: E402
from topo_rev import nomes as N  # noqa: E402
from topo_rev.geometria import linha, ponto  # noqa: E402

LP, RP, RL = "llp_localidade_p", "elemnat_toponimo_fisiografico_natural_p", "elemnat_toponimo_fisiografico_natural_l"
# código: (o que é, precisa de fonte ou de olho?, códigos de flag que contam como acerto, quantos)
TIPOS = {
    "E01": ("Topônimo apagado", True, {"F01", "S01", "V01"}, 4),
    "E02": ("Topônimo inventado", True, {"F04", "V01"}, 2),
    "E03": ("Ponto deslocado de 800 a 1.200 m", True, {"F05", "P01", "P02", "V01"}, 3),
    "E04": ("Topônimo repetido a menos de 200 m", False, {"T05"}, 1),
    "E05": ("Dois pontos no mesmo lugar", False, {"T02"}, 1),
    "E06": ("Topônimo fora da moldura", False, {"T01"}, 1),
    "E07": ("Feição sem geometria", False, {"G01"}, 1),
    "E08": ("Uma feição com dois pontos", False, {"G03"}, 1),
    "E09": ("Campo id repetido", False, {"G05"}, 1),
    "E10": ("Localidade dentro d'água", False, {"P01"}, 1),
    "E11": ("Linha de serra que se cruza", False, {"G02"}, 1),
    "E12": ("Linha de serra sobre o ponto de outro nome", False, {"T04"}, 1),
    "A01": ("Nome vazio", False, {"A01", "A02", "N01"}, 2),
    "A02": ("Nome abreviado", False, {"N01"}, 2),
    "A03": ("Nome todo em maiúsculas ou minúsculas", False, {"N01", "A02"}, 2),
    "A04": ("Espaço sobrando no nome", False, {"N01", "A02"}, 1),
    "A05": ("Letra trocada no nome", True, {"F02", "N03", "F04", "V01"}, 3),
    "A06": ("Nome trocado pelo de outro lugar", True, {"F02", "F04", "F01", "V01"}, 2),
    "A07": ("tipo fora do domínio", False, {"A01"}, 1),
    "A08": ("Topônimo fisiográfico com o tipo trocado", False, {"N02"}, 1),
    "A09": ("Cidade sem população", False, {"A02"}, 1),
    "A10": ("População em nome local ou bairro", False, {"A02"}, 1),
    "A11": ("Localidade com o tipo da fonte trocado", True, {"F03", "V01", "N02"}, 1),
}


def _abre(caminho, nome):
    c = QgsVectorLayer(f"{caminho}|layername={nome}", nome, "ogr")
    return c if c.isValid() else None


def plantar(origem, copia, gabarito, area, semente=None, so=None):
    """Copia o banco e planta os erros em feições e lugares sorteados. Devolve só a contagem, para não estragar o teste."""
    if os.path.exists(copia) or os.path.abspath(origem) == os.path.abspath(copia):
        raise ValueError("A cópia já existe.")
    semente = int.from_bytes(os.urandom(4), "big") if semente is None else semente
    R = random.Random(semente)
    a, c = sqlite3.connect(origem), sqlite3.connect(copia)  # cópia pelo SQLite: leva também o que ainda está no arquivo -wal
    a.backup(c)
    a.close()
    c.close()
    for s in "pla":
        x = _abre(copia, f"aux_revisao_{s}")
        if x:
            x.dataProvider().deleteFeatures([f.id() for f in x.getFeatures()])
    abertas = set(QgsProject.instance().mapLayers())
    ref = _abre(origem, LP)
    QgsProject.instance().addMapLayer(ref, False)
    r = Revisor(tempfile.mkdtemp())
    x = r.definir(ref.id(), area=area)
    if "erro" in x:
        raise ValueError(x["erro"])
    crs, V = r.est["crs"], {}
    for k, x in r.f.items():
        if x["cam"] in (LP, RP, RL):
            c = r._camada(r.est["camadas"][x["cam"]])
            f = c.getFeature(x["fid"])
            V[k] = dict(cam=x["cam"], pts=[list(p) for p in x["pts"]], at={n: None if f[n] == NULL else f[n] for n in c.fields().names() if n != "fid"})
    usados, gab, n0 = set(), [], 0
    nomes_bons = [x["at"]["nome"] for x in V.values()]

    def novo(cam, pts, nome, tipo):
        nonlocal n0
        n0 += 1
        at = {n: None for n in r._camada(r.est["camadas"][cam]).fields().names() if n != "fid"}
        u = str(uuid.uuid4())
        at.update({a: v for a, v in dict(id=u, geocodigo=u, nome=nome, tipo=tipo, visivel=1, justificativa_txt=2).items() if a in at})
        V[f"N{n0}"] = dict(cam=cam, pts=pts, at=at)
        return f"N{n0}"

    def nota(cod, p, ks, antes, depois, campo=None):
        gab.append(dict(cod=cod, erro=TIPOS[cod][0], fonte=TIPOS[cod][1], campo=campo, geom=list(p), chaves=list(ks), antes=str(antes), depois=str(depois)))
        usados.update(ks)

    def uma(cams=(LP, RP), cond=lambda x: True):
        l = [k for k in sorted(V) if k in r.f and k not in usados and V[k]["cam"] in cams and cond(V[k])]
        return R.choice(l) if l else None

    def longe(p, d):
        return all(math.dist(p, r._meio(x)) > d for k, x in r.f.items())

    def lugar(cond):
        b = r._area().boundingBox()
        for _ in range(3000):
            q = [R.uniform(b.xMinimum(), b.xMaximum()), R.uniform(b.yMinimum(), b.yMaximum())]
            if r._dentro(q) and cond(q):
                return q

    seco = lambda q: r._hidro().isEmpty() or r._hidro().distance(ponto(q)) > 30  # noqa: E731

    def um(cod):
        if cod in ("E02", "E10", "E07"):
            q = lugar((lambda q: longe(q, 400) and seco(q)) if cod == "E02" else (lambda q: not seco(q) and r._hidro().buffer(-20, 4).contains(ponto(q)) and longe(q, 200)) if cod == "E10" else lambda q: True)
            if q:
                nome = R.choice([n for n in ("Vila São Bento", "Recanto das Emas", "Setor Boa Esperança", "Povoado Lagoinha", "Jardim Aurora", "Chapéu de Couro") if n not in nomes_bons])
                nomes_bons.append(nome)
                k = novo(LP, None if cod == "E07" else [q], nome, 8)
                c = r._area().centroid().asPoint()
                nota(cod, [c.x(), c.y()] if cod == "E07" else q, [k], "nada", nome)
            return
        if cod in ("E11", "E12"):
            k = uma((RL,), lambda x: len(x["pts"]) > 3)
            if k:
                p = V[k]["pts"]
                if cod == "E11":
                    p[1], p[-2] = p[-2], p[1]
                    nota(cod, p[len(p) // 2], [k], "linha em ordem", "dois vértices trocados")
                else:
                    q = p[len(p) // 2]
                    nota(cod, q, [novo(LP, [list(q)], "Alto da Boa Vista", 8), k], "nada", "ponto em cima da linha")
            return
        if cod == "A08":
            k = uma((RP,), lambda x: (s := N.pelo_nome(x["at"]["nome"], r.par, r.est["modelo"])) and s[0] == "R")
            if k:
                t = R.choice([t for t in (2, 3, 12, 17) if t != V[k]["at"]["tipo"]])
                nota(cod, V[k]["pts"][0], [k], f"tipo = {V[k]['at']['tipo']}", f"tipo = {t}", "tipo")
                V[k]["at"]["tipo"] = t
            return
        cond = {"A02": lambda x: re.match(r"(Setor|Vila|Jardim|Condomínio|Loteamento|Praia|Povoado|Fazenda) ", x["at"]["nome"]), "A09": lambda x: x["cam"] == LP, "A10": lambda x: x["cam"] == LP, "A07": lambda x: x["cam"] == LP,
                "A11": lambda x: x["at"]["tipo"] in (4, 5, 6, 7), "A05": lambda x: len(x["at"]["nome"]) > 6}.get(cod, lambda x: True)
        k = uma((LP, RP), cond)
        if not k:
            return
        x = V[k]
        at, p, nome = x["at"], x["pts"][0], x["at"]["nome"]
        if cod == "E01":
            nota(cod, p, [k], nome, "apagado")
            V.pop(k)
        elif cod == "E03":
            for _ in range(300):
                d, an = R.uniform(800, 1200), R.uniform(0, 2 * math.pi)
                q = [p[0] + d * math.cos(an), p[1] + d * math.sin(an)]
                if r._dentro(q) and seco(q) and longe(q, 120):
                    x["pts"] = [q]
                    return nota(cod, q, [k], "no lugar", f"{d:.0f} m para o lado")
        elif cod == "E04":
            q = [p[0] + R.uniform(80, 130), p[1] + R.uniform(-90, 90)]
            if r._dentro(q) and seco(q):
                nota(cod, p, [k, novo(x["cam"], [q], nome, at["tipo"])], "um ponto", "o mesmo nome outra vez")
        elif cod == "E05":
            nota(cod, p, [k, novo(x["cam"], [list(p)], "Vila Nova Aliança", at["tipo"] if x["cam"] == LP else 12)], "um ponto", "outro nome no mesmo lugar")
        elif cod == "E06":
            b = r._area().boundingBox()
            q = [b.xMinimum() - 90, R.uniform(b.yMinimum() + 500, b.yMaximum() - 500)]
            nota(cod, q, [novo(LP, [q], "Santa Fé", 8)], "nada", "90 m fora da moldura")
        elif cod == "E08":
            x["pts"] = [p, [p[0] + 60, p[1] + 60]]
            nota(cod, p, [k], "uma parte", "duas partes")
        elif cod == "E09":
            o = uma((x["cam"],), lambda y: y is not x)
            if o:
                V[o]["at"]["id"] = at["id"]
                nota(cod, V[o]["pts"][0], [o, k], "id próprio", "id de outra")
        else:
            curto = {"Setor": "St.", "Vila": "Vl.", "Jardim": "Jd.", "Condomínio": "Cond.", "Loteamento": "Lot.", "Praia": "Pr.", "Povoado": "Pov.", "Fazenda": "Faz."}

            def letra():
                i = R.choice([j for j in range(2, len(nome) - 1) if nome[j].isalpha() and nome[j + 1].isalpha() and nome[j] != nome[j + 1]])
                return nome[:i] + nome[i + 1] + nome[i] + nome[i + 2:]

            campo, v = dict(A01=lambda: ("nome", None), A02=lambda: ("nome", curto[nome.split(" ")[0]] + nome[nome.index(" "):]), A03=lambda: ("nome", R.choice([nome.upper(), nome.lower()])), A04=lambda: ("nome", nome + " "), A05=lambda: ("nome", letra()),
                            A06=lambda: ("nome", R.choice(["Vila Rica", "Setor das Palmeiras", "Chácara Paraíso", "Recanto Feliz"])), A07=lambda: ("tipo", R.choice([15, 33, 9999])), A09=lambda: ("tipo", 1), A10=lambda: ("populacao", R.randrange(80, 900)),
                            A11=lambda: ("tipo", R.choice([t for t in (4, 5, 6, 7) if t != at["tipo"]])))[cod]()
            nota(cod, p, [k], f"{campo} = {at[campo]}", f"{campo} = {v}", campo)
            at[campo] = v

    ordem = [k for k, v in TIPOS.items() if so is None or k in so for _ in range(v[3])]
    R.shuffle(ordem)
    ordem.sort(key=lambda k: k not in ("A02", "A08", "A11", "E11"))  # os que têm poucas candidatas escolhem primeiro
    for cod in ordem:
        um(cod)
    volta, fid = QgsCoordinateTransform(QgsCoordinateReferenceSystem(crs), QgsCoordinateReferenceSystem("EPSG:4674"), QgsProject.instance()), {}
    for cam in (LP, RP, RL):
        c = _abre(copia, cam)
        t, pr = QgsCoordinateTransform(QgsCoordinateReferenceSystem(crs), c.crs(), QgsProject.instance()), c.dataProvider()
        pr.deleteFeatures([x["fid"] for x in r.f.values() if x["cam"] == cam])
        l, novas = sorted(k for k in V if V[k]["cam"] == cam), []
        R.shuffle(l)
        for k in l:
            f, x = QgsFeature(c.fields()), V[k]
            for n, v in x["at"].items():
                f.setAttribute(n, NULL if v is None else v)
            if x["pts"]:
                q = linha(x["pts"]) if cam == RL else QgsGeometry.fromMultiPointXY([QgsPointXY(*p) for p in x["pts"]])
                q.transform(t)
                q.convertToMultiType()
                f.setGeometry(q)
            novas.append(f)
        ok, postas = pr.addFeatures(novas)
        if not ok:
            raise RuntimeError(f"Falha ao gravar a cópia em {cam}.")
        fid.update({k: f"{cam} {f.id()}" for k, f in zip(l, postas)})
    for n, x in enumerate(gab, 1):
        x.update(n=n, feicoes=[fid[k] for k in x.pop("chaves") if k in fid])
        p = volta.transform(QgsPointXY(*x["geom"]))
        x["geom"] = [p.x(), p.y()]
    with open(gabarito, "w", encoding="utf-8") as f:
        json.dump(dict(origem=os.path.basename(origem), semente=semente, area=list(area), crs=crs, erros=gab), f, ensure_ascii=False, indent=1)
    for i in set(QgsProject.instance().mapLayers()) - abertas:
        QgsProject.instance().removeMapLayer(i)
    return dict(erros=len(gab), feicoes=len(V), nao_couberam=[k for k in sorted(set(ordem)) if sum(x["cod"] == k for x in gab) < TIPOS[k][3]])


def conferir(gabarito, banco):
    """Compara as flags salvas no banco com o gabarito: achados, perdidos e flags a mais."""
    with open(gabarito, encoding="utf-8") as f:
        g_ = json.load(f)
    crs, flags = QgsCoordinateReferenceSystem(g_["crs"]), []
    for s in "pla":
        c = _abre(banco, f"aux_revisao_{s}")
        t = QgsCoordinateTransform(c.crs(), crs, QgsProject.instance())
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            m = re.match(r".*?\] ([A-Z0-9+]+)(?: em (.*))?$", str(f["observacao"] or ""))
            flags.append(dict(camada=f"aux_revisao_{s}", fid=f.id(), g=g, desc=str(f["descricao"]), cods=set(m.group(1).split("+")) if m else set(), fs=set((m.group(2) or "").split(", ")) - {""} if m else set(), usada=False))
    ida = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4674"), crs, QgsProject.instance())
    linhas = []
    for e in g_["erros"]:
        g = ponto((lambda p: (p.x(), p.y()))(ida.transform(QgsPointXY(*e["geom"]))))
        # acerto: código esperado e a mesma feição; em topônimo apagado, a flag que diz o nome
        if e["cod"] == "E01":
            ok = [f for f in flags if f["cods"] & TIPOS["E01"][2] and (e["antes"] in f["desc"] and f["g"].distance(g) < 1500 or "V01" in f["cods"] and f["g"].distance(g) < 300)]
        else:
            ok = [f for f in flags if f["cods"] & TIPOS[e["cod"]][2] and (set(e["feicoes"]) & f["fs"] or "V01" in f["cods"] and f["g"].distance(g) < 100) and (e["campo"] != "nome" or "ome" in f["desc"])]
        for f in ok:
            f["usada"] = True
        linhas.append(dict({k: e[k] for k in ("n", "cod", "erro", "fonte", "feicoes", "antes", "depois", "campo")}, achado=bool(ok), flag=[f"{f['camada']} {f['fid']}: {f['desc']}" for f in ok][:2]))
    a = collections.Counter((x["fonte"], x["achado"]) for x in linhas)
    return dict(erros=len(linhas), achados=sum(x["achado"] for x in linhas), por_regra=f"{a[(False, True)]} de {a[(False, True)] + a[(False, False)]}", por_fonte=f"{a[(True, True)]} de {a[(True, True)] + a[(True, False)]}", perdidos=[x for x in linhas if not x["achado"]],
                a_mais=[f"{f['camada']} {f['fid']} {'+'.join(sorted(f['cods']))}: {f['desc']}" for f in flags if not f["usada"]], total_flags=len(flags), linhas=linhas)
