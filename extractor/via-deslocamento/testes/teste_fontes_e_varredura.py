# -*- coding: utf-8 -*-
"""IBGE fora do ar, camada dada pelo caminho, varredura e pontas que param antes do cruzamento. Dados simulados, sem rede.

Uso: python teste_fontes_e_varredura.py <pasta vazia>
"""
import json
import os
import sys

import numpy as np
from osgeo import gdal, osr
from qgis.core import QgsApplication, QgsProject, QgsRasterLayer

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
pasta = os.path.abspath(sys.argv[1])
os.makedirs(pasta, exist_ok=True)
app = QgsApplication([], False)
app.initQgis()
from via_dsg import Via, fontes  # noqa: E402

n, p, x0, y0 = 1000, 5.0, 700000.0, 7705000.0
a = np.full((n, n), 90, np.uint8)
a[498:501] = 230
a[100:500, 498:501] = 230
tif = os.path.join(pasta, "imagem.tif")
d = gdal.GetDriverByName("GTiff").Create(tif, n, n, 1, 1)
d.SetGeoTransform((x0, p, 0, y0, 0, -p))
s = osr.SpatialReference()
s.ImportFromEPSG(31981)
d.SetProjection(s.ExportToWkt())
d.GetRasterBand(1).WriteArray(a)
d = None
QgsProject.instance().addMapLayer(QgsRasterLayer(tif, "qualquer nome"))
v = Via(os.path.join(pasta, "t"), escala=50000)
v.criar_banco(os.path.join(pasta, "b.gpkg"))
from qgis.core import QgsGeometry, QgsRectangle  # noqa: E402
g = QgsGeometry.fromRect(QgsRectangle(x0 + 100, y0 - 4900, x0 + 4900, y0 - 100))
g.transform(v._tr("EPSG:31981", "EPSG:4674"))
b = g.boundingBox()
r = v.definir(imagem=tif, destino="infra_via_deslocamento_l", area=[b.xMinimum(), b.yMinimum(), b.xMaximum(), b.yMaximum()])
assert "erro" not in r, r                                  # imagem pelo caminho do arquivo
try:
    v.definir(imagem="nao_existe.tif")
    raise SystemExit("aceitou camada que não existe")
except ValueError as x:
    assert "qualquer nome" in str(x)

# servidor responde XML de erro e o arquivo também não vem: para, com o motivo
chamadas = []
XML = b'<?xml version="1.0"?><ows:ExceptionReport><ows:ExceptionText>banco fora do ar</ows:ExceptionText></ows:ExceptionReport>'


def busca(u, corpo=None, espera=120):
    chamadas.append(u)
    if "geoservicos" in u:
        return XML
    raise RuntimeError("sem rede no teste")


v._busca = busca
fontes.IBGE_ZIP = "http://127.0.0.1:9/nada.zip"
r = v.baixar_ibge()
print(r)
assert r["erro"].startswith("PARE") and "banco fora do ar" in str(r["faltam"]) and len(chamadas) == 1, (r, chamadas)
assert v.desenhar([[[1, 1], [9, 9]]])["erro"].startswith("PARE") and v.gravar(mesmo_com_pendencias=True)["erro"].startswith("PARE")
v.seguir_sem_fontes("teste")

# via que para 60 m antes da outra: é acusada, não é cortada, e prolongar liga
xc, yc = x0 + 499.5 * p, y0 - 499.5 * p
v.desenhar([[[x0 + 90, yc], [x0 + 4910, yc]], [[xc, y0 - 600], [xc, yc + 60]]], tipo=3, revestimento=1)
assert "varredura" in v.gravar()["pendencias"]
with open(v._arq("osm.json"), "w", encoding="utf-8") as f:   # consulta já feita: uma via que a rede não tem
    t = v._tr(v.est["crs"], "EPSG:4326")
    from qgis.core import QgsPointXY  # noqa: E402
    q = [t.transform(QgsPointXY(x0 + 3500, y0 - k)) for k in (3000, 4500)]
    json.dump(dict(elements=[dict(type="node", id=i, lon=z.x(), lat=z.y()) for i, z in enumerate(q)] + [dict(type="way", id=7, nodes=[0, 1], tags=dict(highway="track"))]), f)
r = v.varrer()
print(r)
assert len(r["quadros"]) == 1 and len(r["olhar"]) == 1 and "OpenStreetMap" in r["olhar"][1], r
assert len(r["pontas"]["pontas_a_decidir"]) == 1 and os.path.exists(r["pontas"]["png"]), r
assert v.podar()["retiradas"] == 0
no = v._encontros()[0][0]
assert v.prolongar([no])["ligadas"] == [no] and not v._encontros()
assert max(len(l) for l in v.rede.liga().values()) == 3
v.ponta_certa([k for k, _, _, z in v._pontas() if not z])
for j in v.janelas()["centros"]:
    v.ver(janela=j)
v.finalizar_geometria()
g = v.gravar()
print({k: g.get(k) for k in ("erro", "vias", "pendencias")})
assert "erro" not in g and g["vias"] == 3, g
assert "erro" in v.ver(centro=(xc, yc), extra=[fontes.OSM_REF])
print("TUDO CERTO")
sys.stdout.flush()
os._exit(0)
