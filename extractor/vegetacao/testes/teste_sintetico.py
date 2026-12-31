# -*- coding: utf-8 -*-
"""Teste sem internet: terreno simulado com mata, cerrado, campo, lavoura e brejo, fechado por ferrovia, via, rio, açude e área edificada.

Rode no Python do QGIS. Para guardar os arquivos (o teste do revisor usa), passe uma pasta: teste_sintetico.py <pasta>
"""
import json
import math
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
from veg_dsg import Vegetacao  # noqa: E402
from veg_dsg.comum import NOMES  # noqa: E402
D = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
os.makedirs(D, exist_ok=True)
X0, Y0, L = 740000.0, 7736000.0, 1600                  # EPSG:31981, 1,6 x 1,6 km, 1 m por pixel
P = QgsProject.instance()

# ferrovia de cima até a via; via de lado a lado; rio de cima até a via; açude e vila
rio = [(1200, 1600), (1230, 1300), (1180, 1000), (1200, 600)]
linhas = dict(infra_ferrovia_l=[[(600, 1600), (600, 600)]], infra_via_deslocamento_l=[[(0, 600), (600, 600)], [(600, 600), (1200, 600)], [(1200, 600), (1600, 600)]], elemnat_trecho_drenagem_l=[rio])
acude, vila = [(200, 150), (420, 130), (450, 300), (230, 330), (200, 150)], [(1300, 0), (1600, 0), (1600, 300), (1300, 300), (1300, 0)]
areas = dict(cobter_massa_dagua_a=[acude], cobter_area_edificada_a=[vila])


def verdade(x, y):
    """Código do tipo no terreno simulado. O limite entre cerrado e campo não segue linha nenhuma; o da mata é a ferrovia."""
    xr = np.interp(y, [600, 1000, 1300, 1600], [1200, 1180, 1230, 1200])
    curva = 1050 + 60 * np.sin(x / 90)
    norte = np.where(x < 600, 601, np.where(x < xr, np.where(y > curva, 701, 901), 601))
    sul = np.where(x < 800, 197, 198)
    return np.where(y > 600, norte, np.where(np.hypot(x - 580, y - 230) < 170, 301, sul))      # brejo redondo, encostado no açude


xx, yy = np.meshgrid(np.arange(L) + .5, L - np.arange(L) - .5)
T = verdade(xx, yy)
rng = np.random.default_rng(1)
grao = rng.normal(0, 1, (L // 4, L // 4)).repeat(4, 0).repeat(4, 1).astype(np.float32)  # copas de uns 4 m
img = np.zeros((L, L, 3), np.float32)
for t, cor, g in ((601, (40, 55, 38), 12), (701, (95, 92, 65), 20), (901, (125, 138, 88), 4), (197, (120, 92, 62), 3), (198, (110, 135, 70), 4), (301, (48, 72, 58), 3)):
    m = T == t
    img[m] = np.array(cor) + g * grao[m][:, None]
img[(T == 197) & ((xx + .4 * yy) % 12 < 5)] *= .85     # fileiras de plantio
img[(np.abs(yy - 600) < 5) | ((np.abs(xx - 600) < 4) & (yy > 600))] = (150, 110, 85)
img[(xx > 210) & (xx < 440) & (yy > 140) & (yy < 315)] = (40, 60, 80)
img[(xx > 1300) & (yy < 300)] = (190, 180, 175)
img = np.clip(img + rng.normal(0, 2, img.shape), 0, 255).astype(np.uint8)
s = osr.SpatialReference()
s.ImportFromEPSG(31981)
ds = gdal.GetDriverByName("GTiff").Create(os.path.join(D, "imagem.tif"), L, L, 3, gdal.GDT_Byte)
ds.SetGeoTransform((X0, 1, 0, Y0 + L, 0, -1))
ds.SetProjection(s.ExportToWkt())
for i in range(3):
    ds.GetRasterBand(i + 1).WriteArray(img[:, :, i])
ds = None
P.addMapLayer(QgsRasterLayer(os.path.join(D, "imagem.tif"), "imagem"))
t = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31981"), QgsCoordinateReferenceSystem("EPSG:4674"), P)
for nome, fs in list(linhas.items()) + list(areas.items()):
    m = QgsVectorLayer(("MultiLineString" if nome in linhas else "MultiPolygon") + "?crs=EPSG:4674", nome, "memory")
    for p in fs:
        q = [QgsPointXY(X0 + x, Y0 + y) for x, y in p]
        g = QgsGeometry.fromPolylineXY(q) if nome in linhas else QgsGeometry.fromPolygonXY([q])
        g.transform(t)
        g.convertToMultiType()
        f = QgsFeature()
        f.setGeometry(g)
        m.dataProvider().addFeatures([f])
    arq, o = os.path.join(D, nome + ".gpkg"), QgsVectorFileWriter.SaveVectorOptions()
    o.layerName = nome
    QgsVectorFileWriter.writeAsVectorFormatV3(m, arq, P.transformContext(), o)
    c = QgsVectorLayer(arq, nome, "ogr")
    assert c.isValid() and c.featureCount() == len(fs)
    P.addMapLayer(c)
a, b = t.transform(QgsPointXY(X0 + 20, Y0 + 20)), t.transform(QgsPointXY(X0 + L - 20, Y0 + L - 20))
area = [a.x(), a.y(), b.x(), b.y()]
with open(os.path.join(D, "area.json"), "w") as f:
    json.dump(area, f)

v = Vegetacao(os.path.join(D, "trabalho"))
banco = os.path.join(D, "banco.gpkg")
for z in (banco, os.path.join(D, "trabalho", "estado.json")):
    if os.path.exists(z):
        os.remove(z)
v = Vegetacao(os.path.join(D, "trabalho"))
assert "erro" in v.imagem_google(), "sem teste=True o Google não abre"
P.addMapLayer(QgsRasterLayer("type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}&zmin=0&zmax=20", "satelite", "wms"))
assert "erro" in v.definir(imagem="satelite") and not v.est["imagem"], "nem aberto pelo operador"
P.addMapLayer(QgsVectorLayer("LineString?crs=EPSG:4674", "osm_vias", "memory"))
assert "erro" in v.definir(area=area, linhas={"R": ["osm_vias"]}) and v.est["camadas_limite"] is None, "geometria do OSM não fecha polígono"
# curva de nível é relevo: aberta no projeto não fecha nada, e como linha é recusada, mesmo com outro nome
cn = QgsVectorLayer("LineString?crs=EPSG:4674&field=cota:integer&field=indice:integer", "elemnat_curva_nivel_l", "memory")
f, g = QgsFeature(cn.fields()), QgsGeometry.fromPolylineXY([QgsPointXY(X0 - 50, Y0 + 900), QgsPointXY(X0 + 800, Y0 + 1000), QgsPointXY(X0 + L + 50, Y0 + 850)])
g.transform(t)
f.setGeometry(g)
cn.dataProvider().addFeatures([f])
P.addMapLayer(cn)
assert "erro" in v.definir(area=area, linhas={"O": ["elemnat_curva_nivel_l"]}) and v.est["camadas_limite"] is None
cn.setName("linhas_oeste")
assert "erro" in v.definir(area=area, linhas={"R": ["linhas_oeste"]}), "reconhecida pelos atributos"
cn.setName("elemnat_curva_nivel_l")
r = v.definir(imagem="imagem", area=area, bioma="cerrado")
assert "erro" not in r, r
r = v.criar_banco(banco)
assert "erro" not in r, r
r = v.segmentar()
assert "erro" not in r, r
assert v.linhas()["curvas_de_nivel_ignoradas"] == ["elemnat_curva_nivel_l"] and not any("curva" in x for x in v.linhas()["camadas"])
g = v._grade()                                          # quem usa o agente olha a imagem; aqui a resposta vem do terreno simulado
_, x0, y1 = v._celulas()
por = {}
for k in np.unique(g[g > 0]).tolist():
    j, i = np.nonzero(g == k)
    x, y = x0 + (i + .5) * 10 - X0, y1 - (j + .5) * 10 - Y0
    u, n = np.unique(verdade(x, y), return_counts=True)
    por.setdefault(int(u[n.argmax()]), []).append(k)
assert set(por) == {601, 701, 901, 197, 198, 301}, por
for tipo, ks in por.items():
    v.classificar(ks, tipo, "terreno simulado")
r = v.delimitar_regioes()
assert "erro" not in r, r
v.absorver_pequenas()
v.limpar()
v.marcar_vista(list(v.janelas()["centros"]))
r = v.validar()
print("validação:", r["resumo"])
assert r["erros"] == 0, r
assert v.duvida(list(v._faces())[0], "simulada, confira") == {"duvidas": 1}
r = v.gravar(salvar=True)
assert sum("duvida: simulada, confira" in str(f["observacao"]) for c in v._camadas_gravadas() if c and c.fields().indexOf("observacao") >= 0 for f in c.getFeatures()) == 1, "a dúvida tem de ir para a feição"
assert "erro" not in r and r["conferencia"]["ok"], r
s = v.resumo()
print("resumo:", json.dumps(s, ensure_ascii=False))
assert s["contorno_pct"].get(NOMES["F"], 0) > 0 and s["contorno_pct"].get(NOMES["H"], 0) > 0, "ferrovia e rio têm de fechar polígonos"
fs = v._faces()


def em(x, y):
    p = QgsGeometry.fromPointXY(QgsPointXY(X0 + x, Y0 + y))
    return next((k, f) for k, f in fs.items() if f["g"].contains(p))


assert em(300, 1200)[1]["v"] == 601 and em(900, 1500)[1]["v"] == 701 and em(900, 800)[1]["v"] == 901 and em(300, 450)[1]["v"] == 197 and em(1000, 300)[1]["v"] == 198
assert em(580, 230)[1]["v"] == 301
assert em(300, 230)[1]["v"] == em(1450, 150)[1]["v"] == "mascara", "açude e vila não recebem vegetação"
com = sqlite3.connect(banco)
n = {c: com.execute(f"select count(*) from {c}").fetchone()[0] for c in ("delimitador_vegetacao_l", "centroide_vegetacao_p", "cobter_vegetacao_a", "elemnat_terreno_sujeito_inundacao_a")}
tsi = com.execute("select visivel, observacao from elemnat_terreno_sujeito_inundacao_a").fetchall()
com.close()
print("no banco:", n)
assert tsi == [(1, "Brejo/pântano")], "onde há brejo há terreno sujeito a inundação"
assert abs(s["terreno_sujeito_a_inundacao"]["ha"] - s["por_tipo"]["Brejo/pântano"]["ha"]) < .01
assert n["centroide_vegetacao_p"] == n["cobter_vegetacao_a"] == s["centroides"]
# o delimitador entre cerrado e campo tem de acompanhar a curva simulada
d = [abs(p[1] - Y0 - (1050 + 60 * math.sin((p[0] - X0) / 90))) for x in v.est["delim"].values() for p in x["pts"] if 640 < p[0] - X0 < 1150 and p[1] - Y0 > 700]
print(f"delimitador cerrado e campo: {len(d)} vértices, desvio médio {np.mean(d):.1f} m, maior {max(d):.1f} m")
assert np.mean(d) < 12
assert min(abs(p[0] - X0 - 600) for x in v.est["delim"].values() for p in x["pts"][1:-1] if p[1] - Y0 > 600) > 5, "não se desenha delimitador por cima da ferrovia"

# um polígono, um centroide: dois tipos na mesma face não passam
k = em(900, 800)[0]
r = v.excluir([list(v.est["delim"])[0]], "teste")
assert v.validar(False)["erros"] > 0, "sem o delimitador, a face ficou com dois tipos e a validação tem de acusar"
assert "erro" in v.gravar(), "e gravar() tem de recusar"
v.desfazer()
assert v.validar(False)["erros"] == 0

# terreno sujeito a inundação fora do brejo: pequeno não passa, encostado no brejo une, e o atributo da vegetação acompanha


def quadro(a, b, c, d):
    return [(X0 + x, Y0 + y) for x, y in ((a, b), (c, b), (c, d), (a, d))]


r = v.desenhar_tsi(quadro(1000, 700, 1060, 760), "teste")
assert r["menor_que_o_minimo"] and v.validar(False)["resumo"].get("tsi") == 1
assert v.excluir_tsi(r["id"], "teste")["apagados"] == 1 and v.validar(False)["erros"] == 0
k = em(1000, 300)[0]
r = v.desenhar_tsi(quadro(700, 25, 1600, 595), "várzea", "fonte de teste 2026")
assert v._faces()[k]["inund"] == 1 and r["faces_que_passaram_a_sim"] == [k] and len(v._tsi()) == 1, r
assert v.gravar(salvar=True)["conferencia"]["ok"]
com = sqlite3.connect(banco)
assert [x for x, in com.execute("select observacao from elemnat_terreno_sujeito_inundacao_a")] == ["Brejo/pântano; fonte de teste 2026"]
com.close()
w = Vegetacao(os.path.join(D, "corretor_tsi"))
w.definir(imagem="imagem", area=area, banco="delimitador_vegetacao_l")
w.carregar_do_destino()
assert len(w.est["tsi"]) == 1 and len(w._tsi()) == 1 and w._tsi()[0]["fontes"] == ["Brejo/pântano", "fonte de teste 2026"], w.tsi()
assert v.excluir_tsi(r["id"], "teste")["faces_que_voltaram_a_nao"] == [k]
# polígono de outra subfase, já no banco: a parte fora do brejo fica, e o conjunto sai unido
c = P.mapLayersByName("elemnat_terreno_sujeito_inundacao_a")[0]
assert v.gravar(salvar=True)["conferencia"]["ok"]
t2 = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31981"), c.crs(), P)
f, g = QgsFeature(c.fields()), QgsGeometry.fromPolygonXY([[QgsPointXY(*q) for q in quadro(650, 100, 1000, 300)]])
g.transform(t2)
g.convertToMultiType()
f.setGeometry(g)
f["id"], f["visivel"], f["observacao"] = "de-fora", 1, "hidrografia"
assert c.dataProvider().addFeatures([f])[0]
r = v.gravar(salvar=True)
assert r["conferencia"]["ok"] and r["feicoes"]["elemnat_terreno_sujeito_inundacao_a"] == 1 and c.featureCount() == 1, r
v.excluir_tsi(list(v.est["tsi"]), "teste")
assert v.gravar(salvar=True)["conferencia"]["ok"]

# mancha de cheia de uma fonte: a parte que passa da área é cortada, o que o brejo já cobre não se repete, e a água sai
m = QgsVectorLayer("Polygon?crs=EPSG:31981", "cheia", "memory")
f = QgsFeature()
f.setGeometry(QgsGeometry.fromPolygonXY([[QgsPointXY(*q) for q in quadro(100, 100, 1700, 590)]]))
m.dataProvider().addFeatures([f])
P.addMapLayer(m)
assert "erro" in v.inundacao_da_fonte("cheia", "OSM 2026"), "geometria do OSM não é copiada"
r = v.inundacao_da_fonte("cheia", "ANA 2026, teste")
assert "erro" in v.gravar(), "contorno de fonte tem de ser conferido na imagem"
v.conferir_tsi(r["novos"])
u = v._tsi()
assert len(u) == 1 and u[0]["fontes"] == ["Brejo/pântano", "ANA 2026, teste"] and not any(u[0]["g"].intersection(x).area() > 1 for x in v._agua), r
assert k in r["faces_que_passaram_a_sim"] and len(r["ficam_nao_pela_regra_oficial"]) == 1 and v.gravar(salvar=True)["conferencia"]["ok"], r
v.excluir_tsi(r["novos"], "teste")
# atributo: oficial, depois carta antiga, depois não oficial; a imagem não entra na fila
assert "erro" not in v.tipo([k], 195, "teste", fonte="IBGE 2023") and "erro" in v.tipo([k], 901, "teste", fonte="carta DSG 1980")
assert "erro" not in v.tipo([k], 197, "teste") and "erro" not in v.tipo([k], 195, "teste", fonte="OSM 2026") and "erro" not in v.tipo([k], 198, "teste", fonte="carta DSG 1980")
assert [v.ordem_da_fonte(x) for x in ("ANA 2024", "carta DSG 1980", "osm_vias", "banana", "imagem", "cosmo")] == [1, 2, 3, None, None, None]
assert v.gravar(salvar=True)["conferencia"]["ok"] and c.featureCount() == 1

# corretor: carrega do banco, troca um tipo, regrava, e a contagem não muda
w = Vegetacao(os.path.join(D, "corretor"))
w.definir(imagem="imagem", area=area, banco="delimitador_vegetacao_l")
r = w.carregar_do_destino()
assert r["por_decidir"] == 0 and w.validar(False)["erros"] == 0, (r, w.validar(False))
w.marcar_vista(list(w.janelas()["centros"]))
r = w.gravar(salvar=True)
com = sqlite3.connect(banco)
m = {c: com.execute(f"select count(*) from {c}").fetchone()[0] for c in n}
com.close()
print("depois de regravar:", m)
assert m == n and r["conferencia"]["ok"], r
# polígono que só fecha de um lado pela curva: sem o delimitador não está fechado, e gravar() recusa; desenhado, volta a fechar
u = Vegetacao(os.path.join(D, "curva"))
u.definir(imagem="imagem", area=area, banco="delimitador_vegetacao_l")
u.carregar_do_destino()
u.marcar_vista(list(u.janelas()["centros"]))
k = next(k for k, x in u.est["delim"].items() if len({y["v"] for y in u._faces().values() if y["v"] != "mascara" and y["g"].distance(QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in x["pts"]]).interpolate(50)) < .1}) == 2)
pts, antes = [list(q) for q in u.est["delim"][k]["pts"]], len(u._faces())
g = QgsGeometry.fromPolylineXY([QgsPointXY(*q) for q in pts])
g.transform(t)
f = QgsFeature(cn.fields())
f.setGeometry(g)
cn.dataProvider().addFeatures([f])
u.excluir([f"L{k}"], "só a curva de nível passa ali")
assert len(u._faces()) == antes - 1 and u.validar(False)["erros"] and "erro" in u.gravar(), "a curva não pode fechar o polígono"
u.desfazer()
assert len(u._faces()) == antes and u.validar(False)["erros"] == 0

# rotinas finais: sem o DSGTools o agente avisa que não rodaram; com ele, acha e corrige o que foi estragado de propósito
assert not r["rotinas_finais"]["rodou"] and "NÃO rodaram" in r["aviso"], r["rotinas_finais"]
try:
    from DsgTools.core.DSGToolsProcessingAlgs.dsgtoolsProcessingAlgorithmProvider import DSGToolsProcessingAlgorithmProvider
    from processing.core.Processing import Processing
    from qgis.core import QgsApplication
    Processing.initialize()
    prov = DSGToolsProcessingAlgorithmProvider()
    QgsApplication.processingRegistry().addProvider(prov)
except ImportError:
    print("DSGTools ausente: as rotinas finais só foram testadas no aviso.")
else:
    r = w.gravar(salvar=True)
    assert r["rotinas_finais"]["ok"] and r["conferencia"]["ok"], r
    c = P.mapLayersByName("cobter_vegetacao_a")[0]
    areas = {f.id(): f.geometry().area() for f in c.getFeatures()}
    c.startEditing()
    ds = [x.geometry() for x in P.mapLayersByName("delimitador_vegetacao_l")[0].getFeatures()]
    f, i, m = next((f, i, m) for f in c.getFeatures() for g in [f.geometry()] for i in range(3, g.constGet().nCoordinates())
                   for m in [QgsGeometry.fromPointXY(QgsPointXY((g.vertexAt(i - 1).x() + g.vertexAt(i).x()) / 2, (g.vertexAt(i - 1).y() + g.vertexAt(i).y()) / 2))]
                   if min(x.distance(m) for x in ds) < 1e-9)
    g = f.geometry()
    g.insertVertex(m.asPoint().x(), m.asPoint().y(), i)  # vértice que o delimitador não tem
    g.insertVertex(g.vertexAt(1), 1)  # vértice duplicado
    c.changeGeometry(f.id(), g)
    r = w.rotinas_finais(corrigir=False)
    assert not r["ok"] and r["geometria_invalida"]["depois"] and r["vertice_nao_compartilhado"]["depois"], r
    r = w.rotinas_finais()
    assert r["ok"] and r["geometria_invalida"]["feicoes_corrigidas"] == 1 and sum(r["vertice_nao_compartilhado"]["vertices_inseridos"].values()), r
    assert all(abs(f.geometry().area() - areas[f.id()]) < 1e-9 * areas[f.id()] for f in c.getFeatures()), "a forma não pode mudar"
    assert w.conferir()["ok"]
    print("rotinas finais do DSGTools:", r)
with open(os.path.join(D, "trabalho", "relatorio.md"), encoding="utf-8") as f:
    assert "TESTE" not in f.read(), "imagem local não é teste"
print("Teste concluído sem erro.")
sys.stdout.flush()
os._exit(0)
