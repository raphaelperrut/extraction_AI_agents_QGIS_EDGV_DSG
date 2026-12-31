# -*- coding: utf-8 -*-
"""Teste sem internet: bairro simulado entre uma ferrovia e um córrego, com casas de um lado só da última rua.

Rode no Python do QGIS. Para guardar os arquivos (o teste do revisor usa), passe uma pasta: teste_sintetico.py <pasta>
"""
import json
import os
import sqlite3
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np
from osgeo import gdal, osr
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorFileWriter,
                       QgsVectorLayer)
app = QgsApplication([], False)
app.initQgis()
try:                                                    # com o DSGTools à mão, o teste roda também as duas rotinas finais
    from processing.core.Processing import Processing
    Processing.initialize()
    from DsgTools.core.DSGToolsProcessingAlgs.dsgtoolsProcessingAlgorithmProvider import DSGToolsProcessingAlgorithmProvider
    dsg = DSGToolsProcessingAlgorithmProvider()
    TEM = QgsApplication.processingRegistry().addProvider(dsg)
except Exception as x:
    TEM = False
    print("sem DSGTools:", x)
from edif_dsg import Edificada  # noqa: E402
from edif_dsg import faces as G  # noqa: E402
from edif_dsg.base import GOOGLE, eh_osm, tipo_imagem  # noqa: E402
D = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
os.makedirs(D, exist_ok=True)
X0, Y0, L, R = 740000.0, 7736000.0, 1200, 0.5          # EPSG:31981, 1,2 x 1,2 km
P = QgsProject.instance()

# ruas: 5 na vertical e 5 na horizontal, quadras de 100 x 90 m; a quadra do meio é praça sem casa; a leste da última rua, uma fileira de casas e depois pasto
VX, HY = [300 + 100 * i for i in range(5)], [300 + 90 * i for i in range(5)]
vias = [[(x, 300), (x, 660)] for x in VX] + [[(300, y), (700, y)] for y in HY]
nos = []
for p in vias:                                          # quebra nos cruzamentos, como manda a subfase de vias
    (a, b), (c, d) = p
    q = [(a, y) for y in HY] if a == c else [(x, b) for x in VX]
    nos += [[u, v] for u, v in zip(q, q[1:])]
nos += [[(700, 660), (700, 1200)], [(0, 300), (300, 300)]]
ferrovia, rio = [[(0, 240), (1200, 240)]], [[(150, 1200), (180, 800), (140, 500), (160, 240), (170, 0)]]

rng = np.random.default_rng(1)
n = int(L / R)
img = np.empty((n, n, 3), np.float32)
img[:] = (120, 135, 85)                                 # pasto


def pinta(x0, y0, x1, y1, cor):
    img[int((L - y1) / R):int((L - y0) / R), int(x0 / R):int(x1 / R)] = cor


casas = [(i, j) for i in range(4) for j in range(4) if (i, j) != (1, 1)]
lotes = [(VX[i] + 8 + 14 * a, HY[j] + b) for i, j in casas for a in range(6) for b in (8, 34, 60)] + [(708, 300 + 15 * k) for k in range(24)]
for x, y in lotes:
    c = ((225, 220, 215), (215, 150, 125), (195, 195, 200))[rng.integers(3)]
    pinta(x - 1, y - 6, x + 13, y + 20, (125, 100, 80))  # quintal
    pinta(x, y, x + 11, y + 12, c)                      # telhado de duas águas, com a sombra em volta e um puxadinho
    pinta(x, y + 6, x + 11, y + 12, [z * .75 for z in c])
    pinta(x, y - 2, x + 11, y, (40, 40, 40))
    pinta(x + 5, y, x + 6.5, y + 12, (45, 45, 45))
    pinta(x + 11, y, x + 12.5, y + 12, (45, 45, 45))
    pinta(x + 2, y + 15, x + 8, y + 19, (185, 180, 175))
    pinta(x + 2, y + 13.5, x + 8, y + 15, (45, 45, 45))
for p in nos + ferrovia:
    (a, b), (c, d) = p
    pinta(min(a, c) - 4, min(b, d) - 4, max(a, c) + 4, max(b, d) + 4, (150, 110, 85))
img = np.clip(img + rng.normal(0, 5, img.shape), 0, 255).astype(np.uint8)
s = osr.SpatialReference()
s.ImportFromEPSG(31981)
ds = gdal.GetDriverByName("GTiff").Create(os.path.join(D, "imagem.tif"), n, n, 3, gdal.GDT_Byte)
ds.SetGeoTransform((X0, R, 0, Y0 + L, 0, -R))
ds.SetProjection(s.ExportToWkt())
for i in range(3):
    ds.GetRasterBand(i + 1).WriteArray(img[:, :, i])
ds = None
r = QgsRasterLayer(os.path.join(D, "imagem.tif"), "imagem")
P.addMapLayer(r)
t = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31981"), QgsCoordinateReferenceSystem("EPSG:4674"), P)
for nome, ls in (("infra_via_deslocamento_l", nos), ("infra_ferrovia_l", ferrovia), ("elemnat_trecho_drenagem_l", rio)):
    m = QgsVectorLayer("MultiLineString?crs=EPSG:4674", nome, "memory")
    fs = []
    for p in ls:
        g = QgsGeometry.fromPolylineXY([QgsPointXY(X0 + a, Y0 + b) for a, b in p])
        g.transform(t)
        g.convertToMultiType()
        f = QgsFeature()
        f.setGeometry(g)
        fs.append(f)
    m.dataProvider().addFeatures(fs)
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName = "GPKG"
    QgsVectorFileWriter.writeAsVectorFormatV3(m, os.path.join(D, nome + ".gpkg"), P.transformContext(), o)
    P.addMapLayer(QgsVectorLayer(os.path.join(D, nome + ".gpkg"), nome, "ogr"))

# passagem fina: liga dois blocos, ou dois pontos do mesmo bloco em volta de um vazio; bico de um lado só e ligação larga não contam
def q_(x0, y0, x1, y1):
    return QgsGeometry.fromPolygonXY([[QgsPointXY(a, b) for a, b in ((x0, y0), (x1, y0), (x1, y1), (x0, y1), (x0, y0))]])


blocos = [q_(0, 0, 200, 300), q_(300, 0, 500, 300)]
for nome, extra, certo in (("ligação de 30 m", [q_(200, 100, 300, 130)], 1), ("de 80 m", [q_(200, 100, 300, 180)], 0), ("bico", [q_(200, 100, 260, 130)], 0),
                           ("em volta de um vazio", [q_(200, 100, 300, 130), q_(200, 200, 300, 300)], 1), ("nenhuma", [], 0)):
    assert len(G.passagens(G.une_faces(blocos + extra), 50)) == certo, nome
e = Edificada(os.path.join(D, "tarefa"))
print(e.criar_banco(os.path.join(D, "banco.gpkg"))["modelo"])
b = t.transformBoundingBox(r.extent().buffered(-30))
area = [b.xMinimum(), b.yMinimum(), b.xMaximum(), b.yMaximum()]
with open(os.path.join(D, "area.json"), "w") as f:
    json.dump(area, f)
# imagem: Google e quadros da internet só com o teste dito; nada de misturar com a de produção
assert "erro" in e.imagem_google() and e.est["imagem"] is None
xyz = QgsRasterLayer("type=xyz&url=https://exemplo.invalid/{z}/{x}/{y}.png&zmin=0&zmax=19", "quadros", "wms")
wms = QgsRasterLayer("crs=EPSG:4326&format=image/png&layers=a&styles=&url=https://exemplo.invalid/wms", "wms", "wms")
assert tipo_imagem(xyz) == ("quadros XYZ da internet", False) and tipo_imagem(wms) == ("WMS", True) and tipo_imagem(r) == ("arquivo local", True)
P.addMapLayer(xyz)
assert "erro" in e.definir(imagem="quadros") and "erro" in e._usa_imagem(QgsRasterLayer(GOOGLE, "Imagem", "wms"))
s = e.definir(imagem="imagem", area=area)
assert "erro" not in s and "aviso" not in s, s
assert "erro" in e.definir(imagem="quadros", teste=True), "misturou imagem de teste com a de produção"


def camada_pol(nome, caixas, campo="nome"):
    """Camada em memória com retângulos [x0, y0, x1, y1], em metros a partir do canto da área."""
    c = QgsVectorLayer(f"Polygon?crs=EPSG:31981&field={campo}:string", nome, "memory")
    for b in caixas:
        q = QgsFeature(c.fields())
        q.setGeometry(q_(X0 + b[0], Y0 + b[1], X0 + b[2], Y0 + b[3]))
        c.dataProvider().addFeature(q)
    c.updateExtents()
    P.addMapLayer(c)
    return c


# OpenStreetMap não serve de limite, com qualquer nome de camada
osm = QgsVectorLayer("LineString?crs=EPSG:31981&field=osm_id:string", "ruas", "memory")
P.addMapLayer(osm)
assert eh_osm(osm) and not eh_osm(P.mapLayersByName("infra_via_deslocamento_l")[0])
assert "erro" in e.definir(linhas={"R": ["ruas"]})
e.definir(linhas=dict())
# curva de nível no projeto não muda nada e não serve de limite: do lado leste do bairro só há ela, e o delimitador é obrigatório
n_ = len(e._faces())
curva = QgsVectorLayer("LineString?crs=EPSG:31981&field=cota:integer", "elemnat_curva_nivel_l", "memory")
q = QgsFeature(curva.fields())
q.setGeometry(QgsGeometry.fromPolylineXY([QgsPointXY(X0 + a, Y0 + b) for a, b in ((700, 300), (726, 300), (726, 660), (700, 660))]))
curva.dataProvider().addFeature(q)
curva.updateExtents()
P.addMapLayer(curva)
assert e.linhas()["curvas_de_nivel_ignoradas"] == ["elemnat_curva_nivel_l"]
e._lim = e._fa = None
assert len(e._faces()) == n_, "a curva de nível fechou polígono"
assert "erro" in e.definir(linhas={"O": ["elemnat_curva_nivel_l"]})
e.definir(linhas=dict())
QgsVectorFileWriter.writeAsVectorFormatV3(curva, os.path.join(D, "curva.gpkg"), P.transformContext(), o)
P.removeMapLayer(curva.id())
q = e.linhas()
assert not q["quase_ligadas"] and not q["camadas_que_faltam"], q
s = e.sugerir()
print("sugerir:", s["edificadas"], "edificadas,", s["nao_edificadas"], "não,", len(s["por_decidir"]), "por decidir")
assert s["edificadas"] >= 12 and s["edificadas"] + len(s["por_decidir"]) == 15, s
if s["por_decidir"]:                                    # o que o programa não decide, quem olha decide
    e.edificada([x["id"] for x in s["por_decidir"]])
furo = e.furos()
assert len(furo) == 1 and furo[0]["situacao"] == "preencher" and abs(furo[0]["m2"] - 9000) < 100, furo      # a praça é furo pequeno
assert e.preencher_furos()["restam"] == []
# a fileira de casas a leste da última rua: delimitador com pontas a 6 m da rua, que têm de ser puxadas até ela
d = e.delimitar([(X0 + 706, Y0 + 290), (X0 + 726, Y0 + 296), (X0 + 726, Y0 + 668), (X0 + 706, Y0 + 672)])
print("delimitar:", d["pontas"], d["faces_ao_lado"])
assert d["pontas"] == ["vias", "vias"] and len(d["faces_ao_lado"]) == 2, d
f = e._faces()
peq = min((int(k) for k in d["faces_ao_lado"]), key=lambda k: f[k]["m2"])
e.edificada([peq], motivo="fileira de casas")
e.nao_edificada([k for k, x in e._faces().items() if x["v"] is None], "pasto")
assert not e.furos(), e.furos()
v = e.validar()
print("validar:", v["erros"], "erros,", v["incomuns"], "a confirmar", [x["descricao"] for x in v["exemplos"]])
e.justificar([x["centro"] for x in v["exemplos"] if x["tipo"] == "imagem"], "simulado") if v["erros"] else None
assert e.validar()["erros"] == 0
e.marcar_vista(list(e.janelas()["centros"]))
assert e.duvida(next(k for k, x in e._faces().items() if x["v"] is True), "simulada, confira") == {"duvidas": 1}
g = e.gravar(salvar=True)
assert sum("duvida: simulada, confira" in str(f["observacao"]) for c in e._camadas_gravadas() if c and c.fields().indexOf("observacao") >= 0 for f in c.getFeatures()) == 1, "a dúvida tem de ir para a feição"
print("gravar:", g["feicoes"], g["vertices_postos"], g["conferencia"])
z = g["rotinas_dsgtools"]
if TEM:
    print("rotinas do DSGTools:", z)
    assert z["ok"], z
    d_ = P.mapLayersByName("cobter_area_edificada_a")[0]   # estraga o polígono gravado: repete um vértice e tira outro, que era compartilhado
    f = next(d_.getFeatures())
    h = QgsGeometry(f.geometry())
    p = h.vertexAt(2)
    h.insertVertex(p.x(), p.y(), 2)
    h.deleteVertex(6)
    assert d_.startEditing() and d_.changeGeometry(f.id(), h)
    z = e.rotinas_dsgtools()
    assert z["achados"]["geometrias_invalidas"] == 1 and z["achados"]["vertices_nao_compartilhados"] and z["ok"], z
    assert d_.commitChanges()
else:
    assert "erro" in z, z
q = e.conferir()
assert q["ok"] and q["poligonos"] == q["centroides"] == 1 and q["faces_unidas"] == 17 and not q["furos_m2"] and not g["pontas_sem_vertice"]
DEL, CEN, POL = "delimitador_area_edificada_l", "centroide_area_edificada_p", "cobter_area_edificada_a"


def conta():
    return {n: P.mapLayersByName(n)[0].featureCount() for n in (DEL, CEN, POL)}


def corretor(nome, delim=1):
    c = Edificada(os.path.join(D, nome))
    c.definir(imagem="imagem", area=area, banco=DEL)
    s = c.carregar_do_destino()
    assert s["edificadas"] == 17 and s["delimitadores"] == delim and s["por_decidir"] == 0, s
    return c


# modo corretor: relê o banco e tem de dar a mesma coisa; regravar troca as feições, não duplica, com id vazio inclusive; o que é de fora da área fica
cc = P.mapLayersByName(CEN)[0]
f = next(cc.getFeatures())
longe = QgsFeature(cc.fields())
longe.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(area[2] + .05, area[3] + .05)))
longe["assentamento_precario"] = 2
assert cc.startEditing() and cc.changeAttributeValue(f.id(), cc.fields().indexOf("id"), None) and cc.addFeature(longe) and cc.commitChanges()
dd = P.mapLayersByName(DEL)[0]                          # vértice duplicado no banco: o corretor tira
f = next(dd.getFeatures())
v = f.geometry().vertexAt(1)
assert dd.startEditing() and dd.insertVertex(v.x(), v.y(), f.id(), 1) and dd.commitChanges()
c = corretor("corretor")
assert not c.est["por_quadra"]
for vez in range(3):
    if vez == 2:                                        # outra tarefa sobre o mesmo banco
        c = corretor("corretor2")
    r = c.gravar(mesmo_com_pendencias=True, salvar=True)
    assert "erro" not in r and r["conferencia"]["ok"] and conta() == {DEL: 1, CEN: 2, POL: 1}, (vez, conta(), r)
f = next(dd.getFeatures())
g = QgsGeometry(f.geometry())       # com nome: o QGIS fecha se a geometria for temporária
v = [(q.x(), q.y()) for q in g.vertices()]
assert all(a != b for a, b in zip(v, v[1:]))
# um centroide por quadra, como o workflow do DSGTools pede, e de volta
r = c.gravar(mesmo_com_pendencias=True, salvar=True, por_quadra=True, poligonos=False)
assert r["conferencia"]["com_centroide"] == 17 and r["conferencia"]["ok"] and conta() == {DEL: 1, CEN: 18, POL: 1}, (conta(), r)
c = corretor("corretor3")
assert c.est["por_quadra"]
r = c.gravar(mesmo_com_pendencias=True, salvar=True, por_quadra=True)
assert r["conferencia"]["ok"] and conta() == {DEL: 1, CEN: 18, POL: 1}, (conta(), r)
assert cc.startEditing() and cc.deleteFeatures([q.id() for q in cc.getFeatures() if q.geometry().asPoint().x() > area[2]]) and cc.commitChanges()
a, b = sqlite3.connect(os.path.join(D, "banco.gpkg")), sqlite3.connect(os.path.join(D, "banco_por_quadra.gpkg"))
a.backup(b)                                             # o teste do revisor usa os dois; cópia pelo SQLite, para levar o que está no -wal
a.close()
b.close()
assert cc.startEditing() and cc.addFeature(longe) and cc.commitChanges()
# fontes do atributo: a mais forte vale, em qualquer ordem de chamada, e a divergência fica escrita
camada_pol("favelas_oficial", [(300, 300, 400, 390)])
camada_pol("favelas_carta", [(300, 300, 400, 390), (400, 300, 500, 390)])
camada_pol("favelas_osm", [(300, 300, 400, 390), (500, 300, 600, 390)], "osm_id")
FT = dict(oficial=("favelas_oficial", "IBGE simulado", "oficial"), carta=("favelas_carta", "carta simulada", "carta"), osm=("favelas_osm", "OSM simulado", "nao_oficial"))
for i, ordem in enumerate((("oficial", "carta", "osm"), ("osm", "carta", "oficial"), ("carta", "oficial", "osm"))):
    z = corretor(f"fontes{i}")
    assert "erro" in z.precario_da_fonte("favelas_osm", "x", "oficial") and "erro" in z.edificada([1], precario=1)
    for n in ordem:
        assert "erro" not in z.precario_da_fonte(*FT[n])
    sim = [x for x in z._faces().values() if x.get("precario") == 1]
    assert len(sim) == 1 and "IBGE simulado (dado oficial)" == sim[0]["fonte_precario"], (ordem, sim)
    assert len(z.est["divergencias"]) == 2 and "carta simulada" in str(z.est["divergencias"]), (ordem, z.est["divergencias"])
    k = next(k for k, x in z._faces().items() if x.get("precario") == 1)
    assert z.edificada([k], precario=2, fonte="OSM", tipo="nao_oficial")["divergencias"] and z._faces()[k]["precario"] == 1
    assert "divergencias" in z.edificada([k], precario=2, fonte="operador", tipo="operador") and z._faces()[k]["precario"] == 2
    z.relatorio()
print("fontes: oficial, carta antiga e não oficial, nas três ordens de chamada")
# atributo diferente não une: a quadra de assentamento precário fica separada, com o centroide dela
k = next(k for k, x in c._faces().items() if x["v"] is True and x["m2"] > 5000)
c.edificada([k], precario=1, motivo="simulado", fonte="simulado", tipo="operador")
r = c.gravar(mesmo_com_pendencias=True, salvar=True)
n = r["conferencia"]
print("com uma quadra precária:", r["feicoes"], n)
assert n["ok"] and n["poligonos"] == n["centroides"] >= 2 and n["area_ha"] == q["area_ha"], n
c = corretor("corretor4")
k = next(k for k, x in c._faces().items() if x.get("precario") == 1)
c.edificada([k], precario=2, motivo="simulado", fonte="simulado", tipo="operador")
r = c.gravar(mesmo_com_pendencias=True, salvar=True)
assert r["conferencia"]["ok"] and conta() == {DEL: 1, CEN: 2, POL: 1}, (conta(), r)
print("regravado no modo corretor, unido e por quadra, sem repetir feição:", conta())
assert cc.startEditing() and cc.deleteFeatures([q.id() for q in cc.getFeatures() if q.geometry().asPoint().x() > area[2]]) and cc.commitChanges()
print("Teste concluído sem erro. Arquivos em", D)
sys.stdout.flush()
os._exit(0)
