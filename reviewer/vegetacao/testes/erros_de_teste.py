# -*- coding: utf-8 -*-
"""Planta erros conhecidos numa CÓPIA de um banco de vegetação e confere, depois, quais o revisor achou.

    from erros_de_teste import plantar, conferir
    plantar("bom.gpkg", "teste.gpkg", "gabarito.json", area=[xmin, ymin, xmax, ymax])   # sorteia; não abra o gabarito
    ... rodar o revisor em teste.gpkg e salvar as flags ...
    conferir("gabarito.json", "teste.gpkg")

As vias, a ferrovia, a hidrografia e a área edificada precisam estar abertas no projeto. O sorteio embaralha a ordem das feições, para o fid não denunciar o que foi mexido.
Os polígonos da cópia são refeitos do que as linhas e os centroides com erro formam, como sairiam do DSGTools: um tipo errado não aparece só por comparação com o polígono certo.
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
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer, NULL  # noqa: E402
from veg_rev import Revisor  # noqa: E402
from veg_rev import faces as G  # noqa: E402
from veg_rev.comum import dec  # noqa: E402
from veg_rev.faces import comprimento, contorno, dentro, linha, poligono, ponto, ponto_em, recorta, vertices  # noqa: E402

D, C, A, W = "delimitador_vegetacao_l", "centroide_vegetacao_p", "cobter_vegetacao_a", "elemnat_terreno_sujeito_inundacao_a"
# código: (o que é, só a imagem mostra?, códigos de flag que contam como acerto, quantos)
TIPOS = {
    "E01": ("Delimitador não chega à linha vizinha, vão de 3 a 15 m", False, {"D01"}, 2),
    "E02": ("Delimitador não chega à linha vizinha, vão de 0,2 a 0,9 m (não se vê na tela)", False, {"D01"}, 1),
    "E03": ("Delimitador passa do encontro, 8 a 25 m", False, {"D02"}, 1),
    "E04": ("Ziguezague no delimitador", False, {"G04"}, 1),
    "E05": ("Bico: vértice fora do lugar", False, {"G04", "G03"}, 1),
    "E06": ("Laço no delimitador", False, {"G03"}, 1),
    "E07": ("Delimitador repetido", False, {"D07"}, 1),
    "E08": ("Delimitador apagado: dois tipos no mesmo polígono", False, {"C02"}, 2),
    "E09": ("Delimitador e um dos centroides apagados: um tipo engole o outro", True, {"I01", "I03", "V01"}, 1),
    "E10": ("Delimitador deslocado de 45 a 70 m para dentro do vizinho", True, {"I02", "I01", "V01"}, 2),
    "E11": ("Delimitador que divide um polígono sem necessidade", False, {"D03", "D05"}, 1),
    "E12": ("Delimitador ao lado de uma via ou rio que já fecha o polígono", False, {"D04", "D03", "D05"}, 1),
    "E13": ("Vértice duplicado no delimitador", False, {"G02"}, 1),
    "E14": ("Polígono sem centroide", False, {"C01"}, 3),
    "E15": ("Dois centroides do mesmo tipo no mesmo polígono", False, {"C02"}, 1),
    "E16": ("Dois centroides de tipos diferentes no mesmo polígono", False, {"C02"}, 2),
    "E17": ("Centroide em cima da linha", False, {"C03"}, 1),
    "E18": ("Centroide dentro de massa d'água ou área edificada", False, {"C04"}, 1),
    "E19": ("Mancha isolada menor que o mínimo", False, {"M01"}, 1),
    "E20": ("Tipo errado, com aspecto bem diferente na imagem", True, {"I01", "I03", "D03", "V01"}, 2),
    "E21": ("Tipo igual ao do vizinho: o delimitador deixa de separar", False, {"D03"}, 1),
    "A01": ("tipo a preencher (9999)", False, {"A01"}, 1),
    "A02": ("tipo vazio", False, {"A01"}, 1),
    "A03": ("tipo fora do domínio", False, {"A01"}, 1),
    "A04": ("sujeito_inundacao a preencher ou vazio", False, {"A01"}, 2),
    "A05": ("sujeito_inundacao Sim em brejo", False, {"A02"}, 1),
    "A06": ("Campo id repetido", False, {"G05"}, 1),
    "A07": ("sujeito_inundacao Sim sem fonte e sem terreno sujeito a inundação", False, {"A03", "T08"}, 1),
    "A08": ("Tipo que não existe no bioma", True, {"A04", "V01"}, 1),
    "U01": ("Tipo do polígono diferente do tipo do centroide", False, {"P02"}, 2),
    "U02": ("Polígono faltando", False, {"P04"}, 1),
    "U03": ("Contorno do polígono fora das linhas, 25 m", False, {"P03"}, 1),
    "U04": ("Polígono repetido", False, {"P01"}, 1),
    "W01": ("Brejo ou pântano sem terreno sujeito a inundação", False, {"T01"}, 1),
    "W02": ("Terreno sujeito a inundação não cobre um pedaço do brejo, 25 a 40 m", False, {"T01"}, 1),
    "W03": ("Terreno sujeito a inundação passa do brejo, 25 a 40 m", False, {"T09"}, 1),
    "W04": ("Terreno sujeito a inundação por cima de massa d'água", False, {"T02"}, 1),
    "W05": ("Terreno sujeito a inundação repetido", False, {"T03"}, 1),
    "W06": ("Terreno sujeito a inundação menor que o mínimo", False, {"T04"}, 1),
    "W07": ("Terreno sujeito a inundação partido em dois polígonos encostados", False, {"T05"}, 1),
    "W08": ("visivel a preencher, vazio ou fora do domínio", False, {"T07"}, 1),
    "W09": ("Terreno sujeito a inundação com fonte cobre o polígono, e o centroide diz Não", False, {"T08"}, 1),
    "W10": ("Terreno sujeito a inundação fora de brejo, sem fonte", False, {"T09"}, 1),
    "W12": ("Terreno sujeito a inundação copiado do OSM", False, {"T11"}, 1),
    "W11": ("Terreno sujeito a inundação com contorno que cruza a si mesmo", False, {"T06"}, 1),
}
CLASSE = {601: "mata", 602: "mata", 1296: "mata", 701: "aberta", 801: "aberta", 1200: "aberta"}   # o resto é liso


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
    for s in "pla":
        x = _abre(copia, f"aux_revisao_{s}")
        if x:
            x.dataProvider().deleteFeatures([f.id() for f in x.getFeatures()])
    ref = _abre(origem, D)  # o próprio leitor do revisor monta as faces do banco certo
    QgsProject.instance().addMapLayer(ref, False)
    r = Revisor(tempfile.mkdtemp())
    x = r.definir(ref.id(), area=area)
    if "erro" in x:
        raise ValueError(x["erro"])
    fs, crs, m0 = r._faces(), r.est["crs"], r.minimo("area_min_mm2")
    V = {k: dict(cam=x["cam"], g=x["pts"] if x["letra"] == "L" else x["p"]) for k, x in r.f.items() if x["letra"] != "T"}
    for n in (D, C):
        for f in _abre(origem, n).getFeatures():
            k = f"{'L' if n == D else 'C'}{f.id()}"
            if k in V:
                V[k]["at"] = {c_.name(): None if f[c_.name()] == NULL else f[c_.name()] for c_ in f.fields() if c_.name() != "fid"}
    usados, gab, ocupado, n0, planos = set(), [], [], 0, []

    def novo(cam, g, at=None, tipo=None):
        nonlocal n0
        n0 += 1
        u = str(uuid.uuid4())
        base = {k: None for k in next(v["at"] for v in V.values() if v["cam"] == cam)} if at is None else dict(at)
        base["id"] = u
        if "geocodigo" in base:
            base["geocodigo"] = u
        if cam == C and at is None:
            base["sujeito_inundacao"] = 2
        if tipo is not None:
            base["tipo"] = tipo
        V[f"N{n0}"] = dict(cam=cam, g=g, at=base)
        return f"N{n0}"

    def nota(cod, geom, ks, antes, depois, campo=None):
        gab.append(dict(cod=cod, erro=TIPOS[cod][0], visual=TIPOS[cod][1], campo=campo, geom=[list(q) for q in geom], chaves=list(ks), antes=str(antes), depois=str(depois)))
        usados.update(ks)

    def livre(x):
        return not x["agua"] and len(x["c"]) == 1 and x["v"] is not None and x["c"][0] not in usados and all(x["g"].distance(y) > 1 for y in ocupado)

    def face(cond=lambda x: True):
        l = [x for x in fs if livre(x) and cond(x)]
        if not l:
            return None
        x = R.choice(l)
        ocupado.append(x["g"])
        return x

    def lados(k):
        """As duas faces do meio do delimitador, livres e de tipos diferentes."""
        p = V[k]["g"]
        q, an = ponto_em(p, comprimento(p) / 2)
        ij = [r._face_em((q[0] + z * .4 * math.sin(an), q[1] - z * .4 * math.cos(an))) for z in (1, -1)]
        return [fs[i] for i in ij] if None not in ij and ij[0] != ij[1] else None

    def delim(cond=lambda k: True, faces_livres=False):
        l = []
        for k in sorted(V):
            if V[k]["cam"] == D and k in r.f and k not in usados and comprimento(V[k]["g"]) > 60 and cond(k):
                f = lados(k)
                if f and f[0]["v"] != f[1]["v"] and (all(livre(x) for x in f) if faces_livres else all(linha(V[k]["g"]).distance(y) > 1 for y in ocupado)):
                    l.append(k)
        return R.choice(l) if l else None

    def nome(t):
        return r._nome_tipo(t)

    def um(cod):
        if cod in ("E01", "E02", "E03"):
            k = delim(lambda k: r._borda(V[k]["g"][0]) > 40 or r._borda(V[k]["g"][-1]) > 40)
            if not k or math.dist(V[k]["g"][0], V[k]["g"][-1]) < 1:
                return
            p = V[k]["g"]
            if r._borda(p[-1]) <= 40:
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
            k = delim(lambda k: comprimento(V[k]["g"]) > 150)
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
            nota(cod, m if len(m) > 1 else [lado(f / 2, 0)], [k], "traço regular", txt)
        elif cod == "E07":
            k = delim()
            if k:
                n = novo(D, list(V[k]["g"]), V[k]["at"])
                nota(cod, [ponto_em(V[k]["g"], comprimento(V[k]["g"]) / 2)[0]], [k, n], "um delimitador", "dois iguais")
        elif cod in ("E08", "E09"):
            grande = cod == "E09"
            k = delim(lambda k: not grande or (f := lados(k)) and CLASSE.get(f[0]["v"]) != CLASSE.get(f[1]["v"]) and min(x["g"].area() for x in f) > 1.5 * m0, True)
            if not k:
                return
            f = sorted(lados(k), key=lambda x: x["g"].area())
            ocupado.extend(x["g"] for x in f)
            p = V.pop(k)["g"]
            if grande:
                V.pop(f[0]["c"][0])
                g = f[0]["g"]
                nota(cod, G.partes_area(g)[0][0], [k, f[0]["c"][0]], f"{nome(f[0]['v'])} e {nome(f[1]['v'])}, separados", f"só {nome(f[1]['v'])}")
            else:
                nota(cod, p, [k, f[0]["c"][0], f[1]["c"][0]], f"{nome(f[0]['v'])} e {nome(f[1]['v'])}, separados", "os dois centroides no mesmo polígono")
        elif cod == "E10":
            k = delim(lambda k: comprimento(V[k]["g"]) > 220 and (f := lados(k)) and CLASSE.get(f[0]["v"]) != CLASSE.get(f[1]["v"]))
            if not k:
                return
            p = V[k]["g"]
            L, n, z, m = comprimento(p), R.uniform(45, 70), R.choice([1, -1]), []
            for s in [L * i / 12 for i in range(3, 10)]:
                q, an = ponto_em(p, s)
                m.append((q[0] + z * n * math.sin(an), q[1] - z * n * math.cos(an)))
            q = recorta(p, 0, L / 8) + m + recorta(p, L * 7 / 8, L)
            if not linha(q).isSimple() or not all(r._dentro(w) for w in m) or any(linha(m).distance(linha(v["g"])) < 5 for j, v in V.items() if v["cam"] == D and j != k) or any(linha(m).intersects(linha(l)) for _, l in r._limites()) \
                    or any(linha(p + q[::-1] + [p[0]]).convexHull().contains(ponto(V[c_]["g"])) for x in lados(k) for c_ in x["c"] if c_ in V):
                return
            V[k]["g"] = q
            nota(cod, m, [k], "delimitador na mudança da imagem", f"{n:.0f} m para o lado em uns {L * .6:.0f} m")
        elif cod == "E11":
            x = face(lambda x: x["g"].area() > 2.5 * m0)
            if not x:
                return
            _, _, an, w, h = x["g"].orientedMinimumBoundingBox()
            q = dentro(x["g"])
            an = math.radians(90 - an) + (0 if w < h else math.pi / 2)
            for t in (an, an + math.pi / 2):
                l = linha([(q[0] - 3000 * math.cos(t), q[1] - 3000 * math.sin(t)), (q[0] + 3000 * math.cos(t), q[1] + 3000 * math.sin(t))]).intersection(x["g"])
                ps = [p for p in G.partes_linha(l) if linha(p).distance(ponto(q)) < 1]
                if ps and comprimento(ps[0]) < 700:
                    break
            else:
                return
            ld = [y for y in G.monta([ps[0]] + [a for p in G.partes_area(x["g"]) for a in p], x["g"]) if y.area() > 300]
            if len(ld) != 2:
                return
            k = novo(D, ps[0])
            V[x["c"][0]]["g"] = dentro(ld[0])
            n = novo(C, dentro(ld[1]), V[x["c"][0]]["at"])
            nota(cod, ps[0], [k, n, x["c"][0]], "um polígono", f"dois polígonos de {nome(x['v'])}")
        elif cod == "E12":
            def cond(x):
                return x["g"].area() > m0 and any(linha(p).intersection(contorno(x["g"]).buffer(.1, 2)).length() > 200 for _, p in r._limites() if linha(p).boundingBoxIntersects(x["g"]))
            x = face(cond)
            if not x:
                return
            b = contorno(x["g"])
            l = max((linha(p) for _, p in r._limites() if linha(p).boundingBoxIntersects(x["g"])), key=lambda g: g.intersection(b.buffer(.1, 2)).length())
            p = max(G.partes_linha(contorno(x["g"].buffer(-6, 2)).intersection(l.buffer(6.5, 4))), key=comprimento, default=None)
            if not p or comprimento(p) < 120:
                return
            p = recorta(p, 0, min(comprimento(p), 220))
            e = [l.nearestPoint(ponto(q)).asPoint() for q in (p[0], p[-1])]
            p = [(e[0].x(), e[0].y())] + p + [(e[1].x(), e[1].y())]
            if linha(p).isSimple():
                nota(cod, p, [novo(D, p), x["c"][0]], "a via ou o rio fecha o polígono", "delimitador a 6 m da linha")
        elif cod in ("E14", "E17"):
            x = face(lambda x: x["g"].area() > 3000)
            if not x:
                return
            k = x["c"][0]
            if cod == "E14":
                nota(cod, [V.pop(k)["g"]], [k], "um centroide", "nenhum")
            else:
                q = R.choice([q for q in G.partes_area(x["g"])[0][0] if r._borda(q) > 5] or [None])
                if q:
                    V[k]["g"] = q
                    nota(cod, [q], [k], "centroide no meio", "centroide na linha")
        elif cod in ("E15", "E16"):
            x = face(lambda x: x["g"].area() > 5000)
            if not x:
                return
            b, e = x["g"].buffer(-8, 3), x["g"].boundingBox()
            for _ in range(300):
                q = (R.uniform(e.xMinimum(), e.xMaximum()), R.uniform(e.yMinimum(), e.yMaximum()))
                if b.contains(ponto(q)) and math.dist(q, V[x["c"][0]]["g"]) > 15:
                    t = x["v"] if cod == "E15" else R.choice([t for t in (601, 701, 901, 198) if t != x["v"]])
                    n = novo(C, q, V[x["c"][0]]["at"], t)
                    nota(cod, [q], [x["c"][0], n], nome(x["v"]), f"{nome(x['v'])} e {nome(t)}")
                    return
        elif cod == "E18":
            l = [x for x in fs if x["agua"] and x["g"].area() > 500]
            if l:
                q = dentro(R.choice(l)["g"])
                nota(cod, [q], [novo(C, q, tipo=901)], "sem centroide", "centroide de campo")
        elif cod == "E19":
            for _ in range(400):
                l = [x for x in fs if livre(x) and x["g"].area() > 6 * m0]
                if not l:
                    return
                x = R.choice(l)
                e, w = x["g"].boundingBox(), R.uniform(35, 50)
                q = (R.uniform(e.xMinimum(), e.xMaximum()), R.uniform(e.yMinimum(), e.yMaximum()))
                p = [(q[0] + w * a, q[1] + w * b) for a, b in ((-1, -1), (1, -1), (1, 1), (-1, 1), (-1, -1))]
                if x["g"].buffer(-40, 3).contains(linha(p)) and math.dist(q, V[x["c"][0]]["g"]) > 100:
                    t = 901 if x["v"] != 901 else 601
                    ocupado.append(x["g"])
                    nota(cod, [q], [novo(D, p), novo(C, q, tipo=t)], nome(x["v"]), f"{nome(t)} em {4 * w * w:.0f} m²")
                    return
        elif cod in ("E20", "E21"):
            def cond(x):
                viz = [y for y in fs if y is not x and y["v"] is not None and y["g"].distance(x["g"]) < .1]
                return x["g"].area() > 1.5 * m0 and (cod == "E21" or CLASSE.get(x["v"]) != "aberta") and any(y["v"] != x["v"] for y in viz)
            x = face(cond)
            if not x:
                return
            k = x["c"][0]
            ks = [k]
            if cod == "E20":
                t = 901 if CLASSE.get(x["v"]) == "mata" else 601
                if any(y["v"] == t and y["g"].distance(x["g"]) < .1 for y in fs):
                    t = 198 if t == 901 else 1296
            else:
                t = None
                for j in sorted(V):
                    if V[j]["cam"] == D and j in r.f and j not in usados and (f := lados(j)) and x in f and linha(V[j]["g"]).intersection(contorno(x["g"]).buffer(.1, 2)).length() > .6 * comprimento(V[j]["g"]):
                        t = next(y["v"] for y in f if y is not x)
                        onde = ponto_em(V[j]["g"], comprimento(V[j]["g"]) / 2)[0]
                        ks = [k, j]
                        break
                if t is None or t == x["v"]:
                    return
            V[k]["at"]["tipo"] = t
            nota(cod, [V[k]["g"]] if cod == "E20" else [onde], ks, nome(x["v"]), nome(t), campo="tipo")
        elif cod == "A06":
            a, b = face(), face()
            if a and b:
                V[b["c"][0]]["at"]["id"] = V[a["c"][0]]["at"]["id"]
                nota(cod, [V[b["c"][0]]["g"]], [b["c"][0], a["c"][0]], "ids diferentes", "mesmo id")
        elif cod[0] == "A":
            x = face(lambda x: x["v"] == 301 if cod == "A05" else x["v"] not in (301, 201, 150))
            if not x:
                return
            k = x["c"][0]
            n = "tipo" if cod in ("A01", "A02", "A03", "A08") else "sujeito_inundacao"
            v = {"A01": 9999, "A02": None, "A03": R.choice([600, 700, 999]), "A04": R.choice([9999, None]), "A05": 1, "A07": 1, "A08": R.choice([801, 501, 201])}[cod]
            nota(cod, [V[k]["g"]], [k], V[k]["at"][n], v, campo=n)
            V[k]["at"][n] = v
        else:
            if cod[0] == "U":
                planos.append(cod)
            gab.append(dict(cod=cod))
    ordem = [c_ for c_, t in TIPOS.items() for _ in range(t[3]) if not so or c_ in so]
    R.shuffle(ordem)
    ordem.sort(key=lambda c_: ("A05", "E09", "E10", "E08", "E20", "E21").index(c_) if c_ in ("A05", "E09", "E10", "E08", "E20", "E21") else 9)  # os que pedem condição rara escolhem primeiro
    for cod in ordem:
        n = len(gab)
        for _ in range(12):
            um(cod)
            if len(gab) > n:
                break
    gab = [x for x in gab if len(x) > 1]
    # polígonos: o que as linhas e os centroides com erro formam; os erros de ponta e vértice não mexem neles
    fino = {k for e in gab if e["cod"] in ("E01", "E02", "E03", "E04", "E05", "E06", "E13") for k in e["chaves"]}
    nf = G.monta([p for _, p in r._limites()] + [r.f[k]["pts"] if k in fino else v["g"] for k, v in V.items() if v["cam"] == D], r._area())
    pol, cs = [], [v for v in V.values() if v["cam"] == C]
    for g in nf:
        q = g.pointOnSurface()
        if any(m.contains(q) for m in r._masc):
            continue
        meus = [v for v in cs if g.contains(ponto(v["g"]))]
        if meus:
            pol.append([g, meus[0]["at"]["tipo"]])
    marcas = [linha(e["geom"]) if len(e["geom"]) > 1 else ponto(e["geom"][0]) for e in gab]
    bons = [x for x in pol if x[0].area() > 5000 and all(m.distance(x[0]) > 40 for m in marcas) and str(x[1]) in r._valores("tipo")]
    R.shuffle(bons)
    for cod in planos:
        if not bons:
            continue
        x = bons.pop()
        q = dentro(x[0])
        antes, depois = "um polígono", "nenhum"
        if cod == "U01":
            antes, x[1] = nome(x[1]), R.choice([t for t in (601, 701, 901, 198) if t != x[1]])
            depois = nome(x[1])
        elif cod == "U02":
            pol.remove(x)
        elif cod == "U03":
            q = R.choice([q for q in G.partes_area(x[0])[0][0] if r._borda(q) > 30] or [None])
            if q is None:
                continue
            soma, b = R.choice([True, False]), ponto(q).buffer(25, 6)
            x[0] = max((poligono(p) for p in G.partes_area(x[0].combine(b) if soma else x[0].difference(b))), key=lambda g: g.area())
            antes, depois = "contorno na linha", "25 m a mais" if soma else "25 m a menos"
        else:
            pol.append(list(x))
            depois = "o mesmo polígono duas vezes"
        nota(cod, [q], [], antes, depois, campo="tipo" if cod == "U01" else None)
    volta = QgsCoordinateTransform(QgsCoordinateReferenceSystem(crs), QgsCoordinateReferenceSystem("EPSG:4674"), QgsProject.instance())
    c = _abre(copia, A)
    if c:
        t, pr, novas = QgsCoordinateTransform(QgsCoordinateReferenceSystem(crs), c.crs(), QgsProject.instance()), c.dataProvider(), []
        pr.deleteFeatures([f.id() for f in c.getFeatures()])
        R.shuffle(pol)
        for g, v in pol:
            f, h = QgsFeature(c.fields()), QgsGeometry(g)
            h.transform(t)
            h.convertToMultiType()
            f.setGeometry(h)
            f["tipo"], f["id"] = NULL if v is None else v, str(uuid.uuid4())
            novas.append(f)
        if not pr.addFeatures(novas)[0]:
            raise RuntimeError("Falha ao gravar os polígonos na cópia.")
    # terreno sujeito a inundação: um erro em cada polígono; os novos entram longe dos outros erros
    c = _abre(copia, W)
    if c:
        ts = [dict(g=QgsGeometry(x["g"]), vis=x["at"].get("visivel"), obs=x["obs"], fid=x["fid"]) for x in r.f.values() if x["letra"] == "T"]
        R.shuffle(ts)
        com = [x for x in ts if all(m.distance(x["g"]) > 40 for m in marcas) and x["g"].area() > 2 * m0]
        umido = G.une([x["g"] for x in ts] + [x["g"] for x in fs if x["v"] == 301])
        for cod in [c_ for c_ in ordem if c_[0] == "W"]:
            x, q, antes, depois = None, None, "um polígono", ""
            if cod in ("W01", "W02", "W03", "W05", "W07", "W08", "W11"):
                if not com:
                    continue
                x = com.pop()
                q = dentro(x["g"])
            if cod == "W01":
                ts.remove(x)
                depois = "nenhum"
            elif cod in ("W02", "W03"):
                n = R.uniform(25, 40)
                l = [z for z in G.partes_area(x["g"])[0][0] if r._borda(z) > 80 and not any(m.buffer(n + 1, 4).contains(ponto(z)) for m in r._masc)]
                if not l:
                    continue
                q = R.choice(l)
                b = ponto(q).buffer(n, 8)
                x["g"] = max((poligono(p) for p in G.partes_area(x["g"].difference(b) if cod == "W02" else x["g"].combine(b))), key=lambda g: g.area())
                antes, depois = "contorno do brejo", f"{n:.0f} m a {'menos' if cod == 'W02' else 'mais'}"
            elif cod == "W05":
                ts.append(dict(x))
                depois = "o mesmo polígono duas vezes"
            elif cod == "W07":
                e = x["g"].boundingBox()
                m = dentro(x["g"])
                p = [poligono(z) for z in G.partes_area(x["g"].intersection(QgsGeometry.fromRect(QgsRectangle(e.xMinimum() - 1, e.yMinimum() - 1, m[0], e.yMaximum() + 1))))]
                s = [poligono(z) for z in G.partes_area(x["g"].intersection(QgsGeometry.fromRect(QgsRectangle(m[0], e.yMinimum() - 1, e.xMaximum() + 1, e.yMaximum() + 1))))]
                ts.remove(x)
                ts += [dict(x, g=g) for g in p + s]
                corte = max(G.partes_linha(linha([(m[0], e.yMinimum() - 1), (m[0], e.yMaximum() + 1)]).intersection(x["g"])), key=comprimento)
                depois = f"{len(p + s)} polígonos encostados"
            elif cod == "W08":
                antes, x["vis"] = x["vis"], R.choice([9999, None, 7])
                depois = x["vis"]
            elif cod == "W11":
                a = G.partes_area(x["g"])[0]
                i = R.randrange(1, len(a[0]) - 2)
                (x1, y1), (x2, y2) = a[0][i], a[0][i + 1]
                L = math.dist(a[0][i], a[0][i + 1]) or 1
                u, w = (x2 - x1) / L, (y2 - y1) / L
                m = ((x1 + x2) / 2, (y1 + y2) / 2)
                x["g"] = poligono([a[0][:i + 1] + [m, (m[0] + 15 * u - 15 * w, m[1] + 15 * w + 15 * u), (m[0] - 15 * w, m[1] + 15 * u), (m[0] + 15 * u, m[1] + 15 * w)] + a[0][i + 1:]] + a[1:])
                q, antes, depois = m, "contorno simples", "laço de uns 15 m"
            elif cod == "W04":
                l = [m for m in r._agua if m.area() > 2000]
                if not l:
                    continue
                g = R.choice(l)
                q = dentro(g)
                perto = [x for x in ts if x["g"].distance(g) < .05]
                if perto:  # o brejo encosta na água: o terreno dele passa por cima dela
                    perto[0]["g"] = G.une_faces([perto[0]["g"], g])
                elif g.distance(umido) < 90:
                    continue
                else:
                    ts.append(dict(g=ponto(q).buffer(max(75, math.sqrt(m0 / 3) + 10), 12), vis=1, obs="fonte de teste"))
                antes, depois = "água", "terreno por cima"
            else:
                l = [x for x in fs if livre(x) and x["v"] not in (301, 150, 201) and x["g"].distance(umido) > 5 and x["g"].area() > 1.3 * m0 and (cod == "W09" or not x["g"].buffer(-85, 3).isEmpty()) and all(m.distance(x["g"]) > 5 for m in marcas)]
                if not l:
                    continue
                x = R.choice(l)
                ocupado.append(x["g"])
                q = dentro(x["g"])
                antes = f"{nome(x['v'])}, sem terreno"
                ts.append(dict(g=QgsGeometry(x["g"]) if cod == "W09" else ponto(q).buffer(80 if cod in ("W10", "W12") else 45, 12), vis=1, obs="OSM 2026" if cod == "W12" else None if cod == "W10" else "fonte de teste"))
                if cod in ("W10", "W12") and ts[-1]["g"].area() > .5 * x["g"].area():
                    V[x["c"][0]]["at"]["sujeito_inundacao"] = 1  # um erro só
                depois = "terreno sujeito a inundação de " + dec(ts[-1]["g"].area() / 1e4, 2) + " ha"
                umido = G.une([umido, ts[-1]["g"]])
            nota(cod, corte if cod == "W07" else [q], [x["c"][0]] if cod == "W09" else [], antes, depois, campo="visivel" if cod == "W08" else None)
        t, pr, novas = QgsCoordinateTransform(QgsCoordinateReferenceSystem(crs), c.crs(), QgsProject.instance()), c.dataProvider(), []
        pr.deleteFeatures([f.id() for f in c.getFeatures()])
        R.shuffle(ts)
        for x in ts:
            f, h = QgsFeature(c.fields()), QgsGeometry(x["g"])
            h.transform(t)
            h.convertToMultiType()
            f.setGeometry(h)
            f["visivel"], f["id"], f["observacao"] = NULL if x["vis"] is None else x["vis"], str(uuid.uuid4()), x["obs"] or NULL
            novas.append(f)
        if novas and not pr.addFeatures(novas)[0]:
            raise RuntimeError("Falha ao gravar o terreno sujeito a inundação na cópia.")
    fid = {}
    for cam in (D, C):
        c = _abre(copia, cam)
        t, pr = QgsCoordinateTransform(QgsCoordinateReferenceSystem(crs), c.crs(), QgsProject.instance()), c.dataProvider()
        velhas = {f"{'L' if cam == D else 'C'}{f.id()}": QgsGeometry(f.geometry()) for f in c.getFeatures()}
        exato = {}  # vértice que não foi mexido volta com a coordenada exata
        for k, h in velhas.items():
            if k in r.f and cam == D and r.f[k]["partes"] == 1:
                exato.update(zip([tuple(z) for z in r.f[k]["pts"]], vertices(h)))
        pr.deleteFeatures([int(k[1:]) for k in velhas if k in r.f])
        l = sorted(k for k in V if V[k]["cam"] == cam)
        R.shuffle(l)
        novas = []
        for k in l:
            f = QgsFeature(c.fields())
            for n, v in V[k]["at"].items():
                f.setAttribute(n, NULL if v is None else v)
            if k in velhas and V[k]["g"] == (r.f[k]["pts"] if cam == D else r.f[k]["p"]):
                q = velhas[k]
            else:
                def grau(z):
                    y = t.transform(QgsPointXY(*z))
                    return exato.get(tuple(z), (y.x(), y.y()))
                q = linha([grau(z) for z in V[k]["g"]]) if cam == D else ponto(grau(V[k]["g"]))
                q.convertToMultiType()
            f.setGeometry(q)
            novas.append(f)
        ok, postas = pr.addFeatures(novas)
        if not ok:
            raise RuntimeError(f"Falha ao gravar a cópia em {cam}.")
        fid.update({k: f"{cam} {f.id()}" for k, f in zip(l, postas)})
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
        ok = [f for f in flags if f["cods"] & TIPOS[e["cod"]][2] and (f["g"].distance(g) <= (60 if e["cod"] == "E05" else 30) or e["cod"] in ("E07", "E08", "E10", "E11", "E12", "E15", "E16", "E20", "E21", "A06") and set(e["feicoes"][:2]) & f["fs"])
              and (e["cod"][0] != "A" or set(e["feicoes"]) & f["fs"])]
        for f in ok:
            f["usada"] = True
        linhas.append(dict(n=e["n"], cod=e["cod"], erro=e["erro"], visual=e["visual"], feicoes=e["feicoes"], antes=e["antes"], depois=e["depois"], campo=e["campo"],
                           achado=bool(ok), flag=[f"{f['camada']} {f['fid']}: {f['desc']}" for f in ok][:2]))
    a = collections.Counter((x["visual"], x["achado"]) for x in linhas)
    return dict(erros=len(linhas), achados=sum(x["achado"] for x in linhas), por_regra=f"{a[(False, True)]} de {a[(False, True)] + a[(False, False)]}",
                por_imagem=f"{a[(True, True)]} de {a[(True, True)] + a[(True, False)]}", perdidos=[x for x in linhas if not x["achado"]],
                a_mais=[f"{f['camada']} {f['fid']} {'+'.join(sorted(f['cods']))}: {f['desc']}" for f in flags if not f["usada"]], total_flags=len(flags), linhas=linhas)
