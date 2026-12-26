# -*- coding: utf-8 -*-
"""Planta erros conhecidos numa CÓPIA de um banco de edificação e confere, depois, quais o revisor achou.

    from erros_de_teste import plantar, conferir
    plantar("bom.gpkg", "teste.gpkg", "gabarito.json", area=[xmin, ymin, xmax, ymax])   # sorteia; não abra o gabarito
    ... rodar o revisor em teste.gpkg e salvar as flags ...
    conferir("gabarito.json", "teste.gpkg")

A área edificada, as vias e a hidrografia precisam estar abertas no projeto. O sorteio embaralha a ordem das feições, para o fid não denunciar o que foi mexido.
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
from edificacao_rev import Revisor  # noqa: E402
from edificacao_rev.geometria import poligono, ponto  # noqa: E402

EP, EA, DP, DA = "constr_edificacao_p", "constr_edificacao_a", "constr_deposito_p", "constr_deposito_a"
# código: (o que é, só a imagem mostra?, códigos de flag que contam como acerto, quantos)
TIPOS = {
    "E01": ("Edificação apagada, fora da área edificada (ponto)", True, {"I01", "V01"}, 4),
    "E02": ("Edificação apagada, fora da área edificada (polígono)", True, {"I01", "V01"}, 1),
    "E03": ("Edificação inventada onde não há nada", True, {"I02", "I03", "V01"}, 3),
    "E04": ("Ponto deslocado de 12 a 18 m", True, {"I02", "I03", "V01"}, 3),
    "E05": ("Polígono deslocado de 15 a 25 m", True, {"I02", "I03", "I05", "V01"}, 1),
    "E06": ("Contorno bem maior que o telhado", True, {"I02", "I03", "I05", "V01"}, 1),
    "E07": ("Prédio de 625 m² ou mais marcado como ponto", True, {"I04", "V01"}, 1),
    "E08": ("Polígono menor que o mínimo", False, {"M01"}, 2),
    "E09": ("Canto fora de 90 graus", False, {"G04"}, 2),
    "E10": ("Contorno que se cruza", False, {"G02"}, 1),
    "E11": ("Vértice repetido no contorno", False, {"G06"}, 1),
    "E12": ("Polígono repetido", False, {"T01"}, 1),
    "E13": ("Polígonos sobrepostos em parte", False, {"T01"}, 1),
    "E14": ("Dois pontos no mesmo prédio", False, {"T02"}, 2),
    "E15": ("Ponto dentro do polígono do mesmo prédio", False, {"T02"}, 1),
    "E16": ("Edificação genérica dentro da área edificada", False, {"L01"}, 3),
    "E17": ("Edificação em cima da via", False, {"T03"}, 1),
    "E18": ("Edificação sem geometria", False, {"G01"}, 1),
    "E19": ("Uma feição com dois pontos", False, {"G03"}, 1),
    "E20": ("Campo id repetido", False, {"G05"}, 1),
    "E21": ("Edificação dentro de massa d'água", False, {"T04"}, 1),
    "E22": ("Edificação com nome apagada da área edificada", True, {"F01", "V01"}, 1),
    "A01": ("Atributo a preencher (9999)", False, {"A01"}, 2),
    "A02": ("Atributo obrigatório vazio", False, {"A01"}, 1),
    "A03": ("tipo fora do domínio", False, {"A01"}, 1),
    "A04": ("Nome em edificação sem tipo", False, {"A02"}, 1),
    "A05": ("Nome começando com minúscula", False, {"A02"}, 1),
    "A06": ("Tipo 'outros' sem observação", False, {"A02"}, 1),
    "A07": ("Situação física incomum, sem motivo", True, {"A03", "V01"}, 1),
    "A08": ("Tipo trocado em edificação identificada", True, {"F02", "F01", "F04", "V01"}, 1),
    "A09": ("Nome trocado em edificação identificada", True, {"F03", "V01"}, 1),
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
    ref = _abre(origem, EP)
    QgsProject.instance().addMapLayer(ref, False)
    r = Revisor(tempfile.mkdtemp())
    x = r.definir(ref.id(), area=area)
    if "erro" in x:
        raise ValueError(x["erro"])
    crs, m0, V = r.est["crs"], r.minimo("area_min_mm2"), {}
    grau = QgsCoordinateReferenceSystem("EPSG:4674")
    fidk = {(x["cam"], x["fid"]): k for k, x in r.f.items()}
    for cam in r.est["camadas"]:
        for f in _abre(origem, cam).getFeatures():
            k = fidk.get((cam, f.id()))
            if k:
                V[k] = dict(cam=cam, pts=[list(p) for p in r.f[k]["pts"]], mexida=False, dentro=r.f[k]["dentro"], at={c_.name(): None if f[c_.name()] == NULL else f[c_.name()] for c_ in f.fields() if c_.name() != "fid"})
    usados, gab, n0 = set(), [], 0
    ocup = [x["g"] for x in r.f.values()]

    def novo(cam, pts, at=None, **v):
        nonlocal n0
        n0 += 1
        u, molde = str(uuid.uuid4()), next((dict(x["at"]) for x in V.values() if x["cam"] == cam and not x["at"].get("tipo")), None) or {k_: None for k_ in next(x["at"] for x in V.values() if x["cam"] == cam)}
        b = dict(molde if at is None else at)
        if at is None:
            b.update(tipo=0, nome=None, situacao_fisica=3, material_construcao=0)
        b["id"] = u
        if "geocodigo" in b:
            b["geocodigo"] = u
        V[f"N{n0}"] = dict(cam=cam, pts=pts, at=b, mexida=True, dentro=False, **v)
        return f"N{n0}"

    def nota(cod, geom, ks, antes, depois, campo=None):
        gab.append(dict(cod=cod, erro=TIPOS[cod][0], visual=TIPOS[cod][1], campo=campo, geom=[list(q) for q in geom], chaves=list(ks), antes=str(antes), depois=str(depois)))
        usados.update(ks)

    def uma(cams, cond=lambda x: True):
        l = [k for k in sorted(V) if k in r.f and k not in usados and V[k]["cam"] in cams and cond(V[k])]
        return R.choice(l) if l else None

    def meio(p):
        q = poligono([p]).centroid().asPoint() if len(p) > 2 else QgsPointXY(*p[0])
        return [q.x(), q.y()]

    def vago(folga, dentro, eixo=12):
        """Lugar sorteado sem edificação do banco, fora da água e da via."""
        u, ar = r._edificada(), r._area()
        b = (u.intersection(ar) if dentro and not u.isEmpty() else ar).boundingBox()
        for _ in range(4000):
            q = [R.uniform(b.xMinimum(), b.xMaximum()), R.uniform(b.yMinimum(), b.yMaximum())]
            g = ponto(q)
            if r._dentro(q) and r._borda(q) > 40 and r._na_edificada(g) == dentro and all(g.distance(o) > folga for o in ocup) and not r._hidro().intersects(g.buffer(5, 4)) and all(z.distance(g) > eixo for _, z in r._eixos()):
                return q

    def poe(k, pts):
        V[k].update(pts=pts, mexida=True)

    def caixa(c, l, w):
        cam_crs = r._camada(r.est["camadas"][EA]).crs()
        return r._reto([[c[0] - l / 2, c[1] - w / 2], [c[0] + l / 2, c[1] - w / 2], [c[0] + l / 2, c[1] + w / 2], [c[0] - l / 2, c[1] + w / 2]], cam_crs)

    gen = lambda x: not x["at"].get("tipo") and not x["dentro"]  # noqa: E731

    def um(cod):
        if cod in ("E01", "E02", "E22"):
            k = uma(*{"E01": ((EP,), gen), "E02": ((EA, DA), lambda x: not x["dentro"]), "E22": ((EP, EA), lambda x: x["dentro"] and x["at"].get("nome"))}[cod])
            if k:
                nota(cod, [meio(V[k]["pts"])], [k], V[k]["at"].get("nome") or "edificação", "apagada")
                V.pop(k)
        elif cod in ("E03", "E16"):
            q = vago(60 if cod == "E03" else 15, cod == "E16")
            if q:
                k = novo(EP, [q])
                ocup.append(ponto(q))
                nota(cod, [q], [k], "nada", "ponto genérico")
        elif cod in ("E04", "E05"):
            k = uma((EP,), gen) if cod == "E04" else uma((EA, DA))
            if k:
                for _ in range(200):
                    d, an = R.uniform(12, 18) if cod == "E04" else R.uniform(15, 25), R.uniform(0, 2 * math.pi)
                    p = [[x + d * math.cos(an), y + d * math.sin(an)] for x, y in V[k]["pts"]]
                    g = poligono([p]) if len(p) > 2 else ponto(p[0])
                    if all(g.distance(r.f[o]["g"]) > (6 if cod == "E04" else 0) for o in r.f if o != k) and r._dentro(meio(p)) and r._na_edificada(g) == V[k]["dentro"] and all(z.distance(g) > 2 for _, z in r._eixos()):
                        poe(k, p)
                        nota(cod, [meio(p)], [k], "no telhado", f"{d:.0f} m para o lado")
                        return
        elif cod == "E06":
            k = uma((EA, DA))
            if k:
                c = meio(V[k]["pts"])
                p = [[c[0] + 1.7 * (x - c[0]), c[1] + 1.7 * (y - c[1])] for x, y in V[k]["pts"]]
                if all(poligono([p]).distance(r.f[o]["g"]) > 1 for o in r.f if o != k) and all(z.distance(poligono([p])) > 1 for _, z in r._eixos()):
                    poe(k, p)
                    nota(cod, [c], [k], "contorno no telhado", "1,7 vez maior")
        elif cod == "E07":
            k = uma((EA,), lambda x: poligono([x["pts"]]).area() > 1.4 * m0)
            if k:
                x = V.pop(k)
                c = meio(x["pts"])
                campos = next((y["at"] for y in V.values() if y["cam"] == EP), x["at"])
                n = novo(EP, [c], {a: x["at"].get(a) for a in campos})
                nota(cod, [c], [k, n], f"polígono de {poligono([x['pts']]).area():.0f} m²", "ponto")
        elif cod == "E08":
            k = uma((EP,), gen)
            if k:
                x = V.pop(k)
                a = R.uniform(12, 20)
                campos = next((y["at"] for y in V.values() if y["cam"] == EA), x["at"])
                n = novo(EA, caixa(x["pts"][0], a, a * .7), {b: x["at"].get(b) for b in campos})
                nota(cod, [x["pts"][0]], [k, n], "ponto", f"polígono de {a * a * .7:.0f} m²")
        elif cod in ("E09", "E10", "E11", "E12", "E13", "E15"):
            k = uma((EA, DA), lambda x: 4 <= len(x["pts"]) < 8)
            if not k:
                return
            p = [list(q) for q in V[k]["pts"]]
            if cod == "E09":
                i, d = R.randrange(len(p)), R.uniform(2, 4)
                ant, c = p[i - 1], p[i]
                L = math.dist(ant, c)
                p[i] = [c[0] + d * (c[0] - ant[0]) / L, c[1] + d * (c[1] - ant[1]) / L]
                poe(k, p)
                nota(cod, [p[i]], [k], "canto reto", f"canto puxado {d:.1f} m")
            elif cod == "E10":
                p[1], p[2] = p[2], p[1]
                poe(k, p)
                nota(cod, [r.f[k]["pts"][1]], [k], "contorno em ordem", "dois cantos trocados")
            elif cod == "E11":
                poe(k, p[:2] + [p[1]] + p[2:])
                nota(cod, [p[1]], [k], "um vértice", "dois no mesmo lugar")
            elif cod == "E15":
                n = novo(EP, [meio(p)])
                nota(cod, [meio(p)], [k, n], "um polígono", "polígono e ponto")
            else:
                f = 0 if cod == "E12" else R.uniform(.4, .7)
                d = [(p[1][0] - p[0][0]) * f, (p[1][1] - p[0][1]) * f]
                n = novo(V[k]["cam"], [[x + d[0], y + d[1]] for x, y in p], V[k]["at"])
                nota(cod, [meio(p)], [k, n], "um polígono", "dois iguais" if not f else "outro por cima, em parte")
        elif cod in ("E14", "E19"):
            k = uma((EP,), gen)
            if k:
                q, d, an = V[k]["pts"][0], R.uniform(1, 3) if cod == "E14" else R.uniform(25, 40), R.uniform(0, 6.28)
                w = [q[0] + d * math.cos(an), q[1] + d * math.sin(an)]
                if cod == "E14":
                    nota(cod, [q], [k, novo(EP, [w], V[k]["at"])], "um ponto", f"outro a {d:.1f} m")
                else:
                    poe(k, [q, w])
                    nota(cod, [q], [k], "uma parte", "duas partes")
        elif cod == "E17":
            l = [g for letra, g in r._eixos() if letra == "R" and g.length() > 60 and not r._na_edificada(g.interpolate(g.length() / 2))]
            if l:
                q = R.choice(l)
                q = q.interpolate(q.length() / 2).asPoint()
                if r._dentro((q.x(), q.y())):
                    k = novo(EA, caixa((q.x(), q.y()), 34, 24)) if any(x["cam"] == EA for x in V.values()) else novo(EP, [[q.x(), q.y()]])
                    nota(cod, [[q.x(), q.y()]], [k], "nada", "edificação no eixo da via")
        elif cod == "E18":
            k = novo(EP, None)
            q = r._area().centroid().asPoint()
            nota(cod, [[q.x(), q.y()]], [k], "nada", "linha na tabela sem geometria")
        elif cod == "E20":
            k = uma((EP,))
            o = uma((EP,), lambda x: x is not V.get(k)) if k else None
            if o:
                V[o]["at"]["id"] = V[k]["at"]["id"]
                nota(cod, [V[o]["pts"][0]], [o, k], "id próprio", "id de outra")
        elif cod == "E21":
            if not r._hidro().isEmpty():
                q = r._hidro().pointOnSurface().asPoint()
                if r._dentro((q.x(), q.y())):
                    nota(cod, [[q.x(), q.y()]], [novo(EP, [[q.x(), q.y()]])], "nada", "ponto na água")
        else:
            k = uma((EP, EA), gen if cod in ("A04", "A06", "A07") else (lambda x: x["at"].get("nome") and x["at"].get("tipo")) if cod in ("A05", "A08", "A09") else lambda x: True)
            if not k:
                return
            at, q = V[k]["at"], meio(V[k]["pts"])
            campo, v = dict(A01=lambda: (R.choice(["material_construcao", "situacao_fisica", "tipo"]), 9999), A02=lambda: (R.choice(["situacao_fisica", "material_construcao"]), None), A03=lambda: ("tipo", R.choice([333, 777, 5000])),
                            A04=lambda: ("nome", "Fazenda Boa Vista"), A05=lambda: ("nome", at["nome"][0].lower() + at["nome"][1:]), A06=lambda: ("tipo", 1098), A07=lambda: ("situacao_fisica", R.choice([1, 2])),
                            A08=lambda: ("tipo", R.choice([t for t in (518, 602, 2028, 3098, 1304) if t != at["tipo"]])), A09=lambda: ("nome", "Centro Comunitário Santa Luzia"))[cod]()
            nota(cod, [q], [k], f"{campo} = {at[campo]}", f"{campo} = {v}", campo)
            at[campo] = v
            if cod == "A08":
                at["material_construcao"] = 1

    ordem = [k for k, v in TIPOS.items() if so is None or k in so for _ in range(v[3])]
    R.shuffle(ordem)
    ordem.sort(key=lambda k: (k not in ("E22", "A05", "A08", "A09"), k not in ("E02", "E05", "E06", "E07", "E09", "E10", "E11", "E12", "E13", "E15")))  # os que têm poucas candidatas escolhem primeiro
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
        # acerto: código esperado e a mesma feição; em edificação apagada, ou flag sem feição, o lugar (até 15 m; escola e afins, 60 m)
        perto = 60 if e["cod"] in ("E22", "A08") else 15
        ok = [f for f in flags if f["cods"] & TIPOS[e["cod"]][2] and (set(e["feicoes"]) & f["fs"] or (e["cod"] in ("E01", "E02", "E22", "A08") or "V01" in f["cods"] or e["cod"] == "E18") and f["g"].distance(g) <= perto)
              and (not e["campo"] or e["campo"] in f["desc"] or e["cod"] in ("A08", "A07") or "V01" in f["cods"])]
        for f in ok:
            f["usada"] = True
        linhas.append(dict(n=e["n"], cod=e["cod"], erro=e["erro"], visual=e["visual"], feicoes=e["feicoes"], antes=e["antes"], depois=e["depois"], campo=e["campo"],
                           achado=bool(ok), flag=[f"{f['camada']} {f['fid']}: {f['desc']}" for f in ok][:2]))
    a = collections.Counter((x["visual"], x["achado"]) for x in linhas)
    return dict(erros=len(linhas), achados=sum(x["achado"] for x in linhas), por_regra=f"{a[(False, True)]} de {a[(False, True)] + a[(False, False)]}",
                por_imagem=f"{a[(True, True)]} de {a[(True, True)] + a[(True, False)]}", perdidos=[x for x in linhas if not x["achado"]],
                a_mais=[f"{f['camada']} {f['fid']} {'+'.join(sorted(f['cods']))}: {f['desc']}" for f in flags if not f["usada"]], total_flags=len(flags), linhas=linhas)
