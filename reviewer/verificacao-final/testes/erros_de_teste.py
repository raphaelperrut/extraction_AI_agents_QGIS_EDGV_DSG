# -*- coding: utf-8 -*-
"""Planta erros conhecidos numa CÓPIA de um banco com todas as camadas e confere, depois, quais o revisor achou.

    from erros_de_teste import plantar, conferir
    plantar("bom.gpkg", "teste.gpkg", "gabarito.json")   # sorteia o lugar; não abra o gabarito
    ... rodar o revisor em teste.gpkg e gravar as flags com salvar=True ...
    conferir("gabarito.json", "teste.gpkg")

Erro que não cabe no banco (falta a camada, ou não há feição que sirva) é pulado e contado.
"""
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
from osgeo import ogr  # noqa: E402
from qgis.core import Qgis, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorLayer, NULL  # noqa: E402
from final_rev import Revisor, geometria as G  # noqa: E402
from final_rev.comum import AGUA, COTADO, CURVA, DRE, TSI, URB, VEG, VIA, inteiro  # noqa: E402
from final_rev.geometria import linha, ponto  # noqa: E402

D, C = "delimitador_vegetacao_l", "centroide_vegetacao_p"
# código: (o que é, só a imagem mostra?, códigos de flag que contam como acerto, quantos)
TIPOS = {
    "E01": ("Polígono de vegetação e centroide apagados: buraco grande", False, {"C01"}, 2),
    "E02": ("Fresta de 0,3 a 3 m entre dois polígonos", False, {"C01"}, 2),
    "E03": ("Polígono entra 10 a 25 m no vizinho", False, {"C02"}, 2),
    "E04": ("Polígono sem centroide", False, {"C03"}, 1),
    "E05": ("Segundo centroide, de outro tipo", False, {"C04"}, 1),
    "E06": ("Tipo do polígono diferente do tipo do centroide", False, {"C05"}, 1),
    "E07": ("Delimitador apagado entre dois polígonos", False, {"C06", "C08"}, 1),
    "E08": ("Mancha de vegetação menor que o mínimo", False, {"M01"}, 1),
    "E09": ("Massa d'água mais estreita que o mínimo", False, {"M03"}, 1),
    "E10": ("Rua sem saída menor que o mínimo", False, {"M04"}, 1),
    "E11": ("Ponta de via que não chega à outra, 0,3 a 4 m", False, {"K01"}, 2),
    "E12": ("Ponta de via que passa da outra, 0,3 a 4 m", False, {"K02"}, 1),
    "E13": ("Via não dividida no encontro", False, {"K04", "K05"}, 2),
    "E14": ("Trecho de via sobre outro", False, {"K06", "G04"}, 1),
    "E15": ("Trecho partido sem motivo", False, {"K07"}, 1),
    "E16": ("Drenagem com o sentido trocado", False, {"K09"}, 1),
    "E17": ("Ponta que não chega à moldura, 0,3 a 4 m", False, {"K03"}, 1),
    "E18": ("Via nova que atravessa o rio sem obra", False, {"K10"}, 1),
    "E19": ("Edificação dentro d'água", False, {"R02"}, 1),
    "E20": ("Edificação genérica dentro da área edificada", False, {"R04"}, 1),
    "E21": ("Curva de nível com a cota errada", False, {"R05"}, 1),
    "E22": ("Pedaço do brejo sem terreno sujeito a inundação", False, {"R07"}, 1),
    "E23": ("Duas edificações da mesma classe quase no mesmo lugar", False, {"R09"}, 1),
    "G01": ("Polígono que cruza a si mesmo", False, {"G02"}, 1),
    "G02": ("Vértice duplicado", False, {"G03"}, 2),
    "G03": ("Feição repetida", False, {"G04"}, 1),
    "G04": ("Campo id repetido", False, {"G06"}, 1),
    "G05": ("Feição que sai da moldura", False, {"G07"}, 1),
    "G06": ("Bico: ângulo fechado numa via", False, {"G08"}, 1),
    "A01": ("Atributo obrigatório vazio ou a preencher", False, {"A01"}, 3),
    "A02": ("Valor fora da lista", False, {"A02"}, 2),
    "A03": ("Nome com espaço a mais", False, {"A03"}, 1),
    "P01": ("Ponto cotado com cota múltipla da equidistância", False, {"P02", "P03", "P06"}, 1),
    "P02": ("Ponto cotado com cota errada em 30 m", False, {"P03", "P06"}, 1),
    "P03": ("Ponto cotado repetido a 25 m", False, {"P07"}, 1),
    "V01": ("Tipo de vegetação errado no polígono e no centroide", True, {"V01"}, 2),
}


def _camadas(caminho):
    d, out = ogr.Open(caminho), {}
    for i in range(d.GetLayerCount()):
        n = d.GetLayer(i).GetName()
        c = QgsVectorLayer(f"{caminho}|layername={n}", n, "ogr")
        if c.isValid() and c.isSpatial():
            out[n] = c
    return out


def plantar(origem, copia, gabarito, semente=None, so=None):
    """Copia o banco e planta os erros em lugares sorteados. Devolve só a contagem, para não estragar o teste."""
    if os.path.exists(copia) or os.path.abspath(origem) == os.path.abspath(copia):
        raise ValueError("A cópia já existe.")
    semente = int.from_bytes(os.urandom(4), "big") if semente is None else semente
    R = random.Random(semente)
    a, c = sqlite3.connect(origem), sqlite3.connect(copia)
    a.backup(c)
    a.close()
    c.close()
    P = QgsProject.instance()
    if P.mapLayers():
        raise ValueError("Comece com o projeto vazio.")
    cam = _camadas(copia)
    P.addMapLayers(list(cam.values()))
    for s in "pla":
        cam[f"aux_revisao_{s}"].dataProvider().truncate()
    r = Revisor(tempfile.mkdtemp())
    x = r.definir()
    if "erro" in x:
        raise ValueError(x["erro"])
    r.verificar()
    lugares, usados, gab, pulados = [], set(), [], []
    for q in r.est["ap"]:  # longe do que já é apontado no banco de origem, para o acerto ser do erro plantado
        if len(q["fs"]) < 6 and q["cod"][0] in "GCKMP":
            usados.update(q["fs"])
    T = {}

    def camada_geo(g, n):
        g = QgsGeometry(g)
        if n not in T:
            T[n] = QgsCoordinateTransform(QgsCoordinateReferenceSystem(r.est["crs"]), cam[n].crs(), P)
        g.transform(T[n])
        if cam[n].wkbType() > 3:
            g.convertToMultiType()
        return g

    def nova(n, g, at=None, de=None):
        f = QgsFeature(cam[n].fields())
        base = {} if de is None else {k: v for k, v in r.f[de]["at"].items() if k != "fid"}
        base.update(at or {})
        base.setdefault("id", str(uuid.uuid4()))
        if at is None or "id" not in at:
            base["id"] = str(uuid.uuid4())
        for k, v in base.items():
            i = cam[n].fields().indexOf(k)
            if i >= 0 and v is not None and k != "fid":
                f.setAttribute(i, v)
        f.setGeometry(camada_geo(g, n))
        ok, _ = cam[n].dataProvider().addFeatures([f])
        assert ok, n

    def geom(k, g):
        n, i = k.split("/")
        assert cam[n].dataProvider().changeGeometryValues({int(i): camada_geo(g, n)})

    def atrib(k, campo, v):
        n, i = k.split("/")
        assert cam[n].dataProvider().changeAttributeValues({int(i): {cam[n].fields().indexOf(campo): v}})

    def apaga(k):
        n, i = k.split("/")
        cam[n].dataProvider().deleteFeatures([int(i)])

    def livre(p, d=60):
        return r._dentro(p) and all(math.dist(p, q) > d for q in lugares)

    def sorteia(l, cond=lambda x: True, longe_borda=30):
        l = [x for x in l if x["k"] not in usados and cond(x)]
        R.shuffle(l)
        for x in l:
            p = G.dentro(x["g"]) if x["t"] == "a" else G.ponto_em(G.partes_linha(x["g"])[0], x["g"].length() / 2)[0] if x["t"] == "l" else tuple(x["g"].centroid().asPoint())
            if livre(p) and r._borda(p) > longe_borda:
                return x, p
        return None, None

    def nota(cod, p, ks, extra=""):
        lugares.append(tuple(p))
        usados.update(ks)
        gab.append(dict(cod=cod, erro=TIPOS[cod][0], visual=TIPOS[cod][1], x=round(p[0], 2), y=round(p[1], 2), feicoes=list(ks), detalhe=extra))
        return True

    def cents(x):
        return [y for y in r._perto(x["g"], 0, C) if x["g"].contains(y["g"])]

    def vizinhas(m0=60):
        l = [x for x in r._de(VEG) if x["k"] not in usados and x["g"].area() > 4000]
        R.shuffle(l)
        for x in l:
            for m, y, c in r._vizinhos(x["g"], VEG):
                q = max((p for p in G.partes_linha(c)), key=G.comprimento, default=None)
                if q and G.comprimento(q) > m0 and y["k"] not in usados:
                    p, an = G.ponto_em(q, G.comprimento(q) / 2)
                    if livre(p) and r._borda(p) > 40:
                        yield x, y, q, p, an

    def pontas(solta=False):
        """Pontas de via num encontro em T com três trechos."""
        l = [(q, t) for q, t in r._rede(VIA).items() if len(t) == 3 and livre(t[0][2]) and r._borda(q) > 40 and not any(k in usados for k, _, _ in t)]
        R.shuffle(l)
        for q, t in l:
            def rumo(a):
                pts = G.partes_linha(r.f[a[0]]["g"])[0]
                pts = pts if a[1] == 0 else pts[::-1]
                v = G.ponto_em(pts, min(8, G.comprimento(pts) * .9))[0]
                return math.atan2(v[1] - pts[0][1], v[0] - pts[0][0])
            for i in range(3):
                b, c2 = [t[j] for j in range(3) if j != i]
                if abs(math.cos(rumo(b) - rumo(c2)) + 1) < .02 and abs(math.sin(rumo(t[i]) - rumo(b))) > .8 and r.f[t[i][0]]["g"].length() > 60 and b[0] != c2[0]:
                    yield t[i], b, c2, rumo(t[i])

    def troca_ponta(a, p):
        pts = list(G.partes_linha(r.f[a[0]]["g"])[0])
        pts[a[1]] = tuple(p)
        geom(a[0], linha(pts))

    def funde(b, c2):
        """Une dois trechos num só: o nó do T some da via que passa."""
        pb, pc = (list(G.partes_linha(r.f[k[0]]["g"])[0]) for k in (b, c2))
        pb = pb if b[1] == -1 else pb[::-1]
        pc = pc if c2[1] == 0 else pc[::-1]
        geom(b[0], linha(pb + pc[1:]))
        apaga(c2[0])

    def faz(cod):
        if cod == "E01":
            x, p = sorteia(r._de(VEG), lambda x: x["g"].area() > 3000 and len(cents(x)) == 1)
            if x:
                c = cents(x)[0]
                apaga(x["k"])
                apaga(c["k"])
                return nota(cod, p, [x["k"], c["k"]], f"{x['g'].area():.0f} m²")
        elif cod in ("E02", "E03"):
            for x, y, q, p, an in vizinhas():
                s = G.comprimento(q)
                m = linha(G.recorta(q, s / 2 - 20, s / 2 + 20))
                if cod == "E02":
                    w = R.uniform(.3, 3)
                    h = x["g"].difference(m.buffer(w, 3, Qgis.EndCapStyle.Flat, Qgis.JoinStyle.Miter, 2))
                else:
                    w = R.uniform(10, 25)
                    h = x["g"].combine(ponto(p).buffer(w, 8).intersection(y["g"]))
                l = G.partes_area(h)
                if len(l) != 1 or abs(h.area() - x["g"].area()) < 5:
                    continue
                geom(x["k"], G.poligono(l[0]))
                return nota(cod, p, [x["k"], y["k"]], f"{w:.2f} m")
        elif cod in ("E04", "E05", "E06", "V01"):
            x, p = sorteia(r._de(VEG), lambda x: len(cents(x)) == 1 and x["g"].area() > (30000 if cod == "V01" else 3000))
            if x:
                c = cents(x)[0]
                t = inteiro(x["at"]["tipo"])
                o = {601: 197, 602: 197, 1296: 197}.get(t, 601) if cod == "V01" else 198 if t != 198 else 901
                if cod == "E04":
                    apaga(c["k"])
                elif cod == "E05":
                    q = x["g"].buffer(-5, 2).difference(c["g"].buffer(15, 4)).pointOnSurface()
                    if q.isEmpty():
                        return False
                    nova(C, q, dict(tipo=o), c["k"])
                else:
                    atrib(x["k"], "tipo", o)
                    if cod == "V01":
                        atrib(c["k"], "tipo", o)
                return nota(cod, p, [x["k"], c["k"]], f"{t} para {o}")
        elif cod == "E07":
            x, p = sorteia(r._de(D), lambda x: x["g"].length() > 80)
            if x:
                apaga(x["k"])
                return nota(cod, p, [x["k"]], f"{x['g'].length():.0f} m")
        elif cod == "E08":
            x, p = sorteia(r._de(VEG), lambda x: x["g"].buffer(-45, 4).area() > 100)
            if x:
                p = tuple(x["g"].buffer(-45, 4).pointOnSurface().asPoint())
                c = cents(x)
                z = ponto(p).buffer(30, 8)
                if c and z.contains(c[0]["g"]):
                    return False
                o = 601 if inteiro(x["at"]["tipo"]) != 601 else 901
                geom(x["k"], x["g"].difference(z))
                nova(VEG, z, dict(tipo=o), x["k"])
                nova(D, G.contorno(z))
                nova(C, ponto(p), dict(tipo=o), c[0]["k"])
                return nota(cod, p, [x["k"]])
        elif cod == "E09" and r._de(AGUA):
            x, p = sorteia(r._de(VEG), lambda x: x["g"].buffer(-40, 4).area() > 100)
            if x:
                p = tuple(x["g"].buffer(-40, 4).pointOnSurface().asPoint())
                z = G.poligono([[(p[0] - 30, p[1] - 5), (p[0] + 30, p[1] - 5), (p[0] + 30, p[1] + 5), (p[0] - 30, p[1] + 5), (p[0] - 30, p[1] - 5)]])
                if any(z.contains(c["g"]) for c in cents(x)):
                    return False
                geom(x["k"], x["g"].difference(z))
                nova(AGUA, z, None, r._de(AGUA)[0]["k"])
                return nota(cod, p, [x["k"]])
        elif cod in ("E10", "E18", "G06", "E14", "E15"):
            x, p = sorteia(r._de(VIA), lambda x: x["g"].length() > 90)
            if cod == "E18" and r._de(DRE):
                for y in sorted(r._de(DRE), key=lambda _: R.random()):
                    q, an = G.ponto_em(G.partes_linha(y["g"])[0], y["g"].length() / 2)
                    z = [(q[0] + s * 40 * math.sin(an), q[1] - s * 40 * math.cos(an)) for s in (-1, 1)]
                    if livre(q) and all(y["g"].distance(linha(z)) > 20 for y in r._perto(linha(z), 20, VIA)) and r._borda(q) > 50 and r._de(VIA):
                        nova(VIA, linha(z), dict(tipo_elemento_viario=97), r._de(VIA)[0]["k"])
                        return nota(cod, q, [y["k"]])
                return False
            if x and cod != "E18":
                pts = G.partes_linha(x["g"])[0]
                q, an = G.ponto_em(pts, x["g"].length() / 2)
                s = R.choice((-1, 1))
                n = (q[0] + s * 30 * math.sin(an), q[1] - s * 30 * math.cos(an))
                L = x["g"].length()
                if cod == "E10":
                    z = linha([(q[0] + (n[0] - q[0]) * .3, q[1] + (n[1] - q[1]) * .3), n])
                    if any(y["g"].distance(z) < 8 for y in r._perto(z, 8, VIA)):
                        return False
                    nova(VIA, linha([q, n]), None, x["k"])
                elif cod == "E14":
                    nova(VIA, linha(G.recorta(pts, L * .3, L * .7)), None, x["k"])
                elif cod == "E15":
                    geom(x["k"], linha(G.recorta(pts, 0, L / 2)))
                    nova(VIA, linha(G.recorta(pts, L / 2, L)), None, x["k"])
                else:
                    z = (q[0] + 12 * math.sin(an), q[1] - 12 * math.cos(an))
                    e = G.ponto_em(pts, L / 2 + .8)[0]
                    geom(x["k"], linha(G.recorta(pts, 0, L / 2) + [z] + [e] + G.recorta(pts, L / 2 + .8, L)[1:]))
                return nota(cod, q, [x["k"]])
        elif cod in ("E11", "E12", "E13"):
            for a, b, c2, an in pontas():
                p = a[2]
                d = R.uniform(.3, 4)
                if cod == "E13":
                    funde(b, c2)
                else:
                    s = 1 if cod == "E11" else -1
                    troca_ponta(a, (p[0] + s * d * math.cos(an), p[1] + s * d * math.sin(an)))
                return nota(cod, p, [a[0], b[0], c2[0]], f"{d:.2f} m")
        elif cod == "E16":
            x, p = sorteia([x for x in r._de(DRE) if any(len(l) > 1 and any(k == x["k"] and i == -1 for k, i, _ in l) and r._borda(q) > 5 for q, l in r._rede(DRE).items())])
            if x:
                geom(x["k"], linha(G.partes_linha(x["g"])[0][::-1]))
                return nota(cod, p, [x["k"]])
        elif cod == "E17":
            l = [(k, i, p) for t in r._rede(VIA).values() for k, i, p in t if r._borda(p) < .05 and k not in usados and r.f[k]["g"].length() > 40 and all(math.dist(p, q) > 60 for q in lugares)]
            if l:
                k, i, p = R.choice(l)
                pts, d = G.partes_linha(r.f[k]["g"])[0], R.uniform(.3, 4)
                L = r.f[k]["g"].length()
                geom(k, linha(G.recorta(pts, d, L) if i == 0 else G.recorta(pts, 0, L - d)))
                return nota(cod, p, [k], f"{d:.2f} m")
        elif cod in ("E19", "E20", "E23"):
            n = "constr_edificacao_p"
            onde = {"E19": AGUA, "E20": URB, "E23": n}[cod]
            x, p = sorteia(r._de(onde) if onde in cam else [])
            if x and n in cam:
                de = next((y["k"] for y in r._de(n)), None)
                if cod == "E23":
                    p2 = (p[0] + 1.5, p[1])
                    nova(n, ponto(p2), None, x["k"])
                else:
                    if cod == "E20":
                        for _ in range(60):
                            e = x["g"].boundingBox()
                            p = (R.uniform(e.xMinimum(), e.xMaximum()), R.uniform(e.yMinimum(), e.yMaximum()))
                            if x["g"].contains(ponto(p)) and livre(p):
                                break
                    nova(n, ponto(p), dict(tipo=0) if cod == "E20" else None, de)
                return nota(cod, p, [] if cod != "E23" else [x["k"]])
        elif cod == "E21":
            x, p = sorteia(r._de(CURVA), longe_borda=5)
            if x:
                v = int(x["at"]["cota"]) + R.choice((3, 7, 4))
                atrib(x["k"], "cota", v)
                return nota(cod, p, [x["k"]], f"{x['at']['cota']} para {v}")
        elif cod == "E22" and TSI in cam:
            x, p = sorteia(r._de(TSI), longe_borda=5)
            if x:
                b = x["g"].boundingBox()
                b.setXMaximum(b.center().x())
                h = x["g"].intersection(QgsGeometry.fromRect(b))
                geom(x["k"], G.poligono(max(G.partes_area(h), key=lambda q: G.poligono(q).area())))
                return nota(cod, G.dentro(x["g"].difference(h)), [x["k"]])
        elif cod == "G01":
            x, p = sorteia(r._de(VEG), lambda x: x["g"].area() > 5000)
            if x:
                an = [list(q) for q in G.partes_area(x["g"])[0]]
                e = an[0]
                i = max(range(1, len(e) - 1), key=lambda i: math.dist(e[i], e[i + 1]) if i + 1 < len(e) else 0)
                m = ((e[i][0] + e[i + 1][0]) / 2, (e[i][1] + e[i + 1][1]) / 2)
                t = math.atan2(e[i + 1][1] - e[i][1], e[i + 1][0] - e[i][0])
                d = min(3, math.dist(e[i], e[i + 1]) / 4)
                f = lambda u, v: (m[0] + u * math.cos(t) - v * math.sin(t), m[1] + u * math.sin(t) + v * math.cos(t))
                e[i + 1:i + 1] = [f(d, 0), f(d, d), f(-d, -d), f(-d, 0)]
                geom(x["k"], G.poligono(an))
                return nota(cod, m, [x["k"]])
        elif cod == "G02":
            x, p = sorteia(r._de(R.choice((VIA, D, CURVA))), lambda x: len(G.partes_linha(x["g"])[0]) > 4)
            if x:
                q = list(G.partes_linha(x["g"])[0])
                i = len(q) // 2
                geom(x["k"], linha(q[:i] + [q[i]] + q[i:]))
                return nota(cod, q[i], [x["k"]])
        elif cod == "G03":
            x, p = sorteia(r._de("constr_edificacao_p") or r._de(D))
            if x:
                nova(x["cam"], x["g"], None, x["k"])
                return nota(cod, p, [x["k"]])
        elif cod == "G04":
            x, p = sorteia(r._de(VIA))
            y, q = sorteia(r._de(VIA), lambda y: y is not x)
            if x and y:
                atrib(y["k"], "id", x["at"]["id"])
                nota(cod, p, [x["k"], y["k"]])
                gab[-1]["outro"] = [round(v, 2) for v in q]
                return True
        elif cod == "G05":
            l = [(k, i, p) for t in r._rede(VIA).values() for k, i, p in t if r._borda(p) < .05 and k not in usados and r.f[k]["g"].length() > 40 and all(math.dist(p, q) > 60 for q in lugares)]
            if l:
                k, i, p = R.choice(l)
                pts = list(G.partes_linha(r.f[k]["g"])[0])
                pts = pts if i == -1 else pts[::-1]
                a = G.ponto_em(pts, G.comprimento(pts) - .5)[0]
                pts.append((p[0] + (p[0] - a[0]) * 30, p[1] + (p[1] - a[1]) * 30))
                geom(k, linha(pts if i == -1 else pts[::-1]))
                return nota(cod, p, [k])
        elif cod in ("A01", "A02", "A03"):
            ns = [n for n, m in r.modelo["camadas"].items() if len(r._de(n)) > 2 and n not in (VEG, URB, AGUA, C) and any(a["nome"] == "tipo" and not a["nulo"] for a in m["atributos"])]
            if cod == "A03":
                ns = [VIA]
            x, p = sorteia(r._de(R.choice(ns)), lambda x: "tipo" in x["at"] and inteiro(x["at"]["tipo"]) not in (None, 9999))
            if x:
                campo = "nome" if cod == "A03" else "tipo"
                v = {"A01": R.choice((9999, 9999, NULL)), "A02": 7777, "A03": f"  {x['at'].get('nome') or 'Rua'} Nova"}[cod]
                if v == NULL and x["cam"].startswith("infra"):
                    v = 9999
                atrib(x["k"], campo, v)
                return nota(cod, p, [x["k"]], f"{campo}: {v}")
        elif cod in ("P01", "P02", "P03"):
            x, p = sorteia(r._de(COTADO) if COTADO in cam else [])
            if x:
                v = float(x["at"]["cota"])
                if cod == "P03":
                    nova(COTADO, ponto((p[0] + 20, p[1] + 15)), dict(cota_mais_alta=2), x["k"])
                else:
                    atrib(x["k"], "cota", round(v / 10) * 10 if cod == "P01" else v + 31)
                return nota(cod, p, [x["k"]])
        return False

    for cod, (_, _, _, n) in sorted(TIPOS.items(), key=lambda t: (t[0] not in ("E11", "E12", "E13", "E17", "E22"), t[0])):
        for _ in range(n):
            if so and cod not in so:
                continue
            if not any(faz(cod) for _ in range(12)):
                pulados.append(cod)
    with open(gabarito, "w", encoding="utf-8") as f:
        json.dump(dict(semente=semente, crs=r.est["crs"], erros=gab, pulados=pulados), f, ensure_ascii=False, indent=1)
    P.clear()
    return dict(plantados=len(gab), pulados=len(pulados))


def conferir(gabarito, copia, raio=25):
    """Compara as flags gravadas na cópia com o gabarito. Acerto: código esperado e a flag no lugar, ou na feição mexida."""
    with open(gabarito, encoding="utf-8") as f:
        g = json.load(f)
    flags = []
    for s in "pla":
        c = QgsVectorLayer(f"{copia}|layername=aux_revisao_{s}", s, "ogr")
        t = QgsCoordinateTransform(c.crs(), QgsCoordinateReferenceSystem(g["crs"]), QgsProject.instance())
        for f in c.getFeatures():
            m = re.match(r"final_rev \[.*?\] ([A-Z0-9, ]+) em (.*)", str(f["observacao"]))
            if m:
                h = QgsGeometry(f.geometry())
                h.transform(t)
                flags.append(dict(cods=set(m.group(1).split(", ")), g=h, fs=set(m.group(2).split(" e mais")[0].split(", ")), desc=str(f["descricao"]), usada=False))
    out = []
    for e in g["erros"]:
        ps = [QgsGeometry.fromPointXY(QgsPointXY(*p)) for p in [(e["x"], e["y"])] + ([e["outro"]] if "outro" in e else [])]
        l = [f for f in flags if f["cods"] & TIPOS[e["cod"]][2] and (any(f["g"].distance(p) <= raio for p in ps) or f["fs"] & set(e["feicoes"]))]
        for f in l:
            f["usada"] = True
        out.append(dict(cod=e["cod"], erro=e["erro"], visual=e["visual"], x=e["x"], y=e["y"], detalhe=e["detalhe"], achado=bool(l), flag=l[0]["desc"] if l else ""))
    return dict(erros=len(out), achados=sum(x["achado"] for x in out), pulados=g["pulados"], flags=len(flags), sem_par=[f["desc"] for f in flags if not f["usada"]], lista=out)
