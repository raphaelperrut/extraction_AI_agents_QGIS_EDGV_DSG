# -*- coding: utf-8 -*-
"""Teste sem internet: terreno simulado de 3 x 3 km com campo, mina, linha de transmissão, subestação, pista, rio e área edificada.

Rode no Python do QGIS. Com o DSGTools instalado, testa também as rotinas finais; se ele não estiver na pasta de complementos, diga onde em DSGTOOLS=<pasta que contém DsgTools>. Para guardar os arquivos (o teste do revisor usa), passe uma pasta: teste_sintetico.py <pasta>
"""
import json
import math
import os
import shutil
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np
from osgeo import gdal, osr
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorFileWriter, QgsVectorLayer)
app = QgsApplication([], False)
app.initQgis()
from plan_dsg import Planimetria  # noqa: E402
D = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
shutil.rmtree(D, ignore_errors=True)
os.makedirs(D)
X0, Y0, L, R = 740000.0, 7736000.0, 3000, 0.6        # EPSG:31981, metros, metros por pixel
P, N = QgsProject.instance(), int(L / R)
CAMPO, QUADRA, SOLAR = ((600, 2300), 100, 64), ((2200, 500), 28, 16), ((900, 1500), 90, 40)
MINA = [(1900, 2300), (2150, 2250), (2250, 2450), (2050, 2600), (1880, 2500)]
TORRES = [(-200, 1000), (200, 1040), (600, 1080), (1000, 1120), (1400, 1160), (1800, 1200)]
SUB = [(1780, 1170), (1850, 1170), (1850, 1240), (1780, 1240)]
rng = np.random.default_rng(1)
grao = rng.normal(0, 1, (N // 5, N // 5)).repeat(5, 0).repeat(5, 1).astype(np.float32)
img = np.empty((N, N, 3), np.float32)
img[:] = (95, 105, 75)
img += 14 * grao[..., None]


def pinta(x0, y0, x1, y1, cor):
    img[int((L - y1) / R):int((L - y0) / R), int(x0 / R):int(x1 / R)] = cor


for ((cx, cy), a, b), cor in ((CAMPO, (70, 140, 60)), (QUADRA, (150, 90, 70)), (SOLAR, (35, 45, 80))):
    pinta(cx - a / 2, cy - b / 2, cx + a / 2, cy + b / 2, cor)
pinta(1900, 2300, 2200, 2550, (205, 180, 150))
pinta(2600, 0, 2800, 3000, (40, 60, 80))
pinta(100, 390, 1300, 420, (150, 150, 150))
img = np.clip(img + rng.normal(0, 2, img.shape), 0, 255).astype(np.uint8)
s = osr.SpatialReference()
s.ImportFromEPSG(31981)
for nome, m, tipo in (("imagem", img, gdal.GDT_Byte), ("mde", np.full((50, 50, 1), 520.0, np.float32), gdal.GDT_Float32)):
    ds = gdal.GetDriverByName("GTiff").Create(os.path.join(D, nome + ".tif"), m.shape[1], m.shape[0], m.shape[2], tipo)
    ds.SetGeoTransform((X0, L / m.shape[1], 0, Y0 + L, 0, -L / m.shape[0]))
    ds.SetProjection(s.ExportToWkt())
    for i in range(m.shape[2]):
        ds.GetRasterBand(i + 1).WriteArray(m[:, :, i])
    ds = None
    P.addMapLayer(QgsRasterLayer(os.path.join(D, nome + ".tif"), nome))
t = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31981"), QgsCoordinateReferenceSystem("EPSG:4674"), P)
for nome, p in (("infra_via_deslocamento_l", [(0, 700), (3000, 700)]), ("cobter_massa_dagua_a", [(2600, 0), (2800, 0), (2800, 3000), (2600, 3000), (2600, 0)]), ("cobter_area_edificada_a", [(1600, 100), (2500, 100), (2500, 650), (1600, 650), (1600, 100)])):
    m = QgsVectorLayer(("MultiLineString" if nome.endswith("_l") else "MultiPolygon") + "?crs=EPSG:4674", nome, "memory")
    q = [QgsPointXY(X0 + x, Y0 + y) for x, y in p]
    g = QgsGeometry.fromPolylineXY(q) if nome.endswith("_l") else QgsGeometry.fromPolygonXY([q])
    g.transform(t)
    g.convertToMultiType()
    f = QgsFeature()
    f.setGeometry(g)
    m.dataProvider().addFeatures([f])
    arq, o = os.path.join(D, nome + ".gpkg"), QgsVectorFileWriter.SaveVectorOptions()
    o.layerName = nome
    QgsVectorFileWriter.writeAsVectorFormatV3(m, arq, P.transformContext(), o)
    P.addMapLayer(QgsVectorLayer(arq, nome, "ogr"))
a, b = t.transform(QgsPointXY(X0 + 10, Y0 + 10)), t.transform(QgsPointXY(X0 + L - 10, Y0 + L - 10))
area = [a.x(), a.y(), b.x(), b.y()]
with open(os.path.join(D, "area.json"), "w") as f:
    json.dump(area, f)


def U(p):
    return [X0 + p[0], Y0 + p[1]]


def ret(x):
    (cx, cy), a, b = x
    return [U((cx + i * a / 2, cy + j * b / 2)) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


DSG = bool(os.environ.get("DSGTOOLS"))
if DSG:
    from qgis import processing  # noqa: F401
    sys.path[:0] = [os.environ["DSGTOOLS"]] + [os.path.join(p, "plugins") for p in sys.path if p.endswith("python")]
    from processing.core.Processing import Processing
    Processing.initialize()
    from DsgTools.core.DSGToolsProcessingAlgs.dsgtoolsProcessingAlgorithmProvider import DSGToolsProcessingAlgorithmProvider
    prov = DSGToolsProcessingAlgorithmProvider()
    QgsApplication.processingRegistry().addProvider(prov)

e = Planimetria(os.path.join(D, "trabalho"))
e.criar_banco(os.path.join(D, "banco.gpkg"))
s = e.definir(imagem="imagem", area=area, mde="mde")
g = QgsRasterLayer("type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}&zmin=0&zmax=20", "satelite", "wms")
o = QgsRasterLayer("type=xyz&url=https://exemplo.org/{z}/{x}/{y}.png&zmin=0&zmax=20", "mapa", "wms")
P.addMapLayers([g, o])
imagem = e.est["imagem"]
assert "Google" in e.definir(imagem="satelite")["erro"] and "XYZ" in e.definir(imagem="mapa")["erro"] and e.est["imagem"] == imagem, "imagem proibida"
assert "teste" in e.definir(imagem="satelite", teste=True) and not e._imagem_proibida()
e.est["teste"] = False
assert "Google" in e.gravar()["erro"]
e.definir(imagem="imagem")
P.removeMapLayers([g.id(), o.id()])
assert s["prerequisitos"]["faltam"] == ["ferrovia", "drenagem", "edificacao"], s
assert len(s["grupos_sem_resposta"]) == len(e.par["grupos"]) and e.catalogo("subesta")

# 1. a imagem sugere campo, painel e solo
r = e.propor()
q = {k: (e.est["prop"][k]["sugere"], np.mean(e.est["prop"][k]["pts"], 0)) for k in e._abertas()}
for tipo, c in (("campo", CAMPO[0]), ("solar", SOLAR[0]), ("solo", (2050, 2425))):
    assert any(z == tipo and math.dist(U(c), m) < 20 for z, m in q.values()), (tipo, r)
k = next(k for k, (z, m) in q.items() if z == "campo" and math.dist(U(CAMPO[0]), m) < 20)
assert e.aceitar(f"Q{k}", tipo=201)["novas"] == ["O1"]
if e._abertas():
    assert "erro" in e.recusar(e._abertas(), "") and e.recusar(e._abertas(), "teste")["abertas"] == 0

# 2. mínimos, forma e fonte
assert e.desenhar("X", 4, [U(p) for p in MINA], tipo_produto=42)["forma"] == "polígono"
r = e.desenhar("X", 4, [U(p) for p in ((300, 2700), (380, 2700), (380, 2780), (300, 2780))])
assert r["forma"] == "ponto", r                                                      # 6.400 m² < 15.625 m²
assert "abaixo do mínimo" in e.desenhar("O", 901, [U(p) for p in ((300, 2000), (350, 2000), (350, 2050), (300, 2050))])["erro"]
assert "erro" in e.desenhar("O", 501, ret(CAMPO)) and "erro" in e.marcar("O", 1610, U((500, 500))), "piscina ou estação sem fonte"
assert "erro" in e.desenhar("O", 206, ret(QUADRA)), "quadra pequena sem nome dentro da área edificada"
r = e.desenhar("O", 206, ret(QUADRA), nome="quadra do  Bairro", fonte="operador")
assert r["forma"] == "ponto" and e.est["fe"][r["id"][1:]]["at"]["nome"] == "Quadra do Bairro", r
assert "Já existe" in e.desenhar("O", 201, ret(CAMPO))["erro"]
r = e.desenhar("P", 9, [U(p) for p in ((100, 390), (1300, 390), (1300, 420), (100, 420))], revestimento=3)
assert r["forma"] == "polígono" and e.est["fe"][r["id"][1:]]["at"]["altitude"] == 520, r
r = e.desenhar("P", 9, [U(p) for p in ((100, 2900), (900, 2900), (900, 2912), (100, 2912))])
assert r["forma"] == "linha" and abs(r["medida"] - 800) < 2, r                        # 12 m de largura: fica o eixo
assert e.excluir(r["id"], "teste")["excluidas"] == 1

# 3. linha de transmissão com torres e subestação
r = e.linha_de_energia([U(p) for p in TORRES[:-1]] + [U((1815, 1205))], torres_nas_pontas=False)
assert len(r["torres"]) == 4, r
r = e.desenhar("E", 1802, [U(p) for p in SUB[:3]])
assert len(r["ids"]) == 2 and r["forma"] == "polígono", r
lin = next(x for x in e.est["fe"].values() if x["classe"].endswith("energia") and x["forma"] == "l")
torre = next(k for k, x in e.est["fe"].items() if x["at"].get("tipo") == 1401)
velho = list(e.est["fe"][torre]["pts"][0])
e.corrigir(torre, [velho[0] + 9, velho[1] - 4])
lin = next(x for x in e.est["fe"].values() if x["classe"].endswith("energia") and x["forma"] == "l")
assert e.est["fe"][torre]["pts"][0] in lin["pts"] and not any(math.dist(z, velho) < 1 for z in lin["pts"]), "a linha não acompanhou a torre"
assert "erro" in e.obstaculo(torre, altura=30, fonte="operador") and e.obstaculo(torre, altura=52, fonte="operador")["forma"] == "ponto"

# 4. fonte por camada do projeto
m = QgsVectorLayer("Point?crs=EPSG:31981&field=nome:string&field=cod:string", "aneel", "memory")
fs = []
for (x, y), n in (((2300, 1500), "torre da operadora"), ((2700, 1500), None), ((9000, 9000), "longe")):
    f = QgsFeature(m.fields())
    f.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(*U((x, y)))))
    f.setAttributes([n, "T"])
    fs.append(f)
m.dataProvider().addFeatures(fs)
P.addMapLayer(m)
r = e.fontes(camada="aneel", classe="I", campo_tipo="cod", mapa={"T": 1201}, campo_nome="nome")
assert r["por_resolver"] == 2, r
assert "Olhe antes" in e.usar_fonte("F1")["erro"] and e.ver_fontes()["quadros"] == ["F1", "F2"]
assert e.usar_fonte("F1")["novas"] == 1 and e.usar_fonte("F2")["novas"] == 1
v = e.validar()
assert v["resumo"].get("H01") == 1, v                                                 # torre dentro do rio
e.excluir([k for k, x in e.est["fe"].items() if x["pts"][0][0] > X0 + 2600], "dentro do rio")
assert e._do_osm(dict(power="substation", voltage="500000"))[1] == 1801 and e._do_osm(dict(man_made="tower")) is None and e._do_osm(dict(leisure="pitch", sport="tennis"))[1] == 207

# 4b. prioridade dos atributos: oficial, carta, não oficial; geometria de não oficial não entra


def camada(nome, pts, valor):
    c = QgsVectorLayer("Polygon?crs=EPSG:31981&field=nome:string", nome, "memory")
    f = QgsFeature(c.fields())
    f.setGeometry(QgsGeometry.fromPolygonXY([[QgsPointXY(*q) for q in pts]]))
    f.setAttributes([valor])
    c.dataProvider().addFeatures([f])
    P.addMapLayer(c)


NOVO = ((1300, 2600), 100, 64)
for n, d, v in (("carta_1984", 3, "Campo da Carta"), ("cadastro", 2, "Campo Oficial"), ("osm_pitch", 1, "Campo do Mapa Livre")):
    camada(n, [[a + d, b + d] for a, b in ret(NOVO)], v)
assert "erro" in e.fontes(camada="cadastro", classe="O", tipo=201) and "erro" in e.fontes(camada="osm_pitch", classe="O", tipo=201, origem="oficial"), "origem"
k = next(k for k, x in e.est["fe"].items() if x["at"].get("tipo") == 201)
r = e.fontes(camada="osm_pitch", classe="O", tipo=201, campo_nome="nome", origem="nao_oficial")
f = r["fontes"][0]["id"]
e.ver_fontes()
assert "não se copia" in e.usar_fonte(f)["erro"]
assert "só referência" in e.usar_fonte(f, pontos=[[a + 1, b + 1] for a, b in ret(NOVO)], reto=False)["nao_entraram"][f], "cópia do OSM passou"
assert "só referência" in e.desenhar("O", 201, [[a + 1, b + 1] for a, b in ret(NOVO)], reto=False)["erro"], "cópia do OSM passou"
novo = e.desenhar("O", 201, ret(NOVO))["id"]
x = e.est["fe"][novo[1:]]
assert e.est["fontes"][f[1:]]["sit"] == f"já no trabalho: {novo}" and x["at"]["nome"] is None, "nome do OSM não entra sozinho"
assert e.atributos(novo, fonte="OSM", nome="Campo do Mapa Livre")["alteradas"] == 1
e.fontes(camada="carta_1984", classe="O", tipo=201, campo_nome="nome")
assert x["at"]["nome"] == "Campo da Carta", x
assert "mais prioridade" in e.atributos(novo, fonte="OSM", nome="Outro")["erro"]
e.fontes(camada="cadastro", classe="O", tipo=201, campo_nome="nome", origem="oficial")
assert x["at"]["nome"] == "Campo Oficial" and x["de"]["nome"] == "cadastro" and len(e.est["divergencias"]) == 2, (x, e.est["divergencias"])
assert "erro" in e.atributos(novo, fonte="carta_1984", nome="X") and e.atributos(novo, fonte="operador", nome="Campo Oficial")["alteradas"] == 1
assert "erro" in e.consultar_osm("oi", centro=U((1, 1))), "consulta sem dúvida"

# 4c. vértice repetido e linha que cruza polígono sem vértice comum, para as rotinas finais
if DSG:
    r = e.desenhar("A", 27, [U((1300, 2500)), U((1310, 2700))], reto=False)
    assert "id" in r, r
    e.justificar(r["id"], "C01", "terreno simulado")
    x["pts"].insert(1, [x["pts"][0][0] + .002, x["pts"][0][1]])

# 5. gravar só com tudo respondido; regravar não mexe
v = e.validar()
assert v["erros"] == 0, v
assert "grupos_sem_resposta" in e.gravar()["para_o_revisor"]
e.declarar(e._sem_resposta(), "terreno simulado")
e.marcar_vista(list(e.janelas()["centros"]))
assert e.duvida(list(e.est["fe"])[0], "simulada, confira") == {"duvidas": 1}
g = e.gravar(salvar=True)
assert sum("duvida: simulada, confira" in str(f["observacao"]) for c in e._camadas_gravadas() if c and c.fields().indexOf("observacao") >= 0 for f in c.getFeatures()) == 1, "a dúvida tem de ir para a feição"
assert g["conferencia"]["ok"], g
print("DSGTools:", g["dsgtools"])
if DSG:
    d = g["dsgtools"]
    assert d["achados"].get("vértice não compartilhado", 0) >= 2 and d["corrigidos"].get("vértice não compartilhado", 0) >= 2 and not d["por_resolver"], d
    assert not any(math.dist(a, b) < .01 for a, b in zip(x["pts"], x["pts"][1:])), "vértice repetido ficou"
else:
    assert "erro" in g["dsgtools"]
n = g["conferencia"]["total"]
assert e.gravar(salvar=True)["o_que_mudou"] == {"sem mudança": n}

# 6. outra pasta: o que está no banco vem sozinho; mexer em um não muda os outros
c = Planimetria(os.path.join(D, "corretor"))
s = c.definir(imagem="imagem", area=area, banco="infra_elemento_energia_p", mde="mde")
assert s["ja_estavam_no_banco"] == n, s


def foto():
    return {f"{cam} {z['id']}": (z.geometry().asWkt(12), z.attributes()[1:]) for cam in c.est["destino"] for z in c._camada(cam).getFeatures()}


antes = foto()
k = next(k for k, x in c.est["fe"].items() if x["at"].get("tipo") == 201)
c.atributos(k, fonte="operador", nome="Campo Novo")
g = c.gravar(salvar=True, mesmo_com_pendencias=True)
assert g["o_que_mudou"] == {"alteradas": 1, "sem mudança": n - 1}, g
depois = foto()
assert [z for z in antes if antes[z] != depois[z]] == [f"constr_ocupacao_solo_a {c.est['fe'][k]['uid']}"]
k = next(k for k, x in c.est["fe"].items() if x["classe"] == "constr_extracao_mineral" and x["forma"] == "a")
c.corrigir(k, [[a + 30, b] for a, b in c.est["fe"][k]["pts"]])
torre = next(k for k, x in c.est["fe"].items() if x["at"].get("tipo") == 1401)
c.corrigir(torre, [c.est["fe"][torre]["pts"][0][0] + 5, c.est["fe"][torre]["pts"][0][1]])
g = c.gravar(salvar=True, mesmo_com_pendencias=True)
novo = foto()
mudou = {z.split()[0] for z in novo if novo[z] != depois[z]}
assert {"constr_extracao_mineral_a", "infra_elemento_energia_p", "infra_elemento_energia_l"} <= mudou and len(novo) == n and g["conferencia"]["ok"], (mudou, g)
# id repetido ganha um novo; ponto vira polígono e troca de camada
cam = P.mapLayersByName("constr_extracao_mineral_p")[0]
f2 = QgsFeature(next(cam.getFeatures()))
cam.startEditing()
f2.setAttribute(cam.fields().indexOf("fid"), None)
cam.addFeature(f2)
assert cam.commitChanges()
r = c.carregar_do_destino()
k = r["id_repetido_recebe_novo"][0]
assert c.corrigir(k, [U(p) for p in ((200, 2000), (400, 2000), (400, 2200), (200, 2200))], forma="a")["forma"] == "polígono"
g = c.gravar(salvar=True, mesmo_com_pendencias=True)
assert g["feicoes"]["constr_extracao_mineral_a"] == 2 and cam.featureCount() == 1 and g["conferencia"]["ok"], g
c.excluir(k, "posta pelo teste")
assert c.desfazer() and c.excluir(k, "posta pelo teste")
g = c.gravar(salvar=True, mesmo_com_pendencias=True)
assert g["conferencia"]["total"] == n, g
for x in (c.ver(), c.ver_feicoes(), e.ver_propostas(ids=["Q1"])):
    assert os.path.exists(x["arquivo"])
assert c.ficha() and c.tabela_atributos() and os.path.exists(c.relatorio()["arquivo"])

# 7. Topo 1.4
o = Planimetria(os.path.join(D, "t14"))
o.criar_banco(os.path.join(D, "banco14.gpkg"), modelo="1.4")
o.definir(imagem="imagem", area=area)
assert o.desenhar("X", 4, [U(p) for p in MINA])["forma"] == "polígono" and "não existe" in o.desenhar("C", 1, [U((0, 0)), U((500, 500))])["erro"]
assert o.gravar(mesmo_com_pendencias=True, salvar=True)["conferencia"]["ok"]
print("ok", n, flush=True)
os._exit(0)
