# -*- coding: utf-8 -*-
"""Teste sem internet: imagem local, linha desenhada, prioridade das fontes, consulta que não se copia, obras e conferência com o DSGTools.

O DSGTools é procurado entre os complementos instalados ou na pasta da variável DSGTOOLS_DIR (a que contém a pasta DsgTools).
Sem ele, o teste confere que o agente avisa que a conferência não foi feita.
"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from osgeo import gdal, osr
from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorLayer, QgsVertexId, edit
app = QgsApplication([], True)
app.initQgis()
from ferrovia_dsg import Ferrovia
from ferrovia_dsg.rede import comprimento, ponto_em


def liga_dsgtools():
    for p in (os.environ.get("DSGTOOLS_DIR"), os.path.join(QgsApplication.qgisSettingsDirPath(), "python", "plugins")):
        if p and os.path.isdir(os.path.join(p, "DsgTools")):
            import types
            pac = types.ModuleType("DsgTools")      # só os algoritmos: sem a interface do complemento, que pede a janela do QGIS
            pac.__path__ = [os.path.join(p, "DsgTools")]
            sys.modules["DsgTools"] = pac
            from processing.core.Processing import Processing
            Processing.initialize()
            from DsgTools.core.DSGToolsProcessingAlgs.dsgtoolsProcessingAlgorithmProvider import DSGToolsProcessingAlgorithmProvider
            liga_dsgtools.p = DSGToolsProcessingAlgorithmProvider()
            return QgsApplication.processingRegistry().addProvider(liga_dsgtools.p)
    return False


D = tempfile.mkdtemp()
X, Y, G = -48.0, -15.0, 1 / 111000.0   # 1 metro em graus, o bastante para o teste
PROJ = QgsProject.instance()


def ll(x, y):
    return X + x * G, Y + y * G


def camada(nome, campos, linhas):
    c = QgsVectorLayer("LineString?crs=EPSG:4674" + "".join(f"&field={k}" for k in campos), nome, "memory")
    for pts, at in linhas:
        f = QgsFeature(c.fields())
        f.setGeometry(QgsGeometry.fromWkt("LineString(" + ",".join("%.9f %.9f" % ll(*p) for p in pts) + ")"))
        f.setAttributes(at)
        c.dataProvider().addFeatures([f])
    PROJ.addMapLayer(c)
    return c


v = Ferrovia(os.path.join(D, "tarefa"))
v.criar_banco(os.path.join(D, "b.gpkg"))
area = [X, Y, X + 2000 * G, Y + 1000 * G]

# 1. imagem: sem imagem para; Google é recusado; Google com teste=True avisa; arquivo local serve
r = v.definir(destino="infra_ferrovia_l", area=area)
assert "peça" in r["erro"], r
PROJ.addMapLayer(QgsRasterLayer("type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}&zmax=19", "Satélite", "wms"))
assert "não pode ser usada na produção" in v.definir(imagem="Satélite", destino="infra_ferrovia_l", area=area)["erro"]
assert not v.definir(imagem="Satélite", destino="infra_ferrovia_l", area=area, teste=True).get("erro") and v.est["teste"]
tif = os.path.join(D, "orto.tif")
ds = gdal.GetDriverByName("GTiff").Create(tif, 400, 200, 3)
ds.SetGeoTransform((X, 5 * G, 0, Y + 1000 * G, 0, -5 * G))
sr = osr.SpatialReference()
sr.ImportFromEPSG(4674)
ds.SetProjection(sr.ExportToWkt())
[ds.GetRasterBand(b).Fill(120) for b in (1, 2, 3)]
ds = None
PROJ.addMapLayer(QgsRasterLayer(tif, "ortoimagem"))
r = v.definir(imagem="ortoimagem", destino="infra_ferrovia_l", area=area)
assert not r.get("erro") and not v.est["teste"], r

# 2. fontes: DNIT grosseiro, carta antiga em vetor, consulta com linha planejada
dn = os.path.join(D, "dnit.geojson")
with open(dn, "w", encoding="utf-8") as f:
    json.dump(dict(type="FeatureCollection", features=[dict(type="Feature", geometry=dict(type="LineString", coordinates=[ll(-200, 560), ll(2200, 450)]),
              properties=dict(Linha="Teste - Prova", Concessionaria="RMS", Bitola="Métrica", Sentido="Ambos"))]), f)
v.usar_dnit(dn)
camada("Carta 1980", ["nome:string", "bitola:integer", "eletrificada:integer"], [([(-100, 520), (2100, 520)], ["Linha da Carta", 3, 2]), ([(900, 540), (1500, 960)], ["Ramal Velho", 1, 2])])
v.usar_carta("Carta 1980")
nos, vias = [], []


def way(tags, pts):
    ids = []
    for p in pts:
        lon, lat = ll(*p)
        nos.append(dict(type="node", id=len(nos) + 1, lon=lon, lat=lat))
        ids.append(len(nos))
    vias.append(dict(type="way", id=1000 + len(vias), nodes=ids, tags=tags))


way(dict(railway="rail", gauge="1600", name="Linha do OSM"), [(-100, 502), (400, 503), (900, 501), (1400, 502), (2100, 502)])
way(dict(railway="rail", service="spur", name="Linha só do OSM"), [(200, 100), (500, 110), (800, 100)])
way({"railway": "proposed", "name": "Ferrovia Projetada"}, [(300, 500), (1200, 1200)])
way({"railway": "rail", "name": "Contorno Planejado"}, [(100, 300), (1000, 320), (1900, 300)])
way({"railway": "razed"}, [(100, 800), (1900, 800)])
assert "erro" in v.consultar_osm("")
v._usa_consulta(dict(elements=nos + vias), "há ramal ao sul da linha principal?")
assert len(v.rede.arestas) == 0, "a consulta pôs linha na rede"
cons = PROJ.mapLayersByName("CONSULTA OpenStreetMap (não copiar)")[0]
assert "erro" in v.montar_rede(cons.name()) and "erro" in v.usar_carta(cons.name()) and "erro" in v.usar_entorno(cons.name(), "via")

# 3. desenho sobre a imagem, atributos pela ordem oficial, carta, não oficial
t = v._tr("EPSG:4674", v.est["crs"])


def m(*pts):
    return [(q.x(), q.y()) for q in (t.transform(QgsPointXY(*ll(*p))) for p in pts)]


a = v.nova_via(m((-50, 500), (400, 500), (900, 500), (1400, 500), (2050, 500)))
assert not a.get("erro"), a
b = v.nova_via(m((900, 500), (1050, 560), (1200, 680), (1400, 900)))
assert not b.get("erro"), b
R = v.rede.arestas
x = v.atributos_dnit()
assert not x["sem_correspondente_no_dnit"] or b["id"] in x["sem_correspondente_no_dnit"], x
ramal = max(R, key=lambda e: max(q[1] for q in v.rede.pts(e)))
tronco = [e for e in R if e != ramal]
for k in ("nome", "bitola", "concessionaria", "administracao", "jurisdicao"):   # o ramal sai da linha oficial: aqui, só a carta fala dele
    R[ramal]["at"][k], R[ramal]["fonte"][k] = (None if k in ("nome", "concessionaria") else 0), "padrao"
c = v.atributos_carta()
assert {(R[e]["at"]["nome"], R[e]["at"]["bitola"]) for e in tronco} == {("Linha Teste-Prova", 1)}, [R[e]["at"] for e in tronco]
assert any(q["campo"] == "bitola" and q["carta"] == 3 for q in c["carta_diverge"]), c
assert (R[ramal]["at"]["nome"], R[ramal]["at"]["bitola"], R[ramal]["fonte"]["nome"]) == ("Ramal Velho", 1, "carta"), R[ramal]
assert "prioridade" in v.atribuir(tronco, fonte="osm", bitola=3)["erro"]
assert "prioridade" in v.atribuir(ramal, fonte="osm", nome="Ramal do OSM")["erro"]
assert not v.atribuir(ramal, fonte="ANTT", nome="Ramal Oficial").get("erro")
assert not v.decidir(ramal, "nome", "Ramal Velho", "placa da estação na imagem de rua", fonte="carta").get("erro") and R[ramal]["at"]["nome"] == "Ramal Velho"
q = v.comparar_consulta()
assert [k["nome"] for k in q["olhar"]] == ["Linha só do OSM"], q
v.descartar_consulta(q["olhar"][0]["n"], "não há trilhos ali na imagem")
assert not v.comparar_consulta()["olhar"]
assert {k["condicao"] for k in v.est["planejadas"]} >= {"planejada"} and "Ferrovia Projetada" in {k["nome"] for k in v.est["planejadas"]}

# 4. cópia do OpenStreetMap é erro
k = v._linhas_consulta()[1][0]
cop = v.rede.nova_aresta(v.rede.novo_no(k[0]), v.rede.novo_no(k[-1]), k[1:-1], dict(R[ramal]["at"]), dict(R[ramal]["fonte"]), existe="teste")
assert any("OpenStreetMap" in z["descricao"] for z in v.validar()["resumo"]), v.validar()["resumo"]
v.excluir(cop, "cópia de teste")
assert not any("OpenStreetMap" in z["descricao"] for z in v.validar()["resumo"])

# 5. obras: cruzamentos vêm de camada do projeto
camada("Vias extraídas", ["nome:string"], [([(1450, 300), (1450, 620)], ["Rua de Baixo"]), ([(600, 300), (600, 530)], ["Rua em Nível"])])
e = v.usar_entorno("Vias extraídas", "via")["cruzamentos_por_decidir"]
assert len(e) == 2, e
v.sem_obra(next(z["n"] for z in e if "Nível" in z["via"]), "passagem em nível")
e = v.obras()["cruzamentos_por_decidir"][0]
P0 = v.rede.pts(e["id"])
s0 = min(range(0, int(comprimento(P0)), 5), key=lambda s: abs(ponto_em(P0, s)[0][0] - e["centro"][0]))
o = v.obra(e["id"], 302, "tabuleiro sobre a rua", de=s0 - 45, ate=s0 + 45, nome="Viaduto de Prova", material=2, fonte="DNIT")
assert not o.get("erro"), o
assert abs(v.ajustar_obra(o["id"], inicio=10, fim=-5)["m"] - 85) <= 1
assert not v.obras()["cruzamentos_por_decidir"], v.obras()
longa = max((k for k in R if R[k]["at"]["tipo_elemento_viario"] == 97), key=lambda k: comprimento(v.rede.pts(k)))
assert not v.obra(longa, 101, "a linha some no morro e reaparece", de=100, ate=180).get("erro")
v.existe(list(R), "trilhos visíveis")
v.finalizar_geometria()
val = v.validar()
assert not val["erros"], val

# 6a. vértice inserido em graus a pouco mais de 1 m de outro vértice: entra no segmento certo e não muda o traçado
from ferrovia_dsg import dsgtools as DT
_g = QgsGeometry.fromWkt("LineString(-47.1380 -22.8882, -47.13777343 -22.88833720, -47.1375 -22.8885)")
_p = QgsPointXY(-47.13777343 + 27.343e-6 / 2, -22.88833720 - 16.28e-6 / 2)
_n = DT._insere(_g, _p, 0.1 / 111320)
assert _n and [q.x() for q in _n.vertices()] == sorted(q.x() for q in _n.vertices()) and _n.hausdorffDistance(_g) < 1e-7, _n
assert DT._insere(_g, QgsPointXY(-47.1375, -22.88845), 0.1 / 111320) is None      # a 5 m da linha: não encosta

# 6. gravação e conferência com o DSGTools: duplica um vértice no banco, cruza uma via do mesmo banco sem nó
tem = liga_dsgtools()
from osgeo import ogr
o_ = ogr.Open(os.path.join(D, "b.gpkg"), 1)
l_ = o_.CreateLayer("infra_via_deslocamento_l", sr, ogr.wkbLineString)
g_ = ogr.Feature(l_.GetLayerDefn())
g_.SetGeometry(ogr.CreateGeometryFromWkt("LINESTRING(%.12f %.12f,%.12f %.12f)" % (ll(700, 310) + ll(733, 777))))
l_.CreateFeature(g_)
o_ = l_ = g_ = None
rua = QgsVectorLayer(os.path.join(D, "b.gpkg") + "|layername=infra_via_deslocamento_l", "infra_via_deslocamento_l", "ogr")
PROJ.addMapLayer(rua)
assert v.duvida(list(v.rede.arestas)[0], "simulada, confira") == {"duvidas": 1}
g = v.gravar(mesmo_com_pendencias=True, salvar=True)
assert sum("duvida: simulada, confira" in str(f["observacao"]) for c in v._camadas_gravadas() if c and c.fields().indexOf("observacao") >= 0 for f in c.getFeatures()) == 1, "a dúvida tem de ir para a feição"
dst = v._camada("infra_ferrovia_l")
assert g["salvo"] and g["vias"] == len(R) >= 5 and not dst.isEditable(), g
tipos = {f["tipo_elemento_viario"]: f for f in dst.getFeatures()}
assert {97, 101, 302} == set(tipos) and tipos[302]["nome_elemento_viario"] == "Viaduto de Prova", set(tipos)
with open(v._arq("relatorio.md"), encoding="utf-8") as f:
    rel = f.read()
if tem:
    d = g["dsgtools"]
    print(d)
    assert d["antes"]["vertices_nao_compartilhados"] >= 1 and d["depois"] == dict(geometrias_invalidas=0, vertices_nao_compartilhados=0), d
    vs = lambda c: {(p.x(), p.y()) for f in c.getFeatures() for p in f.geometry().vertices()}
    assert vs(dst) & vs(rua), "o vértice não ficou nas duas camadas"
    f = max(dst.getFeatures(), key=lambda f: f.geometry().length())
    h = QgsGeometry(f.geometry())
    p = h.vertexAt(1)
    antes = h.length()
    h.get().insertVertex(QgsVertexId(0, 0, 1), p)
    with edit(dst):
        dst.changeGeometry(f.id(), h)
    d = v.conferir_dsgtools(salvar=True)
    print(d)
    assert d["antes"]["geometrias_invalidas"] >= 1 and d["corrigidas"] == 1 and d["depois"]["geometrias_invalidas"] == 0, d
    assert abs(dst.getFeature(f.id()).geometry().length() - antes) < 1e-12
    assert "| Geometrias inválidas | 0 | 0 |" in rel
else:
    assert "NÃO foi feita" in g["dsgtools"]["erro"] and "NÃO foi feita" in rel, g["dsgtools"]
assert "Contorno Planejado" in rel and "nenhuma geometria foi copiada" in rel and "Carta 1980" in rel and "TESTE" not in rel
print("OK", g["vias"], "trechos;", "com DSGTools" if tem else "sem DSGTools")
sys.stdout.flush()
os._exit(0)
