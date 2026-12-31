# -*- coding: utf-8 -*-
"""Teste sem internet: terreno simulado de 5 x 5 km com vila, povoado, morro, serra, rio com praia, ilha sem nome e uma carta antiga desenhada.

Rode no Python do QGIS: teste_sintetico.py [pasta] [2.0 ou 1.4]. A pasta guarda os arquivos (o teste do revisor usa).
"""
import json
import os
import sys
import tempfile
import types

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np
from osgeo import gdal, osr
from qgis.core import QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorFileWriter, QgsVectorLayer
from qgis.PyQt.QtCore import QPointF
from qgis.PyQt.QtGui import QColor, QFont, QImage, QPainter
app = QgsApplication([], False)
app.initQgis()
import topo_dsg.comum as comum  # noqa: E402
from topo_dsg import Toponimos, nomes  # noqa: E402

D = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
MODELO = sys.argv[2] if len(sys.argv) > 2 else "2.0"
os.makedirs(D, exist_ok=True)
X0, Y0, L, R = 790000.0, 8870000.0, 5000, 5.0        # EPSG:31982, metros, metros por pixel
P, N = QgsProject.instance(), int(L / R)
feito = []


def ok(nome, cond, extra=""):
    print("ok  " if cond else "ERRO", nome, extra if not cond else "")
    feito.append(bool(cond))


def raster(nome, bandas, tipo=gdal.GDT_Byte):
    s = osr.SpatialReference()
    s.ImportFromEPSG(31982)
    n = bandas[0].shape[0]
    ds = gdal.GetDriverByName("GTiff").Create(os.path.join(D, nome + ".tif"), n, n, len(bandas), tipo)
    ds.SetGeoTransform((X0, L / n, 0, Y0 + L, 0, -L / n))
    ds.SetProjection(s.ExportToWkt())
    for i, b in enumerate(bandas):
        ds.GetRasterBand(i + 1).WriteArray(b)
    ds = None
    P.addMapLayer(QgsRasterLayer(os.path.join(D, nome + ".tif"), nome))


# relevo: morro com cume em (1000, 4000) e serra de (3000, 4500) a (4600, 3300)
xx, yy = np.meshgrid((np.arange(N) + .5) * R, L - (np.arange(N) + .5) * R)
SERRA = [(3000, 4500), (3800, 4000), (4600, 3300)]
z = 200 + 120 * np.exp(-((xx - 1000) ** 2 + (yy - 4000) ** 2) / 2 / 220 ** 2)
for (a, b), (c, d) in zip(SERRA, SERRA[1:]):
    u = np.clip(((xx - a) * (c - a) + (yy - b) * (d - b)) / ((c - a) ** 2 + (d - b) ** 2), 0, 1)
    z = np.maximum(z, 200 + 180 * np.exp(-((xx - a - u * (c - a)) ** 2 + (yy - b - u * (d - b)) ** 2) / 2 / 150 ** 2))
raster("mdt", [z.astype(np.float32)], gdal.GDT_Float32)
img = np.empty((N, N, 3), np.uint8)
img[:] = (105, 118, 78)
img[(yy < 700)] = (40, 60, 80)
for a, b, c, d in ((500, 1500, 1500, 2300), (3300, 1700, 3700, 2100), (2300, 2600, 2700, 3000)):
    img[(xx > a) & (yy > b) & (xx < c) & (yy < d) & ((xx // 10 + yy // 10) % 3 == 0)] = (190, 130, 100)
raster("imagem", [img[:, :, i] for i in range(3)])

# carta antiga: papel claro com os nomes
M = 2000
q = QImage(M, M, QImage.Format.Format_RGB32)
q.fill(QColor("#fbf6e4"))
pt = QPainter(q)
pt.setPen(QColor("black"))
pt.setFont(QFont("Arial", 16))
CARTA = [("Vl. Esperança", 1000, 1900), ("Pov. STO. ANTÔNIO", 3500, 1900), ("Mro. do Cruzeiro", 900, 3900), ("Pr. das Garças", 2500, 720), ("I. Comprida", 3600, 400), ("SERRA AZUL", 3700, 4050)]
for n, x, y in CARTA:
    pt.drawText(QPointF(x / L * M, (1 - y / L) * M), n)
pt.end()
b = q.bits()
b.setsize(q.sizeInBytes())
v = np.frombuffer(b, np.uint8).reshape(M, M, 4)
raster("carta", [v[:, :, i].copy() for i in (2, 1, 0)])

T = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31982"), QgsCoordinateReferenceSystem("EPSG:4674"), P)


def vetor(nome, tipo, campos, fs):
    m = QgsVectorLayer(f"{tipo}?crs=EPSG:4674&" + "&".join(f"field={c}" for c in campos), nome, "memory")
    for pts, at in fs:
        l = [QgsPointXY(X0 + x, Y0 + y) for x, y in pts]
        g = QgsGeometry.fromPolygonXY([l + l[:1]]) if "Polygon" in tipo else QgsGeometry.fromPointXY(l[0])
        g.transform(T)
        if tipo.startswith("Multi"):
            g.convertToMultiType()
        f = QgsFeature(m.fields())
        f.setGeometry(g)
        f.setAttributes(at)
        assert m.dataProvider().addFeatures([f])[0]
    a, o = os.path.join(D, nome + ".gpkg"), QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.layerName = "GPKG", nome
    QgsVectorFileWriter.writeAsVectorFormatV3(m, a, P.transformContext(), o)
    c = QgsVectorLayer(f"{a}|layername={nome}", nome, "ogr")
    assert c.isValid() and c.featureCount() == len(fs)
    P.addMapLayer(c)
    return c


def ret(a, b, c, d):
    return [(a, b), (c, b), (c, d), (a, d)]


vetor("cobter_massa_dagua_a", "MultiPolygon", ["nome:string"], [(ret(-100, -100, 5100, 700), [None])])
vetor("cobter_area_edificada_a", "MultiPolygon", ["nome:string"], [(ret(500, 1500, 1500, 2300), [None]), (ret(3300, 1700, 3700, 2100), [None]), (ret(2300, 2600, 2700, 3000), [None])])
ilhas = vetor("elemnat_ilha_p", "MultiPoint", ["nome:string", "tipo:integer"], [([(3650, 420)], [None, 1]), ([(600, 300)], ["Ilha do Meio", 1])])
vetor("ibge", "Point", ["nm_localidade:string", "ds_categoria:string", "populacao:integer"], [([(1010, 1910)], ["VILA ESPERANÇA", "Vila", 3200]), ([(3490, 1890)], ["SANTO ANTÔNIO", "Povoado", 240]), ([(1200, 3000)], ["FAZENDA BOA VISTA", "Lugarejo", 9])])

vetor("osm_lugares", "Point", ["name:string", "osm_id:string"], [([(1100, 2000)], ["Vila Esperança", "1"])])
P.addMapLayer(QgsRasterLayer("type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}", "fundo", "wms"))

# OpenStreetMap simulado, com a recusa por excesso de nós na primeira chamada
G = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31982"), QgsCoordinateReferenceSystem("EPSG:4326"), P)
els = []
for i, (n, x, y, tg) in enumerate([("Vila Esperança", 1100, 2000, dict(place="village", population="3 100")), ("Morro do Cruzeiro", 850, 3950, dict(natural="peak")), ("Loteamento Sol Nascente", 2500, 2800, dict(place="neighbourhood")), ("QD 12 LT 4", 1200, 1700, dict(place="neighbourhood")), ("Praça da Matriz", 1000, 1700, dict(place="locality")), ("Vila Esperansa", 1900, 2100, dict(place="locality"))]):
    g = G.transform(QgsPointXY(X0 + x, Y0 + y))
    els.append(dict(type="node", id=i + 1, lon=g.x(), lat=g.y(), tags=dict(tg, name=n)))
chamadas = []


def falso(url):
    chamadas.append(url)
    return (400, b"") if len(chamadas) == 1 else (200, json.dumps(dict(elements=els)).encode())


comum._pede = falso


def xy(x, y):
    return [X0 + x, Y0 + y]


t = Toponimos(os.path.join(D, "trabalho"))
r = t.criar_banco(os.path.join(D, "banco.gpkg"), MODELO)
ok("banco com as camadas do modelo", len(r["criadas"]) == 8, r)
r = t.definir(imagem="imagem", area=[*(lambda a, b: (a.x(), a.y(), b.x(), b.y()))(T.transform(QgsPointXY(X0 + 20, Y0 + 20)), T.transform(QgsPointXY(X0 + 4980, Y0 + 4980)))], banco="llp_localidade_p", carta="carta", carta_rotulo="carta 1:100.000 de 1980", mdt="mdt")
ok("imagem do Google recusada fora de teste", "erro" in t.definir(imagem="fundo") and "erro" in t.imagem_google() and t.est["imagem"] == P.mapLayersByName("imagem")[0].id() and not t.est.get("teste"))
ok("definir", r.get("camadas_destino") and r["quadros_da_carta"] > 0, r)

# leitura das fontes
ok("OpenStreetMap não é fonte", "erro" in t.fontes() and "erro" in t.fontes("osm_lugares", "lugares") and not chamadas)
ok("fonte sem origem conhecida: pergunta", "erro" in t.fontes("ibge", "lugares da região"))
r = t.fontes("ibge", "IBGE")
ok("IBGE: campos achados sozinhos", r.get("novas") == 3 and r["usados"]["nome"] == "nm_localidade" and r["usados"]["categoria"] == "ds_categoria", r)
q = t.janelas("carta")
for j, c in q["centros"].items():
    w = t.ver(j)
    k = w["metros_por_pixel"]
    n = [(a, (X0 + x - c[0]) / k + 600, 600 - (Y0 + y - c[1]) / k) for a, x, y in CARTA if abs(X0 + x - c[0]) < q["lado_m"] / 2 and abs(Y0 + y - c[1]) < q["lado_m"] / 2]
    itens = [[a, x, y] if a != "SERRA AZUL" else [a, [[(X0 + s - c[0]) / k + 600, 600 - (Y0 + u - c[1]) / k] for s, u in SERRA]] for a, x, y in n]
    if itens:
        r = t.ler(w["vista"], itens)
        ok(f"ler {j}", len(r.get("lidos", {})) == len(itens) or "nao_entraram" in r, r)
    t.marcar_vista(j)
ok("carta toda lida", t.janelas("carta")["por_ver"] == 0)
r = t.lista_fontes()
g = {x["nome"]: x for x in r["nomes"]}
print("     ", {k: (x["sugere"], len(x["fontes"]), x["id"]) for k, x in g.items()})
ok("duas fontes da vila num lugar só", len(g["Vila Esperança"]["fontes"]) == 2, g.get("Vila Esperança"))
ok("abreviatura por extenso", {"Povoado Santo Antônio", "Morro do Cruzeiro", "Praia das Garças", "Ilha Comprida", "Serra Azul"} <= set(g), list(g))

# consulta ao OpenStreetMap: responde a dúvida e não entra em nada
antes = json.dumps([t.est["fontes"], t.est["topo"]])
r = t.consultar_osm("falta algum nome?")
ok("consulta ao OSM em blocos, sem quadra e lote", len(r["nomes"]) == 5 and r["endereco_de_quadra_ou_lote"] == 1 and len(chamadas) == 5, r)
ok("consulta diz o que só o OSM tem e não guarda posição", "Loteamento Sol Nascente" in r["so_no_osm"] and "Vila Esperança" not in r["so_no_osm"] and antes == json.dumps([t.est["fontes"], t.est["topo"]]) and all(v % 100 == 0 for x in r["nomes"] for v in x["olhar_perto_de"]), r)
ok("nome com fonte OSM ou Google recusado", all("erro" in t.criar("Loteamento Sol Nascente", xy(2500, 2800), "L", 8, f) for f in ("OSM", "OpenStreetMap", "Google Maps")))

# decisão
r = t.aceitar(g["Vila Esperança"]["id"])
ok("aceitar vila", r.get("novos"), r)
r = t.aceitar(g["Povoado Santo Antônio"]["id"], tipo=6)
ok("aceitar povoado", r.get("novos"), r)
r = t.juntar(g["Santo Antônio"]["id"], r["novos"][0].split()[0])
ok("juntar fonte com outra forma do nome", "IBGE" in r.get("fonte", "") and "carta" in r["fonte"], r)
r = t.aceitar([g[n]["id"] for n in ("Morro do Cruzeiro", "Praia das Garças", "Serra Azul")])
ok("aceitar relevo", len(r.get("novos", [])) == 3, r)
r = t.criar("Loteamento Sol Nascente", xy(2500, 2800), "L", 8, "reambulação 2026")
ok("criar com fonte de campo", "id" in r, r)
PR = f"F{t._poe_fontes([dict(t.est['fontes']['1'], nome='Praça da Matriz', bruto='Praça da Matriz', p=xy(1000, 1700), classe=(k := t._sugere('Praça da Matriz'))[0], tipo=k[1], ref='x', texto='')], 'IBGE')[0]}"
r = t.aceitar(PR)
if MODELO == "2.0":
    ok("praça não vira localidade sem tipo", r.get("nao_entraram"), r)
else:  # a 1.4 não tem código para praça
    ok("praça vira nome local na 1.4", r.get("novos"), r)
    t.desfazer()
r = t.recusar([PR, g["Fazenda Boa Vista"]["id"]], "é de outra subfase")
id_ = {x["at"]["nome"]: f"T{k}" for k, x in t.est["topo"].items()}
serra = t.est["topo"][id_["Serra Azul"][1:]]
ok("serra é linha", serra["forma"] == "l" and serra["at"]["tipo"] == 1)
ok("serra em ponto recusada", "erro" in t.criar("Serra Torta", xy(2000, 3500), "R", 1, "operador"))
ok("cidade sem população recusada", "erro" in t.criar("Cidade Nova", xy(2000, 3500), "L", 1, "operador"))
ok("nome só com a imagem recusado", "erro" in t.criar("Vila Nova", xy(2000, 3500), "L", 8, "imagem"))
ok("repetido recusado", "erro" in t.criar("Vila Esperança", xy(1100, 1950), "L", 4, "operador"))
ok("fora da moldura recusado", "erro" in t.criar("Longe", xy(6000, 3500), "L", 8, "operador"))

# a fonte oficial manda no nome e no tipo; a carta, na falta dela
ok("tipo e grafia da fonte oficial", t.est["topo"][id_["Vila Esperança"][1:]]["at"]["tipo"] == 4 and t.est["topo"][id_["Vila Esperança"][1:]]["de"]["nome"].startswith("IBGE"), t.est["topo"][id_["Vila Esperança"][1:]])
t.identificar(id_["Vila Esperança"], tipo=6, fonte="carta 1:100.000 de 1980")
ok("tipo contra a fonte oficial acusado", any(x["codigo"] == "F03" for x in t.validar()["exemplos"]), t.validar())
t.desfazer()

# relevo e nome de outras feições
e = [x for x in t.validar()["exemplos"] if x["codigo"] == "P03"]
r = t.ao_cume(id_["Morro do Cruzeiro"])
p = t.est["topo"][id_["Morro do Cruzeiro"][1:]]["pts"][0]
ok("morro no cume", e and abs(p[0] - X0 - 1000) < 25 and abs(p[1] - Y0 - 4000) < 25, (e, r, p))
r = t.sem_nome()
ok("ilha sem nome achada, com candidato", len(r["lista"]) >= 1 and any(x["candidatos"] and x["nome_obrigatorio"] for x in r["lista"]), r)
i = next(x for x in r["lista"] if x["id"].startswith("elemnat_ilha_p"))
r = t.nomear(i["id"], f=i["candidatos"][0].split()[0])
ok("nomear ilha", r.get("nome") == "Ilha Comprida", r)
ok("não troca nome de outra subfase", "erro" in t.nomear("elemnat_ilha_p 2", "Outra", "operador"))
r = t.excluir(id_["Loteamento Sol Nascente"], "teste")
ok("mancha sem nome acusada", any(x["codigo"] == "S01" for x in t.validar()["exemplos"]), t.validar())
t.desfazer()
ok("desfazer", id_["Loteamento Sol Nascente"][1:] in t.est["topo"])
r = t.identificar(id_["Loteamento Sol Nascente"], nome="lot.  sol nascente", fonte="operador")
ok("identificar põe por extenso", t.est["topo"][id_["Loteamento Sol Nascente"][1:]]["at"]["nome"] == "Loteamento Sol Nascente", r)
w = t.ver_toponimos()
ok("folha de conferência", w["arquivo"] and os.path.exists(w["arquivo"]))
r = t.gravar()
ok("conferência não impede gravar, vai para o revisor", "erro" not in r and "por_conferir_na_imagem" in r["para_o_revisor"], r)
t.conferidos([f"T{k}" for k in t.est["topo"]])
print("     ", t.pendencias(), t.validar()["exemplos"])
assert t.duvida(list(t.est["topo"])[0], "simulada, confira") == {"duvidas": 1}
r = t.gravar(salvar=True)
assert sum("duvida: simulada, confira" in str(f["observacao"]) for c in t._camadas_gravadas() if c and c.fields().indexOf("observacao") >= 0 for f in c.getFeatures()) == 1, "a dúvida tem de ir para a feição"
ok("gravar", r.get("conferencia", {}).get("ok"), r)
f = {x["nome"]: x for x in P.mapLayersByName("llp_localidade_p")[0].getFeatures()}
ok("atributos no banco", f["Vila Esperança"]["tipo"] == 4 and "IBGE" in f["Vila Esperança"]["observacao"] and f["Vila Esperança"]["visivel"] == 1 and comum.limpo(f["Vila Esperança"]["populacao"]) is None, {k: x.attributes() for k, x in f.items()})
ok("ilha com nome no banco", {x["nome"] for x in P.mapLayersByName("elemnat_ilha_p")[0].getFeatures()} == {"Ilha Comprida", "Ilha do Meio"})
r = t.gravar(salvar=True)
ok("regravar não mexe", r["o_que_mudou"] == {"sem mudança": 6}, r)

# corretor: outra pasta, a partir do banco
c = Toponimos(os.path.join(D, "corretor"))
c.definir(imagem="imagem", area=[*(lambda a, b: (a.x(), a.y(), b.x(), b.y()))(T.transform(QgsPointXY(X0 + 20, Y0 + 20)), T.transform(QgsPointXY(X0 + 4980, Y0 + 4980)))], banco="llp_localidade_p", mdt="mdt")
r = c.carregar_do_destino()
ok("corretor carrega", len(c.est["topo"]) == 6, r)
k = next(k for k, x in c.est["topo"].items() if x["at"]["nome"] == "Vila Esperança")
c.mover(k, xy(1050, 1850))
c.identificar(k, tipo=8, fonte="operador")
r = c.gravar(True, salvar=True)
f = next(x for x in P.mapLayersByName("llp_localidade_p")[0].getFeatures() if x["nome"] == "Vila Esperança")
g = f.geometry()
g.transform(QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:4674"), QgsCoordinateReferenceSystem("EPSG:31982"), P))
ok("correção chega ao banco, e só ela", r["o_que_mudou"] == {"alteradas": 1, "sem mudança": 5} and f["tipo"] == 8 and abs(g.asMultiPoint()[0].x() - X0 - 1050) < .1, (r, f["tipo"]))
if MODELO == "2.0":
    k2 = next(k for k, x in c.est["topo"].items() if "Santo Antônio" in x["at"]["nome"])
    r = c.poligono(k2)
    ok("localidade em polígono", "id" in r and abs(r["hectares"] - 16) < .2, r)
    r = c.gravar(True, salvar=True)
    ok("polígono no banco", r.get("feicoes", {}).get("llp_localidade_a") == 1 and r["conferencia"]["ok"], r)
ok("no modo corretor a dúvida antiga sai do banco", not sum("duvida:" in str(f["observacao"]) for x in c._camadas_gravadas() if x and x.fields().indexOf("observacao") >= 0 for f in x.getFeatures()))
c.duvida(next(iter(c.est["topo"])), "simulada, confira")  # o teste do revisor conta com ela
c.gravar(True, salvar=True)
# vértice novo a poucos metros de outro, em camada em graus: tem de entrar no segmento certo
from topo_dsg.geometria import insere_vertice
certos = 0
for i in range(1, 60):
    g = QgsGeometry.fromPolylineXY([QgsPointXY(-48.4, -10.2), QgsPointXY(-48.39, -10.2), QgsPointXY(-48.39, -10.19)])
    q, k = (QgsPointXY(-48.39 - i * 2e-6, -10.2), QgsPointXY(-48.39, -10.2 + i * 2e-6))[i % 2], g.length()
    certos += insere_vertice(g, q, 1e-6) and abs(g.length() - k) < 1e-9 and g.constGet().nCoordinates() == 4
ok("vértice inserido no segmento certo, em graus", certos == 59, certos)

# DSGTools: com a pasta que contém o complemento em DSGTOOLS_DIR, roda de verdade; sem ela, o agente tem de avisar
if os.environ.get("DSGTOOLS_DIR"):
    sys.path.append(os.path.join(QgsApplication.pkgDataPath(), "python", "plugins"))
    from processing.core.Processing import Processing
    Processing.initialize()
    sys.path.append(os.environ["DSGTOOLS_DIR"])
    sys.modules["DsgTools"] = types.ModuleType("DsgTools")  # só os algoritmos, sem a interface do complemento
    sys.modules["DsgTools"].__path__ = [os.path.join(os.environ["DSGTOOLS_DIR"], "DsgTools")]
    from DsgTools.core.DSGToolsProcessingAlgs.dsgtoolsProcessingAlgorithmProvider import DSGToolsProcessingAlgorithmProvider
    prov = DSGToolsProcessingAlgorithmProvider()
    QgsApplication.processingRegistry().addProvider(prov)
    r = c.dsgtools()
    ok("DSGTools roda e o banco está limpo", r["rodou"] and r["ok"], r)
    para = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31982"), QgsCoordinateReferenceSystem("EPSG:4674"), P)
    s = P.mapLayersByName("elemnat_toponimo_fisiografico_natural_l")[0]
    s.startEditing()
    f = next(s.getFeatures())
    g = f.geometry()
    v = g.vertexAt(1)
    g.get().insertVertex(__import__("qgis.core").core.QgsVertexId(0, 0, 1), v)
    s.changeGeometry(f.id(), g)
    if MODELO == "2.0":
        a = P.mapLayersByName("llp_localidade_a")[0]
        a.startEditing()
        for q in ([(100, 3000), (500, 3000), (500, 3400), (100, 3400)], [(500, 3100), (900, 3100), (900, 3300), (500, 3300)], [(100, 4500), (400, 4500), (400, 4800), (110, 4800), (90, 4790), (110, 4790), (100, 4800)]):  # vizinhos sem vértice comum; laço
            f = __import__("qgis.core").core.QgsFeature(a.fields())
            g = QgsGeometry.fromPolygonXY([[QgsPointXY(X0 + x, Y0 + y) for x, y in q + q[:1]]])
            g.transform(para)
            g.convertToMultiType()
            f.setGeometry(g)
            a.addFeature(f)
    r = c.dsgtools(corrigir=False)
    ok("DSGTools acha os erros postos", (r["achados"]["vértice duplicado"] or r["achados"]["geometria inválida"]) and (MODELO == "1.4" or r["achados"]["geometria inválida"] >= 1), r)
    r = c.dsgtools()
    ok("DSGTools: corrigidos e conferidos de novo", r["ok"] and r["corrigidos"].get("vértice duplicado retirado", 0) >= 1 and (MODELO == "1.4" or r["corrigidos"].get("polígono inválido consertado") == 1 and r["corrigidos"].get("vértice inserido", 0) >= 1), r)
    print("     ", r)
else:
    r = c.dsgtools()
    ok("sem o DSGTools, avisa", r["rodou"] is False and "não rodaram" in c._linhas_dsgtools()[0], r)
# esquema do arquivo real do IBGE (Localidades do Brasil, Censo 2022): subcategoria à parte e uma linha por categoria do mesmo lugar
vetor("ibge_2022", "Point", ["NM_LOCALIDADE:string", "CT_LOCALIDADE:string", "SCT_LOCALIDADE:string"], [([(2000, 2000)], ["Capital Nova", "Cidade", "Sede Municipal"]), ([(2000, 2000)], ["Capital Nova", "Cidade", "Capital Estadual"]), ([(3000, 3000)], ["Aldeia Indígena Alta", "Povoado", None]),
      ([(3000, 3000)], ["Aldeia Indígena Alta", "Localidade Indígena", "Agrupamento Indígena"]), ([(2500, 4000)], ["Agrovila do PA Sul - Núcleo A", "Agrovila do PA", None]), ([(4000, 4000)], ["Rio Abaixo", "Outras Localidades", None]), ([(4200, 2500)], ["Condomínios da BR-010", "Núcleo Urbano", None])])
r = c._da_camada("ibge_2022", "IBGE")
v = {x["nome"]: x["tipo"] for x in r["fontes"] if x["classe"] == "L"}
ok("arquivo real do IBGE: tipos, capital, lugar repetido e nomes", v == {"Capital Nova": 2, "Aldeia Indígena Alta": 9 if MODELO == "2.0" else 6, "Agrovila do PA Sul - Núcleo A": 5, "Rio Abaixo": 8, "Condomínios da BR-010": 8} and r["linhas_repetidas"] == 2, r)
print(json.dumps(c.resumo(), ensure_ascii=False))
print(f"{sum(feito)} de {len(feito)} verificações certas. Arquivos em {D}")
sys.stdout.flush()
os._exit(0 if all(feito) else 1)
