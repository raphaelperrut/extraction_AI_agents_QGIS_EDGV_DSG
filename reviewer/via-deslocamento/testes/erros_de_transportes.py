# -*- coding: utf-8 -*-
"""Planta erros nas demais camadas de transporte (viaduto, túnel, duto, calçadão, teleférico, travessia, pista de pouso) de uma CÓPIA.

    from erros_de_transportes import plantar_transportes
    plantar_transportes("teste.gpkg", "gabarito.json", area=[xmin, ymin, xmax, ymax])   # depois de erros_de_teste.plantar, na mesma cópia, ou só

O gabarito tem o mesmo formato do de erros_de_teste, e quem compara é a função conferir() de lá. As feições dessas camadas são
citadas com letra e fid (D3 é o duto 3), como nas flags.
"""
import json
import math
import os
import random
import uuid

import erros_de_teste as V
from erros_de_teste import C, NULL, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer
from via_rev.transportes import CAMADAS, OBRAS, minimo_mm

# código: (o que é, só a imagem ou a fonte mostram?, códigos de flag que contam como acerto)
TIPOS = {
    "X01": ("Viaduto apagado do atributo da via", False, {"R08", "O03", "F03", "R03", "V01"}),
    "X02": ("Túnel onde há viaduto (na via)", True, {"O03", "F03", "A04", "V01", "O06"}),
    "X03": ("Viaduto onde não há obra", False, {"O06", "O07", "F03"}),
    "X04": ("Obra sem a feição da classe própria", False, {"O07"}),
    "X05": ("Obra fora da via, 8 a 12 m", False, {"O02"}),
    "X06": ("Faixas da obra diferentes das da via", False, {"O05"}),
    "X07": ("Feição não extraída", True, {"F05", "V01"}),
    "X08": ("Feição repetida", False, {"T01"}),
    "X09": ("Linha dividida sem motivo", False, {"T06"}),
    "X10": ("Vão de 3 a 9 m no meio da linha", False, {"T04"}),
    "X11": ("Linha não chega à moldura", False, {"T03"}),
    "X12": ("Linha fora do lugar na imagem, 30 a 40 m", True, {"I01", "V01", "F05"}),
    "X13": ("Ziguezague onde a linha é reta", False, {"G05"}),
    "X14": ("Duto menor que o mínimo", False, {"T08"}),
    "X15": ("Calçadão em cima de via", False, {"T02"}),
    "X16": ("Travessia solta, longe da via", False, {"T05"}),
    "X17": ("Tipo errado, mas possível", True, {"F06", "A04", "T07"}),
    "X18": ("Tipo a preencher (9999)", False, {"A01"}),
    "X19": ("Situação física fora do domínio", False, {"A01"}),
    "X20": ("Nome em minúsculas", False, {"N01", "A02"}),
}
OUTRO_TIPO = {308: 301, 301: 308, 302: 301, 306: 301, 300: 301, 2001: 1501, 608: 607, 609: 608, 1: 2, 9: 10, 10: 9, 101: 301, 201: 202, 1938: 1942, 1942: 1938}
BASE = dict(situacao_fisica=3, visivel=1, justificativa_txt=2, posicao_relativa=2, revestimento=3, uso_pista=11, simb_ponto=1)


def plantar_transportes(copia, gabarito, area, semente=None, cada=1, so=None):
    semente = int.from_bytes(os.urandom(4), "big") if semente is None else semente
    R = random.Random(semente)
    if os.path.exists(gabarito):
        with open(gabarito, encoding="utf-8") as f:
            G = json.load(f)
    else:
        G = dict(origem=os.path.basename(copia), semente=semente, area=list(area), crs=None, erros=[])
    g = QgsGeometry.fromRect(QgsRectangle(*area))
    x = g.centroid().asPoint()
    crs = QgsCoordinateReferenceSystem(f"EPSG:{(31960 if x.y() < 0 else 31954) + int((x.x() + 180) // 6) + 1}")
    G["crs"] = crs.authid()
    geo = QgsCoordinateReferenceSystem("EPSG:4674")
    ida, volta = (QgsCoordinateTransform(a, b, QgsProject.instance()) for a, b in ((geo, crs), (crs, geo)))
    dens = g.densifyByDistance(0.0005)
    dens.transform(ida)
    lim = QgsGeometry(dens.constGet().boundary())

    def borda(p):
        return lim.distance(QgsGeometry.fromPointXY(QgsPointXY(*p)))

    def dentro(p):
        return dens.contains(QgsPointXY(*p))

    def le(nome):
        c = QgsVectorLayer(f"{copia}|layername={nome}", nome, "ogr")
        if not c.isValid():
            return None, {}
        F, campos = {}, [f.name() for f in c.fields() if f.name() != "fid"]
        for f in c.getFeatures():
            q = QgsGeometry(f.geometry())
            q.transform(ida)
            if nome.endswith("_p"):
                p = [(z.x(), z.y()) for z in (q.asMultiPoint() if q.isMultipart() else [q.asPoint()])]
            elif nome.endswith("_a"):
                p = [(z.x(), z.y()) for z in (q.asMultiPolygon() if q.isMultipart() else [q.asPolygon()])[0][0]]
            else:
                p = [(z.x(), z.y()) for z in (q.asMultiPolyline() if q.isMultipart() else [q.asPolyline()])[0]]
            F[f.id()] = dict(pts=p, at={k: None if f[k] == NULL else f[k] for k in campos}, camada=nome)
        return c, F
    cv, vias = le(V.CAMADA)
    camadas, O, mexeu = {}, {}, set()
    for n in CAMADAS:
        c, F = le(n)
        if c is not None:
            camadas[n] = c
            O.update({f"{CAMADAS[n][0]}{k}": v for k, v in F.items()})
    usados, usadas, gab, prox = {v for e in G["erros"] for v in e["vias"]}, set(), [], [0]

    def nota(cod, geom, vs, chaves, antes, depois, campo=None):
        gab.append(dict(cod=cod, erro=TIPOS[cod][0], visual=TIPOS[cod][1], campo=campo, geom=geom, vias=list(vs), chaves=list(chaves),
                        nome=next((str(z.get("nome")) for z in [O[k]["at"] for k in chaves if k in O] + [vias[v]["at"] for v in vs] if z.get("nome")), None), antes=antes, depois=depois))
        usados.update(vs)
        usadas.update(chaves)
        mexeu.update(O[k]["camada"] for k in chaves if k in O)

    def novo(camada, pts, at):
        prox[0] += 1
        k = f"{CAMADAS[camada][0]}n{prox[0]}"
        at = dict(at)
        if "id" in [f.name() for f in camadas[camada].fields()]:
            at["id"] = str(uuid.uuid4())
        O[k] = dict(pts=list(pts), at=at, camada=camada)
        mexeu.add(camada)
        return k

    def zero(camada, **k):
        nomes = [f.name() for f in camadas[camada].fields() if f.name() != "fid"]
        return {n: {**BASE, **k}.get(n) for n in nomes}

    def tira(k):
        mexeu.add(O[k]["camada"])
        del O[k]

    def sorteia(l):
        l = [z for z in l if z not in usados and z not in usadas]
        return R.choice(sorted(l, key=str)) if l else None

    def comp(z):
        return C.comprimento((O if isinstance(z, str) else vias)[z]["pts"])

    def grava_via(v):
        f = cv.getFeature(v)
        cv.dataProvider().changeAttributeValues({v: {f.fields().indexOf(k): NULL if x_ is None else x_ for k, x_ in vias[v]["at"].items()}})

    def lado(p, s, d):
        q, a = C.ponto_em(p, s)
        return (q[0] - d * math.sin(a), q[1] + d * math.cos(a))
    lin = lambda letras, m=0: [k for k, v in O.items() if k[0] in letras and not v["camada"].endswith(("_p", "_a")) and comp(k) > m and dentro(C.meio(v["pts"])) and borda(C.meio(v["pts"])) > 30]
    meu = lambda k: k[0] != "I" or minimo_mm(O[k])

    def um(cod):
        TE, MT = "tipo_elemento_viario", "material_construcao_elemento_viario"
        if cod in ("X01", "X02", "X03"):
            v = sorteia([v for v, z in vias.items() if dentro(C.meio(z["pts"])) and borda(C.meio(z["pts"])) > 20 and
                         (z["at"][TE] == 97 and z["at"]["tipo"] == 5 and comp(v) > 40 if cod == "X03" else z["at"][TE] in (301, 302))])
            if v is None:
                return
            a = vias[v]["at"]
            antes = a[TE]
            a[TE] = {"X01": 97, "X02": 101, "X03": 302}[cod]
            a[MT] = 97 if cod == "X01" else a[MT] if cod == "X02" else 2
            if cod == "X03" and "posicao_pista_elemento_viario" in a and str(a["nr_pistas"]) != "1":
                a["posicao_pista_elemento_viario"] = 12
            grava_via(v)
            nota(cod, [C.meio(vias[v]["pts"])], [v], [], antes, a[TE], None if cod != "X02" else "")
        elif cod in ("X04", "X05", "X06"):
            k = sorteia([k for k in lin("O") if O[k]["at"]["tipo"] in OBRAS])
            if not k:
                return
            p, L = O[k]["pts"], comp(k)
            v = [f for f, z in vias.items() if C.projeta(C.meio(p), z["pts"])[0] < 1]
            if cod == "X04":
                usadas.add(k)
                nota(cod, [C.meio(p)], v, [], "feição da obra", "feição ausente")
                tira(k)
            elif cod == "X05":
                h = R.uniform(8, 12)
                O[k]["pts"] = [lado(p, L * i / 4, h) for i in range(5)]
                nota(cod, [C.meio(O[k]["pts"])], [], [k], "obra sobre a via", f"obra {h:.0f} m ao lado da via")
            else:
                a = O[k]["at"]["nr_faixas"]
                O[k]["at"]["nr_faixas"] = str(int(a or 2) + 2)
                nota(cod, [C.meio(p)], [], [k], a, O[k]["at"]["nr_faixas"], "nr_faixas")
        elif cod == "X14" and "infra_trecho_duto_l" in camadas:
            for _ in range(200):
                q = (R.uniform(x0, x1), R.uniform(y0, y1))
                a, d = R.uniform(0, math.pi), R.uniform(60, 180)
                p = [q, (q[0] + d * math.cos(a), q[1] + d * math.sin(a))]
                if all(dentro(z) and borda(z) > 40 for z in p) and all(C.projeta(z, O[k]["pts"])[0] > 60 for z in p for k in lin("D")):
                    k = novo("infra_trecho_duto_l", p, zero("infra_trecho_duto_l", tipo=308))
                    return nota(cod, p, [], [k], "não havia duto", f"duto solto de {d:.0f} m")
        elif cod == "X15" and "infra_mobilidade_urbana_l" in camadas:
            v = sorteia([v for v, z in vias.items() if z["at"]["tipo"] == 5 and comp(v) > 60 and borda(C.meio(z["pts"])) > 30 and dentro(C.meio(z["pts"]))])
            if v is not None:
                k = novo("infra_mobilidade_urbana_l", vias[v]["pts"], zero("infra_mobilidade_urbana_l", tipo=1))
                usados.add(v)
                nota(cod, vias[v]["pts"], [], [k], "só a via", "calçadão com a mesma geometria da via")
        elif cod == "X16" and "infra_travessia_hidroviaria_l" in camadas:
            for _ in range(400):
                q = (R.uniform(x0, x1), R.uniform(y0, y1))
                p = [q, (q[0] + R.uniform(50, 90), q[1])]
                if all(dentro(z) and borda(z) > 30 and min(C.projeta(z, w["pts"])[0] for w in vias.values()) > 25 for z in p):
                    k = novo("infra_travessia_hidroviaria_l", p, zero("infra_travessia_hidroviaria_l", tipo=1))
                    return nota(cod, p, [], [k], "não havia travessia", "balsa sem ligação com via")
        elif cod == "X11":
            k = sorteia([k for k in O if k[0] == "D" and comp(k) > 60 and min(borda(O[k]["pts"][z]) for z in (0, -1)) < .1])
            if k:
                p, d = O[k]["pts"], R.uniform(3, 12)
                if borda(p[0]) < .1:
                    p = p[::-1]
                O[k]["pts"] = C.recorta(p, 0, C.comprimento(p) - d)
                nota(cod, [p[-1]], [], [k], "ponta na moldura", f"ponta recuada {d:.0f} m")
        elif cod in ("X17", "X18", "X19", "X20"):
            campo = {"X19": "situacao_fisica", "X20": "nome"}.get(cod, "tipo")
            k = sorteia([k for k, v in O.items() if k[0] != "O" and meu(k) and campo in v["at"] and dentro(C.meio(v["pts"])) and
                         (cod != "X17" or v["at"]["tipo"] in OUTRO_TIPO) and (cod != "X20" or v["at"]["nome"])])
            if k:
                a = O[k]["at"][campo]
                O[k]["at"][campo] = {"X17": lambda: OUTRO_TIPO[a], "X18": lambda: 9999, "X19": lambda: 8, "X20": lambda: a.lower()}[cod]()
                nota(cod, [C.meio(O[k]["pts"])], [], [k], a, O[k]["at"][campo], campo)
        elif cod in ("X07", "X08", "X09", "X10", "X12", "X13"):
            k = sorteia([k for k in lin("DIMTL", 90 if cod != "X07" else 0) if meu(k) and (cod not in ("X09", "X10") or k[0] == "D")])
            if not k:
                return
            p, L, at, cam = O[k]["pts"], comp(k), O[k]["at"], O[k]["camada"]
            s = R.uniform(.35, .6) * L
            if cod == "X07":
                usadas.add(k)
                nota(cod, p, [], [], f"{cam} de {L:.0f} m", "ausente")
                tira(k)
            elif cod == "X08":
                nota(cod, p, [], [k, novo(cam, p, at)], "uma feição", "duas iguais, uma sobre a outra")
            elif cod in ("X09", "X10"):
                d = 0 if cod == "X09" else R.uniform(3, 9)
                q = C.ponto_em(p, s)[0]
                O[k]["pts"] = C.recorta(p, 0, s)
                w = novo(cam, C.recorta(p, s + d, L), at)
                if not d:
                    O[k]["pts"][-1] = O[w]["pts"][0] = q
                nota(cod, [q], [], [k, w], "uma linha só", "dividida com os mesmos atributos" if not d else f"vão de {d:.1f} m")
            elif cod == "X12":
                h = R.uniform(30, 40) * R.choice((1, -1))
                n = max(3, int(L // 40))
                O[k]["pts"] = [p[0]] + [lado(p, L * i / n, h) for i in range(1, n)] + [p[-1]]
                nota(cod, [lado(p, s, h)], [], [k], "linha no lugar", f"linha {abs(h):.0f} m ao lado")
            else:
                h = R.uniform(3, 5)
                O[k]["pts"] = C.recorta(p, 0, s - 15) + [lado(p, s - 15 + 5 * i, h * (-1) ** i) for i in range(1, 6)] + C.recorta(p, s + 15, L)
                nota(cod, [lado(p, s, 0)], [], [k], "trecho reto", f"5 quebras de {h:.1f} m para cada lado em 30 m")
    r = dens.boundingBox()
    x0, y0, x1, y1 = r.xMinimum(), r.yMinimum(), r.xMaximum(), r.yMaximum()
    ordem = [k for k in TIPOS if not so or k in so]
    for cod in ordem:
        for _ in range(cada):
            um(cod)
    # regrava embaralhado o que mudou
    fid = {k: k for k in O}
    for n in mexeu:
        c, ks = camadas[n], [k for k, v in O.items() if v["camada"] == n]
        R.shuffle(ks)
        pr = c.dataProvider()
        pr.deleteFeatures([f.id() for f in c.getFeatures()])
        fs = []
        for k in ks:
            f, q = QgsFeature(c.fields()), [volta.transform(QgsPointXY(*p)) for p in O[k]["pts"]]
            for a, v in O[k]["at"].items():
                f.setAttribute(a, NULL if v is None else v)
            f.setGeometry(QgsGeometry.fromMultiPointXY(q) if n.endswith("_p") else QgsGeometry.fromMultiPolygonXY([[q]]) if n.endswith("_a") else QgsGeometry.fromMultiPolylineXY([q]))
            fs.append(f)
        ok, postas = pr.addFeatures(fs)
        if not ok:
            raise RuntimeError(f"Falha ao gravar {n}.")
        fid.update({k: f"{CAMADAS[n][0]}{f.id()}" for k, f in zip(ks, postas)})
    for e in gab:
        e.update(n=len(G["erros"]) + 1, vias=e["vias"] + [fid[k] for k in e.pop("chaves")])
        e["campo"] = e["campo"] or None
        e["geom"] = [[p.x(), p.y()] for p in (volta.transform(QgsPointXY(*q)) for q in e["geom"])]
        G["erros"].append(e)
    with open(gabarito, "w", encoding="utf-8") as f:
        json.dump(G, f, ensure_ascii=False, indent=1)
    return dict(erros=len(gab), feicoes={n: sum(v["camada"] == n for v in O.values()) for n in camadas}, nao_couberam=[k for k in ordem if not any(z["cod"] == k for z in gab)])
