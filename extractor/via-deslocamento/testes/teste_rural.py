# -*- coding: utf-8 -*-
"""Área rural pelos pontos: classe da área, traçado, atributos, trilha fora, rodovia sem sigla, ferrovia e gravação. Dados simulados, sem rede.

Uso: python teste_rural.py <pasta vazia>
"""
import json
import math
import os
import sys

import numpy as np
from osgeo import gdal, osr
from qgis.core import QgsApplication, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsRectangle

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
pasta = os.path.abspath(sys.argv[1])
os.makedirs(pasta, exist_ok=True)
app = QgsApplication([], False)
app.initQgis()
import via_dsg  # noqa: E402
from via_dsg import Via  # noqa: E402
from via_dsg import atributos as A  # noqa: E402
from via_dsg.rural import classe, fracao_densa  # noqa: E402

# nomes
assert A._acento("ACAI") == "AÇAÍ" and A.nome_proprio("RODOVIA BR 163") == "Rodovia BR-163"
assert "SEM DENOM" not in str(A.nome_proprio("SEM DENOMINACAO")).upper()

# classe: 64 endereços por quadrícula em um canto só, em todas e em nenhuma
cx = (-54.72, -20.52, -54.68, -20.48)
todos = [(cx[0] + .04 * (i + .5) / 64, cx[1] + .04 * (j + .5) / 64) for i in range(64) for j in range(64)]
assert classe(fracao_densa([], cx, 18.5)) == "rural" and classe(fracao_densa(todos, cx, 18.5)) == "urbana"
canto = [p for p in todos if p[0] < cx[0] + .02 and p[1] < cx[1] + .01]
assert classe(fracao_densa(canto, cx, 18.5)) == "mista"

# imagem: estrada sinuosa de terra (via 1), asfalto reto (2), caminho (3), trilha (4), trilho de trem (5)
n, p, x0, y0 = 800, 5.0, 700000.0, 7705000.0
rng = np.random.default_rng(1)
a = np.stack([np.full((n, n), c, float) for c in (80, 110, 60)]) + rng.normal(0, 6, (3, n, n))
yy, xx = np.mgrid[:n, :n]


def risca(pts, cor):
    for (xa, ya), (xb, yb) in zip(pts, pts[1:]):
        d2 = (xb - xa) ** 2 + (yb - ya) ** 2
        t = np.clip(((xx - xa) * (xb - xa) + (yy - ya) * (yb - ya)) / d2, 0, 1)
        m = np.hypot(xx - xa - t * (xb - xa), yy - ya - t * (yb - ya)) <= 1.1
        for k in range(3):
            a[k][m] = cor[k]


onda = [(x, 300 + 40 * math.sin(x / 90)) for x in range(0, n, 10)]
asfalto, caminho = [(500, 0), (500, 799)], [(200, 300 + 40 * math.sin(200 / 90)), (200, 650)]
trilha, trem = [(650, 300 + 40 * math.sin(650 / 90)), (650, 520)], [(0, 720), (799, 720)]
for l, cor in ((onda, (215, 170, 130)), (asfalto, (30, 32, 36)), (caminho, (215, 170, 130)), (trilha, (200, 165, 120)), (trem, (205, 170, 135))):
    risca(l, cor)
tif = os.path.join(pasta, "imagem.tif")
d = gdal.GetDriverByName("GTiff").Create(tif, n, n, 3, 1)
d.SetGeoTransform((x0, p, 0, y0, 0, -p))
s = osr.SpatialReference()
s.ImportFromEPSG(31981)
d.SetProjection(s.ExportToWkt())
for k in range(3):
    d.GetRasterBand(k + 1).WriteArray(np.clip(a[k], 0, 255).astype(np.uint8))
d = None
QgsProject.instance().addMapLayer(QgsRasterLayer(tif, "imagem"))

v = Via(os.path.join(pasta, "t"), escala=50000)
v.criar_banco(os.path.join(pasta, "b.gpkg"))
g = QgsGeometry.fromRect(QgsRectangle(x0 + 100, y0 - 3900, x0 + 3900, y0 - 100))
g.transform(v._tr("EPSG:31981", "EPSG:4674"))
b = g.boundingBox()
r = v.definir(imagem="imagem", destino="infra_via_deslocamento_l", area=[b.xMinimum(), b.yMinimum(), b.xMaximum(), b.yMaximum()])
assert "erro" not in r, r

# o que viria do IBGE
t = v._tr("EPSG:31981", "EPSG:4674")
graus = lambda q: (lambda z: (z.x(), z.y()))(t.transform(QgsPointXY(x0 + (q[0] + .5) * p, y0 - (q[1] + .5) * p)))
v.seguir_sem_fontes("teste")
v.est["municipios"] = ["5000000"]
v._censo = lambda m, b: [graus((205, 640))]
v._trajetos_ibge = lambda m, b: [[graus(q) for q in onda]]
r = v.escolher_metodo()
assert r["metodo"] == "rural" and r["classe"] == "rural", r
assert v.escolher_metodo("completo")["metodo"] == "modelo" and "erro" in v.escolher_metodo("outro")
v.escolher_metodo()

r = v.rural_marcar()
assert "erro" not in r and len(r["figuras"]) >= 1 and all(os.path.exists(f) for f in r["figuras"]) and os.path.exists(r["pedido"]), r
v._pistas["ferrovia"] = [[v._do_quadro(v._ao_quadro((x0 + (q[0] + .5) * p, y0 - (q[1] + .5) * p))) for q in trem]]
trilhos = [(None, v._pistas["ferrovia"][0])]
velho = v._linhas_ibge
v._linhas_ibge = lambda c: trilhos if "ferrovi" in c.lower() else velho(c)


def px(l):
    return [[round(z) for z in v._ao_quadro((x0 + (x + .5) * p, y0 - (y + .5) * p))] for x, y in l]


vias = [dict(id=1, tipo=2, tom="claro", pontos=px(onda[::8] + [onda[-1]])), dict(id=2, tipo=2, tom="escuro", pontos=px([(500, 0), (500, 400), (500, 799)])),
        dict(id=3, tipo=3, tom="claro", pontos=px([caminho[0], (200, 450), caminho[1]])), dict(id=4, tipo=3, tom="claro", pontos=px(trilha)),
        dict(id=5, tipo=3, tom="claro", pontos=px([(0, 720), (400, 720), (799, 720)]))]
assert "erro" in v.rural_tracar("não sei")
resposta = "Aqui está: " + json.dumps(dict(unidade="pixel", vias=vias))



def osm(mostrar=True):                                     # o caminho já marcado, uma via que falta e uma calçada
    ways, nos = [], []
    for i, (l, tg) in enumerate(((caminho, dict(highway="track", surface="ground")), ([(620, 60), (780, 200)], dict(highway="unclassified")), ([(20, 600), (150, 700)], dict(highway="footway")))):
        ids = [10 * i + k + 1 for k in range(len(l))]
        nos += [dict(type="node", id=k, lon=graus(q)[0], lat=graus(q)[1]) for k, q in zip(ids, l)]
        ways.append(dict(type="way", id=100 + i, nodes=ids, tags=tg))
    with open(v._arq("osm.json"), "w", encoding="utf-8") as f:
        json.dump(dict(elements=nos + ways), f)


v.consultar_osm = osm
r = v.rural_tracar(resposta)
assert "outra vez" in r["proximo"] and r["vias"] == 5, r
with open(r["pedido"], encoding="utf-8") as f:
    m = [x for x in f.read().splitlines() if x.startswith("Consulta ao OpenStreetMap")]
l = json.loads(m[0].split("]: ", 1)[1].split(". É só")[0])
assert l and all(x[1] == "unclassified" and 100 < x[0] < 1200 and len(x) == 4 for x in l), m
r = v.rural_tracar(resposta)
assert "rural_atributos" in r["proximo"], r
with open(r["pedido"], encoding="utf-8") as f:
    assert "(OpenStreetMap: track, surface=ground)" in f.read()
assert "erro" in v.rural_atributos("{}")
de = {k: i["via"] for k, i in v.est["rural"]["itens"].items()}
resp = {1: [2, 1, 2, 1, 2, ""], 2: [2, 3, 2, 1, 2, ""], 3: [3, 1, 1, 1, 2, ""], 4: [3, 1, 1, 1, 2, "trilha de pasto"], 5: [3, 1, 1, 1, 2, ""]}
r = v.rural_atributos(json.dumps({k: resp[x] for k, x in de.items()}))
print(r)
assert r["osm"] == dict(lugares=len(l), viraram_via=0), r["osm"]
assert "erro" not in r and r["trilhas"]["tiradas"] == 1 and not r["sem_resposta"], r


# posição: a menos de 10 m do risco
def longe(e, l):
    alvo = QgsGeometry.fromPolylineXY([QgsPointXY(x0 + (x + .5) * p, y0 - (y + .5) * p) for x, y in l])
    return max(alvo.distance(QgsGeometry.fromPointXY(QgsPointXY(*q))) for q in v.rede.pts(e))


pior = {e: min(longe(e, l) for l in (onda, asfalto, caminho, trem)) for e in v.rede.arestas}
print({e: round(x, 1) for e, x in pior.items()})
assert max(pior.values()) < 10, pior
assert all(longe(e, trilha) > 50 for e in v.rede.arestas)
obs = " | ".join(f'{x["at"]["tipo"]}: {x["at"].get("observacao") or ""}' if "observacao" in x["at"] else str(x.get("duvida") or x.get("obs") or "") for x in v.rede.arestas.values())
tudo = json.dumps(v.est, ensure_ascii=False, default=str) + obs + str([x for x in v.rede.arestas.values()])
assert "BC250 não traz rodovia" in tudo and "conferir se é via ou trilho" in tudo, tudo[-1500:]
assert all(x["at"]["trafego"] == (2 if x["at"]["tipo"] == 3 else 1) for x in v.rede.arestas.values())
g = v.gravar(salvar=True)
print({k: g.get(k) for k in ("erro", "vias", "pendencias", "para_o_revisor")})
assert "erro" not in g and not g["pendencias"], g
with open(os.path.join(pasta, "t", "relatorio.md"), encoding="utf-8") as f:
    assert "Método: rural" in f.read()
assert via_dsg.__version__ == "0.6.1"
print("TUDO CERTO")
sys.stdout.flush()
os._exit(0)
