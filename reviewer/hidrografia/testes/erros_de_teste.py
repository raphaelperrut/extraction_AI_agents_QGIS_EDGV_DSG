# -*- coding: utf-8 -*-
"""Planta erros conhecidos numa CÓPIA de um banco de hidrografia e confere, depois, quais o revisor achou.

    from erros_de_teste import plantar, conferir
    plantar("bom.gpkg", "teste.gpkg", "gabarito.json", area=[xmin, ymin, xmax, ymax])   # sorteia; não abra o gabarito
    ... rodar o revisor em teste.gpkg e salvar as flags ...
    conferir("gabarito.json", "teste.gpkg")

O sorteio embaralha a ordem das feições, para o fid não denunciar o que foi mexido.
"""
import collections
import json
import math
import os
import random
import re
import sqlite3
import sys
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer, NULL  # noqa: E402
from hid_rev.base import leia  # noqa: E402
from hid_rev.insumos import COM_FLUXO, area_de, linha, partes_area, partes_linha, poligono  # noqa: E402
from hid_rev.rede import comprimento, ponto_em, recorta  # noqa: E402

D, M, C = "elemnat_trecho_drenagem_l", "cobter_massa_dagua_a", "elemnat_curva_nivel_l"
CENTRO, CONTORNO = "centroide_massa_dagua_p", "delimitador_massa_dagua_l"
# código: (o que é, só a imagem ou a fonte mostram?, códigos de flag que contam como acerto)
VETOR = {
    "E01": ("Afluente desconectado, vão de 3 a 15 m", False, {"R05"}),
    "E02": ("Afluente desconectado, vão de 0,3 a 0,9 m (não se vê na tela)", False, {"R05"}),
    "E03": ("Afluente passa do encontro com o rio", False, {"R02"}),
    "E04": ("Ziguezague onde o curso é regular", False, {"G05"}),
    "E05": ("Bico: vértice fora do lugar, ângulo agudo", False, {"G06", "G05", "G04"}),
    "E06": ("Nascente menor que 250 m (não devia ter sido extraída)", False, {"R08"}),
    "E07": ("Trecho repetido", False, {"R01"}),
    "E09": ("Rio não dividido na confluência", False, {"R03"}),
    "E10": ("Trecho dividido sem motivo", False, {"R06"}),
    "E11": ("Curso d'água existente não extraído", True, {"F01", "F04", "V01"}),
    "E12": ("Linha fora da mata ciliar e do vale, 45 a 70 m", True, {"I01", "C05", "C06", "C07", "V01"}),
    "E13": ("Sentido do fluxo invertido", False, {"R09"}),
    "E15": ("Laço na linha", False, {"G04"}),
    "E16": ("Curso não chega à moldura", False, {"R04"}),
    "E17": ("Vértice duplicado", False, {"G02"}),
    "E18": ("Massa d'água fora do lugar na imagem, 25 a 40 m", True, {"I02", "V01"}),
    "E19": ("Massa d'água existente não extraída", True, {"F03", "V01"}),
    "E20": ("Massa d'água sem furo na ilha", False, {"P07"}),
    "E21": ("Barragem existente não extraída", True, {"P12", "V01"}),
    "E22": ("Ilha em polígono menor que 4 mm²", False, {"P06"}),
    "E23": ("Massas d'água sobrepostas", False, {"P01"}),
    "E24": ("Trecho não dividido na margem da massa d'água", False, {"P04"}),
    "E25": ("Massa d'água com fluxo sem eixo de drenagem", False, {"P02"}),
    "E27": ("Curva de nível interrompida", False, {"C03"}),
    "E28": ("Curvas de nível que se cruzam", False, {"C01"}),
    "E29": ("Massa d'água sem centroide", False, {"P14"}),
    "E30": ("Contorno sem delimitador", False, {"P15"}),
}


def _erra_letra(n, rnd):
    """Troca duas letras vizinhas diferentes, no meio de uma palavra."""
    pos = [i for i in range(1, len(n) - 2) if n[i - 1].isalpha() and n[i].islower() and n[i + 1].islower() and n[i] != n[i + 1]]
    i = rnd.choice([i for i in pos if i > n.find(" ")] or pos)
    return n[:i] + n[i + 1] + n[i] + n[i + 2:]


def _abrevia(n):
    for a, b in (("Ribeirão", "Rib."), ("Córrego", "Cór."), ("Rio", "R."), ("Reservatório", "Res.")):
        if n.startswith(a + " "):
            return b + n[len(a):]
    return None


# código: (o que é, só imagem/fonte?, camada (começo do nome), campo, condição, novo valor)
ATRIB = {
    "A01": ("Trecho temporário no meio de curso permanente", False, D, "regime", lambda a, v: a["regime"] == 1 and v["antes_perene"], lambda a, r, n: 3),
    "A02": ("Regime fora do domínio", False, D, "regime", lambda a, v: True, lambda a, r, n: 7),
    "A03": ("Atributo a preencher (9999)", False, "infra_barragem", "material_construcao", lambda a, v: True, lambda a, r, n: 9999),
    "A04": ("Nome abreviado", False, D, "nome", lambda a, v: a["nome"] and _abrevia(a["nome"]), lambda a, r, n: _abrevia(a["nome"])),
    "A05": ("Nome todo em maiúsculas", False, D, "nome", lambda a, v: a["nome"], lambda a, r, n: a["nome"].upper()),
    "A06": ("Nome apagado no meio do curso", False, D, "nome", lambda a, v: a["nome"] and v["antes_nome"] and v["depois_nome"], lambda a, r, n: None),
    "A07": ("Nome de outro rio", True, D, "nome", lambda a, v: a["nome"], lambda a, r, n: r.choice([x for x in n if x != a["nome"]])),
    "A08": ("Nome com letras trocadas", True, D, "nome", lambda a, v: len(a["nome"] or "") > 7, lambda a, r, n: _erra_letra(a["nome"], r)),
    "A09": ("Situação em polígono errada (fora, mas está dentro)", False, D, "situacao_em_poligono", lambda a, v: a["situacao_em_poligono"] in (2, 3), lambda a, r, n: 1),
    "A10": ("Rio ou represa com fluxo classificado como lago", False, M, "tipo", lambda a, v: a["tipo"] in (1, 10) and v["tem_eixo"], lambda a, r, n: 7),
    "A11": ("Nome da massa d'água diferente do rio dentro dela", False, M, "nome", lambda a, v: a["tipo"] == 1 and a["nome"], lambda a, r, n: None),
    "A12": ("Curva mestra classificada como normal", False, C, "indice", lambda a, v: a["indice"] == 1, lambda a, r, n: 2),
    "A13": ("Cota errada em 10 m", False, C, "cota", lambda a, v: a["indice"] == 2 and v["m"] > 600, lambda a, r, n: a["cota"] + r.choice([-10, 10])),
    "A14": ("Material da barragem errado, mas possível", True, "infra_barragem", "material_construcao", lambda a, v: a["material_construcao"] in (1, 2, 4), lambda a, r, n: 5 if a["material_construcao"] != 5 else 1),
    "A15": ("Rocha classificada como outro elemento", True, "elemnat_elemento_hidrografico_a", "tipo", lambda a, v: a["tipo"] == 8, lambda a, r, n: 14),
    "A16": ("Rio permanente classificado como seco", True, M, "regime", lambda a, v: a["regime"] == 1, lambda a, r, n: 5),
}


def _abre(caminho, nome):
    c = QgsVectorLayer(f"{caminho}|layername={nome}", nome, "ogr")
    return c if c.isValid() else None


def _pt(q):
    return QgsGeometry.fromPointXY(QgsPointXY(*q))


def plantar(origem, copia, gabarito, area, semente=None, cada=1, so=None):
    """Copia o banco e planta 'cada' erros de cada tipo, em feições sorteadas. Devolve só a contagem, para não estragar o teste."""
    if os.path.exists(copia) or os.path.abspath(origem) == os.path.abspath(copia):
        raise ValueError("A cópia já existe.")
    semente = int.from_bytes(os.urandom(4), "big") if semente is None else semente
    R = random.Random(semente)
    a, c = sqlite3.connect(origem), sqlite3.connect(copia)  # cópia pelo SQLite: leva também o que ainda está no arquivo -wal
    a.backup(c)
    a.close()
    c.close()
    g = QgsGeometry.fromRect(QgsRectangle(*area))
    x = g.centroid().asPoint()
    crs = QgsCoordinateReferenceSystem(f"EPSG:{(31960 if x.y() < 0 else 31954) + int((x.x() + 180) // 6) + 1}")
    b = g.densifyByDistance(0.0005)
    b.transform(QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4674"), crs, QgsProject.instance()))
    b = QgsGeometry(b.constGet().boundary())

    def borda(p):
        return b.distance(_pt(p))
    modelo, cams, V, n0 = leia("modelo_hidro.json"), {}, {}, 0
    for n, d in modelo["2.0"]["camadas"].items():
        c = _abre(copia, n)
        if c is None or not c.featureCount():
            continue
        cams[n] = c
        ida = QgsCoordinateTransform(c.crs(), crs, QgsProject.instance())
        for f in c.getFeatures():
            q = QgsGeometry(f.geometry())
            q.transform(ida)
            if d["geom"] == "p":
                p = [(z.x(), z.y()) for z in (q.asMultiPoint() if q.isMultipart() else [q.asPoint()])]
            else:
                p = partes_linha(q)[0] if d["geom"] == "l" else partes_area(q)[0]
            V[n0] = dict(cam=n, g=d["geom"], pts=p, at={a.name(): None if f[a.name()] == NULL else f[a.name()] for a in c.fields() if a.name() != "fid"})
            n0 += 1
    usados, gab = set(), []
    rios = sorted({v["at"]["nome"] for v in V.values() if v["cam"] == D and v["at"]["nome"]})

    def de(cam):
        return [k for k, v in V.items() if v["cam"].startswith(cam)]

    def geo(k):
        v = V[k]
        return _pt(v["pts"][0]) if v["g"] == "p" else linha(v["pts"]) if v["g"] == "l" else poligono(v["pts"])

    def contorno(k):
        h = geo(k)  # a referência evita que o QGIS libere a geometria antes da hora
        return QgsGeometry(h.constGet().boundary())

    def novo(cam, pts, at):
        nonlocal n0
        a = dict(at, id=str(uuid.uuid4()))
        if "geocodigo" in a:
            a["geocodigo"] = a["id"]
        V[n0] = dict(cam=cam, g=modelo["2.0"]["camadas"][cam]["geom"], pts=pts, at=a)
        n0 += 1
        return n0 - 1

    def nota(cod, geom, ks, antes, depois, campo=None, nome=None):
        d = VETOR[cod][:2] if cod in VETOR else ATRIB[cod][:2]
        gab.append(dict(cod=cod, erro=d[0], visual=d[1], campo=campo, geom=list(geom), chaves=list(ks), nome=nome, antes=antes, depois=depois))
        usados.update(ks)

    def nos():
        out = collections.defaultdict(list)
        for k in de(D):
            p = V[k]["pts"]
            out[(round(p[0][0], 1), round(p[0][1], 1))].append((k, "a"))
            out[(round(p[-1][0], 1), round(p[-1][1], 1))].append((k, "b"))
        return out

    def sorteia(l):
        l = [x for x in l if not (set(x if isinstance(x, tuple) else (x,)) & usados)]
        return R.choice(l) if l else None

    def meio(k):
        v = V[k]
        if v["g"] == "l":
            L = comprimento(v["pts"])
            return next((q for q in (ponto_em(v["pts"], L * s)[0] for s in (.5, .3, .7)) if area_g.contains(_pt(q))), ponto_em(v["pts"], L / 2)[0])
        q = geo(k).makeValid().intersection(area_g).pointOnSurface().asPoint()
        return (q.x(), q.y())
    area_g = QgsGeometry(g)
    area_g.transform(QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4674"), crs, QgsProject.instance()))
    compara = [a["nome"] for a in modelo["2.0"]["camadas"][D]["atributos"] if a["nome"] not in ("ordem_strahler", "largura")]

    def terra(k):
        """Trecho fora de massa d'água."""
        return V[k]["at"]["situacao_em_poligono"] == 1

    def funde(a, b_):
        V[a]["pts"] = V[a]["pts"] + V[b_]["pts"][1:]
        del V[b_]
        usados.add(a)

    def confluencias():
        """(afluente, rio de cima, rio de baixo, nó) em terra."""
        out = []
        for p, l in nos().items():
            en, sa = [k for k, x in l if x == "b"], [k for k, x in l if x == "a"]
            if len(en) == 2 and len(sa) == 1 and borda(p) > 60 and all(terra(k) for k in en + sa):
                for a, r in (en, en[::-1]):
                    if comprimento(V[a]["pts"]) > 280 and len(set(V[k]["at"]["regime"] for k in (r, sa[0]))) == 1:
                        out.append((a, r, sa[0], p))
        return out

    def um(cod):
        nome = None
        if cod in ("E01", "E02", "E03", "E09"):
            l = [x for x in confluencias() if not set(x[:3]) & usados]
            if cod == "E09":  # só junta o que tem os mesmos atributos
                l = [x for x in l if all(V[x[1]]["at"].get(c) == V[x[2]]["at"].get(c) for c in compara)]
            if not l:
                return
            a, r, s, _ = R.choice(l)
            p = V[a]["pts"]
            fim, nome = p[-1], V[a]["at"]["nome"]
            if cod == "E09":
                funde(r, s)
                nota(cod, [fim], [r, a], "rio dividido na chegada do afluente", "rio inteiro, sem nó", nome=nome)
                return
            if cod == "E03":
                _, t = ponto_em(p, comprimento(p))
                n = R.uniform(8, 25)
                V[a]["pts"] = p + [(fim[0] + n * math.cos(t), fim[1] + n * math.sin(t))]
            else:
                n = R.uniform(3, 15) if cod == "E01" else R.uniform(.3, .9)
                V[a]["pts"] = recorta(p, 0, comprimento(p) - n)
            nota(cod, [fim], [a], "ponta no encontro", f"ponta a {n:.1f} m " + ("depois" if cod == "E03" else "antes") + " do encontro", nome=nome)
            usados.update((r, s))
        elif cod in ("E04", "E05", "E12", "E15", "E17", "E10"):
            k = sorteia([k for k in de(D) if terra(k) and comprimento(V[k]["pts"]) > (500 if cod == "E12" else 200)])
            if k is None:
                return
            p = V[k]["pts"]
            L, nome = comprimento(p), V[k]["at"]["nome"]
            s = R.uniform(.35, .6) * L
            q, t = ponto_em(p, s)
            if not area_g.contains(_pt(q)):
                return
            lado = lambda s2, o: (lambda z: (z[0][0] - math.sin(z[1]) * o, z[0][1] + math.cos(z[1]) * o))(ponto_em(p, s2))  # noqa: E731
            if cod == "E10":
                V[k]["pts"] = recorta(p, 0, s)
                o = novo(D, recorta(p, s, L), V[k]["at"])
                nota(cod, [q], [k, o], "um trecho", "dois trechos com os mesmos atributos", nome=nome)
                return
            if cod == "E04":
                m, d2 = [lado(s + 12 * i, 9 * (-1) ** i) for i in range(5)], (s - 10, s + 58)
                txt = "ziguezague de 9 m para cada lado"
            elif cod == "E05":
                m, d2 = [lado(s, R.choice([-1, 1]) * R.uniform(35, 50))], (s - 5, s + 5)
                txt = "vértice puxado 35 a 50 m para o lado"
            elif cod == "E15":
                m, d2 = [lado(s + 25, 0), lado(s + 20, 18), lado(s + 5, 18), lado(s + 8, -8)], (s, s + 45)
                txt = "laço de uns 20 m"
            elif cod == "E17":
                i = min(range(1, len(p) - 1), key=lambda i: math.dist(p[i], q))
                V[k]["pts"] = p[:i + 1] + p[i:]
                nota(cod, [p[i]], [k], "vértices únicos", "vértice repetido", nome=nome)
                return
            else:
                o, n = R.choice([-1, 1]) * R.uniform(45, 70), 240
                s = max(60, s - n / 2)
                m, d2 = [lado(s + 40 + i * 20, o) for i in range(int((n - 80) / 20) + 1)], (s, min(L - 20, s + n))
                txt = f"linha a {abs(o):.0f} m do lugar em {n - 80} m"
                q = m[len(m) // 2]
            V[k]["pts"] = recorta(p, 0, d2[0]) + m + recorta(p, d2[1], L)
            nota(cod, [q], [k], "linha no lugar", txt, nome=nome)
        elif cod == "E06":
            k = sorteia([k for k in de(D) if terra(k) and comprimento(V[k]["pts"]) > 400])
            if k is None:
                return
            p = V[k]["pts"]
            s = R.uniform(.3, .7) * comprimento(p)
            q, t = ponto_em(p, s)
            n, a = R.uniform(90, 200), t + R.choice([-1, 1]) * R.uniform(1.2, 1.8)
            if borda(q) < 260 or not area_g.contains(_pt(q)):
                return
            pts = [(q[0] + n * f * math.cos(a), q[1] + n * f * math.sin(a)) for f in (1, .7, .4)] + [q]
            if any(o != k and geo(o).distance(linha(pts)) < 20 for o in de(D)):
                return
            V[k]["pts"], o = recorta(p, 0, s), novo(D, recorta(p, s, comprimento(p)), V[k]["at"])
            v = novo(D, pts, dict(V[k]["at"], nome=None, regime=3))
            nota(cod, pts, [v], "não existia", f"nascente de {n:.0f} m")
            usados.update((k, o))
        elif cod == "E07":
            k = sorteia([k for k in de(D) if terra(k) and comprimento(V[k]["pts"]) > 100])
            if k is not None:
                o = novo(D, list(V[k]["pts"]), V[k]["at"])
                nota(cod, V[k]["pts"], [k, o], "um trecho", "o mesmo trecho duas vezes", nome=V[k]["at"]["nome"])
        elif cod == "E11":
            N = nos()
            l = []
            for a, r, s, p in confluencias():
                i = V[a]["pts"][0]
                if comprimento(V[a]["pts"]) > 400 and len(N[(round(i[0], 1), round(i[1], 1))]) == 1 and not {a, r, s} & usados:
                    l.append((a, r, s))
            if not l:
                return
            a, r, s = R.choice(l)
            pts, nome = V[a]["pts"], V[a]["at"]["nome"]
            del V[a]
            if all(V[r]["at"].get(c) == V[s]["at"].get(c) for c in compara):
                funde(r, s)
            nota(cod, pts, [], f"trecho de {comprimento(pts):.0f} m", "apagado", nome=nome)
        elif cod == "E13":
            k = sorteia([k for k in de(D) if terra(k) and comprimento(V[k]["pts"]) > 100])
            if k is not None:
                V[k]["pts"] = V[k]["pts"][::-1]
                nota(cod, V[k]["pts"], [k], "de montante para jusante", "ao contrário", nome=V[k]["at"]["nome"])
        elif cod == "E16":
            k = sorteia([k for k in de(D) if comprimento(V[k]["pts"]) > 100 and min(borda(V[k]["pts"][0]), borda(V[k]["pts"][-1])) < .5 and terra(k)])
            if k is None:
                return
            p, n = V[k]["pts"], R.uniform(4, 25)
            if borda(p[0]) < .5:
                q, V[k]["pts"] = p[0], recorta(p, n, comprimento(p))
            else:
                q, V[k]["pts"] = p[-1], recorta(p, 0, comprimento(p) - n)
            nota(cod, [q], [k], "na moldura", f"a {n:.0f} m da moldura", nome=V[k]["at"]["nome"])
        elif cod in ("E18", "E19"):
            Dg = [geo(k) for k in de(D)] + [geo(k) for k in de("infra_barragem")]
            k = sorteia([k for k in de(M) if V[k]["at"]["tipo"] not in COM_FLUXO and all(d.distance(geo(k)) > 1 for d in Dg)
                         and all(borda(q) > 45 for q in V[k]["pts"][0])])
            if k is None:
                return
            h, q = geo(k), meio(k)
            irmaos = [o for o in de(CONTORNO) if geo(o).distance(h) < 1] + [o for o in de(CENTRO) if geo(o).distance(h) == 0] + [o for o in de("elemnat_ilha") + de("centroide_ilha") if geo(o).distance(h) == 0]
            if cod == "E19":
                anel = V[k]["pts"][0]
                for o in irmaos + [k]:
                    del V[o]
                nota(cod, anel, [], f"massa d'água de {h.area():.0f} m²", "apagada")
                return
            n, t = R.uniform(25, 40), R.uniform(0, 6.283)
            for o in irmaos + [k]:
                f = lambda z: (z[0] + n * math.cos(t), z[1] + n * math.sin(t))  # noqa: E731
                V[o]["pts"] = [[f(z) for z in a] for a in V[o]["pts"]] if V[o]["g"] == "a" else [f(z) for z in V[o]["pts"]]
            nota(cod, [f(q)], [k], "no lugar", f"deslocada {n:.0f} m")
        elif cod == "E20":
            l = [(i, m) for i in de("elemnat_ilha_a") for m in de(M) if len(V[m]["pts"]) > 1 and any(geo(i).distance(_pt(a[0])) < 1 for a in V[m]["pts"][1:])]
            s = sorteia(l)
            if s is None:
                return
            i, m = s
            V[m]["pts"] = [V[m]["pts"][0]] + [a for a in V[m]["pts"][1:] if geo(i).distance(_pt(a[0])) >= 1]
            nota(cod, [meio(i)], [i, m], "furo no lugar da ilha", "polígono sem furo")
        elif cod == "E21":
            k = sorteia([k for k in de("infra_barragem") if any(geo(m).distance(geo(k)) < 40 and V[m]["at"]["tipo"] in (10, 11) for m in de(M))])
            if k is not None:
                q, h = meio(k), geo(k)
                del V[k]
                nota(cod, [q], [], f"barragem de {h.length():.0f} m", "apagada")
        elif cod == "E22":
            k = sorteia([k for k in de(M) if geo(k).area() > 30000])
            if k is None:
                return
            dentro = geo(k).buffer(-25, 4)
            for _ in range(200):
                r = dentro.boundingBox()
                q = (R.uniform(r.xMinimum(), r.xMaximum()), R.uniform(r.yMinimum(), r.yMaximum()))
                if dentro.contains(_pt(q)) and borda(q) > 30 and area_g.contains(_pt(q)) and all(geo(d).distance(_pt(q)) > 25 for d in de(D) + de("elemnat_ilha")):
                    a = [(q[0] + R.uniform(11, 16) * math.cos(t * .785), q[1] + R.uniform(9, 13) * math.sin(t * .785)) for t in range(8)]
                    a.append(a[0])
                    V[k]["pts"] = V[k]["pts"] + [a[::-1]]
                    i = novo("elemnat_ilha_a", [a], V[next(iter(de("elemnat_ilha_a")))]["at"]) if de("elemnat_ilha_a") else None
                    if i is None:
                        return
                    novo(CONTORNO, a, V[de(CONTORNO)[0]]["at"])
                    nota(cod, [q], [i], "não existia", f"ilha de {area_de(a):.0f} m²")
                    return
        elif cod == "E23":
            l = [(a, c) for a in de(M) for c in de(M) if a != c and geo(a).distance(geo(c)) < 60 and geo(a).area() < 2e6]
            s = sorteia(l)
            if s is None:
                return
            a, c = s
            n = geo(a).distance(geo(c)) + 12
            q = geo(c).nearestPoint(geo(a)).asPoint()
            z = geo(a).combine(_pt((q.x(), q.y())).buffer(n, 6))
            z = z.combine(geo(a).shortestLine(geo(c)).buffer(6, 4)) if geo(a).distance(geo(c)) > 0 else z
            x2 = z.intersection(geo(c))
            if x2.isEmpty() or z.isMultipart() and len(z.asGeometryCollection()) > 1:
                return
            V[a]["pts"] = partes_area(z)[0]
            q = x2.pointOnSurface().asPoint()
            nota(cod, [(q.x(), q.y())], [a, c], "polígonos separados", f"sobreposição de {x2.area():.0f} m²")
        elif cod == "E24":
            l = []
            for p, x2 in nos().items():
                if len(x2) == 2 and {e for _, e in x2} == {"a", "b"} and borda(p) > 20:
                    a, c = (next(k for k, e in x2 if e == w) for w in "ba")
                    if a != c and terra(a) != terra(c) and any(contorno(m).distance(_pt(p)) < 1 for m in de(M)) and not any(geo(o).distance(_pt(p)) < 20 for o in de("infra_barragem")):
                        l.append((a, c))
            s = sorteia(l)
            if s:
                q, nome = V[s[1]]["pts"][0], V[s[0]]["at"]["nome"]
                funde(*s)
                nota(cod, [q], [s[0]], "dividido na margem", "um trecho só, dentro e fora da água", nome=nome)
        elif cod == "E25":
            l = []
            for m in de(M):
                h = geo(m).buffer(1, 4)
                d = [k for k in de(D) if not terra(k) and h.contains(geo(k))]
                if V[m]["at"]["tipo"] in COM_FLUXO and len(d) == 1:
                    l.append((m, d[0]))
            s = sorteia(l)
            if s:
                del V[s[1]]
                nota(cod, [meio(s[0])], [s[0]], "eixo dentro da massa d'água", "eixo apagado")
        elif cod in ("E27", "E28"):
            l = [k for k in de(C) if comprimento(V[k]["pts"]) > 600]
            k = sorteia(l)
            if k is None:
                return
            p = V[k]["pts"]
            s = R.uniform(.3, .7) * comprimento(p)
            q, t = ponto_em(p, s)
            if cod == "E27":
                n = R.uniform(20, 60)
                V[k]["pts"] = recorta(p, 0, s - n / 2)
                o = novo(C, recorta(p, s + n / 2, comprimento(p)), V[k]["at"])
                nota(cod, [ponto_em(p, s - n / 2)[0]], [k, o], "contínua", f"falha de {n:.0f} m")
                return
            viz = sorted((geo(o).distance(_pt(q)), o) for o in de(C) if o != k and V[o]["at"]["cota"] != V[k]["at"]["cota"])
            if not viz or viz[0][0] > 150 or viz[0][1] in usados:
                return
            z = geo(viz[0][1]).nearestPoint(_pt(q)).asPoint()
            f = 1 + 15 / max(viz[0][0], 1)
            m = (q[0] + (z.x() - q[0]) * f, q[1] + (z.y() - q[1]) * f)
            V[k]["pts"] = recorta(p, 0, s - 25) + [m] + recorta(p, s + 25, comprimento(p))
            nota(cod, [(z.x(), z.y())], [k, viz[0][1]], "curvas separadas", "uma atravessa a outra")
        elif cod == "E29":
            l = [(m, o) for m in de(M) for o in de(CENTRO) if geo(m).distance(geo(o)) == 0]
            s = sorteia(l)
            if s:
                del V[s[1]]
                nota(cod, [meio(s[0])], [s[0]], "com centroide", "sem centroide")
        elif cod == "E30":
            l = [(m, o) for m in de(M) for o in de(CONTORNO) if geo(o).length() > 40 and geo(m).distance(geo(o)) < 1 and borda(ponto_em(V[o]["pts"], geo(o).length() / 2)[0]) > 5]
            s = sorteia(l)
            if s:
                q = ponto_em(V[s[1]]["pts"], geo(s[1]).length() / 2)[0]
                n = geo(s[1]).length()
                del V[s[1]]
                nota(cod, [q], [s[0]], "contorno com delimitador", f"faltam {n:.0f} m de delimitador")
        else:
            _, _, cam, campo, cond, val = ATRIB[cod]
            N, l = nos(), []
            for k in de(cam):
                v, p = V[k], V[k]["pts"]
                x2 = dict(m=comprimento(p) if v["g"] == "l" else 0)
                if cam == D:
                    en = [o for o, e in N[(round(p[0][0], 1), round(p[0][1], 1))] if e == "b"]
                    sa = [o for o, e in N[(round(p[-1][0], 1), round(p[-1][1], 1))] if e == "a"]
                    x2.update(antes_perene=any(V[o]["at"]["regime"] == 1 and terra(o) for o in en), antes_nome=any(V[o]["at"]["nome"] == v["at"]["nome"] for o in en),
                              depois_nome=any(V[o]["at"]["nome"] == v["at"]["nome"] for o in sa))
                if cam == M:
                    x2["tem_eixo"] = any(not terra(o) and geo(k).intersection(geo(o)).length() > 30 for o in de(D))
                if (k, campo) not in usados and k not in usados and cond(v["at"], x2):
                    l.append(k)
            if not l or campo == "nome" and cod == "A07" and len(rios) < 2:
                return
            k = R.choice(l)
            a = V[k]["at"]
            n = val(a, R, rios)
            nota(cod, [meio(k)], [k], a[campo], n, campo, a.get("nome"))
            a[campo] = n
            if cam == M:  # o centroide leva o mesmo valor, como sai do fluxo da DSG
                for o in de(CENTRO):
                    if geo(o).distance(geo(k)) == 0:
                        V[o]["at"][campo] = n
    ordem = [k for k in ("E23", "E11", "E19", "E18", "E25", "E24", "E20", "E21", "E22", "E09", "E01", "E03", "E02", "E16", "E06", "E13", "E07", "E12", "E04", "E05", "E15", "E17", "E10", "E27", "E28", "E29", "E30")
             + tuple(ATRIB) if not so or k in so]
    for cod in ordem:
        for _ in range(cada):
            for _ in range(6):
                n = len(gab)
                um(cod)
                if len(gab) > n:
                    break
    # regrava embaralhado
    fid = {}
    for cam, c in cams.items():
        volta, pr = QgsCoordinateTransform(crs, c.crs(), QgsProject.instance()), c.dataProvider()
        pr.deleteFeatures([f.id() for f in c.getFeatures()])
        l = R.sample(sorted(k for k in V if V[k]["cam"] == cam), sum(v["cam"] == cam for v in V.values()))
        fs = []
        for k in l:
            f = QgsFeature(c.fields())
            for n, x2 in V[k]["at"].items():
                f.setAttribute(n, NULL if x2 is None else x2)
            q = geo(k)
            q.transform(volta)
            q.convertToMultiType()
            f.setGeometry(q)
            fs.append(f)
        ok, postas = pr.addFeatures(fs)
        if not ok:
            raise RuntimeError(f"Falha ao gravar a cópia em {cam}.")
        fid.update({k: f"{cam} {f.id()}" for k, f in zip(l, postas)})
    volta = QgsCoordinateTransform(crs, QgsCoordinateReferenceSystem("EPSG:4674"), QgsProject.instance())
    for n, x2 in enumerate(gab, 1):
        x2.update(n=n, feicoes=[fid[k] for k in x2.pop("chaves") if k in fid])
        x2["geom"] = [[p.x(), p.y()] for p in (volta.transform(QgsPointXY(*q)) for q in x2["geom"])]
    with open(gabarito, "w", encoding="utf-8") as f:
        json.dump(dict(origem=os.path.basename(origem), semente=semente, area=list(area), crs=crs.authid(), erros=gab), f, ensure_ascii=False, indent=1)
    return dict(erros=len(gab), feicoes=len(V), nao_couberam=[k for k in ordem if not any(x2["cod"] == k for x2 in gab)])


def conferir(gabarito, banco):
    """Compara as flags salvas no banco com o gabarito: achados, perdidos e flags a mais."""
    with open(gabarito, encoding="utf-8") as f:
        G = json.load(f)
    crs = QgsCoordinateReferenceSystem(G["crs"])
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
    for e in G["erros"]:
        g = linha([tuple(p) for p in e["geom"]]) if len(e["geom"]) > 1 else _pt(e["geom"][0])
        g.transform(ida)
        mesma = [f for f in flags if set(e["feicoes"]) & f["fs"]]
        if e["campo"]:
            ok = [f for f in mesma if re.search(rf"\b{e['campo']}\b", f["desc"])]
        else:
            # linha deslocada ou invertida e massa sem eixo valem em qualquer ponto da mesma feição
            toda = e["cod"] in ("E12", "E13", "E18", "E25", "E29")
            ok = [f for f in flags if f["cods"] & VETOR[e["cod"]][2] and (f["g"].distance(g) <= 60 or toda and f in mesma) and (not e["feicoes"] or not f["fs"] or f in mesma)]
        for f in ok:
            f["usada"] = True
        linhas.append(dict(n=e["n"], cod=e["cod"], erro=e["erro"], visual=e["visual"], feicoes=e["feicoes"], nome=e["nome"], antes=e["antes"], depois=e["depois"], campo=e["campo"],
                           achado=bool(ok), flag=[f"{f['camada']} {f['fid']}: {f['desc']}" for f in ok][:2]))
    a = collections.Counter((x["visual"], x["achado"]) for x in linhas)
    return dict(erros=len(linhas), achados=sum(x["achado"] for x in linhas), por_regra=f"{a[(False, True)]} de {a[(False, True)] + a[(False, False)]}",
                por_imagem_ou_fonte=f"{a[(True, True)]} de {a[(True, True)] + a[(True, False)]}", perdidos=[x for x in linhas if not x["achado"]],
                a_mais=[f"{f['camada']} {f['fid']} {'+'.join(sorted(f['cods']))}: {f['desc']}" for f in flags if not f["usada"]], total_flags=len(flags), linhas=linhas)
