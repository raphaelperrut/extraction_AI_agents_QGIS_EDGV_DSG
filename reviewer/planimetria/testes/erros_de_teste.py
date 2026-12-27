# -*- coding: utf-8 -*-
"""Planta erros conhecidos numa CÓPIA de um banco de planimetria e confere, depois, quais o revisor achou.

    from erros_de_teste import plantar, conferir
    plantar("bom.gpkg", "teste.gpkg", "gabarito.json", area=[xmin, ymin, xmax, ymax])   # sorteia; não abra o gabarito
    ... rodar o revisor em teste.gpkg e salvar as flags ...
    conferir("gabarito.json", "teste.gpkg")

As vias, a hidrografia, a área edificada e as edificações precisam estar abertas no projeto. O sorteio embaralha a ordem das feições, para o fid não denunciar o que foi mexido.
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
from plan_rev import Revisor  # noqa: E402
from plan_rev.comum import ANTROPICO, ENERGIA, INFRA, MINERAL, OCUPACAO, geom, meio  # noqa: E402
from plan_rev.geometria import linha, poligono, ponto  # noqa: E402

REDE = (302, 303)
# código: (o que é, só a imagem ou uma fonte mostra?, códigos de flag que contam como acerto, quantos)
TIPOS = {
    "V01": ("Campo ou quadra apagado", True, {"I01", "S01", "V01"}, 2),
    "V02": ("Painel solar apagado", True, {"I01", "S01", "V01"}, 3),
    "V03": ("Torre de energia apagada", True, {"E04", "S01", "V01"}, 3),
    "V04": ("Extração mineral apagada", True, {"I01", "S01", "V01"}, 1),
    "V05": ("Píer ou antena apagado", True, {"S01", "V01"}, 2),
    "V06": ("Campo inventado", True, {"I02", "I03", "V01"}, 2),
    "V07": ("Torre de energia inventada na linha", True, {"S04", "V01"}, 1),
    "V08": ("Antena inventada", True, {"S04", "V01"}, 1),
    "V09": ("Campo deslocado de 22 a 30 m", True, {"I02", "I03", "S05", "V01"}, 1),
    "V10": ("Painel solar deslocado de 22 a 30 m", True, {"I02", "I03", "S05", "V01"}, 2),
    "V11": ("Torre de comunicação deslocada de 15 a 25 m", True, {"S05", "V01"}, 1),
    "V12": ("Tipo trocado", True, {"S02", "S04", "A03", "V01"}, 3),
    "V13": ("Nome trocado", True, {"S03", "V01"}, 1),
    "G01": ("Feição sem geometria", False, {"G01"}, 1),
    "G02": ("Contorno que se cruza", False, {"G02"}, 1),
    "G03": ("Uma feição com dois pontos", False, {"G03"}, 1),
    "G04": ("Canto fora de 90 graus", False, {"G04"}, 2),
    "G05": ("Campo id repetido", False, {"G05"}, 1),
    "G06": ("Vértice repetido", False, {"G06"}, 1),
    "G07": ("Linha que volta sobre si mesma", False, {"G07", "V01"}, 1),
    "M01": ("Polígono menor que o mínimo", False, {"M01"}, 2),
    "M02": ("Linha menor que o mínimo", False, {"M02"}, 1),
    "M03": ("Classe que não entra em 1:25.000 (piscina)", False, {"M03"}, 1),
    "M04": ("Quadra em ponto, sem nome, na área edificada", False, {"M04"}, 1),
    "R01": ("Torre fora da linha de energia (4 a 12 m)", False, {"E01"}, 2),
    "R02": ("Subestação em polígono sem o ponto", False, {"E02"}, 1),
    "R03": ("Central eólica sem aerogerador", False, {"E03"}, 1),
    "R04": ("Antena dentro da água", False, {"H01"}, 1),
    "R05": ("Quebra-mar em terra", False, {"H02"}, 1),
    "R06": ("Via passa por dentro do campo", False, {"T03"}, 1),
    "R07": ("Campo em cima de edificação", False, {"T04"}, 1),
    "R08": ("Polígono repetido", False, {"T01"}, 1),
    "R09": ("Polígonos sobrepostos em parte", False, {"T01"}, 1),
    "R10": ("Ponto repetido", False, {"T02"}, 2),
    "R11": ("Aterro sobreposto a transporte, longe de via", False, {"C01", "V01"}, 1),
    "R12": ("Linha de energia que para antes da moldura", False, {"L02"}, 1),
    "A01": ("Atributo a preencher (9999)", False, {"A01"}, 2),
    "A02": ("Atributo obrigatório vazio", False, {"A01"}, 1),
    "A03": ("tipo fora do domínio", False, {"A01"}, 1),
    "A04": ("Nome começando com minúscula", False, {"A02"}, 1),
    "A05": ("Tipo 'outras' sem observação", False, {"A02"}, 1),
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
    antes_abertas = set(QgsProject.instance().mapLayers())
    ref = _abre(origem, f"{ENERGIA}_p")
    QgsProject.instance().addMapLayer(ref, False)
    r = Revisor(tempfile.mkdtemp())
    x = r.definir(ref.id(), area=area)
    if "erro" in x:
        raise ValueError(x["erro"])
    crs, V = r.est["crs"], {}
    grau = QgsCoordinateReferenceSystem("EPSG:4674")
    fidk = {(x["cam"], x["fid"]): k for k, x in r.f.items()}
    for cam in r.est["camadas"]:
        for f in _abre(origem, cam).getFeatures():
            k = fidk.get((cam, f.id()))
            if k:
                V[k] = dict(cam=cam, pts=[list(p) for p in r.f[k]["pts"]], mexida=False, at={c_.name(): None if f[c_.name()] == NULL else f[c_.name()] for c_ in f.fields() if c_.name() != "fid"})
    usados, gab, n0 = set(), [], 0
    ocup = [x["g"] for x in r.f.values()]

    def novo(cam, pts, tipo, at=None, **v):
        nonlocal n0
        n0 += 1
        u = str(uuid.uuid4())
        if at is None:
            at = {}
            for a in r._atributos(cam):
                d = a.get("valores") or {}
                at[a["nome"]] = tipo if a["nome"] == "tipo" else dict(situacao_fisica=3, visivel=1, sobreposto_transportes=1).get(a["nome"]) if a["nome"] in ("situacao_fisica", "visivel", "sobreposto_transportes") else next((int(z) for z in d if z not in ("9999",)), None) if d else None
        b = dict({c_.name(): None for c_ in _abre(origem, cam).fields() if c_.name() != "fid"}, **at)
        b["id"] = u
        if "geocodigo" in b:
            b["geocodigo"] = u
        V[f"N{n0}"] = dict(cam=cam, pts=pts, at=b, mexida=True, **v)
        return f"N{n0}"

    def nota(cod, geom, ks, antes, depois, campo=None):
        gab.append(dict(cod=cod, erro=TIPOS[cod][0], visual=TIPOS[cod][1], campo=campo, geom=[list(q) for q in geom], chaves=list(ks), antes=str(antes), depois=str(depois)))
        usados.update(ks)

    def uma(cond):
        l = [k for k in sorted(V) if k in r.f and k not in usados and cond(V[k], r.f[k])]
        return R.choice(l) if l else None

    def centro(k):
        return list(meio(V[k]["cam"][-1], V[k]["pts"]))

    def eh(classe, forma, *tipos):
        return lambda x, f: f["classe"] == classe and f["forma"] in forma and (not tipos or (f["at"].get("tipo") or 0) in tipos or (f["at"].get("tipo") or 0) // 100 in tipos)

    def vago(folga, dentro=None, eixo=12, lado=0):
        """Lugar sorteado sem feição do banco, fora da água, da via e das edificações."""
        u, ar = r._edificada(), r._area()
        r._predios()
        b = (u.intersection(ar) if dentro and not u.isEmpty() else ar).boundingBox()
        for _ in range(4000):
            q = [R.uniform(b.xMinimum(), b.xMaximum()), R.uniform(b.yMinimum(), b.yMaximum())]
            g = ponto(q)
            if r._dentro(q) and r._borda(q) > 60 and dentro in (None, r._na_edificada(g)) and all(g.distance(o) > folga for o in ocup) and r._hidro().distance(g) > 5 + lado and all(z.distance(g) > eixo + lado for _, z in r._eixos()) and not any(e.distance(g) < lado for e in r._edif):
                return q

    def poe(k, pts):
        V[k].update(pts=pts, mexida=True)

    def caixa(c, l, w):
        an = R.uniform(0, math.pi / 2)
        p = [[c[0] + a * math.cos(an) - b * math.sin(an), c[1] + a * math.sin(an) + b * math.cos(an)] for a, b in ((-l / 2, -w / 2), (l / 2, -w / 2), (l / 2, w / 2), (-l / 2, w / 2))]
        return r._reto(p, r._camada(r.est["camadas"][f"{OCUPACAO}_a"]).crs())

    def tira(k, cod, antes=None):
        nota(cod, [centro(k)], [k], antes or r._nt(k), "apagada")
        V.pop(k)

    def poe_nova(cod, cam, pts, tipo, depois):
        k = novo(cam, pts, tipo)
        ocup.append(geom(cam[-1], pts))
        nota(cod, [list(meio(cam[-1], pts))], [k], "nada", depois)
        return k

    campo, solar, torre = eh(OCUPACAO, "a", 2), eh(ENERGIA, "pa", 406), eh(ENERGIA, "p", 1401)
    quatro = lambda x, f: f["forma"] == "a" and len(f["pts"]) == 4 and (campo(x, f) or solar(x, f))  # noqa: E731

    def um(cod):
        if cod in ("V01", "V02", "V03", "V04", "V05"):
            interna = lambda x, f: torre(x, f) and r._borda(f["pts"][0]) > 60 and not any(y["classe"] == ENERGIA and y["forma"] == "a" and y["g"].distance(f["g"]) < 60 for y in r.f.values()) and any(  # noqa: E731
                y["forma"] == "l" and y["classe"] == ENERGIA and any(math.dist(f["pts"][0], q) < .1 for q in y["pts"]) for y in r.f.values())
            k = uma(dict(V01=campo, V02=solar, V03=interna, V04=eh(MINERAL, "ap"), V05=eh(INFRA, "p", 12, 13, 19))[cod])
            if k:
                tira(k, cod)
        elif cod == "V06":
            q = vago(60, lado=30)
            if q:
                poe_nova(cod, f"{OCUPACAO}_a", caixa(q, R.uniform(35, 60), R.uniform(24, 34)), 201, "campo de futebol onde não há")
        elif cod == "V07":
            l = [f for f in r.f.values() if f["classe"] == ENERGIA and f["forma"] == "l" and f["at"].get("tipo") == 303]
            for _ in range(200) if l else ():
                f = R.choice(l)
                q = f["g"].interpolate(R.uniform(0, f["g"].length())).asPoint()
                q = [q.x(), q.y()]
                if r._dentro(q) and r._borda(q) > 60 and all(math.dist(q, y["pts"][0]) > 60 for y in r.f.values() if torre(None, y)):
                    return poe_nova(cod, f"{ENERGIA}_p", [q], 1401, "torre onde não há")
        elif cod == "V08":
            q = vago(80)
            if q:
                poe_nova(cod, f"{INFRA}_p", [q], 1201, "torre de comunicação onde não há")
        elif cod in ("V09", "V10", "V11", "R01"):
            k = uma(dict(V09=campo, V10=solar, V11=eh(INFRA, "p", 1201), R01=torre)[cod])
            for _ in range(200) if k else ():
                d, an = R.uniform(*dict(V11=(15, 25), R01=(4, 12)).get(cod, (22, 30))), R.uniform(0, 2 * math.pi)
                p = [[x + d * math.cos(an), y + d * math.sin(an)] for x, y in V[k]["pts"]]
                g = geom(V[k]["cam"][-1], p)
                linhas = [y["g"] for y in r.f.values() if y["classe"] == ENERGIA and y["forma"] == "l"]
                if r._dentro(meio(V[k]["cam"][-1], p)) and (cod == "R01" and min(z.distance(g) for z in linhas) > 2 or cod != "R01" and all(g.distance(y["g"]) > 2 for o, y in r.f.items() if o != k) and all(z.distance(g) > 1 for _, z in r._eixos())):
                    poe(k, p)
                    return nota(cod, [list(meio(V[k]["cam"][-1], p))], [k], "no lugar", f"{d:.0f} m para o lado")
        elif cod == "V12":
            k = uma(lambda x, f: campo(x, f) or solar(x, f) or f["at"].get("tipo") in (1801, 1802, 1201, 1942, 4))
            if k:
                a = V[k]["at"]["tipo"]
                n = R.choice([207, 206]) if a // 100 == 2 else {406: 409, 1801: 1802, 1802: 1801, 1201: 1301, 4: 6}.get(a, 1938)
                nota(cod, [centro(k)], [k], f"tipo = {a} {r._nt(k)}", f"tipo = {n}", "tipo")
                V[k]["at"]["tipo"] = n
        elif cod in ("V13", "A04"):
            k = uma(lambda x, f: f["at"].get("nome"))
            if k:
                a = V[k]["at"]["nome"]
                V[k]["at"]["nome"] = "Santa Luzia" if cod == "V13" else a[0].lower() + a[1:]
                nota(cod, [centro(k)], [k], f"nome = {a}", f"nome = {V[k]['at']['nome']}", "nome")
        elif cod == "G01":
            q = r._area().centroid().asPoint()
            nota(cod, [[q.x(), q.y()]], [novo(f"{ENERGIA}_p", None, 1401)], "nada", "linha na tabela sem geometria")
        elif cod in ("G02", "G04", "R08", "R09"):
            k = uma(quatro)
            if not k:
                return
            p = [list(q) for q in V[k]["pts"]]
            if cod == "G02":
                p[1], p[2] = p[2], p[1]
                poe(k, p)
                nota(cod, [p[1]], [k], "contorno em ordem", "dois cantos trocados")
            elif cod == "G04":
                i, d = R.randrange(4), R.uniform(2, 4)
                a, c = p[i - 1], p[i]
                m = math.dist(a, c)
                p[i] = [c[0] + d * (c[0] - a[0]) / m, c[1] + d * (c[1] - a[1]) / m]
                poe(k, p)
                nota(cod, [p[i]], [k], "canto reto", f"canto puxado {d:.1f} m")
            else:
                f = 0 if cod == "R08" else R.uniform(.4, .7)
                d = [(p[1][0] - p[0][0]) * f, (p[1][1] - p[0][1]) * f]
                nota(cod, [centro(k)], [k, novo(V[k]["cam"], [[x + d[0], y + d[1]] for x, y in p], None, V[k]["at"])], "um polígono", "dois iguais" if not f else "outro por cima, em parte")
        elif cod in ("G03", "R10"):
            k = uma(lambda x, f: f["forma"] == "p" and (cod == "R10" or torre(x, f)))
            if k:
                q, d, an = V[k]["pts"][0], R.uniform(.2, .8) if cod == "R10" else R.uniform(25, 40), R.uniform(0, 6.28)
                w = [q[0] + d * math.cos(an), q[1] + d * math.sin(an)]
                if cod == "R10":
                    nota(cod, [q], [k, novo(V[k]["cam"], [w], None, V[k]["at"])], "um ponto", f"outro a {d:.1f} m")
                else:
                    poe(k, [q, w])
                    nota(cod, [q], [k], "uma parte", "duas partes")
        elif cod == "G05":
            k = uma(torre)
            o = uma(lambda x, f: torre(x, f) and x is not V[k]) if k else None
            if o:
                V[o]["at"]["id"] = V[k]["at"]["id"]
                nota(cod, [V[o]["pts"][0]], [o, k], "id próprio", "id de outra")
        elif cod in ("G06", "G07", "R12"):
            k = uma(lambda x, f: f["forma"] == "l" and f["classe"] == ENERGIA and len(f["pts"]) > 3 and (cod != "R12" or any(r._borda(f["pts"][i]) < 1 and math.dist(f["pts"][i], f["pts"][i + (1 if not i else -1)]) > 40 for i in (0, -1)))) if cod != "G06" else uma(quatro)
            if not k:
                return
            p = [list(q) for q in V[k]["pts"]]
            if cod == "G06":
                p = p[:2] + [list(p[1])] + p[2:]
                q = p[1]
                nota(cod, [q], [k], "um vértice", "dois no mesmo lugar")
            elif cod == "G07":
                i = R.randrange(1, len(p) - 2)
                p[i], p[i + 1] = p[i + 1], p[i]
                nota(cod, [p[i]], [k], "vértices em ordem", "dois trocados")
            else:
                i = 0 if r._borda(p[0]) < 1 and math.dist(p[0], p[1]) > 40 else -1
                v, d = p[1 if not i else -2], R.uniform(8, 20)
                m = math.dist(p[i], v)
                p[i] = [p[i][0] + d * (v[0] - p[i][0]) / m, p[i][1] + d * (v[1] - p[i][1]) / m]
                nota(cod, [p[i]], [k], "até a moldura", f"para {d:.0f} m antes, no rumo da linha")
            poe(k, p)
        elif cod in ("M01", "M03", "R03"):
            q = vago(60, dentro=None if cod == "R03" else False, lado=15)
            if q:
                w = R.uniform(14, 20)
                if cod == "M01":
                    poe_nova(cod, f"{OCUPACAO}_a", caixa(q, w * 1.4, w), 206, f"quadra de {w * w * 1.4:.0f} m²")
                elif cod == "M03":
                    poe_nova(cod, f"{OCUPACAO}_a", caixa(q, w * 2, w), 501, "piscina")
                else:
                    poe_nova(cod, f"{ENERGIA}_a", caixa(q, 120, 80), 405, "central eólica")
        elif cod in ("M02", "R11"):
            q = vago(60, eixo=5 if cod == "M02" else 90)
            if q:
                an, d = R.uniform(0, 6.28), R.uniform(12, 18) if cod == "M02" else 40
                poe_nova(cod, f"{ANTROPICO}_l", [[q[0] - d * math.cos(an), q[1] - d * math.sin(an)], [q[0] + d * math.cos(an), q[1] + d * math.sin(an)]], 27, f"aterro de {2 * d:.0f} m")
        elif cod == "M04":
            q = vago(40, True)
            if q:
                poe_nova(cod, f"{OCUPACAO}_p", [q], 206, "quadra em ponto, sem nome")
        elif cod == "R02":
            k = uma(eh(ENERGIA, "p", 1801, 1802))
            if k:
                donos = [j for j, f in r.f.items() if f["classe"] == ENERGIA and f["forma"] == "a" and f["g"].contains(r.f[k]["g"])]
                nota(cod, [centro(k)], [k] + donos, "ponto dentro do polígono", "sem o ponto")
                V.pop(k)
        elif cod == "R04":
            if not r._hidro().isEmpty():
                q = r._hidro().pointOnSurface().asPoint()
                if r._dentro((q.x(), q.y())):
                    poe_nova(cod, f"{INFRA}_p", [[q.x(), q.y()]], 1301, "antena na água")
        elif cod == "R05":
            q = vago(60, False)
            if q:
                poe_nova(cod, f"{INFRA}_l", [[q[0] - 70, q[1]], [q[0] + 70, q[1] + 20]], 701, "quebra-mar em terra")
        elif cod in ("R06", "R07"):
            r._predios()
            l = [(g.interpolate(g.length() / 2)) for letra, g in r._eixos() if letra == "R" and g.length() > 60] if cod == "R06" else [e.centroid() for e in r._edif if 300 < e.area() < 3000 and all(z.distance(e) > 25 for _, z in r._eixos())]
            l = [q.asPoint() for q in l if r._dentro((q.asPoint().x(), q.asPoint().y())) and r._borda((q.asPoint().x(), q.asPoint().y())) > 60 and all(q.distance(o) > 60 for o in ocup)]
            if l:
                q = R.choice(l)
                poe_nova(cod, f"{OCUPACAO}_a", caixa((q.x(), q.y()), 34, 24), 206, "quadra em cima da via" if cod == "R06" else "quadra em cima do prédio")
        else:
            k = uma(campo if cod == "A05" else lambda x, f: True)
            if not k:
                return
            at = V[k]["at"]
            campo_, v = dict(A01=lambda: ("situacao_fisica", 9999), A02=lambda: ("situacao_fisica", None), A03=lambda: ("tipo", R.choice([333, 777, 5000])), A05=lambda: ("tipo", 298))[cod]()
            if campo_ not in at:
                return
            nota(cod, [centro(k)], [k], f"{campo_} = {at[campo_]}", f"{campo_} = {v}", campo_)
            at[campo_] = v

    ordem = [k for k, v in TIPOS.items() if so is None or k in so for _ in range(v[3])]
    R.shuffle(ordem)
    ordem.sort(key=lambda k: (k not in ("V13", "A04", "R02", "V04", "V11", "R12", "G07"), k not in ("V01", "V02", "V09", "V10", "G02", "G04", "G06", "R08", "R09", "A05")))  # os que têm poucas candidatas escolhem primeiro
    for cod in ordem:
        for _ in range(8):
            n = len(gab)
            um(cod)
            if len(gab) > n:
                break
    volta, fid = QgsCoordinateTransform(QgsCoordinateReferenceSystem(crs), grau, QgsProject.instance()), {}
    for cam in r.est["camadas"]:
        c = _abre(copia, cam)
        t, pr = QgsCoordinateTransform(QgsCoordinateReferenceSystem(crs), c.crs(), QgsProject.instance()), c.dataProvider()
        velhas = {fidk[cam, f.id()]: QgsGeometry(f.geometry()) for f in c.getFeatures() if (cam, f.id()) in fidk}
        pr.deleteFeatures([r.f[k]["fid"] for k in velhas])
        l, novas = sorted(k for k in V if V[k]["cam"] == cam), []
        R.shuffle(l)
        for k in l:
            f, x = QgsFeature(c.fields()), V[k]
            for n, v in x["at"].items():
                f.setAttribute(n, NULL if v is None else v)
            if k in velhas and not x["mexida"]:
                f.setGeometry(velhas[k])
            elif x["pts"]:
                if cam.endswith("_a"):
                    q = poligono([x["pts"]])
                elif cam.endswith("_l"):
                    q = linha(x["pts"])
                else:
                    q = QgsGeometry.fromMultiPointXY([QgsPointXY(*p) for p in x["pts"]])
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
        x["geom"] = [[p.x(), p.y()] for p in (volta.transform(QgsPointXY(*q)) for q in x["geom"])]
    with open(gabarito, "w", encoding="utf-8") as f:
        json.dump(dict(origem=os.path.basename(origem), semente=semente, area=list(area), crs=crs, erros=gab), f, ensure_ascii=False, indent=1)
    for i in set(QgsProject.instance().mapLayers()) - antes_abertas:
        QgsProject.instance().removeMapLayer(i)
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
        g = ponto(e["geom"][0])
        g.transform(ida)
        # acerto: código esperado e a mesma feição; em feição apagada, ou flag vista na imagem, o lugar (até 20 m do ponto, ou dentro do contorno)
        perto = 60 if e["cod"] in ("V04",) else 20
        lugar = e["cod"] in ("V01", "V02", "V03", "V04", "V05", "R02")
        ok = [f for f in flags if f["cods"] & TIPOS[e["cod"]][2] and (set(e["feicoes"]) & f["fs"] or (lugar or "V01" in f["cods"]) and f["g"].distance(g) <= perto) and (not e["campo"] or e["campo"] in f["desc"] or "V01" in f["cods"])]
        for f in ok:
            f["usada"] = True
        linhas.append(dict(n=e["n"], cod=e["cod"], erro=e["erro"], visual=e["visual"], feicoes=e["feicoes"], antes=e["antes"], depois=e["depois"], campo=e["campo"],
                           achado=bool(ok), flag=[f"{f['camada']} {f['fid']}: {f['desc']}" for f in ok][:2]))
    a = collections.Counter((x["visual"], x["achado"]) for x in linhas)
    return dict(erros=len(linhas), achados=sum(x["achado"] for x in linhas), por_regra=f"{a[(False, True)]} de {a[(False, True)] + a[(False, False)]}",
                por_imagem=f"{a[(True, True)]} de {a[(True, True)] + a[(True, False)]}", perdidos=[x for x in linhas if not x["achado"]],
                a_mais=[f"{f['camada']} {f['fid']} {'+'.join(sorted(f['cods']))}: {f['desc']}" for f in flags if not f["usada"]], total_flags=len(flags), linhas=linhas)
