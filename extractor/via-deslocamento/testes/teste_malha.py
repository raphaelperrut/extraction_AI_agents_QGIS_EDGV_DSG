# -*- coding: utf-8 -*-
"""Acertos da malha: traçado com pontos de guia, avenida com córrego, rotatória, linha repetida, contorno de talhão e grupo isolado. Dados simulados, sem rede.

Uso: python teste_malha.py <pasta vazia>
"""
import math
import os
import sys

import numpy as np
from qgis.core import QgsApplication, QgsGeometry, QgsPointXY

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
pasta = os.path.abspath(sys.argv[1])
os.makedirs(pasta, exist_ok=True)
app = QgsApplication([], False)
app.initQgis()
from via_dsg import Via  # noqa: E402
from via_dsg import atributos as A  # noqa: E402
from via_dsg import tracado as T  # noqa: E402
from via_dsg.malha import duas_pistas  # noqa: E402
from via_dsg.rede import Rede, comprimento, projeta, simplifica  # noqa: E402

# 1. estrada reta com um ruído forte ao lado e pontos do modelo fora dela: sai reta, em cima da estrada
n, p = 300, 4.5
rng = np.random.default_rng(3)
img = np.stack([np.full((n, n), c, float) for c in (90, 110, 70)]) + rng.normal(0, 14, (3, n, n))
img[:, 149:152, :] = np.array([190, 150, 120])[:, None, None] + rng.normal(0, 14, (3, 3, n))
campos = T.respostas(img, np.ones((n, n), bool), p)
r = T.tracar(campos, p, [dict(tipo=2, tom="claro", pontos=[[5, 150], [80, 156], [150, 145], [220, 155], [294, 150]])])
l = r[0][1]
q = np.diff(np.array(simplifica(l, .4)), axis=0)
ang = np.unwrap(np.arctan2(q[:, 1], q[:, 0]))
assert max(abs(y - 150) for _, y in l) < 2 and np.degrees(np.abs(np.diff(ang)).sum()) < 30, l
# duas vias que usam o mesmo ponto continuam ligadas
img[:, :, 99:102] = np.array([190, 150, 120])[:, None, None]
r = T.tracar(T.respostas(img, np.ones((n, n), bool), p), p, [dict(tipo=2, tom="claro", pontos=[[5, 150], [100, 152], [294, 150]]), dict(tipo=3, tom="claro", pontos=[[100, 152], [100, 290]])])
assert projeta(r[1][1][0], r[0][1])[0] < .6, r[1][1][0]

# 2. avenida com córrego: pistas a 30 m de cada lado do eixo
yy = np.arange(n)[:, None] * np.ones((1, n))
av = np.stack([np.full((n, n), 120.) for _ in range(3)]) + rng.normal(0, 5, (3, n, n))
av[:, np.abs(yy - 150) < 5] = 40
for c in (150 - 7, 150 + 7):
    av[:, np.abs(yy - c) < 1.6] = 170
a, b = duas_pistas(av, p, [(20, 151), (280, 149)])
assert {round(np.median([y for _, y in l])) for l in (a, b)} == {143, 157}, (a[:3], b[:3])

v = Via(os.path.join(pasta, "t"), escala=50000)
v.criar_banco(os.path.join(pasta, "b.gpkg"))
v.est["crs"] = "EPSG:31981"
X, Y = 750000.0, 7730000.0
v._area = lambda *x: QgsGeometry.fromWkt(f"Polygon(({X - 2000} {Y - 2000},{X + 2000} {Y - 2000},{X + 2000} {Y + 2000},{X - 2000} {Y + 2000},{X - 2000} {Y - 2000}))")


def nova(linhas):
    """[(pontos, atributos, grupo)] -> rede, com nó em todo ponto repetido."""
    v.rede = Rede()
    for k, (l, at, g) in enumerate(linhas, 1):
        l = [(X + x, Y + y) for x, y in l]
        x = dict(A.padrao(v.modelo, at.get("tipo", 5)), **at)
        v.rede.nova_aresta(v.rede.no_em(l[0]), v.rede.no_em(l[-1]), l[1:-1], x, {}, origem="agente", visto=True, grupo=g or k)
    return v.rede.arestas


# 3. divide a avenida: ruas dos dois lados, uma ponte
nova([([(-400, 0), (-200, 0)], dict(nome="Avenida A"), 1), ([(-200, 0), (100, 0)], dict(nome="Avenida A"), 1), ([(100, 0), (400, 0)], dict(nome="Avenida A"), 1),
      ([(-200, 0), (-200, 300)], {}, 2), ([(-200, 0), (-200, -300)], {}, 3), ([(100, 0), (100, 300)], {}, 4), ([(100, 0), (100, -300)], {}, 5)])
v.est["rural"] = dict(x0=X - 675, y1=Y + 675, p=p, W=n, H=n, itens={})
v._rural = dict(a=av, val=np.ones((n, n), bool))
v._divide_avenida([1, 2, 3], [(X + 100, Y)])
ar = v.rede.arestas
pis = [x for x in ar.values() if x.get("pista")]
dist = lambda a_, b_: min(math.dist(v.rede.nos[i], (X + b_[0], Y + b_[1])) for i in a_)
assert all(x["at"]["nr_pistas"] == "1" for x in pis)
ruas = {x["grupo"]: v.rede.pts(e) for e, x in ar.items() if x["grupo"] in (2, 3, 4, 5) and not x.get("pista")}
assert len(ruas) == 4 and all(20 < min(abs(l[0][1] - Y), abs(l[-1][1] - Y)) < 42 for l in ruas.values()), ruas    # cada rua para na pista do lado dela
trav = [v.rede.pts(e) for e, x in ar.items() if x.get("pista") and abs(v.rede.pts(e)[0][1] - v.rede.pts(e)[-1][1]) > 40]
assert len(trav) == 1 and abs(trav[0][0][0] - X - 100) < 15, trav                                                  # só a ponte atravessa

# 4. rotatória de 60 m vira cruzamento; a de 160 m fica
circ = lambda c, r_, a0, a1: [(c + r_ * math.cos(t), r_ * math.sin(t)) for t in np.linspace(a0, a1, 7)]
pi = math.pi
for raio, sobra in ((30, 2), (80, 4)):
    nova([(circ(0, raio, 0, pi), {}, 0), (circ(0, raio, pi, 2 * pi)[:-1] + [(raio, 0.0)], {}, 0), ([(raio, 0), (500, 0)], {}, 0), ([(-500, 0), (-raio, 0)], {}, 0)])
    for i, z in list(v.rede.nos.items()):
        for j, w in list(v.rede.nos.items()):
            if i < j and math.dist(z, w) < .5 and j in v.rede.nos:
                v.rede.funde_nos(i, j)
    z = v._rotatorias()
    assert z["viraram_cruzamento"] == (raio == 30) and len(v.rede.arestas) == (1 if raio == 30 else sobra), (raio, z, len(v.rede.arestas))

# 5. a mesma via duas vezes, a 12 m: fica uma. Ruas de quadra, a 80 m, ficam
nova([([(-600, 0), (-300, 0)], {}, 0), ([(-300, 0), (300, 0)], {}, 0), ([(-300, 0), (-250, 12), (250, 12), (300, 0)], {}, 0), ([(300, 0), (600, 0)], {}, 0)])
assert v._linhas_repetidas() == 1 and round(sum(comprimento(v.rede.pts(e)) for e in v.rede.arestas)) == 1200
nova([([(0, 0), (300, 0)], {}, 0), ([(0, 80), (300, 80)], {}, 0), ([(0, 0), (0, 80)], {}, 0), ([(300, 0), (300, 80)], {}, 0), ([(-300, 0), (0, 0)], {}, 0), ([(300, 80), (600, 80)], {}, 0)])
assert v._linhas_repetidas() == 0

# 6. contorno de talhão sai; o anel com casa e o caminho que liga duas vias ficam
base = [([(-1000, 0), (-300, 0)], dict(tipo=2), 1), ([(-300, 0), (300, 0)], dict(tipo=2), 1), ([(300, 0), (1000, 0)], dict(tipo=2), 1)]
anel = ([(-300, 0), (-300, 500), (300, 500), (300, 0)], dict(tipo=3), 2)
for sede, tira in (([], 1), ([(X, Y + 520)], 0)):
    nova(base + [anel])
    v.est["rural"]["itens"] = {"1": dict(via=1), "2": dict(via=2)}
    v._pistas = dict(enderecos=sede, gps=[], ferrovia=[], vizinhos=[])
    assert v._tira_contornos() == tira, sede
# o caminho que vai de uma via a outra não é contorno
v.est["rural"]["itens"]["3"] = dict(via=3)
v._pistas["enderecos"] = []
nova([([(-1000, 0), (-300, 0)], dict(tipo=2), 1), ([(-300, 0), (1000, 0)], dict(tipo=2), 1), ([(-300, 0), (-300, 500)], dict(tipo=3), 2), ([(-1000, 500), (-300, 500)], dict(tipo=2), 3), ([(-300, 500), (900, 500)], dict(tipo=2), 3)])
assert v._tira_contornos() == 0

# 7. grupo isolado
nova(base + [([(0, 800), (500, 800)], dict(tipo=3), 2)])
assert [len(c) for c in v._grupos_isolados()] == [1] and v._avisa_isolados() == 1 and v.sem_rua() > .8
print("TUDO CERTO")
sys.stdout.flush()
os._exit(0)
