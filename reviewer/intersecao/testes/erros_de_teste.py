# -*- coding: utf-8 -*-
"""Planta erros conhecidos numa CÓPIA das camadas da interseção e confere, depois, quais o revisor achou.

    from erros_de_teste import plantar, conferir
    plantar("teste.gpkg", "gabarito.json", area=[xmin, ymin, xmax, ymax])   # copia as camadas abertas no projeto e sorteia; não abra o gabarito
    ... abrir só o teste.gpkg, rodar o revisor e salvar as flags ...
    conferir("gabarito.json", "teste.gpkg")

As camadas certas ficam como estão. A ordem das feições da cópia é embaralhada, para o fid não denunciar o que foi mexido.
"""
import collections
import json
import math
import os
import random
import re
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsVectorFileWriter, QgsVectorLayer, QgsWkbTypes, NULL  # noqa: E402
from inter_rev import Revisor  # noqa: E402
from inter_rev.comum import BUEIRO, ELE, FER, HID, NIV, NIVEL, PONTES, VAUS, VIA, inteiro  # noqa: E402
from inter_rev.geometria import comprimento, corta, linha, onde, ponto, ponto_em  # noqa: E402

AGUA = "cobter_massa_dagua_a"
NORMAL = dict(tipo_elemento_viario=97, nome_elemento_viario=None, posicao_pista_elemento_viario=97, material_construcao_elemento_viario=97, posicao_relativa=2)
# código: (o que é, só a imagem ou a fonte mostra?, códigos de flag que contam como acerto, quantos)
TIPOS = {
    "E01": ("Ponte ou vau apagado", False, {"C01", "V01"}, 2),
    "E02": ("Bueiro apagado", False, {"C01", "V01"}, 3),
    "E03": ("Ponte trocada por bueiro", True, {"I01", "F02", "V01"}, 1),
    "E04": ("Bueiro trocado por ponte ou vau", True, {"I01", "F02", "V01"}, 2),
    "E05": ("Ponte inventada, sem água", False, {"C02", "V01"}, 1),
    "E06": ("Ponte ou vau fora do lugar, 25 a 40 m adiante na via", False, {"C08", "C01", "C02"}, 1),
    "E07": ("Ponte que não vai de uma margem à outra", False, {"C08"}, 1),
    "E08": ("Bueiro fora do lugar, 40 m adiante no rio", False, {"C05", "C01"}, 1),
    "E09": ("Linha do bueiro ao lado da drenagem", False, {"C09"}, 1),
    "E10": ("Bueiro repetido", False, {"C06"}, 1),
    "E11": ("Ponta da obra solta", False, {"C07"}, 1),
    "E12": ("Bueiro sem em_galeria_bueiro na drenagem", False, {"C09"}, 1),
    "E13": ("Drenagem em galeria sem a linha do bueiro", False, {"C09"}, 1),
    "E14": ("Drenagem não dividida: em galeria muito além do bueiro", False, {"C09"}, 1),
    "E15": ("Ponte no lugar errado do modelo (a mais ou a menos em infra_elemento_viario_l)", False, {"C10"}, 1),
    "E16": ("Passagem em nível apagada", False, {"C03", "V01"}, 1),
    "E17": ("Passagem em nível fora do cruzamento", False, {"C04", "C03"}, 1),
    "E18": ("Passagem em nível onde há viaduto", False, {"C04"}, 1),
    "E19": ("Bueiro sem geometria", False, {"G01"}, 1),
    "E20": ("Campo id repetido", False, {"G05"}, 1),
    "E21": ("Falta o vértice comum no cruzamento", False, {"C11"}, 1),
    "A01": ("Atributo a preencher (9999)", False, {"A01"}, 2),
    "A02": ("Tipo fora do domínio", False, {"A01"}, 1),
    "A03": ("Nome começando com minúscula", False, {"A02"}, 1),
    "A04": ("Modal do bueiro diferente de 'não aplicável'", False, {"A02", "A03"}, 1),
    "A05": ("Material preenchido em via sem obra", False, {"A02"}, 1),
    "A06": ("Ponte ferroviária com posição relativa na superfície", False, {"A02"}, 1),
    "A07": ("em_galeria_bueiro vazio", False, {"A01"}, 1),
    "A08": ("Nome inventado na obra", True, {"F03", "F04", "V01"}, 1),
}


def _abre(caminho, nome):
    c = QgsVectorLayer(f"{caminho}|layername={nome}", nome, "ogr")
    return c if c.isValid() else None


def plantar(copia, gabarito, area, semente=None, so=None):
    """Copia as camadas abertas no projeto e planta os erros em obras sorteadas. Devolve só a contagem, para não estragar o teste."""
    if os.path.exists(copia):
        raise ValueError("A cópia já existe.")
    semente = int.from_bytes(os.urandom(4), "big") if semente is None else semente
    R = random.Random(semente)
    r = Revisor(tempfile.mkdtemp())
    x = r.definir(area=area)
    if "erro" in x:
        raise ValueError(x["erro"])
    dois, V, fora = r._v("grava_nos_dois_lugares")[r.est["modelo"]], {}, collections.defaultdict(list)
    for cam in (VIA, FER, HID, ELE, NIV):
        c = r._id_camada(cam)
        if c is None:
            continue
        letra = {VIA: "R", FER: "F", HID: "H", ELE: "L", NIV: "N"}[cam]
        for f in c.getFeatures():
            k = f"{letra}{f.id()}"
            if k in r.f:
                y = r.f[k]
                V[k] = dict(cam=cam, pts=[tuple(p) for p in y["pts"]] if "pts" in y else [tuple(y["p"])], mexida=False, g=QgsGeometry(f.geometry()), at={a.name(): None if f[a.name()] == NULL else f[a.name()] for a in f.fields() if a.name() != "fid"})
            else:
                fora[cam].append(f)
    gab, usadas, n0 = [], set(), 0
    dentro = lambda o: all(r._dentro(p) and r._borda(p) > 25 for p in o["linha"])  # noqa: E731
    obras = [dict(o, n=i) for i, o in enumerate(r.O) if dentro(o)]

    def nova(cam, pts, molde, **muda):
        nonlocal n0
        n0 += 1
        u = str(uuid.uuid4())
        at = dict(molde, **{a: z for a, z in muda.items() if a in molde})
        at.update({a: u for a in ("id", "geocodigo") if a in at})
        V[f"Z{n0}"] = dict(cam=cam, pts=pts, mexida=True, g=None, at=at)
        return f"Z{n0}"

    def nota(cod, p, ks, antes, depois, campo=None):
        gab.append(dict(cod=cod, erro=TIPOS[cod][0], visual=TIPOS[cod][1], campo=campo, geom=[list(p)], chaves=list(ks), antes=str(antes), depois=str(depois)))

    def obra(cond):
        l = [o for o in obras if o["n"] not in usadas and cond(o)]
        if not l:
            return None
        o = R.choice(l)
        usadas.add(o["n"])
        return o

    meio = lambda o: ponto_em(o["linha"], comprimento(o["linha"]) / 2)[0] if len(o["linha"]) > 1 else o["linha"][0]  # noqa: E731
    ponte = lambda o: o["tipo"] in PONTES + VAUS and "via" in o["db"]  # noqa: E731
    bueiro = lambda o: o["tipo"] == BUEIRO and "ele" in o["db"] and "hid" in o["db"]  # noqa: E731

    def tira_ponte(o):
        for k in o["db"]["via"]:
            V[k]["at"].update({a: z for a, z in NORMAL.items() if a in V[k]["at"]})
        if "ele" in o["db"]:
            V.pop(o["db"]["ele"])

    def tira_bueiro(o):
        for k in o["db"]["hid"]:
            V[k]["at"]["em_galeria_bueiro"] = 2
        V.pop(o["db"]["ele"])

    def parte(k, a, b, **muda):
        """Divide a linha em até três e muda os atributos do pedaço do meio."""
        x = V[k]
        L, p, at = comprimento(x["pts"]), x["pts"], dict(x["at"])
        ks = []
        for s, t in ((0, a), (a, b), (b, L)):
            if t - s > .01:
                ks.append((nova(x["cam"], corta(p, s, t), at, **(muda if (s, t) == (a, b) else {})), (s, t) == (a, b)))
        V.pop(k)
        return next(j for j, m in ks if m)

    def vizinha(k, p):
        return [j for j, y in V.items() if j != k and y["cam"] == V[k]["cam"] and min(math.dist(y["pts"][0], p), math.dist(y["pts"][-1], p)) < .02]

    def material_de(k):
        return dict(tipo_elemento_viario=203, material_construcao_elemento_viario=0, posicao_pista_elemento_viario=97 if inteiro(V[k]["at"].get("nr_pistas")) in (0, 1, None) else 12)

    def um(cod):
        if cod in ("E01", "E03", "E06", "E07", "E11"):
            o = obra(lambda o: ponte(o) and len(o["db"]["via"]) == 1 and (cod not in ("E03", "E06") or o["m"] == "R" and any(x["hs"] for x in r.C if r._cobre(o, x))) and (cod != "E07" or any(x["agua"] and comprimento(x["agua"]) > 8 and r._cobre(o, x) for x in r.C)))
            if not o:
                return
            k, c = o["db"]["via"][0], meio(o)
            if cod == "E01":
                tira_ponte(o)
                nota(cod, c, [k], f"tipo {o['tipo']}", "97")
            elif cod == "E03":
                h = next(h for x in r.C if r._cobre(o, x) for h in x["hs"])
                s = onde(V[h]["pts"], c)[0]
                a, b = max(0, s - 8), min(comprimento(V[h]["pts"]), s + 8)
                tira_ponte(o)
                molde = next((V[j]["at"] for j in V if V[j]["cam"] == ELE), None)
                if not molde or b - a < 8:
                    return
                j = parte(h, a, b, em_galeria_bueiro=1)
                e = nova(ELE, V[j]["pts"], molde, tipo=BUEIRO, nome=None, material_construcao=0, modal_uso=97, nr_faixas="0", nr_pistas="0", posicao_pista=97)
                nota(cod, c, [k, j, e], f"tipo {o['tipo']}", "bueiro")
            else:
                for p, w in (V[k]["pts"][0], 0), (V[k]["pts"][-1], 1):
                    l = vizinha(k, p)
                    if len(l) != 1 or comprimento(V[l[0]]["pts"]) < 60:
                        continue
                    q = V[l[0]]["pts"] if math.dist(V[l[0]]["pts"][0], p) < .02 else V[l[0]]["pts"][::-1]
                    if cod == "E11":
                        d = R.uniform(1, 3)
                        V[l[0]].update(pts=corta(q, d, comprimento(q)), mexida=True)
                        nota(cod, p, [k, l[0]], "encostada", f"solta {d:.1f} m")
                        return
                    if cod == "E07":
                        L = comprimento(V[k]["pts"])
                        x = next(x for x in r.C if x["agua"] and r._cobre(o, x))
                        d = min(L - 1.5, abs(L - comprimento(x["agua"])) + comprimento(x["agua"]) * R.uniform(.35, .45))
                        a, b = (corta(V[k]["pts"], 0, d), corta(V[k]["pts"], d, L)) if w == 0 else (corta(V[k]["pts"], L - d, L), corta(V[k]["pts"], 0, L - d))
                        V[k].update(pts=b, mexida=True)
                        V[l[0]].update(pts=(a[::-1] if w == 0 else a) + q[1:] if w == 0 else a[::-1][::-1] + q[1:], mexida=True)
                        if w == 0:
                            V[l[0]]["pts"] = b[0:1] + a[::-1][1:] + q[1:]
                        if "ele" in o["db"]:
                            V[o["db"]["ele"]].update(pts=b, mexida=True)
                        nota(cod, c, [k], f"{L:.0f} m", f"{comprimento(b):.0f} m")
                        return
                    n, at = comprimento(V[k]["pts"]), {a: V[k]["at"].get(a) for a in NORMAL if a in V[k]["at"]}
                    d = R.uniform(25, 40)
                    if comprimento(q) < d + n + 5:
                        continue
                    tira_ponte(o)
                    j = parte(l[0], *sorted((s for s in ((d, d + n) if math.dist(V[l[0]]["pts"][0], p) < .02 else (comprimento(q) - d - n, comprimento(q) - d)))), **at)
                    if dois and o["tipo"] < 600:
                        nova(ELE, V[j]["pts"], r.f[o["db"]["ele"]]["at"])
                    nota(cod, meio(dict(linha=V[j]["pts"])), [k, j], "sobre a água", f"{d:.0f} m adiante")
                    return
        elif cod == "E05":
            l = [k for k, x in V.items() if x["cam"] == VIA and inteiro(x["at"].get("tipo_elemento_viario")) == 97 and comprimento(x["pts"]) > 80 and r._dentro(ponto_em(x["pts"], comprimento(x["pts"]) / 2)[0]) and not r._perto("H", linha(x["pts"]), 70)
                 and (r._massa.isEmpty() or r._massa.distance(linha(x["pts"])) > 70)]
            if l:
                k = R.choice(sorted(l))
                s = comprimento(V[k]["pts"]) / 2
                j = parte(k, s - 8, s + 8, **material_de(k))
                if dois:
                    molde = next((V[z]["at"] for z in V if V[z]["cam"] == ELE), None)
                    if molde:
                        nova(ELE, V[j]["pts"], molde, tipo=203, nome=None, material_construcao=0, modal_uso=4, nr_faixas="1", nr_pistas="1", posicao_pista=97)
                nota(cod, ponto_em(V[j]["pts"], 8)[0], [j], "nada", "ponte de 16 m")
        elif cod in ("E02", "E04", "E08", "E09", "E10", "E12", "E13", "E14", "E19", "E21", "A04"):
            o = obra(lambda o: bueiro(o) and (cod != "E04" or sum(r._cobre(o, x) for x in r.C) == 1))
            if not o:
                return
            c, e, hs = meio(o), o["db"]["ele"], o["db"]["hid"]
            if cod == "E02":
                tira_bueiro(o)
                nota(cod, c, hs, "bueiro", "nada")
            elif cod == "E04":
                x = next(x for x in r.C if r._cobre(o, x))
                k = next((k for k in x["vias"] if k in V), None)
                if not k or not hs:
                    return
                s, L = onde(V[k]["pts"], x["p"])[0], comprimento(V[k]["pts"])
                if s < 8 or L - s < 8:
                    return
                tira_bueiro(o)
                t = 401 if inteiro(V[k]["at"].get("revestimento")) != 3 and R.random() < .5 and k[0] == "R" else 203
                m = dict(material_de(k), tipo_elemento_viario=t, posicao_relativa=3)
                m["material_construcao_elemento_viario"] = 97 if t == 401 else 0
                j = parte(k, s - 6, s + 6, **m)
                if dois:
                    nova(ELE, V[j]["pts"], r.E[e]["at"], tipo=t, modal_uso=4, nr_faixas="1", nr_pistas="1", material_construcao=97 if t == 401 else 0)
                nota(cod, x["p"], [j], "bueiro", f"tipo {t}")
            elif cod == "E08":
                h = hs[0]
                for p in (V[h]["pts"][0], V[h]["pts"][-1]):
                    l = [j for j in vizinha(h, p) if comprimento(V[j]["pts"]) > 90]
                    if len(l) == 1:
                        q, n = V[l[0]]["pts"], comprimento(o["linha"])
                        s = 40 if math.dist(q[0], p) < .02 else comprimento(q) - 40 - n
                        g = linha(corta(q, s, s + n))
                        if any(r._perto(m, g, 3) for m in "RF"):
                            continue
                        at = V[e]["at"]
                        tira_bueiro(o)
                        j = parte(l[0], s, s + n, em_galeria_bueiro=1)
                        z = nova(ELE, V[j]["pts"], at)
                        nota(cod, meio(dict(linha=V[j]["pts"])), [j, z], "sob a via", "40 m adiante")
                        return
            elif cod == "E09":
                an, d = ponto_em(o["linha"], 1)[1] + math.pi / 2, R.uniform(3, 6)
                V[e].update(pts=[(p[0] + d * math.cos(an), p[1] + d * math.sin(an)) for p in V[e]["pts"]], mexida=True)
                nota(cod, c, [e], "sobre a drenagem", f"{d:.0f} m ao lado")
            elif cod == "E10":
                z = nova(ELE, V[e]["pts"], V[e]["at"])
                nota(cod, c, [e, z], "um", "dois iguais")
            elif cod == "E12":
                for h in hs:
                    V[h]["at"]["em_galeria_bueiro"] = 2
                nota(cod, c, hs, "1", "2", "em_galeria_bueiro")
            elif cod == "E13":
                V.pop(e)
                nota(cod, c, hs, "bueiro e galeria", "só galeria")
            elif cod == "E14":
                l = [j for p in (V[hs[0]]["pts"][0], V[hs[0]]["pts"][-1]) for j in vizinha(hs[0], p) if comprimento(V[j]["pts"]) > 25]
                if l:
                    V[l[0]]["at"]["em_galeria_bueiro"] = 1
                    nota(cod, c, [hs[0], l[0]], "só no bueiro", "no trecho vizinho também", "em_galeria_bueiro")
            elif cod == "E19":
                z = nova(ELE, None, V[e]["at"])
                q = r._area().centroid().asPoint()
                nota(cod, (q.x(), q.y()), [z], "nada", "linha na tabela sem geometria")
            elif cod == "E21":
                x = next(x for x in r.C if r._cobre(o, x))
                for k in x["vias"] + hs:
                    if k in V:
                        q = [p for i, p in enumerate(V[k]["pts"]) if i in (0, len(V[k]["pts"]) - 1) or math.dist(p, x["p"]) > .05]
                        if len(q) < len(V[k]["pts"]) and linha(q).distance(ponto(x["p"])) < .5:
                            V[k].update(pts=q, mexida=True)
                            nota(cod, x["p"], [k], "vértice comum", "sem vértice")
                            return
            else:
                V[e]["at"]["modal_uso"] = 4
                nota(cod, c, [e], 97, 4, "modal_uso")
        elif cod == "E15":
            o = obra(lambda o: ponte(o) and (dois == ("ele" in o["db"])))
            molde = next((V[z]["at"] for z in V if V[z]["cam"] == ELE), None)
            if o and dois:
                V.pop(o["db"]["ele"])
                nota(cod, meio(o), o["db"]["via"], "nos dois lugares", "só na via")
            elif o and molde:
                z = nova(ELE, o["linha"], molde, tipo=o["tipo"], nome=o["at"]["nome"], material_construcao=o["at"]["material"], modal_uso=5 if o["m"] == "F" else 4, nr_faixas="1", nr_pistas="1", posicao_pista=97)
                nota(cod, meio(o), [z, *o["db"]["via"]], "só na via", "nos dois lugares")
        elif cod in ("E16", "E17"):
            o = obra(lambda o: o["tipo"] == NIVEL)
            if o:
                k, c = o["db"]["niv"], o["linha"][0]
                if cod == "E16":
                    V.pop(k)
                    nota(cod, c, [], "passagem em nível", "nada")
                else:
                    d, an = R.uniform(8, 20), R.uniform(0, 6.28)
                    V[k].update(pts=[(c[0] + d * math.cos(an), c[1] + d * math.sin(an))], mexida=True)
                    nota(cod, V[k]["pts"][0], [k], "no cruzamento", f"a {d:.0f} m")
        elif cod == "E18":
            l = [x for x in r.C if x["t"] == "N" and r._de_outra_subfase(x)]
            molde = next((V[z]["at"] for z in V if V[z]["cam"] == NIV), None)
            if l and molde:
                x = R.choice(l)
                nota(cod, x["p"], [nova(NIV, [tuple(x["p"])], molde)], "viaduto", "passagem em nível também")
        elif cod in ("E20", "A01", "A02", "A03", "A06", "A08"):
            o = obra(lambda o: o["tipo"] != NIVEL and (cod not in ("A02", "A03", "A08") or o["tipo"] in PONTES) and (cod != "A06" or o["m"] == "F" and o["tipo"] in PONTES))
            if not o:
                return
            ks = o["db"].get("via") or [o["db"]["ele"]] if o["tipo"] != BUEIRO else [o["db"]["ele"]] if "ele" in o["db"] else []
            if not ks:
                return
            k, c, dv = ks[0], meio(o), "via" in o["db"]
            at = V[k]["at"]
            if cod == "E20":
                j = R.choice(sorted(j for j in V if V[j]["cam"] == V[k]["cam"] and j != k) or [None])
                if j is None:
                    return
                nota(cod, c, [k, j], at["id"], V[j]["at"]["id"], "id")
                at["id"] = V[j]["at"]["id"]
                return
            campo, v = dict(A01=("material_construcao_elemento_viario" if dv else "material_construcao", 9999), A02=("tipo_elemento_viario", 777), A03=("nome_elemento_viario", "ponte do meio"), A06=("posicao_relativa", 2),
                            A08=("nome_elemento_viario", "Ponte Presidente Fulano"))[cod]
            nota(cod, c, [k], f"{campo} = {at.get(campo)}", f"{campo} = {v}", campo)
            at[campo] = v
            if dois and "ele" in o["db"] and cod in ("A03", "A08"):
                V[o["db"]["ele"]]["at"]["nome"] = v
        elif cod in ("A05", "A07"):
            cam, campo, v = (VIA, "material_construcao_elemento_viario", 2) if cod == "A05" else (HID, "em_galeria_bueiro", None)
            l = [k for k, x in V.items() if x["cam"] == cam and inteiro(x["at"].get("tipo_elemento_viario" if cod == "A05" else campo)) in (97, 2) and comprimento(x["pts"]) > 20 and r._dentro(ponto_em(x["pts"], comprimento(x["pts"]) / 2)[0])]
            if l:
                k = R.choice(sorted(l))
                nota(cod, ponto_em(V[k]["pts"], comprimento(V[k]["pts"]) / 2)[0], [k], f"{campo} = {V[k]['at'][campo]}", f"{campo} = {v}", campo)
                V[k]["at"][campo] = v

    ordem = [k for k, v in TIPOS.items() if so is None or k in so for _ in range(v[3])]
    R.shuffle(ordem)
    ordem.sort(key=lambda k: k not in ("E07", "A06", "E15", "E03", "E06", "E11", "A03", "A02", "A08"))  # os que têm poucas candidatas escolhem primeiro
    ordem.sort(key=lambda k: k == "E20")  # por último, para nenhum outro erro apagar o par do id repetido
    for cod in ordem:
        for _ in range(8):
            n = len(gab)
            um(cod)
            if len(gab) > n:
                break
    # escreve a cópia
    grau, fid, prim = QgsCoordinateReferenceSystem("EPSG:4674"), {}, True
    for cam in (VIA, FER, HID, ELE, NIV, AGUA, "aux_revisao_p", "aux_revisao_l", "aux_revisao_a"):
        c = r._id_camada(cam)
        if c is None:
            continue
        o = QgsVectorFileWriter.SaveVectorOptions()
        o.driverName, o.layerName, o.layerOptions = "GPKG", cam, ["GEOMETRY_NAME=geom", "FID=fid"]
        if not prim:
            o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
        prim = False
        campos = c.fields()
        if campos.indexOf("fid") >= 0:
            campos.remove(campos.indexOf("fid"))
        w = QgsVectorFileWriter.create(copia, campos, QgsWkbTypes.multiType(c.wkbType()), c.crs(), QgsProject.instance().transformContext(), o)
        if w.hasError() != QgsVectorFileWriter.WriterError.NoError:
            raise RuntimeError(w.errorMessage())
        del w
        if cam.startswith("aux_revisao"):
            continue
        d = _abre(copia, cam)
        t, novas, ks = QgsCoordinateTransform(QgsCoordinateReferenceSystem(r.est["crs"]), c.crs(), QgsProject.instance()), [], []
        for f in c.getFeatures() if cam == AGUA else fora[cam]:
            z = QgsFeature(d.fields())
            z.setGeometry(f.geometry())
            for a in campos.names():
                z.setAttribute(a, f[a])
            novas.append(z)
            ks.append(None)
        for k, x in V.items():
            if x["cam"] != cam:
                continue
            z = QgsFeature(d.fields())
            for a, v in x["at"].items():
                z.setAttribute(a, NULL if v is None else v)
            if not x["mexida"]:
                z.setGeometry(x["g"])
            elif x["pts"]:
                q = []
                for p in x["pts"]:
                    u = r.orig.get(tuple(p))
                    u = QgsPointXY(*u) if u else t.transform(QgsPointXY(*p))
                    q.append(u)
                g = QgsGeometry.fromPolylineXY(q) if cam != NIV else QgsGeometry.fromPointXY(q[0])
                g.convertToMultiType()
                z.setGeometry(g)
            novas.append(z)
            ks.append(k)
        i = list(range(len(novas)))
        R.shuffle(i)
        ok, postas = d.dataProvider().addFeatures([novas[j] for j in i])
        if not ok:
            raise RuntimeError(f"Falha ao gravar a cópia em {cam}.")
        fid.update({ks[j]: f"{cam} {f.id()}" for j, f in zip(i, postas) if ks[j]})
    volta = QgsCoordinateTransform(QgsCoordinateReferenceSystem(r.est["crs"]), grau, QgsProject.instance())
    for n, x in enumerate(gab, 1):
        x.update(n=n, feicoes=[fid[k] for k in x.pop("chaves") if k in fid])
        x["geom"] = [[p.x(), p.y()] for p in (volta.transform(QgsPointXY(*q)) for q in x["geom"])]
    with open(gabarito, "w", encoding="utf-8") as f:
        json.dump(dict(semente=semente, area=list(area), crs=r.est["crs"], erros=gab), f, ensure_ascii=False, indent=1)
    return dict(erros=len(gab), nao_couberam=[k for k in sorted(set(ordem)) if sum(x["cod"] == k for x in gab) < TIPOS[k][3]])


def conferir(gabarito, banco, raio=12.0):
    """Compara as flags salvas no banco com o gabarito: achados, perdidos e flags a mais."""
    with open(gabarito, encoding="utf-8") as f:
        g_ = json.load(f)
    crs, flags = QgsCoordinateReferenceSystem(g_["crs"]), []
    for s in "pla":
        c = _abre(banco, f"aux_revisao_{s}")
        if c is None:
            continue
        t = QgsCoordinateTransform(c.crs(), crs, QgsProject.instance())
        for f in c.getFeatures():
            g = QgsGeometry(f.geometry())
            g.transform(t)
            m = re.match(r".*?\] ([A-Z0-9+]+)(?: em (.*))?$", str(f["observacao"] or ""))
            flags.append(dict(camada=f"aux_revisao_{s}", fid=f.id(), g=g, desc=str(f["descricao"]), cods=set(m.group(1).split("+")) if m else set(), fs=set((m.group(2) or "").split(", ")) if m else set(), erros=[]))
    t = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4674"), crs, QgsProject.instance())
    linhas = []
    for x in g_["erros"]:
        p = t.transform(QgsPointXY(*x["geom"][0]))
        p = ponto((p.x(), p.y()))
        bons = [f for f in flags if f["cods"] & TIPOS[x["cod"]][2] and (set(x["feicoes"]) & f["fs"] and (f["g"].distance(p) < 600 or x["cod"] == "E20") or f["g"].distance(p) < raio)]
        for f in bons:
            f["erros"].append(x["n"])
        linhas.append(dict(n=x["n"], cod=x["cod"], erro=x["erro"], visual=x["visual"], de=x["antes"], para=x["depois"], feicoes=x["feicoes"], achado=bool(bons), flags=[f"{f['camada']} {f['fid']}: {f['desc']}" for f in bons][:3]))
    return dict(erros=len(linhas), achados=sum(x["achado"] for x in linhas), so_imagem=[sum(x["achado"] for x in linhas if x["visual"]), sum(x["visual"] for x in linhas)], flags=len(flags),
                flags_fora_da_lista=[dict(camada=f["camada"], fid=f["fid"], cods=sorted(f["cods"]), desc=f["desc"], centro=[round(f["g"].centroid().asPoint().x()), round(f["g"].centroid().asPoint().y())]) for f in flags if not f["erros"]], linhas=linhas)
