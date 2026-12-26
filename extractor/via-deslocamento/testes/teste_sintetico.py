# -*- coding: utf-8 -*-
"""Teste sem internet: bairro simulado, com a rede deslocada de propósito em (+4, -3) m."""
import json, math, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np
from osgeo import gdal, osr
from qgis.core import QgsApplication, QgsProject, QgsRasterLayer, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsPointXY
app = QgsApplication([], False); app.initQgis()
from via_dsg import Via
from via_dsg.rede import comprimento, ponto_em
D = tempfile.mkdtemp()
X0, Y0, N, R = 748000.0, 7735000.0, 2400, 0.3   # EPSG:31981
rng = np.random.default_rng(1)
img = np.zeros((N, N, 3), np.uint8)
img[:] = (150, 95, 70)
for _ in range(2500):                            # telhados e árvores
    x, y, w = rng.integers(0, N - 60, 2).tolist() + [int(rng.integers(15, 50))]
    img[y:y + w, x:x + w] = ((60, 100, 50), (200, 190, 180), (170, 90, 60), (110, 110, 112))[int(rng.integers(0, 4))]
ruas = [("v", x, 10) for x in (100, 220, 460, 600)] + [("h", y, 10) for y in (120, 260, 400, 620)]
def faixa(k, c, w):
    a, b = int((c - w / 2) / R), int((c + w / 2) / R)
    if k == "v": img[:, a:b] = 120
    else: img[N - b:N - a, :] = 120
for r in ruas: faixa(*r)
faixa("v", 340 - 9, 9); faixa("v", 340 + 9, 9)   # avenida com canteiro, pistas a 18 m
img = np.clip(img.astype(int) + rng.normal(0, 6, img.shape), 0, 255).astype(np.uint8)
s = osr.SpatialReference(); s.ImportFromEPSG(31981)
tif = os.path.join(D, "img.tif")
ds = gdal.GetDriverByName("GTiff").Create(tif, N, N, 3); ds.SetGeoTransform((X0, R, 0, Y0 + N * R, 0, -R)); ds.SetProjection(s.ExportToWkt())
for b in range(3): ds.GetRasterBand(b + 1).WriteArray(img[:, :, b])
ds = None
t = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31981"), QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance())
nos, vias, k = {}, [], [0]
def no(x, y):
    if (x, y) not in nos: nos[(x, y)] = len(nos) + 1
    return nos[(x, y)]
xs, ys = [100, 220, 331, 349, 460, 600], [120, 260, 400, 620]
def via(pts, **tg): vias.append(dict(type="way", id=len(vias) + 1, nodes=[no(*p) for p in pts], tags=tg))
for i, y in enumerate(ys): via([(-60, y)] + [(x, y) for x in xs] + [(780, y)], highway="residential", name=f"RUA {i + 1} DE MAIO", surface="asphalt")
for i, x in enumerate((100, 220, 460, 600)): via([(x, -60)] + [(x, y) for y in ys] + [(x, 780)], highway="residential", name=f"R. Teste {i}")
via([(349, -60)] + [(349, y) for y in ys] + [(349, 780)], highway="primary", name="Avenida Dupla", oneway="yes", lanes="3")
via([(331, 780)] + [(331, y) for y in ys[::-1]] + [(331, -60)], highway="primary", name="Avenida Dupla", oneway="yes", lanes="3")
via([(220, 400), (220, 430), (260, 460)], highway="service")
via([(100, 120), (220, 260)], highway="footway")
el = [dict(type="node", id=i, **dict(zip(("lon", "lat"), (lambda p: (p.x(), p.y()))(t.transform(QgsPointXY(X0 + x + 4, Y0 + y - 3)))))) for (x, y), i in nos.items()]
v = Via(os.path.join(D, "tarefa"))
json.dump(dict(elements=el + vias), open(os.path.join(D, "tarefa", "osm.json"), "w"))
r = QgsRasterLayer(tif, "img"); QgsProject.instance().addMapLayer(r)
print(v.criar_banco(os.path.join(D, "b.gpkg"))["modelo"])
b = t.transformBoundingBox(r.extent())
print(v.definir(imagem="img", area=[b.xMinimum() + 2e-5, b.yMinimum() + 2e-5, b.xMaximum() - 2e-5, b.yMaximum() - 2e-5]))
m = v.montar_rede(); print(m)
j = v.juntar_pistas(); print(j)
assert j["eixos"] == 5 and j["sobraram_mao_unica"] == 0, j
print(v.medir())
a = v.ajuste_fino(); print(a)
def desvio():
    pior = 0
    for e, q in v.rede.arestas.items():
        p = v.rede.pts(e); c = p[len(p) // 2] if len(p) > 2 else ((p[0][0] + p[1][0]) / 2, (p[0][1] + p[1][1]) / 2)
        if q.get("osm_highway") == "service": continue
        x, y = c[0] - X0, c[1] - Y0
        dx, dy = abs(p[0][0] - p[-1][0]), abs(p[0][1] - p[-1][1])
        ref = [100, 220, 340, 460, 600] if dy > dx else ys
        pior = max(pior, min(abs((x if dy > dx else y) - w) for w in ref))
    return pior
print("maior desvio depois do ajuste (m):", round(desvio(), 2)); assert desvio() < 1.2
o = v.ver(janela="B2", limpa_ao_lado=True); print(o["png"], o["vias"])
pd = v.podar(); print(pd); assert pd['retiradas'] == 1, pd  # só o serviço de 80 m; as que chegam à moldura ficam
print(v.atribuir(v.por_nome("Avenida Dupla"), nr_faixas="6"))
x = v.atribuir(v.por_nome('Avenida Dupla')[:1], tipo=99); print(x); assert 'domínio' in x['erro']
print({k: x for k, x in v.validar().items() if k != "nomes_para_revisar"})
assert "erro" in v.gravar()
for e, q in v.rede.arestas.items():
    if q["at"]["revestimento"] == 9999: v._atribui(e, dict(revestimento=3), "imagem")
v.confirmar(list(v.rede.arestas)); v.marcar_vista(list(v.janelas()["centros"]))
p0 = v.gravar(); assert "demais_transportes" in p0["pendencias"], p0  # avisa que os demais transportes não foram procurados
json.dump({"elements": []}, open(v._arq("osm_transportes.json"), "w"))
e0 = max(v.rede.arestas, key=lambda e: comprimento(v.rede.pts(e))); q0 = v.rede.pts(e0); L0 = comprimento(q0)
m0 = ponto_em(q0, L0 / 2)[0]; v.remendar(e0, [ponto_em(q0, L0 / 2 - 10)[0], (m0[0] + 1, m0[1] + 1), ponto_em(q0, L0 / 2 + 10)[0]])
assert v.rede.pts(e0)[0] == q0[0] and v.rede.pts(e0)[-1] == q0[-1] and abs(comprimento(v.rede.pts(e0)) - L0) < 3; v.desfazer()
g = v.gravar(salvar=True); print(g); assert "erro" not in g, g
n = v._camada(v.est["destino"]).featureCount(); g = v.gravar(salvar=True); assert v._camada(v.est["destino"]).featureCount() == n == g["substituidas"]
c = v.carregar_do_destino(); print(c, "erros:", v.validar()["erros"]); assert c["vias"] == n and v.validar()["erros"] == 0
g = v.gravar(mesmo_com_pendencias=True, salvar=True); assert v._camada(v.est["destino"]).featureCount() == n
_e = max(v.rede.arestas, key=lambda e: math.dist(v.rede.pts(e)[0], v.rede.pts(e)[-1]))
_a, _b = v.rede.pts(_e)[0], v.rede.pts(_e)[-1]
v.dividir(_e, [(_a[0] + _b[0]) / 2, (_a[1] + _b[1]) / 2]); v.gravar(mesmo_com_pendencias=True, salvar=True)
_ids = [f["id"] for f in v._camada(v.est["destino"]).getFeatures()]
assert len(_ids) == len(set(_ids)) == n + 1, "id repetido depois de dividir"
from via_dsg.atributos import nome_proprio
assert [nome_proprio(x) for x in ("Rua A", "RUA E", "Rua da Paz", "Rua José A Lima")] == ["Rua A", "Rua E", "Rua da Paz", "Rua José A Lima"]
from qgis.core import QgsFeature, QgsGeometry
cr = QgsProject.instance().mapLayersByName("aux_revisao_p")[0]; f = QgsFeature(cr.fields()); f["descricao"] = "via deslocada"
f.setGeometry(QgsGeometry.fromWkt("MultiPoint((%f %f))" % (b.center().x(), b.center().y()))); cr.dataProvider().addFeature(f)
fl = v.flags(); print(fl); print(v.fechar_flag(**{k: fl["flags"][0][k] for k in ("camada", "fid")}, justificativa="ajustada")); assert v.flags()["abertos"] == 0
print("TUDO CERTO", D)
