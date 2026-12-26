# -*- coding: utf-8 -*-
"""Planta erros conhecidos numa CÓPIA de um banco de área edificada e confere, depois, quais o revisor achou.

    from erros_de_teste import plantar, conferir
    plantar("bom.gpkg", "teste.gpkg", "gabarito.json", area=[xmin, ymin, xmax, ymax])   # sorteia; não abra o gabarito
    ... rodar o revisor em teste.gpkg e salvar as flags ...
    conferir("gabarito.json", "teste.gpkg")

As vias, a ferrovia e a hidrografia precisam estar abertas no projeto. O sorteio embaralha a ordem das feições, para o fid não denunciar o que foi mexido.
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
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer, NULL  # noqa: E402
from edif_rev import Revisor  # noqa: E402
from edif_rev import faces as G  # noqa: E402
from edif_rev.faces import comprimento, dentro, linha, ponto, ponto_em, recorta, vertices  # noqa: E402

D, C = "delimitador_area_edificada_l", "centroide_area_edificada_p"
# código: (o que é, só a imagem mostra?, códigos de flag que contam como acerto, quantos)
TIPOS = {
    "E01": ("Delimitador não chega à linha vizinha, vão de 3 a 15 m", False, {"D01"}, 2),
    "E02": ("Delimitador não chega à linha vizinha, vão de 0,2 a 0,9 m (não se vê na tela)", False, {"D01"}, 1),
    "E03": ("Delimitador passa do encontro, 8 a 25 m", False, {"D02"}, 1),
    "E04": ("Ziguezague no delimitador", False, {"G04"}, 1),
    "E05": ("Bico: vértice fora do lugar", False, {"G04", "G03"}, 1),
    "E06": ("Laço no delimitador", False, {"G03"}, 1),
    "E07": ("Delimitador repetido", False, {"D07"}, 1),
    "E08": ("Delimitador apagado entre área edificada e vazio", True, {"I02", "I03", "I04", "V01", "C02"}, 1),
    "E09": ("Delimitador cortando casas, 25 a 40 m para dentro", True, {"I05", "I03", "V01"}, 1),
    "E10": ("Delimitador folgado, 50 a 70 m para fora", True, {"I06", "I04", "V01"}, 1),
    "E11": ("Delimitador que divide uma quadra sem necessidade", False, {"D03", "D05"}, 1),
    "E12": ("Delimitador ao lado de uma via que já fecha o polígono", False, {"D04", "D03", "D05"}, 1),
    "E13": ("Vértice duplicado no delimitador", False, {"G02"}, 1),
    "E14": ("Quadra do meio da mancha sem centroide (furo)", False, {"C01", "C07"}, 4),
    "E15": ("Quadra da beira da mancha sem centroide", True, {"I01", "I03", "V01"}, 2),
    "E16": ("Dois centroides na mesma quadra", False, {"C02"}, 3),
    "E17": ("Centroide em cima da linha", False, {"C03"}, 1),
    "E18": ("Centroide dentro de massa d'água", False, {"C04"}, 1),
    "E19": ("Mancha isolada menor que o mínimo", False, {"M01"}, 1),
    "E20": ("Centroide em campo ou mata", True, {"I02", "V01"}, 1),
    "E21": ("Vazio grande do bairro marcado como edificado", True, {"I02", "I04", "V01"}, 1),
    "A01": ("assentamento_precario a preencher (9999)", False, {"A01"}, 1),
    "A02": ("assentamento_precario vazio", False, {"A01"}, 2),
    "A03": ("assentamento_precario fora do domínio", False, {"A01"}, 1),
    "A04": ("assentamento_precario Sim em quadra comum", True, {"A03", "V01"}, 2),
    "A05": ("Campo id repetido", False, {"G05"}, 1),
}


def _abre(caminho, nome):
    c = QgsVectorLayer(f"{caminho}|layername={nome}", nome, "ogr")
    return c if c.isValid() else None


def plantar(origem, copia, gabarito, area, semente=None, so=None):
    """Copia o banco e planta os erros em lugares sorteados. Devolve só a contagem, para não estragar o teste."""
    if os.path.exists(copia) or os.path.abspath(origem) == os.path.abspath(copia):
        raise ValueError("A cópia já existe.")
    semente = int.from_bytes(os.urandom(4), "big") if semente is None else semente
    R = random.Random(semente)
    a, c = sqlite3.connect(origem), sqlite3.connect(copia)  # cópia pelo SQLite: leva também o que ainda está no arquivo -wal
    a.backup(c)
    a.close()
    c.close()
    # o próprio leitor do revisor monta as faces do banco certo
    ref = _abre(origem, D)
    QgsProject.instance().addMapLayer(ref, False)
    r = Revisor(tempfile.mkdtemp())
    x = r.definir(ref.id(), area=area)
    if "erro" in x:
        raise ValueError(x["erro"])
    fs, crs = r._faces(), r.est["crs"]
    V = {k: dict(cam=x["cam"], g=x["pts"] if x["letra"] == "L" else x["p"], fid=x["fid"]) for k, x in r.f.items()}
    AT = {}
    for n in (D, C):
        for f in _abre(origem, n).getFeatures():
            AT[f"{'L' if n == D else 'C'}{f.id()}"] = {c_.name(): None if f[c_.name()] == NULL else f[c_.name()] for c_ in f.fields() if c_.name() != "fid"}
    for k in V:
        V[k]["at"] = dict(AT[k])
    mancha, usados, gab, faces_usadas = r._mancha(), [], [], []
    vazios = G.furos(mancha)
    n0 = 0

    def novo(cam, g, at=None):
        nonlocal n0
        n0 += 1
        u = str(uuid.uuid4())
        base = {k: None for k in next(v["at"] for v in V.values() if v["cam"] == cam)} if at is None else dict(at)
        base["id"] = u
        if "geocodigo" in base:
            base["geocodigo"] = u
        if cam == C and at is None:
            base["assentamento_precario"] = 2
        V[f"N{n0}"] = dict(cam=cam, g=g, at=base)
        return f"N{n0}"

    def nota(cod, geom, ks, antes, depois, campo=None):
        gab.append(dict(cod=cod, erro=TIPOS[cod][0], visual=TIPOS[cod][1], campo=campo, geom=[list(q) for q in geom], chaves=list(ks), antes=antes, depois=depois))
        usados.extend(ks)

    def livre(x):
        """Face com um centroide, longe das que já levaram erro."""
        return len(x["c"]) == 1 and x["c"][0] in V and x["c"][0] not in usados and all(x["g"].distance(y) > 40 for y in faces_usadas)

    def sorteia_face(cond):
        l = [x for x in fs if livre(x) and cond(x)]
        if not l:
            return None
        x = R.choice(l)
        faces_usadas.append(x["g"])
        return x

    def sorteia_delim(cond=lambda k: True):
        l = [k for k in V if V[k]["cam"] == D and k in r.f and k not in usados and comprimento(V[k]["g"]) > 60 and cond(k)]
        return R.choice(sorted(l)) if l else None
    m0 = r.minimo("area_min_mm2")

    def interna(x):
        """Tirando o centroide, vira furo (e não reentrância da borda)."""
        u = G.une_faces([y["g"] for y in fs if y["c"] and not y["agua"] and y is not x])
        return any(h.contains(x["g"].pointOnSurface()) for h in G.furos(u))

    def um(cod):
        if cod in ("E01", "E02", "E03"):
            k = sorteia_delim(lambda k: r._borda(V[k]["g"][0]) > 1 or r._borda(V[k]["g"][-1]) > 1)
            if not k:
                return
            p = V[k]["g"]
            if r._borda(p[-1]) < 1:
                p = p[::-1]
            fim, L = p[-1], comprimento(p)
            _, an = ponto_em(p, L)
            if cod == "E03":
                n = R.uniform(8, 25)
                p = p + [(fim[0] + n * math.cos(an), fim[1] + n * math.sin(an))]
            else:
                n = R.uniform(3, 15) if cod == "E01" else R.uniform(.2, .9)
                p = recorta(p, 0, L - n)
            V[k]["g"] = p
            nota(cod, [fim], [k], "ponta no encontro", f"ponta a {n:.1f} m {'depois' if cod == 'E03' else 'antes'} do encontro")
        elif cod in ("E04", "E05", "E06", "E13"):
            k = sorteia_delim(lambda k: comprimento(V[k]["g"]) > 130)
            if not k:
                return
            p = V[k]["g"]
            L = comprimento(p)
            s = R.uniform(.35, .6) * L

            def lado(d, o):
                q, t = ponto_em(p, s + d)
                return (q[0] - math.sin(t) * o, q[1] + math.cos(t) * o)
            if cod == "E04":
                m, f, txt = [lado(9 * i, 8 * (-1) ** i) for i in range(6)], 55, "ziguezague de 8 m para cada lado"
            elif cod == "E05":
                m, f, txt = [lado(3, R.choice([-1, 1]) * R.uniform(35, 50))], 6, "vértice puxado 35 a 50 m para o lado"
            elif cod == "E06":
                m, f, txt = [lado(25, 0), lado(20, 18), lado(5, 18), lado(8, -8)], 45, "laço de uns 20 m"
            else:
                i = min(range(1, len(p) - 1), key=lambda i: math.dist(p[i], lado(0, 0))) if len(p) > 2 else 0
                V[k]["g"] = p[:i + 1] + [p[i]] + p[i + 1:]
                nota(cod, [p[i]], [k], "um vértice", "dois vértices no mesmo lugar")
                return
            V[k]["g"] = recorta(p, 0, s) + m + recorta(p, s + f, L)
            nota(cod, [lado(f / 2, 0)], [k], "traço regular", txt)
        elif cod in ("E07", "E08"):
            k = sorteia_delim()
            if not k:
                return
            q = ponto_em(V[k]["g"], comprimento(V[k]["g"]) / 2)[0]
            if cod == "E07":
                n = novo(D, list(V[k]["g"]), V[k]["at"])
                nota(cod, [q], [k, n], "um delimitador", "dois iguais")
            else:
                p = V.pop(k)["g"]
                nota(cod, p, [k], "delimitador entre a área edificada e o vazio", "nada")
        elif cod in ("E09", "E10"):
            k = sorteia_delim(lambda k: comprimento(V[k]["g"]) > 150)
            if not k:
                return
            p = V[k]["g"]
            L, n = comprimento(p), R.uniform(25, 40) if cod == "E09" else R.uniform(50, 70)
            q, an = ponto_em(p, L / 2)
            for z in (1, -1):
                i = r._face_em((q[0] + z * .4 * math.sin(an), q[1] - z * .4 * math.cos(an)))
                if i is not None and bool(fs[i]["c"]) == (cod == "E09"):
                    break
            else:
                return
            m = []
            for s in [L * i / 12 for i in range(3, 10)]:
                q, an = ponto_em(p, s)
                m.append((q[0] + z * n * math.sin(an), q[1] - z * n * math.cos(an)))
            novo_p = recorta(p, 0, L / 8) + m + recorta(p, L * 7 / 8, L)
            if not linha(novo_p).isSimple() or not all(r._dentro(q) for q in m) or any(linha(m).distance(linha(v["g"])) < 5 for j, v in V.items() if v["cam"] == D and j != k) or \
                    any(linha(m).intersects(linha(l)) for _, l in r._limites()):
                return
            V[k]["g"] = novo_p
            nota(cod, m, [k], "delimitador rente às casas", f"{n:.0f} m para {'dentro' if cod == 'E09' else 'fora'} em uns {L * .6:.0f} m")
        elif cod == "E11":
            x = sorteia_face(lambda x: 4000 < x["g"].area() < 60000)
            if not x:
                return
            b = x["g"].orientedMinimumBoundingBox()
            _, _, an, w, h = b
            c = dentro(x["g"])
            an = math.radians(90 - an) + (0 if w < h else math.pi / 2)
            for t in (an, an + math.pi / 2):
                l = linha([(c[0] - 900 * math.cos(t), c[1] - 900 * math.sin(t)), (c[0] + 900 * math.cos(t), c[1] + 900 * math.sin(t))]).intersection(x["g"])
                ps = [p for p in G.partes_linha(l) if linha(p).distance(ponto(c)) < 1]
                if ps and comprimento(ps[0]) < 250:
                    break
            k = novo(D, ps[0])
            lados = G.monta([ps[0]] + [a for a in [q for p in G.partes_area(x["g"]) for q in p]], x["g"])
            lados = sorted((y for y in lados if y.area() > 300), key=lambda y: -y.area())
            if len(lados) != 2:
                V.pop(k)
                faces_usadas.pop()
                return
            V[x["c"][0]]["g"] = dentro(lados[0])
            n = novo(C, dentro(lados[1]), V[x["c"][0]]["at"])
            nota(cod, [ponto_em(ps[0], comprimento(ps[0]) / 2)[0]], [k, n, x["c"][0]], "quadra inteira", "quadra dividida, com um centroide de cada lado")
        elif cod == "E12":
            x = sorteia_face(lambda x: 6000 < x["g"].area() < 60000)
            if not x:
                return
            g = x["g"].buffer(-6, 2)
            a = max(G.partes_area(g), key=lambda p: comprimento(p[0]))[0]
            L = comprimento(a)
            p = recorta(a, 0, min(L * .45, 180))
            pts = [linha(q[0]).nearestPoint(ponto(e)).asPoint() for e in (p[0], p[-1]) for q in [max(G.partes_area(x["g"]), key=lambda z: comprimento(z[0]))]]
            p = [(pts[0].x(), pts[0].y())] + p + [(pts[1].x(), pts[1].y())]
            k = novo(D, p)
            nota(cod, [ponto_em(p, comprimento(p) / 2)[0]], [k, x["c"][0]], "a via fecha a quadra", "delimitador a 6 m da via")
        elif cod in ("E14", "E15"):
            x = sorteia_face((lambda x: 1500 < x["g"].area() < m0 and interna(x)) if cod == "E14" else (lambda x: 6000 < x["g"].area() < 60000 and not interna(x)))
            if not x:
                return
            k = x["c"][0]
            p = V.pop(k)["g"]
            nota(cod, [p], [k], "quadra com centroide", "quadra sem centroide")
        elif cod == "E16":
            x = sorteia_face(lambda x: x["g"].area() > 3000)
            if not x:
                return
            b = x["g"].buffer(-8, 3)
            for _ in range(200):
                e = b.boundingBox()
                q = (R.uniform(e.xMinimum(), e.xMaximum()), R.uniform(e.yMinimum(), e.yMaximum()))
                if b.contains(ponto(q)) and math.dist(q, V[x["c"][0]]["g"]) > 10:
                    n = novo(C, q, V[x["c"][0]]["at"])
                    nota(cod, [q], [x["c"][0], n], "um centroide", "dois centroides")
                    return
        elif cod == "E17":
            x = sorteia_face(lambda x: 1500 < x["g"].area() < m0)
            if not x:
                return
            k = x["c"][0]
            q = linha(max(G.partes_area(x["g"]), key=lambda z: comprimento(z[0]))[0]).nearestPoint(ponto(V[k]["g"])).asPoint()
            V[k]["g"] = (q.x(), q.y())
            nota(cod, [V[k]["g"]], [k], "centroide no meio da quadra", "centroide na linha")
        elif cod == "E18":
            l = [x for x in fs if x["agua"]]
            if l:
                q = dentro(R.choice(l)["g"])
                nota(cod, [q], [novo(C, q)], "água sem centroide", "centroide na água")
        elif cod == "E19":
            for _ in range(500):
                x = R.choice([x for x in fs if not x["c"] and not x["agua"] and x["g"].area() > 6 * m0])
                e = x["g"].boundingBox()
                q, w = (R.uniform(e.xMinimum(), e.xMaximum()), R.uniform(e.yMinimum(), e.yMaximum())), R.uniform(35, 50)
                p = [(q[0] + w * a, q[1] + w * b) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1))]
                h = linha(p)
                if x["g"].buffer(-40, 3).contains(h):
                    nota(cod, [q], [novo(D, p), novo(C, q)], "nada", f"mancha de {4 * w * w:.0f} m² isolada")
                    return
        elif cod in ("E20", "E21"):
            def ehvazio(x):
                return any(h.contains(x["g"].pointOnSurface()) for h in vazios)
            l = [x for x in fs if not x["c"] and not x["agua"] and x["g"].area() > m0 and ehvazio(x) == (cod == "E21") and all(ponto(dentro(x["g"])).distance(ponto(e["geom"][0])) > 80 for e in gab)]
            if l:
                q = dentro(R.choice(l)["g"])
                nota(cod, [q], [novo(C, q)], "sem centroide", "com centroide")
        elif cod == "A05":
            a, b = sorteia_face(lambda x: True), sorteia_face(lambda x: True)
            if a and b:
                V[b["c"][0]]["at"]["id"] = V[a["c"][0]]["at"]["id"]
                nota(cod, [V[b["c"][0]]["g"]], [b["c"][0], a["c"][0]], "ids diferentes", "mesmo id")
        else:
            x = sorteia_face(lambda x: x["g"].area() > 3000)
            if x:
                k = x["c"][0]
                v = {"A01": 9999, "A02": None, "A03": R.choice([0, 3, 7]), "A04": 1}[cod]
                antes = V[k]["at"]["assentamento_precario"]
                V[k]["at"]["assentamento_precario"] = v
                nota(cod, [V[k]["g"]], [k], str(antes), str(v), campo="assentamento_precario")
    ordem = [c_ for c_, t in TIPOS.items() for _ in range(t[3]) if not so or c_ in so]
    R.shuffle(ordem)
    ordem.sort(key=lambda c_: c_ not in ("E08", "E09", "E10"))  # os que precisam de delimitador comprido escolhem primeiro
    for cod in ordem:
        n = len(gab)
        for _ in range(12):
            um(cod)
            if len(gab) > n:
                break
    fid = {}
    for cam in (D, C):
        c = _abre(copia, cam)
        volta, pr = QgsCoordinateTransform(QgsCoordinateReferenceSystem(crs), c.crs(), QgsProject.instance()), c.dataProvider()
        velhas = {f"{'L' if cam == D else 'C'}{f.id()}": QgsGeometry(f.geometry()) for f in c.getFeatures()}
        exato = {}  # vértice que não foi mexido volta com a coordenada exata
        for k, h in velhas.items():
            if k in r.f and cam == D and r.f[k]["partes"] == 1:
                exato.update(zip([tuple(z) for z in r.f[k]["pts"]], vertices(h)))
        pr.deleteFeatures([f.id() for f in c.getFeatures()])
        l = sorted(k for k in V if V[k]["cam"] == cam)
        R.shuffle(l)
        novas = []
        for k in l:
            f = QgsFeature(c.fields())
            for n, v in V[k]["at"].items():
                f.setAttribute(n, NULL if v is None else v)
            if k in velhas and V[k]["g"] == (r.f[k]["pts"] if cam == D else r.f[k]["p"]):
                q = velhas[k]  # o que não foi mexido volta com a coordenada exata
            else:
                def grau(z):
                    y = volta.transform(QgsPointXY(*z))
                    return exato.get(tuple(z), (y.x(), y.y()))
                q = linha([grau(z) for z in V[k]["g"]]) if cam == D else ponto(grau(V[k]["g"]))
                q.convertToMultiType()
            f.setGeometry(q)
            novas.append(f)
        ok, postas = pr.addFeatures(novas)
        if not ok:
            raise RuntimeError(f"Falha ao gravar a cópia em {cam}.")
        fid.update({k: f"{cam} {f.id()}" for k, f in zip(l, postas)})
    volta = QgsCoordinateTransform(QgsCoordinateReferenceSystem(crs), QgsCoordinateReferenceSystem("EPSG:4674"), QgsProject.instance())
    for n, x in enumerate(gab, 1):
        x.update(n=n, feicoes=[fid[k] for k in x.pop("chaves") if k in fid])
        x["geom"] = [[p.x(), p.y()] for p in (volta.transform(QgsPointXY(*q)) for q in x["geom"])]
    with open(gabarito, "w", encoding="utf-8") as f:
        json.dump(dict(origem=os.path.basename(origem), semente=semente, area=list(area), crs=crs, erros=gab), f, ensure_ascii=False, indent=1)
    QgsProject.instance().removeMapLayer(ref.id())
    return dict(erros=len(gab), feicoes=len(V), nao_couberam=[k for k in sorted(set(ordem)) if sum(x["cod"] == k for x in gab) < TIPOS[k][3]])


def conferir(gabarito, banco):
    """Compara as flags salvas no banco com o gabarito: achados, perdidos e flags a mais."""
    with open(gabarito, encoding="utf-8") as f:
        g_ = json.load(f)
    crs = QgsCoordinateReferenceSystem(g_["crs"])
    flags = []
    for s in "pla":
        c = _abre(banco, f"aux_revisao_{s}")
        t = QgsCoordinateTransform(c.crs(), crs, QgsProject.instance())
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            m = re.match(r".*?\] ([A-Z0-9+]+)(?: em (.*))?$", str(f["observacao"] or ""))
            flags.append(dict(camada=f"aux_revisao_{s}", fid=f.id(), g=g, desc=str(f["descricao"]), cods=set(m.group(1).split("+")) if m else set(),
                              fs=set((m.group(2) or "").split(", ")) - {""} if m else set(), usada=False))
    ida = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4674"), crs, QgsProject.instance())
    linhas = []
    for e in g_["erros"]:
        p = [tuple(q) for q in e["geom"]]
        g = linha(p) if len(p) > 1 else ponto(p[0])
        g.transform(ida)
        # acerto: código esperado, a até 30 m do erro; o que é da feição inteira (repetida, ao lado da via, dois centroides) vale em qualquer ponto dela
        ok = [f for f in flags if f["cods"] & TIPOS[e["cod"]][2] and (f["g"].distance(g) <= (60 if e["cod"] == "E05" else 30) or e["cod"] in ("E07", "E10", "E11", "E12", "E16", "A05") and set(e["feicoes"][:2]) & f["fs"])
              and (e["cod"][0] != "A" or set(e["feicoes"]) & f["fs"])]
        for f in ok:
            f["usada"] = True
        linhas.append(dict(n=e["n"], cod=e["cod"], erro=e["erro"], visual=e["visual"], feicoes=e["feicoes"], antes=e["antes"], depois=e["depois"], campo=e["campo"],
                           achado=bool(ok), flag=[f"{f['camada']} {f['fid']}: {f['desc']}" for f in ok][:2]))
    a = collections.Counter((x["visual"], x["achado"]) for x in linhas)
    return dict(erros=len(linhas), achados=sum(x["achado"] for x in linhas), por_regra=f"{a[(False, True)]} de {a[(False, True)] + a[(False, False)]}",
                por_imagem=f"{a[(True, True)]} de {a[(True, True)] + a[(True, False)]}", perdidos=[x for x in linhas if not x["achado"]],
                a_mais=[f"{f['camada']} {f['fid']} {'+'.join(sorted(f['cods']))}: {f['desc']}" for f in flags if not f["usada"]], total_flags=len(flags), linhas=linhas)
