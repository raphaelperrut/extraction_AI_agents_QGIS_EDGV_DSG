# -*- coding: utf-8 -*-
"""Planta erros conhecidos numa CÓPIA de um banco e confere, depois, quais o revisor achou.

    from erros_de_teste import plantar, conferir
    plantar("bom.gpkg", "teste.gpkg", "gabarito.json", area=[xmin, ymin, xmax, ymax], consulta="consulta_osm.json")   # sorteia; não abra o gabarito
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
from ferrovia_rev import atributos as A, checagens as C  # noqa: E402

CAMADA = "infra_ferrovia_l"
# código: (o que é, só a imagem ou a fonte mostram?, códigos de flag que contam como acerto)
VETOR = {
    "E01": ("Ponta desconectada, vão de 3 a 9 m", False, {"R05", "R07"}),
    "E02": ("Ponta desconectada, vão de 0,3 a 0,9 m (não se vê na tela)", False, {"R05", "R07"}),
    "E03": ("Linha passa do entroncamento", False, {"R02"}),
    "E04": ("Ziguezague onde a linha é reta", False, {"G05"}),
    "E05": ("Bico: vértice fora do lugar", False, {"G06", "G05", "G08"}),
    "E06": ("Ramal menor que 250 m (não devia ter sido extraído)", False, {"R09"}),
    "E07": ("Linha repetida", False, {"R01"}),
    "E08": ("Curva desenhada com quebra", False, {"G08"}),
    "E09": ("Linha não dividida no entroncamento", False, {"R03"}),
    "E10": ("Linha dividida sem motivo", False, {"R06"}),
    "E11": ("Ferrovia existente não extraída", True, {"F01", "R12", "V01"}),
    "E12": ("Ferrovia planejada, ainda não construída, no banco", True, {"F05", "F02", "V01"}),
    "E13": ("Linha fora dos trilhos, 8 a 12 m", True, {"I01", "V01"}),
    "E14": ("Desvio a menos de 50 m desenhado como linha separada", False, {"R10"}),
    "E15": ("Laço na linha", False, {"G04"}),
    "E16": ("Linha não chega à moldura", False, {"R04"}),
    "E17": ("Vértice duplicado", False, {"G02"}),
    "E18": ("Ferrovia que não existe", True, {"F02", "V01"}),
    "E19": ("Ramal sai em ângulo reto", False, {"R11"}),
    "E20": ("Id repetido", False, {"G07"}),
    "E21": ("Ponta de viaduto ou túnel fora do lugar, 25 a 60 m", True, {"F09", "I02", "V01"}),
}


def _erra_letra(n, rnd):
    """Troca duas letras vizinhas diferentes, no meio de uma palavra."""
    pos = [i for i in range(1, len(n) - 2) if n[i].isalpha() and n[i + 1].isalpha() and n[i].islower() and n[i + 1].islower() and n[i] != n[i + 1] and n[i - 1].isalpha()]
    pos = [i for i in pos if i > n.find(" ")] or pos
    i = rnd.choice(pos)
    return n[:i] + n[i + 1] + n[i] + n[i + 2:]


EMPRESAS = ["Rumo Malha Paulista S.A.", "Rumo Malha Sul S.A.", "Rumo Malha Oeste S.A.", "MRS Logística S.A.", "Ferrovia Centro-Atlântica S.A.", "Ferrovia Tereza Cristina S.A."]
trem, sem_obra = (lambda a: a["tipo"] == 7), (lambda a: a["tipo_elemento_viario"] == 97)
# código: (o que é, só imagem/fonte?, campo, condição, novo valor)
ATRIB = {
    "A1": ("Bitola errada, mas possível", True, "bitola", lambda a: a["bitola"] in (1, 3, 5), lambda a, r, n: {1: 3, 3: 1, 5: 1}[a["bitola"]]),
    "A2": ("Concessionária de outra malha", True, "concessionaria", lambda a: a["concessionaria"], lambda a, r, n: r.choice([x for x in EMPRESAS if x != a["concessionaria"]])),
    "A3": ("Concessionada sem o nome da empresa", False, "concessionaria", lambda a: a["administracao"] == 7, lambda a, r, n: None),
    "A4": ("Nome da empresa com letras trocadas", False, "concessionaria", lambda a: a["concessionaria"], lambda a, r, n: _erra_letra(a["concessionaria"], r)),
    "A5": ("Número de linhas errado, mas possível", True, "nr_linhas", lambda a: a["nr_linhas"] in (1, 2, 3), lambda a, r, n: {1: 3, 2: 1, 3: 1}[a["nr_linhas"]]),
    "A6": ("Eletrificada onde não há rede aérea", True, "eletrificada", lambda a: a["eletrificada"] == 2, lambda a, r, n: 1),
    "A7": ("Situação física errada (em construção)", True, "situacao_fisica", lambda a: a["situacao_fisica"] == 3, lambda a, r, n: 4),
    "A8": ("Nome de outra linha", True, "nome", lambda a: a["nome"], lambda a, r, n: r.choice([x for x in n + ["Linha Bauru-Corumbá", "Ramal de Paranaguá", "Linha Lages-Roca Sales"] if A.parecido(x, a["nome"]) < .75])),
    "A9": ("Nome apagado", True, "nome", lambda a: a["nome"], lambda a, r, n: None),
    "A10": ("Nome com letras trocadas", True, "nome", lambda a: len(a["nome"] or "") > 8, lambda a, r, n: _erra_letra(a["nome"], r)),
    "A11": ("Nome todo em maiúsculas", False, "nome", lambda a: a["nome"], lambda a, r, n: a["nome"].upper()),
    "A12": ("Código fora do domínio", False, "bitola", trem, lambda a, r, n: 9),
    "A13": ("Atributo a preencher (9999)", False, "eletrificada", trem, lambda a, r, n: 9999),
    "A14": ("Ponte ou viaduto não informado", True, "tipo_elemento_viario", lambda a: not sem_obra(a), lambda a, r, n: 97),
    "A15": ("Ponte onde não há ponte", True, "tipo_elemento_viario", sem_obra, lambda a, r, n: 203),
    "A16": ("Jurisdição municipal em linha federal", False, "jurisdicao", lambda a: a["jurisdicao"] == 1, lambda a, r, n: 3),
    "A17": ("Administração não concessionada, com empresa preenchida", False, "administracao", lambda a: a["administracao"] == 7, lambda a, r, n: 1),
    "A18": ("Material de construção sem ponte", False, "material_construcao_elemento_viario", sem_obra, lambda a, r, n: 3),
    "A19": ("Trem classificado como metrô", False, "tipo", trem, lambda a, r, n: 8),
    "A20": ("Trilho em arruamento", False, "em_arruamento", trem, lambda a, r, n: 1),
    "A21": ("Linha abandonada dada como construída", True, "situacao_fisica", lambda a: a["situacao_fisica"] == 1, lambda a, r, n: 3),
    "A23": ("Viaduto trocado por túnel, ou túnel por viaduto", True, "tipo_elemento_viario", lambda a: a["tipo_elemento_viario"] in (101, 302), lambda a, r, n: {101: 302, 302: 101}[a["tipo_elemento_viario"]]),
    "A24": ("Viaduto sobre via ou vale classificado como ponte", True, "tipo_elemento_viario", lambda a: a["tipo_elemento_viario"] == 302, lambda a, r, n: 203),
    "A25": ("Nome de outro viaduto", True, "nome_elemento_viario", lambda a: a["nome_elemento_viario"], lambda a, r, n: r.choice([x for x in ("Viaduto Pesseguinho", "Viaduto Mula Preta", "Viaduto 13", "Viaduto 11") if x != a["nome_elemento_viario"]])),
    "A26": ("Nome do viaduto apagado", True, "nome_elemento_viario", lambda a: a["nome_elemento_viario"], lambda a, r, n: None),
    "A27": ("Viaduto de concreto dado como de metal", True, "material_construcao_elemento_viario", lambda a: a["tipo_elemento_viario"] == 302 and a["material_construcao_elemento_viario"] == 2, lambda a, r, n: 3),
    "A28": ("Viaduto na superfície", False, "posicao_relativa", lambda a: a["tipo_elemento_viario"] == 302, lambda a, r, n: 2),
    "A29": ("Túnel elevado", False, "posicao_relativa", lambda a: a["tipo_elemento_viario"] == 101, lambda a, r, n: 3),
    "A22": ("Subterrânea sem túnel", False, "posicao_relativa", lambda a: sem_obra(a) and a["posicao_relativa"] == 2, lambda a, r, n: 6),
}
# a coerência com outro campo pode ser apontada no outro campo
JUNTO = {"A17": "concessionaria|administracao", "A19": "tipo|eletrificada", "A14": "tipo_elemento_viario|material_construcao_elemento_viario|posicao_relativa",
         "A4": "concessionaria", "A18": "material_construcao_elemento_viario"}


def _abre(caminho, nome):
    c = QgsVectorLayer(f"{caminho}|layername={nome}", nome, "ogr")
    if not c.isValid():
        raise ValueError(f"{nome} não abriu em {caminho}")
    return c


def plantar(origem, copia, gabarito, area, semente=None, so=None, consulta=None, por_linha=2):
    """Copia o banco e planta um erro de cada tipo de so (ou de todos), em linhas sorteadas; devolve só a contagem, para não estragar o teste.

    Cada linha recebe no máximo um erro de vetor e por_linha erros de atributo, em campos diferentes. consulta: consulta_osm.json da área, de onde sai a
    ferrovia planejada (E12)."""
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
    g_m = QgsGeometry(b)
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
    usados, campos, gab, ruas = set(), collections.defaultdict(set), [], sorted({v["at"]["nome"] for v in V.values() if v["at"]["nome"]})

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
        if campo:
            for v in vias:
                campos[v].add(campo)
        gab.append(dict(cod=cod, erro=d[0], visual=d[1], campo=campo, geom=geom, chaves=[v for v in vias if v in V], nome=antes_nome[0], antes=antes, depois=depois))
        if not campo:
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
        ix = C.Indice([(k, v["pts"]) for k, v in V.items()])
        if cod in ("E01", "E02", "E03"):
            # o ramal que se desliga; nunca a linha que segue em frente
            l = [(v, k) for (v, k), n in M.de.items() if grau[n] == 3 and comp(v) > 60 and borda(M.nos[n]) > 40 and livre(*[z for z, _ in M.liga[n]])
                 and any(v not in p for p in retos(M, n))]
            s = sorteia(l)
            if not s:
                return
            v, k = s
            p = M.nos[M.de[s]]
            d = {"E01": -R.uniform(3, 9), "E02": -R.uniform(.3, .9), "E03": R.uniform(4, 9)}[cod]
            antes_nome[0] = V[v]["at"]["nome"]
            if cod == "E03":  # sai pelo outro lado da linha, sem ficar por cima dela
                q, a = C.ponto_em(V[v]["pts"], comp(v) if k else 0)
                a += (0 if k else math.pi) + math.radians(35)
                fim = (q[0] + d * math.cos(a), q[1] + d * math.sin(a))
                V[v]["pts"] = V[v]["pts"] + [fim] if k else [fim] + V[v]["pts"]
            else:
                alonga(v, k == 1, d)
            usados.update(z for z, _ in M.liga[M.de[s]])
            nota(cod, [p], [v], "ponta no entroncamento", f"ponta a {abs(d):.1f} m " + ("depois" if d > 0 else "antes") + " do entroncamento")
        elif cod in ("E04", "E05", "E08", "E13", "E15", "E17", "E10"):
            v = sorteia([v for v in V if comp(v) > (200 if cod == "E13" else 90) and borda(C.meio(V[v]["pts"])) > 30 and not C._obra(V[v])])
            if v is None:
                return
            p, L = V[v]["pts"], comp(v)
            antes_nome[0] = V[v]["at"]["nome"]

            def lado(s, d):
                q, a = C.ponto_em(p, s)
                return (q[0] - d * math.sin(a), q[1] + d * math.cos(a))

            def mete(s0, s1, meio):
                V[v]["pts"] = C.recorta(p, 0, s0) + meio + C.recorta(p, s1, L)
            s = R.uniform(.35, .6) * L
            if cod == "E04":
                n, h = R.randint(4, 6), R.uniform(1.5, 4)
                mete(s - 20, s + 20, [lado(s - 20 + 40 * (i + 1) / (n + 1), h * (-1) ** i) for i in range(n)])
                nota(cod, [lado(s, 0)], [v], "linha lisa", f"{n} quebras de {h:.1f} m para cada lado em 40 m")
            elif cod == "E05":
                h = R.uniform(6, 14) * R.choice((1, -1))
                mete(s - 1, s + 1, [lado(s, h)])
                nota(cod, [lado(s, h)], [v], "linha lisa", f"vértice a {abs(h):.0f} m da linha")
            elif cod == "E08":
                h = R.uniform(5, 9) * R.choice((1, -1))
                mete(s - 40, s + 40, [lado(s, h)])
                nota(cod, [lado(s, h)], [v], "linha lisa", f"um vértice a {abs(h):.0f} m no lugar da curva, em 80 m")
            elif cod == "E13":
                h = R.uniform(8, 12) * R.choice((1, -1))
                s0, s1 = max(20, s - 150), min(L - 20, s + 150)
                n = max(8, int((s1 - s0) / 10))
                mete(s0, s1, [lado(s0 + (s1 - s0) * i / n, h * min(1, min(i, n - i) * (s1 - s0) / n / 60) ** 2) for i in range(1, n)])
                nota(cod, [lado((s0 + s1) / 2, h)], [v], "linha sobre os trilhos", f"linha {abs(h):.0f} m ao lado dos trilhos por cerca de {s1 - s0 - 80:.0f} m")
            elif cod == "E15":
                mete(s - 1, s + 1, [lado(s + 6, 5), lado(s, 9), lado(s - 6, 5)])
                nota(cod, [lado(s, 3)], [v], "linha lisa", "laço de 9 m")
            elif cod == "E17":
                q = lado(s, 0)
                mete(s - 1, s + 1, [q, q])
                nota(cod, [q], [v], "vértice único", "dois vértices no mesmo ponto")
            else:
                q = lado(s, 0)
                w = novo([q] + C.recorta(p, s, L)[1:], V[v]["at"])
                V[v]["pts"] = C.recorta(p, 0, s)[:-1] + [q]
                nota(cod, [q], [v, w], "uma linha só", "duas linhas com os mesmos atributos")
        elif cod in ("E06", "E14", "E18", "E19"):
            l = [v for v in V if comp(v) > (200 if cod == "E14" else 80) and borda(C.meio(V[v]["pts"])) > 60 and not C._obra(V[v]) and v not in usados]
            R.shuffle(l)
            for v in l:
                p, L, s = V[v]["pts"], comp(v), R.uniform(.3, .6) * comp(v)
                q, a = C.ponto_em(p, s)
                for sinal in R.sample((1, -1), 2):
                    def lado(x, d):
                        z, b = C.ponto_em(p, x)
                        return (z[0] - sinal * d * math.sin(b), z[1] + sinal * d * math.cos(b))
                    if cod == "E14":
                        e, s0, s1 = R.uniform(5, 20), .15 * L, .85 * L
                        k = max(8, int((s1 - s0) / 10))
                        n = [C.ponto_em(p, s0)[0]] + [lado(s0 + (s1 - s0) * i / k, e * min(1, min(i, k - i) * (s1 - s0) / k / (8 * e))) for i in range(1, k)] + [C.ponto_em(p, s1)[0]]
                        livres = [n[len(n) // 2]]
                    else:
                        d = {"E06": R.uniform(70, 220), "E18": R.uniform(320, 500), "E19": R.uniform(280, 350)}[cod]
                        fecha = math.radians(90 if cod == "E19" else 35)
                        n = [q]
                        for i in range(1, int(d / 10) + 1):  # curva que se afasta da linha
                            b = a + sinal * (fecha if cod == "E19" else min(fecha, .12 + fecha * i * 10 / 120))
                            n.append((n[-1][0] + 10 * math.cos(b), n[-1][1] + 10 * math.sin(b)))
                        livres = n[8:]
                    if any(borda(z) < 25 for z in n[1:]) or not all(g_m.contains(QgsGeometry.fromPointXY(QgsPointXY(*z))) for z in n) or any(ix.perto(z, 4 if cod == "E14" else 25, (v,)) for z in livres) :
                        continue
                    antes_nome[0] = V[v]["at"]["nome"]
                    at = dict(V[v]["at"])
                    cortes = [s] if cod != "E14" else [s0, s1]
                    nos = [C.ponto_em(p, x)[0] for x in cortes]
                    pedacos, ant = [], 0.0
                    for i, x in enumerate(cortes + [L]):
                        z = C.recorta(p, ant, x)
                        z[0] = nos[i - 1] if i else p[0]
                        z[-1] = nos[i] if i < len(cortes) else p[-1]
                        pedacos.append(z)
                        ant = x
                    V[v]["pts"] = pedacos[0]
                    for z in pedacos[1:]:
                        usados.add(novo(z, V[v]["at"]))
                    usados.add(v)
                    w = novo(n, dict(at, nr_linhas=1) if cod == "E14" else dict(at, nome=None, nr_linhas=1))
                    t = {"E06": ("não havia linha", f"ramal de {d:.0f} m" if cod != "E14" else ""), "E14": ("desvio contado em nr_linhas", f"desvio de {C.comprimento(n):.0f} m desenhado à parte, a {e if cod == 'E14' else 0:.0f} m da linha"),
                         "E18": ("não havia linha", f"linha inventada de {C.comprimento(n):.0f} m"), "E19": ("não havia linha", "ramal sai a 90° da linha")}[cod]
                    nota(cod, n if cod != "E19" else [q], [w], *t)
                    return
        elif cod == "E07":
            v = sorteia([v for v in V if comp(v) > 50 and borda(C.meio(V[v]["pts"])) > 30])
            if v is not None:
                antes_nome[0] = V[v]["at"]["nome"]
                w = novo(V[v]["pts"], V[v]["at"])
                nota(cod, V[v]["pts"], [v, w], "uma linha", "duas linhas iguais, uma sobre a outra")
        elif cod == "E09":
            l = []
            for n in range(len(M.nos)):
                vs, r = [z for z, _ in M.liga[n]], retos(M, n)
                r = [x for x in r if all(M.outro(x[0], n) != M.outro(x[1], n) for _ in (0,))]
                if borda(M.nos[n]) > 40 and livre(*vs) and len(set(vs)) == len(vs) == 3 and r and not any(C._obra(V[z]) for z in vs):
                    l.append((n, r[0], vs))
            if not l:
                return
            n, (a, b_), vs = R.choice(l)
            antes_nome[0] = V[a]["at"]["nome"]
            funde(a, b_, n, M)
            nota(cod, [M.nos[n]], [a], "linha dividida no entroncamento", "a linha principal passa direto, sem divisão")
            usados.update(vs)
        elif cod == "E11":
            v = sorteia([v for v in V if 250 < comp(v) and borda(C.meio(V[v]["pts"])) > 30 and V[v]["at"]["situacao_fisica"] == 3
                         and not any(x[1] != v for z in (.3, .5, .7) for x in ix.perto(C.ponto_em(V[v]["pts"], comp(v) * z)[0], 50, (v,)))])
            if v is not None:
                antes_nome[0] = V[v]["at"]["nome"]
                usados.update(z for k in (0, 1) for z, _ in M.liga[M.de[(v, k)]])
                pts, L = V[v]["pts"], comp(v)
                del V[v]
                nota(cod, pts, [], f"linha de {L:.0f} m", "linha ausente")
        elif cod == "E12":
            if not consulta:
                return
            with open(consulta, encoding="utf-8") as f_:
                d = json.load(f_)
            t = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4326"), crs, QgsProject.instance())
            pos = {e["id"]: t.transform(QgsPointXY(e["lon"], e["lat"])) for e in d["elements"] if e["type"] == "node"}
            for w in d["elements"]:
                if w["type"] == "way" and A.condicao(w.get("tags", {}))[0] == "planejada":
                    q = QgsGeometry.fromPolylineXY([pos[n] for n in w["nodes"] if n in pos]).intersection(g_m)
                    if q.isEmpty() or q.length() < 250:
                        continue
                    p = [(z.x(), z.y()) for z in (max(q.asMultiPolyline(), key=len) if q.isMultipart() else q.asPolyline())]
                    m = next(iter(V.values()))["at"]
                    w = novo(p, dict(m, nome=None, nr_linhas=1, situacao_fisica=3, tipo_elemento_viario=97, posicao_relativa=2, material_construcao_elemento_viario=97))
                    antes_nome[0] = None
                    nota(cod, p, [w], "fora do banco", f"{C.comprimento(p):.0f} m de linha planejada, desenhada como construída")
                    return
        elif cod == "E21":
            # a ponta comum à obra e ao trecho seguinte anda ao longo da linha; o traçado não muda
            l = []
            for (v, k), n in M.de.items():
                viz = [x for x in M.liga[n] if x != (v, k)]
                if C._obra(V[v]) and len(viz) == 1 and not C._obra(V[viz[0][0]]) and livre(v, viz[0][0]) and comp(v) > 90 and borda(M.nos[n]) > 90:
                    l.append((v, k, viz[0]))
            if l:
                v, k, (w, kw) = R.choice(l)
                cresce = comp(w) > 90 and R.random() < .5
                d = R.uniform(25, min(60, comp(w if cresce else v) - 25))
                de, para = (w, v) if cresce else (v, w)
                kd, kp = (kw, k) if cresce else (k, kw)
                p = V[de]["pts"] if kd else V[de]["pts"][::-1]
                q = V[para]["pts"] if kp else V[para]["pts"][::-1]
                L = C.comprimento(p)
                sai = C.recorta(p, L - d, L)
                p, q = C.recorta(p, 0, L - d), q + sai[::-1][1:]
                p[-1] = q[-1]
                V[de]["pts"], V[para]["pts"] = (p if kd else p[::-1]), (q if kp else q[::-1])
                antes_nome[0] = V[v]["at"]["nome"]
                nota(cod, [q[-1]], [v], "ponta no encontro ou no emboque", f"obra {'cresceu' if cresce else 'encolheu'} {d:.0f} m sobre a linha")
        elif cod == "E16":
            s = sorteia([(v, k) for (v, k), n in M.de.items() if grau[n] == 1 and borda(M.nos[n]) < .1 and comp(v) > 40])
            if s:
                p, d = M.nos[M.de[s]], R.uniform(3, 12)
                antes_nome[0] = V[s[0]]["at"]["nome"]
                alonga(s[0], s[1] == 1, -d)
                nota(cod, [p], [s[0]], "ponta na moldura", f"ponta recuada {d:.0f} m")
        elif cod == "E20":
            l = sorted(V)
            if len(l) > 1:
                a, b_ = R.sample(l, 2)
                V[b_]["at"]["id"] = V[a]["at"]["id"]
                antes_nome[0] = V[b_]["at"]["nome"]
                gab.append(dict(cod=cod, erro=VETOR[cod][0], visual=False, campo=None, geom=[C.meio(V[b_]["pts"])], chaves=[a, b_], nome=antes_nome[0], antes="ids diferentes", depois="mesmo id"))
        else:
            _, _, campo, cond, val = ATRIB[cod]
            pares = {"A3": {"administracao", "concessionaria"}, "A17": {"administracao", "concessionaria"}, "A19": {"tipo", "eletrificada"}, "A15": {"tipo_elemento_viario", "posicao_relativa", "material_construcao_elemento_viario"},
                     "A23": {"tipo_elemento_viario", "posicao_relativa"}}
            meus = pares.get(cod, {campo})
            v = sorteia_a([v for v in V if len(campos[v]) < por_linha and not meus & campos[v] and cond(V[v]["at"]) and comp(v) > (12 if cod == "A14" or "elemento" in campo or cod == "A28" else 60) and borda(C.meio(V[v]["pts"])) > 15])
            if v is not None:
                a = V[v]["at"]
                n = val(a, R, ruas)
                antes_nome[0] = a["nome"]
                nota(cod, [C.meio(V[v]["pts"])], [v], a[campo], n, campo)
                a[campo] = n
                campos[v] |= meus - {campo}
                if cod == "A15":
                    a.update(material_construcao_elemento_viario=0, posicao_relativa=3)
                elif cod == "A23":
                    a["posicao_relativa"] = 3 if n == 302 else 6
                elif cod == "A14":
                    a.update(material_construcao_elemento_viario=97, posicao_relativa=2)
    def sorteia_a(l):
        return R.choice(l) if l else None
    # os que tiram ou dividem linhas vêm antes; atributos por último
    ordem = [k for k in ("E11", "E09", "E03", "E01", "E02", "E16", "E14", "E19", "E18", "E06", "E12", "E13", "E07", "E04", "E05", "E08", "E15", "E17", "E10", "E20", "E21") + tuple(ATRIB) if not so or k in so]
    for cod in ordem:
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
            m = re.search(r"\] ([A-Z0-9+]+)(?: trecho ([\d, ]+))?", o)
            flags.append(dict(camada=f"aux_revisao_{s}", fid=f.id(), g=g, desc=str(f["descricao"]), cods=set((m.group(1) if m else "").split("+")),
                              vias={int(x) for x in (m.group(2) or "").replace(" ", "").split(",") if x} if m else set(), usada=False))
    ida = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4674"), crs, QgsProject.instance())
    linhas = []
    for e in G["erros"]:
        g = QgsGeometry.fromPolylineXY([QgsPointXY(*p) for p in e["geom"]]) if len(e["geom"]) > 1 else QgsGeometry.fromPointXY(QgsPointXY(*e["geom"][0]))
        g.transform(ida)
        if e["campo"]:
            ok = [f for f in flags if f["vias"] & set(e["vias"]) and re.search(rf"\b({JUNTO.get(e['cod'], e['campo'])})\b", f["desc"])]
        else:
            # a linha deslocada (E13) está errada no trecho todo, e o id repetido (E20) é das duas: a flag vale em qualquer ponto da mesma linha
            ok = [f for f in flags if f["cods"] & VETOR[e["cod"]][2] and not (f["cods"] == {"V01"} and re.match(r"[a-z_]+: ", f["desc"])) and (f["g"].distance(g) <= 25 or e["cod"] in ("E13", "E20")) and (not e["vias"] or not f["vias"] or f["vias"] & set(e["vias"]))]
        for f in ok:
            f["usada"] = True
        linhas.append(dict(n=e["n"], cod=e["cod"], erro=e["erro"], visual=e["visual"], via=e["vias"], nome=e["nome"], antes=e["antes"], depois=e["depois"], campo=e["campo"],
                           achado=bool(ok), flag=[f"{f['camada']} {f['fid']}: {f['desc']}" for f in ok][:2]))
    a = collections.Counter((x["visual"], x["achado"]) for x in linhas)
    return dict(erros=len(linhas), achados=sum(x["achado"] for x in linhas), por_regra=f"{a[(False, True)]} de {a[(False, True)] + a[(False, False)]}",
                por_imagem_ou_fonte=f"{a[(True, True)]} de {a[(True, True)] + a[(True, False)]}", perdidos=[x for x in linhas if not x["achado"]],
                a_mais=[f"{f['camada']} {f['fid']} {'+'.join(sorted(f['cods']))}: {f['desc']}" for f in flags if not f["usada"]], total_flags=len(flags), linhas=linhas)
