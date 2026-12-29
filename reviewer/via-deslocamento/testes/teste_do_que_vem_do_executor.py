# -*- coding: utf-8 -*-
"""Triângulo ilegível, dúvida deixada pelo executor e rua de terra: sem internet. python-qgis testes/teste_do_que_vem_do_executor.py"""
import os
import sys
import tempfile

import numpy as np
from osgeo import gdal, osr
from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsRasterLayer, QgsVectorLayer

app = QgsApplication([], False)
app.initQgis()
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from via_rev import Revisor  # noqa: E402

D, X, Y = tempfile.mkdtemp(), 750000.0, 7730000.0
# campo verde e marrom com uma estrada de terra clara de 8 m, em y = 1000 e x = 1000
rng = np.random.default_rng(3)
a = np.stack([np.full((2000, 2000), v, float) for v in (120, 115, 80)]) + rng.normal(0, 6, (3, 2000, 2000))
for v, k in zip((205, 170, 125), range(3)):
    a[k, 996:1004, :] = a[k, :, 996:1004] = v
ds = gdal.GetDriverByName("GTiff").Create(os.path.join(D, "img.tif"), 2000, 2000, 3, gdal.GDT_Byte)
ds.SetGeoTransform((X, 1, 0, Y + 2000, 0, -1))
s = osr.SpatialReference()
s.ImportFromEPSG(31981)
ds.SetProjection(s.ExportToWkt())
[ds.GetRasterBand(k + 1).WriteArray(a[k].clip(0, 255).astype(np.uint8)) for k in range(3)]
ds = None
im = QgsRasterLayer(os.path.join(D, "img.tif"), "img")
modelo = Revisor(os.path.join(D, "x")).modelos["2.0"]["atributos"]
c = QgsVectorLayer("LineString?crs=EPSG:31981&field=id:string&field=observacao:string" + "".join(f"&field={m['nome']}:{'string' if 'char' in m['tipo'] else 'integer'}" for m in modelo), "infra_via_deslocamento_l", "memory")
QgsProject.instance().addMapLayers([im, c])


def via(i, pts, **at):
    f = QgsFeature(c.fields())
    f.setGeometry(QgsGeometry.fromWkt("LineString(" + ", ".join(f"{X + x} {Y + y}" for x, y in pts) + ")"))
    for k, v in dict(dict(id=str(i), tipo=3, revestimento=1, nr_faixas="1", nr_pistas="1", canteiro_divisorio=2), **at).items():
        f[k] = v
    c.dataProvider().addFeature(f)


via(1, [(0, 1008), (900, 1008)])                              # 8 m ao norte da estrada
via(2, [(900, 1008), (1000, 1008)])
via(3, [(1000, 1008), (2000, 1000)], observacao="duvida: a ponte ainda existe?")
via(4, [(1000, 0), (1000, 920)])                              # em cima da estrada
via(5, [(1000, 920), (1000, 1008)])
via(6, [(900, 1008), (1000, 920)])                            # atalho de 133 m: triângulo de 4.400 m²
m = QgsVectorLayer("Polygon?crs=EPSG:31981", "moldura", "memory")
f = QgsFeature()
f.setGeometry(QgsGeometry.fromWkt(f"Polygon(({X} {Y}, {X + 2000} {Y}, {X + 2000} {Y + 2000}, {X} {Y + 2000}, {X} {Y}))"))
m.dataProvider().addFeature(f)
QgsProject.instance().addMapLayer(m)
for escala, espera, lado in ((50000, True, 1200), (25000, False, 600)):   # 2 mm²: 5.000 m² em 1:50.000 e 1.250 m² em 1:25.000
    r = Revisor(os.path.join(D, str(escala)), escala=escala)
    r.definir(vias=c.id(), imagem="img", area=m.id())
    assert r.janelas()["lado_m"] == lado, r.janelas()["lado_m"]
    r.verificar()
    cod = [(x["cod"], x["vias"], x["sit"]) for x in r.est["ap"]]
    assert ("D01", [3], "triar") in cod, cod
    assert any(k == "R11" for k, _, _ in cod) == espera, cod
r.medir()
fora = {x["vias"][0] for x in r.est["ap"] if x["cod"] == "I01"}
assert 1 in fora and 4 not in fora, fora
print("fora da via na estrada de terra:", sorted(fora))
print("TUDO CERTO")
sys.stdout.flush()
os._exit(0)
