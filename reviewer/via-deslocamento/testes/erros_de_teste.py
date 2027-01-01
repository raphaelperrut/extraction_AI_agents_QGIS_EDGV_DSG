# -*- coding: utf-8 -*-
"""Planta erros conhecidos numa CÓPIA de um banco e confere, depois, quais o revisor achou.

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
import shutil
import sys
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qgis.core import QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRectangle, QgsVectorLayer, NULL  # noqa: E402
from via_rev import checagens as C  # noqa: E402

CAMADA = "infra_via_deslocamento_l"
# código: (o que é, só a imagem ou a fonte mostram?, códigos de flag que contam como acerto)
VETOR = {
    "E01": ("Ponta desconectada, vão de 3 a 9 m", False, {"R05", "R07"}),
    "E02": ("Ponta desconectada, vão de 0,3 a 0,9 m (não se vê na tela)", False, {"R05", "R07"}),
    "E03": ("Via passa do cruzamento", False, {"R02"}),
    "E04": ("Ziguezague onde a via é reta", False, {"G05"}),
    "E05": ("Bico: vértice fora do lugar, ângulo agudo", False, {"G06", "G05", "G04"}),
    "E06": ("Via sem saída menor que 250 m (não devia ter sido extraída)", False, {"R09"}),
    "E07": ("Via repetida", False, {"R01"}),
    "E08": ("Cruzamento sem nó", False, {"R08"}),
    "E09": ("Via não dividida no cruzamento em T", False, {"R03"}),
    "E10": ("Via dividida sem motivo", False, {"R06"}),
    "E11": ("Via existente não extraída", True, {"F01", "V01"}),
    "E12": ("Grupo de vias não extraído", True, {"F01", "V01"}),
    "E13": ("Linha fora da via na imagem, 10 a 14 m", True, {"I01", "V01"}),
    "E14": ("Pista dupla com dois eixos", False, {"R10"}),
    "E15": ("Laço na linha", False, {"G04"}),
    "E16": ("Via não chega à moldura", False, {"R04"}),
    "E17": ("Vértice duplicado", False, {"G02"}),
    "E18": ("Via que não existe na imagem", True, {"V01", "F02"}),
}


def _so_num(x):
    return int(x) if str(x or "").isdigit() else 0


def _erra_letra(n, rnd):
    """Troca duas letras vizinhas diferentes, no meio de uma palavra."""
    pos = [i for i in range(1, len(n) - 2) if n[i].isalpha() and n[i + 1].isalpha() and n[i].islower() and n[i + 1].islower() and n[i] != n[i + 1] and n[i - 1].isalpha()]
    pos = [i for i in pos if i > n.find(" ")] or pos
    i = rnd.choice(pos)
    return n[:i] + n[i + 1] + n[i] + n[i + 2:]


# código: (o que é, só imagem/fonte?, campo, condição, novo valor)
ATRIB = {
    "A1": ("Rodovia sem sigla", False, "sigla", lambda a: a["tipo"] == 2 and a["sigla"], lambda a, r, n: None),
    "A2": ("Jurisdição federal em rua", False, "jurisdicao", lambda a: a["tipo"] == 5, lambda a, r, n: 1),
    "A3": ("Rua classificada como caminho carroçável", False, "tipo", lambda a: a["tipo"] == 5 and a["revestimento"] == 3, lambda a, r, n: 3),
    "A4": ("Revestimento errado, mas possível (asfalto como terra)", True, "revestimento", lambda a: a["tipo"] == 5 and a["revestimento"] == 3, lambda a, r, n: 1),
    "A5": ("Tráfego periódico em rua", False, "trafego", lambda a: a["tipo"] == 5, lambda a, r, n: 2),
    "A6": ("Número de faixas errado, mas possível", True, "nr_faixas", lambda a: a["tipo"] == 5 and a["canteiro_divisorio"] == 2 and a["nr_faixas"] in ("1", "2"), lambda a, r, n: "4"),
    "A7": ("Número de faixas por extenso", False, "nr_faixas", lambda a: a["tipo"] == 5, lambda a, r, n: "duas"),
    "A8": ("Canteiro divisório em via de uma pista", False, "canteiro_divisorio", lambda a: a["tipo"] == 5 and a["nr_pistas"] == "1", lambda a, r, n: 1),
    "A9": ("Nome abreviado", False, "nome", lambda a: re.match(r"(Rua|Avenida) ", a["nome"] or ""), lambda a, r, n: re.sub("^Avenida", "Av.", re.sub("^Rua", "R.", a["nome"]))),
    "A10": ("Nome de outra rua", True, "nome", lambda a: a["nome"], lambda a, r, n: r.choice([x for x in n if x != a["nome"]])),
    "A11": ("Nome com letras trocadas", True, "nome", lambda a: len(a["nome"] or "") > 12, lambda a, r, n: _erra_letra(a["nome"], r)),
    "A12": ("Nome apagado", True, "nome", lambda a: a["nome"], lambda a, r, n: None),
    "A13": ("Código fora do domínio", False, "revestimento", lambda a: True, lambda a, r, n: 8),
    "A14": ("Atributo a preencher (9999)", False, "situacao_fisica", lambda a: True, lambda a, r, n: 9999),
    "A15": ("Administração diferente do resto da rodovia", False, "administracao", lambda a: a["tipo"] == 2 and a["administracao"] == 7, lambda a, r, n: 1),
    "A16": ("Ponte onde não há ponte", True, "tipo_elemento_viario", lambda a: a["tipo"] == 5 and a["tipo_elemento_viario"] == 97, lambda a, r, n: 203),
    "A17": ("Situação física errada (em construção)", True, "situacao_fisica", lambda a: a["tipo"] == 5, lambda a, r, n: 4),
    "A18": ("Material de construção sem ponte", False, "material_construcao_elemento_viario", lambda a: a["tipo_elemento_viario"] == 97, lambda a, r, n: 2),
    "A19": ("Nome todo em maiúsculas", False, "nome", lambda a: a["nome"], lambda a, r, n: a["nome"].upper()),
    "A20": ("Número de pistas maior que o de faixas", False, "nr_pistas", lambda a: a["tipo"] == 5 and a["nr_faixas"] in ("1", "2"), lambda a, r, n: "3"),
}


def _abre(caminho, nome):
    c = QgsVectorLayer(f"{caminho}|layername={nome}", nome, "ogr")
    if not c.isValid():
        raise ValueError(f"{nome} não abriu em {caminho}")
    return c


def plantar(origem, copia, gabarito, area, semente=None, cada=1, so=None, escala=25000, rural=False):
    """Copia o banco e planta 'cada' erros de cada tipo, em vias sorteadas. Devolve só a contagem, para não estragar o teste."""
    if os.path.exists(copia) or os.path.abspath(origem) == os.path.abspath(copia):
        raise ValueError("A cópia já existe.")
    semente = int.from_bytes(os.urandom(4), "big") if semente is None else semente
    R = random.Random(semente)
    shutil.copyfile(origem, copia)
    c = _abre(copia, CAMADA)
    nomes = [f.name() for f in c.fields()]
    g = QgsGeometry.fromRect(QgsRectangle(*area))
    x = g.centroid().asPoint()
    crs = QgsCoordinateReferenceSystem(f"EPSG:{(31960 if x.y() < 0 else 31954) + int((x.x() + 180) // 6) + 1}")
    ida, volta = (QgsCoordinateTransform(a, b, QgsProject.instance()) for a, b in ((c.crs(), crs), (crs, c.crs())))
    m = _abre(copia, "aux_moldura_a")
    if not m.featureCount():
        f = QgsFeature(m.fields())
        q = QgsGeometry(g)
        q.convertToMultiType()
        f.setGeometry(q)
        m.dataProvider().addFeatures([f])
    b = g.densifyByDistance(0.0005)
    b.transform(ida)
    b = QgsGeometry(b.constGet().boundary())

    def borda(p):
        return b.distance(QgsGeometry.fromPointXY(QgsPointXY(*p)))
    V, prox = {}, 0
    for f in c.getFeatures():
        q = QgsGeometry(f.geometry())
        q.transform(ida)
        p = (q.asMultiPolyline() if q.isMultipart() else [q.asPolyline()])[0]
        V[prox] = dict(pts=[(k.x(), k.y()) for k in p], at={n: None if f[n] == NULL else f[n] for n in nomes if n != "fid"})
        prox += 1
    usados, gab, ruas = set(), [], sorted({v["at"]["nome"] for v in V.values() if v["at"]["nome"]})

    def novo(pts, at):
        nonlocal prox
        a = dict(at, id=str(uuid.uuid4()))
        if "geocodigo" in a:
            a["geocodigo"] = a["id"]
        V[prox] = dict(pts=list(pts), at=a)
        prox += 1
        return prox - 1

    def nota(cod, geom, vias, antes, depois, campo=None):
        d = VETOR[cod][:2] if cod in VETOR else ATRIB[cod][:2]
        gab.append(dict(cod=cod, erro=d[0], visual=d[1], campo=campo, geom=geom, chaves=[v for v in vias if v in V], nome=antes_nome[0], antes=antes, depois=depois))
        usados.update(vias)
    antes_nome = [None]

    def comp(v):
        return C.comprimento(V[v]["pts"])

    def reta(v):
        p = V[v]["pts"]
        return max(C.projeta(q, [p[0], p[-1]])[0] for q in p) < 2

    def alonga(v, no_fim, d):
        """Tira (d<0) ou acrescenta (d>0) d metros na ponta."""
        p = V[v]["pts"] if no_fim else V[v]["pts"][::-1]
        if d < 0:
            p = C.recorta(p, 0, C.comprimento(p) + d)
        else:
            q, a = C.ponto_em(p, C.comprimento(p))
            p = p + [(q[0] + d * math.cos(a), q[1] + d * math.sin(a))]
        V[v]["pts"] = p if no_fim else p[::-1]

    def sorteia(l):
        l = [x for x in l if not ({x[0] if isinstance(x, tuple) else x} & usados)]
        return R.choice(l) if l else None

    def funde(a, b_, n, M):
        """Junta duas vias no nó n."""
        pa = V[a]["pts"] if M.de[(a, 1)] == n else V[a]["pts"][::-1]
        pb = V[b_]["pts"] if M.de[(b_, 0)] == n else V[b_]["pts"][::-1]
        V[a]["pts"] = pa + pb[1:]
        usados.add(a)
        del V[b_]

    def retos(M, n):
        """Pares de vias que seguem em frente no nó."""
        l, out = [x for x in M.liga[n]], []
        for i, (a, la) in enumerate(l):
            for b_, lb in l[i + 1:]:
                if a != b_ and abs(180 - math.degrees(M.rumo(a, la) - M.rumo(b_, lb)) % 360) < 20:
                    out.append((a, b_))
        return out

    def livre(*l):
        return not (set(l) & usados)

    def um(cod):
        M = C.Malha(V)
        grau = {n: len(l) for n, l in enumerate(M.liga)}
        if cod in ("E01", "E02", "E03"):
            l = [(v, k) for (v, k), n in M.de.items() if grau[n] >= 3 and comp(v) > 50 and borda(M.nos[n]) > 40 and grau[M.outro(v, n)] >= 2
                 and livre(*[z for z, _ in M.liga[n]])]
            if cod == "E03":
                l = [(v, k) for v, k in l if grau[M.de[(v, k)]] == 3 and not any(v in p for p in retos(M, M.de[(v, k)]))]
            s = sorteia(l)
            if not s:
                return
            v, k = s
            p = M.nos[M.de[s]]
            d = {"E01": -R.uniform(3, 9), "E02": -R.uniform(.3, .9), "E03": R.uniform(4, 9)}[cod]
            antes_nome[0] = V[v]["at"]["nome"]
            alonga(v, k == 1, d)
            usados.update(z for z, _ in M.liga[M.de[s]])
            nota(cod, [p], [v], "ponta no cruzamento", f"ponta a {abs(d):.1f} m " + ("depois" if d > 0 else "antes") + " do cruzamento")
        elif cod in ("E04", "E05", "E13", "E15", "E17", "E10"):
            v = sorteia([v for v in V if comp(v) > 90 and (reta(v) or rural and cod == "E13" and comp(v) > 200) and borda(C.meio(V[v]["pts"])) > 30])
            if v is None:
                return
            p, L = V[v]["pts"], comp(v)
            antes_nome[0] = V[v]["at"]["nome"]

            def lado(s, d):
                q, a = C.ponto_em(p, s)
                return (q[0] - d * math.sin(a), q[1] + d * math.cos(a))

            def mete(s0, s1, meio):
                V[v]["pts"] = C.recorta(p, 0, s0) + meio + C.recorta(p, s1, L)
            s = R.uniform(.35, .55) * L
            if cod == "E04":
                n, h = R.randint(4, 6), R.uniform(3, 5)
                mete(s - 15, s + 15, [lado(s - 15 + 30 * (i + 1) / (n + 1), h * (-1) ** i) for i in range(n)])
                nota(cod, [lado(s, 0)], [v], "trecho reto", f"{n} quebras de {h:.1f} m para cada lado em 30 m")
            elif cod == "E05":
                h = R.uniform(9, 14) * R.choice((1, -1))
                mete(s - .5, s + .5, [lado(s, h)])
                nota(cod, [lado(s, h)], [v], "trecho reto", f"vértice a {abs(h):.0f} m da linha")
            elif cod == "E13":
                h = R.uniform(10, 14) * max(1, escala / 25000) * R.choice((1, -1))
                mete(18, L - 18, [lado(30 + (L - 60) * k / max(1, L // 40), h) for k in range(int(max(1, L // 40)) + 1)])
                nota(cod, [lado(s, h)], [v], "linha no meio da via", f"linha {abs(h):.0f} m ao lado da via")
            elif cod == "E15":
                mete(s - 1, s + 1, [lado(s + 6, 5), lado(s, 9), lado(s - 6, 5)])
                nota(cod, [lado(s, 3)], [v], "trecho reto", "laço de 9 m")
            elif cod == "E17":
                q = lado(s, 0)
                mete(s - 1, s + 1, [q, q])
                nota(cod, [q], [v], "vértice único", "dois vértices no mesmo ponto")
            else:
                q = lado(s, 0)
                w = novo([q] + C.recorta(p, s, L)[1:], V[v]["at"])
                V[v]["pts"] = C.recorta(p, 0, s)[:-1] + [q]
                nota(cod, [q], [v, w], "uma via só", "duas vias com os mesmos atributos")
        elif cod == "E06":
            l = [v for v in V if comp(v) > 80 and V[v]["at"]["tipo"] == 5 and borda(C.meio(V[v]["pts"])) > 120]
            R.shuffle(l)
            ix = C.Indice([(k, v["pts"]) for k, v in V.items()])
            for v in l:
                if v in usados:
                    continue
                p, L, s = V[v]["pts"], comp(v), R.uniform(.35, .65) * comp(v)
                q, a = C.ponto_em(p, s)
                for sinal in R.sample((1, -1), 2):
                    d = R.uniform(30, 90)
                    n = [(q[0] - sinal * d * f * math.sin(a), q[1] + sinal * d * f * math.cos(a)) for f in (0, .5, 1)]
                    if any(ix.perto(C.ponto_em(n, d * f)[0], 18, (v,)) for f in (.3, .5, .7, .9, 1)):
                        continue
                    antes_nome[0] = V[v]["at"]["nome"]
                    V[v]["pts"] = C.recorta(p, 0, s)[:-1] + [q]
                    usados.add(novo([q] + C.recorta(p, s, L)[1:], V[v]["at"]))
                    usados.add(v)
                    w = novo(n, dict(V[v]["at"], nome=None))
                    nota(cod, n, [w], "não havia via", f"via sem saída de {d:.0f} m")
                    return
        elif cod == "E07":
            v = sorteia([v for v in V if comp(v) > 50 and borda(C.meio(V[v]["pts"])) > 30])
            if v is not None:
                antes_nome[0] = V[v]["at"]["nome"]
                w = novo(V[v]["pts"], V[v]["at"])
                nota(cod, V[v]["pts"], [v, w], "uma via", "duas vias iguais, uma sobre a outra")
        elif cod in ("E08", "E09"):
            l = []
            for n in range(len(M.nos)):
                vs, r = [z for z, _ in M.liga[n]], retos(M, n)
                if borda(M.nos[n]) > 40 and livre(*vs) and len(set(vs)) == len(vs) == (4 if cod == "E08" else 3) and len(r) == (2 if cod == "E08" else 1) and len({z for x in r for z in x}) == 2 * len(r) \
                        and all(M.outro(a, n) != M.outro(b_, n) for a, b_ in r) and not any(C._obra(V[z]) for z in vs):
                    l.append((n, r, vs))
            if not l:
                return
            n, r, vs = R.choice(l)
            antes_nome[0] = " x ".join(sorted({str(V[z]["at"]["nome"]) for z in vs}))
            for a, b_ in r:
                funde(a, b_, n, M)
            nota(cod, [M.nos[n]], [a for a, _ in r], "vias divididas no nó do cruzamento", "vias passam direto, sem nó" if cod == "E08" else "a via principal passa direto, sem divisão")
            usados.update(vs)
        elif cod == "E11":
            v = sorteia([v for v in V if 60 < comp(v) < (2000 if rural else 300) and grau[M.de[(v, 0)]] >= 3 and grau[M.de[(v, 1)]] >= 3 and (rural or V[v]["at"]["tipo"] == 5)
                         and borda(C.meio(V[v]["pts"])) > 60 and livre(*[z for k in (0, 1) for z, _ in M.liga[M.de[(v, k)]]])])
            if v is not None:
                antes_nome[0] = V[v]["at"]["nome"]
                usados.update(z for k in (0, 1) for z, _ in M.liga[M.de[(v, k)]])
                pts, L = V[v]["pts"], comp(v)
                del V[v]
                nota(cod, pts, [], f"via de {L:.0f} m", "via ausente")
        elif cod == "E12":
            l = [n for n in range(len(M.nos)) if grau[n] == 4 and borda(M.nos[n]) > 90 and livre(*[z for z, _ in M.liga[n]])
                 and all(50 < comp(z) < 260 and grau[M.outro(z, n)] >= 3 for z, _ in M.liga[n])]
            if l:
                n = R.choice(l)
                vs = [z for z, _ in M.liga[n]]
                antes_nome[0] = " x ".join(sorted({str(V[z]["at"]["nome"]) for z in vs}))
                usados.update(z for v in vs for z, _ in M.liga[M.outro(v, n)])
                pts, L = [M.nos[n]], sum(comp(z) for z in vs)
                for z in vs:
                    del V[z]
                nota(cod, pts, [], f"4 vias, {L:.0f} m", "vias ausentes em volta do cruzamento")
        elif cod == "E18":
            a, b_ = (400, 1100) if rural else (150, 400)
            l = sorted(v for v in V if v not in usados and comp(v) > 60 and borda(C.meio(V[v]["pts"])) > 60)
            R.shuffle(l)
            for v in l[:60]:
                for w in l[:60]:
                    p, q = C.ponto_em(V[v]["pts"], comp(v) * .4)[0], C.ponto_em(V[w]["pts"], comp(w) * .6)[0]
                    if v == w or not a < math.dist(p, q) < b_:
                        continue
                    n = [(p[0] + (q[0] - p[0]) * k / 4, p[1] + (q[1] - p[1]) * k / 4) for k in range(5)]
                    ix = C.Indice([(k, z["pts"]) for k, z in V.items() if k not in (v, w)])
                    if any(ix.perto(C.ponto_em(n, math.dist(p, q) * k / 40)[0], 30) for k in range(1, 40)):
                        continue
                    for z, x in ((v, .4), (w, .6)):
                        g_, L = V[z]["pts"], comp(z)
                        m_ = C.ponto_em(g_, L * x)[0]
                        V[z]["pts"] = C.recorta(g_, 0, L * x)[:-1] + [m_]
                        usados.update((z, novo([m_] + C.recorta(g_, L * x, L)[1:], V[z]["at"])))
                    antes_nome[0] = None
                    k = novo(n, dict(V[v]["at"], nome=None, sigla=None))
                    nota(cod, n, [k], "não havia via", f"via inventada de {math.dist(p, q):.0f} m")
                    return
        elif cod == "E14":
            v = sorteia([v for v in V if V[v]["at"]["canteiro_divisorio"] == 1 and comp(v) > 80 and borda(C.meio(V[v]["pts"])) > 30])
            if v is not None:
                p, L, a = V[v]["pts"], comp(v), V[v]["at"]
                antes_nome[0] = a["nome"] or a["sigla"]
                eixos = []
                for h in (7, -7):
                    e = [p[0]]
                    for i in range(1, max(3, int(L // 15))):
                        s = 10 + (L - 20) * (i - 1) / (max(3, int(L // 15)) - 2)
                        q, r = C.ponto_em(p, s)
                        e.append((q[0] - h * math.sin(r), q[1] + h * math.cos(r)))
                    eixos.append(e + [p[-1]])
                at = dict(a, canteiro_divisorio=2, nr_pistas="1", nr_faixas=str(max(1, _so_num(a["nr_faixas"]) // 2)))
                V[v].update(pts=eixos[0], at=dict(at, id=a["id"]))
                w = novo(eixos[1], at)
                nota(cod, p, [v, w], "um eixo com canteiro", "dois eixos a 14 m, um por pista")
        elif cod == "E16":
            s = sorteia([(v, k) for (v, k), n in M.de.items() if grau[n] == 1 and borda(M.nos[n]) < .1 and comp(v) > 40])
            if s:
                p, d = M.nos[M.de[s]], R.uniform(3, 12)
                antes_nome[0] = V[s[0]]["at"]["nome"] or V[s[0]]["at"]["sigla"]
                alonga(s[0], s[1] == 1, -d)
                nota(cod, [p], [s[0]], "ponta na moldura", f"ponta recuada {d:.0f} m")
        else:
            _, _, campo, cond, val = ATRIB[cod]
            v = sorteia([v for v in V if cond(V[v]["at"]) and comp(v) > 25 and borda(C.meio(V[v]["pts"])) > 15])
            if v is not None:
                a = V[v]["at"]
                n = val(a, R, ruas)
                antes_nome[0] = a["nome"] or a["sigla"]
                nota(cod, [C.meio(V[v]["pts"])], [v], a[campo], n, campo)
                a[campo] = n
    ordem = [k for k in ("E12", "E14", "E08", "E09", "E11", "E03", "E01", "E02", "E16", "E06", "E07", "E18", "E04", "E05", "E13", "E15", "E17", "E10") + tuple(ATRIB) if not so or k in so]
    for cod in ordem:
        for _ in range(cada):
            um(cod)
    # regrava embaralhado
    pr = c.dataProvider()
    pr.deleteFeatures([f.id() for f in c.getFeatures()])
    fs, ordem_v = [], R.sample(sorted(V), len(V))
    for v in ordem_v:
        f = QgsFeature(c.fields())
        for n, x in V[v]["at"].items():
            f.setAttribute(n, NULL if x is None else x)
        q = QgsGeometry.fromPolylineXY([volta.transform(QgsPointXY(*p)) for p in V[v]["pts"]])
        q.convertToMultiType()
        f.setGeometry(q)
        fs.append(f)
    ok, postas = pr.addFeatures(fs)
    if not ok:
        raise RuntimeError("Falha ao gravar a cópia.")
    fid = {v: f.id() for v, f in zip(ordem_v, postas)}
    for n, x in enumerate(gab, 1):
        x.update(n=n, vias=[fid[k] for k in x.pop("chaves")])
        x["geom"] = [[p.x(), p.y()] for p in (volta.transform(QgsPointXY(*q)) for q in x["geom"])]
    with open(gabarito, "w", encoding="utf-8") as f:
        json.dump(dict(origem=os.path.basename(origem), semente=semente, area=list(area), crs=crs.authid(), erros=gab), f, ensure_ascii=False, indent=1)
    return dict(erros=len(gab), vias=len(fs), nao_couberam=[k for k in ordem if not any(x["cod"] == k for x in gab)])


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
            o = str(f["observacao"] or "")
            m = re.search(r"\] ([A-Z0-9+]+)(?: via ([\dA-Z, ]+))?", o)
            flags.append(dict(camada=f"aux_revisao_{s}", fid=f.id(), g=g, desc=str(f["descricao"]), cods=set((m.group(1) if m else "").split("+")),
                              vias={int(x) if x.isdigit() else x for x in (m.group(2) or "").replace(" ", "").split(",") if x} if m else set(), usada=False))
    ida = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4674"), crs, QgsProject.instance())
    from erros_de_transportes import TIPOS   # as demais camadas de transporte têm tabela própria
    linhas = []
    for e in G["erros"]:
        g = QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in e["geom"]]) if len(e["geom"]) > 1 else QgsGeometry.fromPointXY(QgsPointXY(*e["geom"][0]))
        g.transform(ida)
        if e["campo"]:
            ok = [f for f in flags if f["vias"] & set(e["vias"]) and re.search(rf"\b{e['campo']}\b", f["desc"])]
        else:
            # a linha deslocada (E13 e X12) está errada no trecho todo: a flag vale em qualquer ponto da mesma via
            ok = [f for f in flags if f["cods"] & (VETOR.get(e["cod"]) or TIPOS[e["cod"]])[2] and (f["g"].distance(g) <= 25 or e["cod"] in ("E13", "X12") and f["vias"] & set(e["vias"])) and (not e["vias"] or not f["vias"] or f["vias"] & set(e["vias"]))]
        for f in ok:
            f["usada"] = True
        linhas.append(dict(n=e["n"], cod=e["cod"], erro=e["erro"], visual=e["visual"], via=e["vias"], nome=e["nome"], antes=e["antes"], depois=e["depois"], campo=e["campo"],
                           achado=bool(ok), flag=[f"{f['camada']} {f['fid']}: {f['desc']}" for f in ok][:2]))
    a = collections.Counter((x["visual"], x["achado"]) for x in linhas)
    return dict(erros=len(linhas), achados=sum(x["achado"] for x in linhas), por_regra=f"{a[(False, True)]} de {a[(False, True)] + a[(False, False)]}",
                por_imagem_ou_fonte=f"{a[(True, True)]} de {a[(True, True)] + a[(True, False)]}", perdidos=[x for x in linhas if not x["achado"]],
                a_mais=[f"{f['camada']} {f['fid']} {'+'.join(sorted(f['cods']))}: {f['desc']}" for f in flags if not f["usada"]], total_flags=len(flags), linhas=linhas)
