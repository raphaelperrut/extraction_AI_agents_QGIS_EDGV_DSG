# -*- coding: utf-8 -*-
"""Área urbana pelas ruas do IBGE: malha, correções, viaduto sem nó, rua que entra pela borda, atributos, gravação e divisão em quartos. Dados simulados, sem rede.

Uso: python teste_urbano.py <pasta vazia>
"""
import json
import math
import os
import sys

import numpy as np
from osgeo import gdal, osr
from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsRectangle, QgsVectorLayer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
pasta = os.path.abspath(sys.argv[1])
os.makedirs(pasta, exist_ok=True)
app = QgsApplication([], False)
app.initQgis()
import blocos  # noqa: E402
import padrao  # noqa: E402
import via_dsg  # noqa: E402
from via_dsg import Via  # noqa: E402

# ruas de 15 m a cada 200 m; coordenadas em metros a partir do canto de baixo
n, p, X0, Y0 = 500, 3.0, 750000.0, 7730000.0
RUAS = [300, 500, 700, 900, 1100]
ruas = [(f"{'HV'[k]}{i + 1}", [(0, c), (1500, c)] if k == 0 else [(c, 0), (c, 1500)]) for k in (0, 1) for i, c in enumerate(RUAS)]
beco, nova = [(1150, 1200), (1500, 1200)], [(500, 600), (900, 600)]
a = np.full((n, n), 150.0) + np.random.default_rng(1).normal(0, 6, (n, n))
yy, xx = 1500 - (np.mgrid[:n, :n][0] + .5) * p, (np.mgrid[:n, :n][1] + .5) * p
for l in [r for _, r in ruas] + [beco, nova]:
    (xa, ya), (xb, yb) = l
    a[(xx >= min(xa, xb) - 7) & (xx <= max(xa, xb) + 7) & (yy >= min(ya, yb) - 7) & (yy <= max(ya, yb) + 7)] = 60
tif = os.path.join(pasta, "imagem.tif")
d = gdal.GetDriverByName("GTiff").Create(tif, n, n, 3, 1)
d.SetGeoTransform((X0, p, 0, Y0 + 1500, 0, -p))
s = osr.SpatialReference()
s.ImportFromEPSG(31981)
d.SetProjection(s.ExportToWkt())
for k in range(3):
    d.GetRasterBand(k + 1).WriteArray(np.clip(a, 0, 255).astype(np.uint8))
d = None
QgsProject.instance().addMapLayer(QgsRasterLayer(tif, "imagem"))

# lados de quadra, como vêm do IBGE; os de H4 estão 14 m ao norte da rua
c = QgsVectorLayer("LineString?crs=EPSG:31981&field=NM_TIP_LOG:string&field=NM_TIT_LOG:string&field=NM_LOG:string", "IBGE faces de logradouros 2022", "memory")
L = []
for nome, l in ruas + [("BECO", beco)]:
    fora = 14 if nome == "H4" else 0
    cortes = [1150, 1500] if nome == "BECO" else [0] + RUAS + [1500]
    for u, w in zip(cortes, cortes[1:]):
        for lado in (-8, 8):
            k = l[0][1] if l[0][1] == l[1][1] else l[0][0]
            q = [(u + 8, k + lado + fora), (w - 8, k + lado + fora)]
            f = QgsFeature(c.fields())
            f.setAttributes(["RUA", "", nome])
            f.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(X0 + x, Y0 + y) for x, y in (q if l[0][1] == l[1][1] else [(y, x) for x, y in q])]))
            L.append(f)
c.dataProvider().addFeatures(L)
QgsProject.instance().addMapLayer(c)

v = Via(os.path.join(pasta, "t"), escala=50000)
v.criar_banco(os.path.join(pasta, "b.gpkg"))
g = QgsGeometry.fromRect(QgsRectangle(X0 + 150, Y0 + 150, X0 + 1350, Y0 + 1350))
g.transform(v._tr("EPSG:31981", "EPSG:4674"))
b = g.boundingBox()
r = v.definir(imagem="imagem", destino="infra_via_deslocamento_l", area=[b.xMinimum(), b.yMinimum(), b.xMaximum(), b.yMaximum()])
assert "erro" not in r, r
v.seguir_sem_fontes("teste")
v.consultar_osm = lambda *x, **k: (_ for _ in ()).throw(RuntimeError("sem rede"))
v.est["municipios"] = ["5000000"]
v._enderecos = lambda: [(b.xMinimum() + b.width() * (i + .5) / 40, b.yMinimum() + b.height() * (j + .5) / 40) for i in range(40) for j in range(40)]
r = v.escolher_metodo()
assert r["metodo"] == "urbano" and r["classe"] == "urbana" and r["proximo"] == "urbano_partida()", r
assert v.escolher_metodo("completo")["metodo"] == "modelo" and v.escolher_metodo("urbano")["metodo"] == "urbano"
v.escolher_metodo()

xy = lambda q: [round(z) for z in v._ao_quadro((X0 + q[0], Y0 + q[1]))]
r = v.urbano_partida()
assert "erro" not in r and all(os.path.exists(f) for f in r["figuras"]) and os.path.exists(r["pedido"]), r
via = {x["at"]["nome"]: x["grupo"] for x in v.rede.arestas.values()}
assert set(via) == {f"Rua {k}" for k in "H1 H2 H3 H4 H5 V1 V2 V3 V4 V5 Beco".split()}, via
assert "erro" in v.urbano_corrigir("não sei")
pares = [[via["Rua H4"], xy((x, 914)), xy((x, 900))] for x in (250, 400, 600, 800, 1000, 1250)]
desvio = lambda nome, y: max(abs(q[1] - Y0 - y) for e in v.rede.arestas if v.rede.arestas[e]["at"]["nome"] == nome for q in v.rede.pts(e))
if desvio("Rua H4", 900) < 6:                              # o ajuste automático já a levou à rua
    pares = []
pontas = {f"P{k}": "acaba" for k in v.est["soltas"]}
r = v.urbano_corrigir("Aqui está: " + json.dumps(dict(pares=pares, pontas=pontas, novas=[dict(pontos=[xy(nova[0]), xy((700, 600)), xy(nova[1])])], tirar=[], duvidas={str(via["Rua H1"]): "teste de dúvida"})))
assert "erro" not in r and r["feito"]["novas"] == 1, r
via = {x["at"]["nome"]: x["grupo"] for x in v.rede.arestas.values()}
assert "erro" in v.urbano_fechar("{}")
pontas = {f"P{k}": "acaba" for k in v.est["soltas"]}
r = v.urbano_fechar(json.dumps(dict(padrao=[5, 3, 2, 1, 2], vias={via["Rua V1"]: [5, 3, 4, 2, 1]}, trechos=[], pares=[], pontas=pontas, novas=[], tirar=[], duvidas={}, obras=[["viaduto", 0, xy((670, 600)), xy((730, 600))]])))
print(r)
assert "erro" not in r and r["obras"] == 1 and not r["nao_aplicado"], r
A = v.rede.arestas
assert desvio("Rua H4", 900) < 6, desvio("Rua H4", 900)
ob = [e for e, x in A.items() if x["at"]["tipo_elemento_viario"] == 302]
assert len(ob) == 1, ob
po = v.rede.pts(ob[0])
assert 40 < math.dist(po[0], po[-1]) < 90 and not any(math.dist(q, (X0 + 700, Y0 + 600)) < 15 for q in v.rede.nos.values()), po   # passa por cima: sem nó
assert sum(x["at"]["nome"] == "Rua Beco" for x in A.values()) == 1, "rua que entra pela borda sumiu"
assert all(x["at"]["nr_faixas"] == ("4" if x["at"]["nome"] == "Rua V1" else "2") for x in A.values())
g = v.gravar(salvar=True)
print({k: g.get(k) for k in ("erro", "vias", "pendencias", "para_o_revisor")})
assert "erro" not in g and not g["pendencias"] and g["para_o_revisor"]["duvidas"], g
with open(os.path.join(pasta, "t", "relatorio.md"), encoding="utf-8") as f:
    assert "Método: urbano" in f.read()

# bloco grande com cidade vira quatro, no mesmo lugar da fila, e os vizinhos acompanham
plano = os.path.join(pasta, "plano")
W = lambda x, y, m: QgsGeometry.fromRect(QgsRectangle(X0 + x, Y0 + y, X0 + x + m, Y0 + y + m)).asWkt(9)
d = dict(crs="EPSG:31981", ordem=["A", "B", "C"], blocos=dict(A=dict(wkt=W(0, 0, 4000), vizinhos=["B"], situacao="urbano"), B=dict(wkt=W(4000, 0, 4000), vizinhos=["A", "C"], situacao="livre"), C=dict(wkt=W(8000, 0, 4000), vizinhos=["B"], situacao="livre")))
assert padrao._em_quartos(plano, d, "B") == ["B-NO", "B-NE", "B-SO", "B-SE"] and d["ordem"] == ["A", "B-NO", "B-NE", "B-SO", "B-SE", "C"]
B = d["blocos"]
assert set(B["A"]["vizinhos"]) == {"B-NO", "B-SO"} and set(B["C"]["vizinhos"]) == {"B-NE", "B-SE"} and set(B["B-NO"]["vizinhos"]) == {"A", "B-NE", "B-SO", "B-SE"}, B
assert padrao._quer(B, "B-NO", {"B"}) and not padrao._quer(B, "A", {"B"}) and blocos._camadas(os.path.join(plano, "B-SE", "area.gpkg"))[0].featureCount() == 1
assert via_dsg.__version__ == "0.6.0"
print("TUDO CERTO")
sys.stdout.flush()
os._exit(0)
