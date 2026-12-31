# -*- coding: utf-8 -*-
"""Teste sem internet: terreno simulado de 900 x 900 m com telhados, via, açude, área edificada e uma escola dentro dela.

Rode no Python do QGIS. Para guardar os arquivos (o teste do revisor usa), passe uma pasta: teste_sintetico.py <pasta>
"""
import json
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np
from osgeo import gdal, osr
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorFileWriter, QgsVectorLayer)
app = QgsApplication([], False)
app.initQgis()
from edificacao_dsg import Edificacao  # noqa: E402
D = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
os.makedirs(D, exist_ok=True)
X0, Y0, L, R = 740000.0, 7736000.0, 900, 0.3        # EPSG:31981, metros, metros por pixel
P, N = QgsProject.instance(), int(L / R)

# telhados: centro, comprimento, largura, giro em graus, cor. Os cinco primeiros ficam fora da área edificada
FORA = [((150, 700), 14, 9, 20, (205, 200, 195)), ((230, 640), 12, 10, 0, (190, 110, 80)), ((330, 760), 60, 22, 35, (215, 215, 215)), ((120, 480), 20, 8, 75, (175, 95, 70)), ((420, 560), 35, 25, 10, (225, 225, 230))]
VILA = [((600 + 40 * i, 80 + 45 * j), 12, 10, 0, (185, 105, 75)) for i in range(5) for j in range(4)]
ESCOLA = ((700, 330), 45, 18, 0, (230, 230, 225))
vila, acude, via = [(560, 40), (840, 40), (840, 380), (560, 380), (560, 40)], [(200, 150), (420, 130), (450, 300), (230, 330), (200, 150)], [(0, 420), (900, 420)]

rng = np.random.default_rng(1)
xx, yy = np.meshgrid((np.arange(N) + .5) * R, L - (np.arange(N) + .5) * R)
grao = rng.normal(0, 1, (N // 5, N // 5)).repeat(5, 0).repeat(5, 1).astype(np.float32)
img = np.empty((N, N, 3), np.float32)
img[:] = (105, 118, 78)
img += 7 * grao[..., None]
img[np.abs(yy - 420) < 5] = (150, 110, 85)
img[(xx > 210) & (xx < 440) & (yy > 140) & (yy < 315)] = (40, 60, 80)


def mascara(t, dx=0.0, dy=0.0):
    (cx, cy), c, l, g, _ = t
    u, v, a = xx - cx - dx, yy - cy - dy, math.radians(g)
    return (np.abs(u * math.cos(a) + v * math.sin(a)) < c / 2) & (np.abs(-u * math.sin(a) + v * math.cos(a)) < l / 2)


for t in FORA + VILA + [ESCOLA]:
    img[mascara(t, -2.5, -2.5)] *= .45              # sombra para sudoeste
for t in FORA + VILA + [ESCOLA]:
    img[mascara(t)] = t[4]
img = np.clip(img + rng.normal(0, 2, img.shape), 0, 255).astype(np.uint8)
s = osr.SpatialReference()
s.ImportFromEPSG(31981)
ds = gdal.GetDriverByName("GTiff").Create(os.path.join(D, "imagem.tif"), N, N, 3, gdal.GDT_Byte)
ds.SetGeoTransform((X0, R, 0, Y0 + L, 0, -R))
ds.SetProjection(s.ExportToWkt())
for i in range(3):
    ds.GetRasterBand(i + 1).WriteArray(img[:, :, i])
ds = None
P.addMapLayer(QgsRasterLayer(os.path.join(D, "imagem.tif"), "imagem"))
t = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31981"), QgsCoordinateReferenceSystem("EPSG:4674"), P)
for nome, p in (("infra_via_deslocamento_l", via), ("cobter_massa_dagua_a", acude), ("cobter_area_edificada_a", vila)):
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


def cantos(t):
    (cx, cy), c, l, g, _ = t
    a = math.radians(g)
    return [U((cx + i * c / 2 * math.cos(a) - j * l / 2 * math.sin(a), cy + i * c / 2 * math.sin(a) + j * l / 2 * math.cos(a))) for i, j in ((-1, -1), (1, -1), (1, 1), (-1, 1))]


banco = os.path.join(D, "banco.gpkg")
for z in (banco, os.path.join(D, "trabalho", "estado.json")):
    if os.path.exists(z):
        os.remove(z)
e = Edificacao(os.path.join(D, "trabalho"))
e.criar_banco(banco)
s = e.definir(imagem="imagem", area=area)
assert s["prerequisitos"]["poligonos_na_area"] == 1 and s["prerequisitos"]["faltam"] == ["ferrovia", "hidrografia"], s

# sem a área edificada o agente não anda
P.mapLayersByName("cobter_area_edificada_a")[0].setName("outra")
e._ae = None
assert "erro" in e.propor()
P.mapLayersByName("outra")[0].setName("cobter_area_edificada_a")
e._ae = None

# 1. propostas só fora, uma por telhado
r = e.propor()
abertas = {k: e.est["prop"][k] for k in e._abertas()}
centros = [np.mean(x["pts"], 0) for x in abertas.values()]
for t_ in FORA:
    d = min(math.dist(U(t_[0]), c) for c in centros)
    assert d < 3, (t_, d)
assert not any(math.dist(U(t_[0]), c) < 6 for t_ in VILA + [ESCOLA] for c in centros), "proposta dentro da área edificada"
boas = [k for k, x in abertas.items() if any(math.dist(U(t_[0]), np.mean(x["pts"], 0)) < 3 for t_ in FORA)]
assert len(boas) == 5, boas
r = e.aceitar([f"Q{k}" for k in boas])
assert r["aceitas"] == 5, r
ruins = e._abertas()
if ruins:
    assert "erro" in e.recusar(ruins, "") and e.recusar(ruins, "ruído")["abertas"] == 0

# 2. forma pelo mínimo e esquadro no sistema da camada
f = {k: x for k, x in e.est["ed"].items()}
assert sorted(x["forma"] for x in f.values()) == ["a", "a", "p", "p", "p"], [(x["forma"], x["m2"]) for x in f.values()]
for x in f.values():
    if x["forma"] == "a":
        assert e._desvio(x["pts"], QgsCoordinateReferenceSystem("EPSG:4674")) < .01

# 3. dentro da área edificada: genérica não, escola com fonte sim
assert e.marcar(U(VILA[0][0]))["nao_entraram"], "genérica entrou dentro da área edificada"
assert "erro" in e.desenhar(cantos(ESCOLA), tipo=518), "tipo sem fonte"
r = e.desenhar(cantos(ESCOLA), tipo=518, nome="escola  Municipal Teste", fonte="operador", material_construcao=1)
assert r["forma"] == "polígono", r
esc = r["novas"][0]
x = e.est["ed"][esc[1:]]["at"]
assert x["nome"] == "Escola Municipal Teste" and x["tipo"] == 518, x
assert "erro" in e.identificar(esc, tipo=0, fonte="teste"), "virou genérica dentro da área edificada"

# 4. depósito, repetida, tipo inexistente
sil = [k for k, z in e.est["ed"].items() if z["forma"] == "p"][0]
assert "erro" in e.identificar(sil, tipo=7777, fonte="x")
assert e.identificar(sil, tipo=109, fonte="imagem", classe="D")["alteradas"] == 1 and e.est["ed"][sil]["classe"] == "D"
assert e.marcar([z + 1 for z in e.est["ed"][sil]["pts"][0]])["nao_entraram"]

# 5. gravação: pendências, contagem, regravar não mexe em nada
assert "erro" in e.gravar()
e.marcar_vista(list(e.janelas()["centros"]))
assert "fonte_oficial_nao_consultada" in e.gravar()["pendencias"], "gravou sem procurar dado oficial"
e.sem_fonte_oficial("área simulada")
v = e.validar()
assert v["erros"] == 0, v
assert e.duvida(list(e.est["ed"])[0], "simulada, confira") == {"duvidas": 1}
g = e.gravar(salvar=True)
assert sum("duvida: simulada, confira" in str(f["observacao"]) for c in e._camadas_gravadas() if c and c.fields().indexOf("observacao") >= 0 for f in c.getFeatures()) == 1, "a dúvida tem de ir para a feição"
assert g["conferencia"]["ok"] and g["feicoes"] == dict(constr_deposito_p=1, constr_edificacao_a=3, constr_edificacao_p=2), g
g = e.gravar(salvar=True)
assert g["o_que_mudou"] == {"sem mudança": 6}, g

# 6. modo corretor numa pasta nova: mexe em uma, as outras não mudam
c = Edificacao(os.path.join(D, "corretor"))
for z in ("estado.json",):
    if os.path.exists(os.path.join(D, "corretor", z)):
        os.remove(os.path.join(D, "corretor", z))
        c = Edificacao(os.path.join(D, "corretor"))
c.definir(imagem="imagem", area=area, banco="constr_edificacao_p")
assert c.carregar_do_destino()["edificacoes"] == 5
cam = P.mapLayersByName("constr_edificacao_a")[0]
antes = {z["id"]: (z.geometry().asWkt(12), z.attributes()[1:]) for z in cam.getFeatures()}
k = [k for k, z in c.est["ed"].items() if z["at"].get("nome")][0]
assert c.identificar(k, nome="Escola Municipal Nova", fonte="operador")["alteradas"] == 1
c.marcar_vista(list(c.janelas()["centros"]))
c.sem_fonte_oficial("área simulada")
g = c.gravar(salvar=True)
assert g["o_que_mudou"] == {"alteradas": 1, "sem mudança": 5}, g
depois = {z["id"]: (z.geometry().asWkt(12), z.attributes()[1:]) for z in cam.getFeatures()}
assert sum(antes[z] != depois[z] for z in antes) == 1 and all(antes[z][0] == depois[z][0] for z in antes)
# polígono que encolhe vira ponto e troca de camada, com os mesmos atributos
q = cantos(ESCOLA)
q = [q[0], [q[0][0] + 20, q[0][1]], [q[0][0] + 20, q[0][1] + 12], [q[0][0], q[0][1] + 12]]
assert c.corrigir(k, q)["forma"] == "ponto"
g = c.gravar(salvar=True)
assert g["feicoes"] == dict(constr_deposito_p=1, constr_edificacao_a=2, constr_edificacao_p=3) and g["conferencia"]["ok"], g
assert [z["nome"] for z in P.mapLayersByName("constr_edificacao_p")[0].getFeatures() if z["tipo"] == 518] == ["Escola Municipal Nova"]
assert c.desfazer() and c.est["ed"][k]["forma"] == "a"
c.corrigir(k, cantos(ESCOLA))
c.est["ed"][k]["db"] = next(dict(cam="constr_edificacao_p", uid=z["id"], fid=z.id()) for z in P.mapLayersByName("constr_edificacao_p")[0].getFeatures() if z["tipo"] == 518)
assert c.gravar(salvar=True)["feicoes"] == dict(constr_deposito_p=1, constr_edificacao_a=3, constr_edificacao_p=2)
# feição que veio do banco: mover o ponto tem de chegar ao banco, e id repetido ganha um novo
cam = P.mapLayersByName("constr_edificacao_p")[0]
f = next(cam.getFeatures())
f2 = QgsFeature(f)
cam.startEditing()
f2.setAttribute(cam.fields().indexOf("fid"), None)
cam.addFeature(f2)
assert cam.commitChanges(), cam.commitErrors()
r = c.carregar_do_destino()
assert len(r["id_repetido_recebe_novo"]) == 1, r
k = r["id_repetido_recebe_novo"][0][1:]
q = c.est["ed"][k]["pts"][0]
assert c.corrigir(k, [q[0] + 30, q[1]])["forma"] == "ponto"
c.gravar(salvar=True, mesmo_com_pendencias=True)
assert len({z["id"] for z in cam.getFeatures()}) == cam.featureCount() == 3
z = next(z for z in cam.getFeatures() if z["id"] == c.est["ed"][k]["uid"])
assert z.geometry().distance(f.geometry()) > 1e-4, "a posição nova não chegou ao banco"
assert not sum("duvida:" in str(f["observacao"]) for x in c._camadas_gravadas() if x and x.fields().indexOf("observacao") >= 0 for f in x.getFeatures()), "no modo corretor a dúvida antiga sai do banco"
c.excluir(k, "cópia posta pelo teste")
assert c.duvida(next(z for z in c.est["ed"] if z != k), "simulada, confira") == {"duvidas": 1}  # o teste do revisor conta com ela
c.gravar(salvar=True, mesmo_com_pendencias=True)
assert cam.featureCount() == 2
assert os.path.exists(c.ver()["arquivo"]) and os.path.exists(c.ver_edificacoes()["arquivo"]) and c.ficha() and os.path.exists(c.relatorio()["arquivo"])

# 7. imagem: mapa público da internet só entra com pedido explícito de teste
t = Edificacao(tempfile.mkdtemp())
P.addMapLayer(QgsRasterLayer("type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}&zmin=0&zmax=20", "mapa", "wms"))
assert "erro" in t.imagem_google() and "erro" in t.definir(imagem="mapa", area=area) and not t.est["imagem"]
assert "imagem_de_teste" in t.definir(imagem="mapa", area=area, teste=True)
assert "imagem_de_teste" not in t.definir(imagem="imagem", area=area)


# 8. fontes: oficial > carta antiga > não oficial; a geometria nunca vem da fonte
def pontos(nome, campos, linhas):
    v = QgsVectorLayer("Point?crs=EPSG:31982&" + "&".join(f"field={x}" for x in campos), nome, "memory")
    l = []
    for p, at in linhas:
        g = QgsFeature(v.fields())
        g.setGeometry(QgsGeometry.fromPointXY(QgsPointXY(*p)))
        g.setAttributes(at)
        l.append(g)
    v.dataProvider().addFeatures(l)
    P.addMapLayer(v)


pe = [np.mean(cantos(ESCOLA), 0)[0] + 5, np.mean(cantos(ESCOLA), 0)[1]]
crs = P.mapLayersByName("cobter_area_edificada_a")[0]
de = QgsCoordinateTransform(QgsCoordinateReferenceSystem(t.est["crs"]), QgsCoordinateReferenceSystem("EPSG:31982"), P)
pm = de.transform(QgsPointXY(*pe))
pontos("cnefe", ["COD_ESPECIE:string", "DSC_ESTABELECIMENTO:string", "NOM_TIPO_SEGLOGR:string", "NOM_SEGLOGR:string", "NUM_ENDERECO:integer"], [((pm.x(), pm.y()), ["4", "ESCOLA MUNICIPAL DO CNEFE", "RUA", "DAS FLORES", 10]), ((pm.x(), pm.y()), ["1", None, "RUA", "DAS FLORES", 12])])
pontos("folha_antiga", ["tipo:integer", "nome:string"], [((pm.x(), pm.y()), [519, "Escola da Carta"]), ((pm.x(), pm.y()), [0, None])])
pontos("predios", ["nome:string"], [((pm.x(), pm.y()), ["Outro Nome"])])
assert "erro" in t.fontes() and "erro" in t.fontes("predios"), "aceitou fonte sem origem"
assert "erro" in t.consultar_osm("que escola é esta?"), "OSM antes das outras fontes"
t._osm = lambda: [dict(p=list(pe), nome="Nome do OSM", tipo=521, classe="E", fonte="OSM", origem="nao_oficial", ref="way 1", endereco="Rua do OSM, 1", m2=None, texto="")]
t.fontes("folha_antiga", origem="carta")
assert t.est["fontes"]["1"]["tipo"] == 519 and len(t.est["fontes"]) == 1
assert "erro" in t.da_fonte("F1", pontos=pe), "aceitou a posição da fonte"
n = t.da_fonte("F1", pontos=cantos(ESCOLA))["predio"]
z = t.est["ed"][n[1:]]
assert t.fontes("cnefe")["fontes"][0]["origem"] == "oficial"
assert "mantidos" not in t.da_fonte("F2", predio=n)
assert (z["at"]["nome"], z["at"]["endereco"]) == ("Escola Municipal do Cnefe", "Rua das Flores, 10"), z["at"]
certo = dict(z["at"])
assert t.identificar(n, tipo=519, nome="Escola da Carta", fonte="carta antiga")["mantidos"] and z["at"] == certo, "carta antiga trocou dado oficial"
assert "erro" in t.consultar_osm("") and t.consultar_osm("o nome mudou?")["por_resolver"] == 1
assert "erro" in t.da_fonte("F3", predio=n), "não oficial sem apoio da imagem"
assert len(t.da_fonte("F3", predio=n, apoio="pátio e quadra")["mantidos"]) == 2 and z["at"] == certo, "OSM trocou dado oficial"
assert t.identificar(n, nome="Nome do Operador", fonte="operador")["alteradas"] == 1 and z["at"]["nome"] == "Nome do Operador"
assert "erro" in t.identificar(n, nome="X", fonte="ouvi dizer")

# 9. conferência final: só com o DSGTools; sem ele, diz que não foi feita
c = Edificacao(tempfile.mkdtemp())
c.definir(imagem="imagem", area=area, banco="constr_edificacao_p")
c.carregar_do_destino()
if not c._instalado():
    assert "NÃO FEITA" in c.conferencia_final()["erro"] and "Não foi feita" in open(os.path.join(c.pasta, "relatorio.md"), encoding="utf-8").read()
    print("DSGTools ausente: conferência final não testada")
else:
    c.conferencia_final()
    a = P.mapLayersByName("constr_edificacao_a")[0]
    if not a.isEditable():
        a.startEditing()
    k = next(k for k, x in c.est["ed"].items() if x["forma"] == "a" and x["classe"] == "E" and len(x["pts"]) == 4)
    r = c.est["ed"][k]["pts"]
    u = np.array(r[1]) - r[0]
    w = np.array(r[0]) - r[3]
    para = QgsCoordinateTransform(QgsCoordinateReferenceSystem(c.est["crs"]), a.crs(), P)

    def poe(p, uid):
        g = QgsGeometry.fromPolygonXY([[para.transform(QgsPointXY(*q)) for q in list(p) + [p[0]]]])
        g.convertToMultiType()
        f = QgsFeature(a.fields())
        f.setGeometry(g)
        f.setAttribute("id", uid)
        a.addFeature(f)

    # vizinha encostada no lado, começando no meio dele, e outra com vértice duplicado
    b = np.array(r[0]) + u * .4
    poe([b, b + u, b + u + w, b + w], "encostada")
    b = np.array(r[0]) + w * 3
    poe([b, b + u, b + u, b + u + w, b + w], "duplicado")
    c.carregar_do_destino()
    antes = {x["uid"]: c._g(x).area() for x in c.est["ed"].values() if x["forma"] == "a"}
    f = c.conferencia_final()
    assert f["antes"]["geometrias_invalidas"] == 1 and f["geometrias_consertadas"] == 1 and f["vertices_postos"] >= 2, f
    assert f["depois"] == dict(geometrias_invalidas=0, vertices_nao_compartilhados=0) and not f["resta"], f
    assert all(abs(c._g(x).area() - antes[x["uid"]]) < .5 for x in c.est["ed"].values() if x["forma"] == "a"), "a correção mudou a forma"
    assert c.conferencia_final()["antes"] == dict(geometrias_invalidas=0, vertices_nao_compartilhados=0), "a segunda rodada ainda acha problema"
    assert c.gravar(mesmo_com_pendencias=True)["o_que_mudou"] == {"sem mudança": len(c.est["ed"])}
    a.rollBack()
    print("conferência final com o DSGTools testada")
print("ok", flush=True)
os._exit(0)
