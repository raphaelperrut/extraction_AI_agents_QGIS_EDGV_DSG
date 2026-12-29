# -*- coding: utf-8 -*-
"""Teste sem internet: bairro simulado, com a rede deslocada de propósito em (+4, -3) m."""
import json, math, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np
from osgeo import gdal, osr
from qgis.core import QgsApplication, QgsProject, QgsRasterLayer, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry, QgsPointXY, QgsVectorLayer
app = QgsApplication([], False); app.initQgis()
from com_dsgtools import liga
TEM = liga()  # True quando o DSGTools está neste QGIS
from via_dsg import Via
from via_dsg.fontes import e_google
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


def camada(nome, extra=()):
    """As vias simuladas como camada aberta no QGIS."""
    cs = ["highway", "name", "surface", "lanes", "oneway", *extra]
    c = QgsVectorLayer("LineString?crs=EPSG:4326&" + "&".join(f"field={k}:string" for k in cs), nome, "memory")
    pos, fs = {e["id"]: QgsPointXY(e["lon"], e["lat"]) for e in el}, []
    for w in vias:
        f = QgsFeature(c.fields()); f.setGeometry(QgsGeometry.fromPolylineXY([pos[k] for k in w["nodes"]]))
        for k, x in w["tags"].items(): f[k] = x
        fs.append(f)
    c.dataProvider().addFeatures(fs); QgsProject.instance().addMapLayer(c)
    return c


v = Via(os.path.join(D, "tarefa"))
r = QgsRasterLayer(tif, "img"); QgsProject.instance().addMapLayer(r)
print(v.criar_banco(os.path.join(D, "b.gpkg"))["modelo"])
b = t.transformBoundingBox(r.extent())
print(v.definir(imagem="img", area=[b.xMinimum() + 2e-5, b.yMinimum() + 2e-5, b.xMaximum() - 2e-5, b.yMaximum() - 2e-5]))
oficial, CAMPOS = camada("base municipal"), {k: k for k in ("highway", "name", "surface", "lanes", "oneway")}
# imagem do Google só em modo de teste
goo = QgsRasterLayer("type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}", "Imagem", "wms"); QgsProject.instance().addMapLayer(goo)
assert "erro" in v.definir(imagem="Imagem") and "erro" in v.imagem_google() and v.est["imagem"] == r.id()
xml = os.path.join(D, "disfarce.xml"); open(xml, "w").write("<GDAL_WMS><Service name='TMS'><ServerUrl>https://mt1.google.com/x</ServerUrl></Service></GDAL_WMS>")
assert e_google(QgsRasterLayer(xml, "ortofoto")) and not e_google(r)
# OpenStreetMap não vira geometria; fonte sem classificação é recusada
assert "OpenStreetMap" in v.montar_rede(camada("ruas", ("osm_id",)), "oficial: disfarce", CAMPOS)["erro"]
assert "erro" in v.montar_rede(oficial, "não oficial: qualquer", CAMPOS) and "erro" in v.montar_rede(oficial, "sei lá", CAMPOS)
m = v.montar_rede(oficial, "oficial: base municipal", CAMPOS); print(m)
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
assert v.janelas()["lado_m"] == 600 and Via(os.path.join(D, "outra_escala"), escala=50000).minimo("janela_mm") == 1200
v.janelas(300); o = v.ver(janela="B2", limpa_ao_lado=True); print(o["png"], o["vias"])
pd = v.podar(); print(pd); assert pd['retiradas'] == 1, pd  # só o serviço de 80 m; as que chegam à moldura ficam
print(v.atribuir(v.por_nome("Avenida Dupla"), nr_faixas="6"))
x = v.atribuir(v.por_nome('Avenida Dupla')[:1], tipo=99); print(x); assert 'domínio' in x['erro']
print({k: x for k, x in v.validar().items() if k != "nomes_para_revisar"})
assert "erro" in v.gravar()
for e, q in v.rede.arestas.items():
    if q["at"]["revestimento"] == 9999: v._atribui(e, dict(revestimento=3), "imagem")
p0 = v.gravar(); assert {"janelas_nao_abertas", "varredura"} == set(p0["pendencias"]), p0  # a área tem de ser vista inteira
p0 = v.gravar(mesmo_com_pendencias=True); print(p0)  # conferência não impede gravar: volta como recado para o revisor
assert "erro" not in p0 and "demais_transportes" in p0["para_o_revisor"] and v.est["vistas"] == {"B2": "aberta"}, p0
v.atribuir("resto", nr_faixas="2", nr_pistas="1", canteiro_divisorio=2, revestimento=3); assert v.validar()["presumidos"] == 0
v.confirmar(list(v.rede.arestas)); v.marcar_vista(list(v.janelas()["centros"]))
v.transportes_procurados("imagem inteira, sem achar")
e0 = max(v.rede.arestas, key=lambda e: comprimento(v.rede.pts(e))); q0 = v.rede.pts(e0); L0 = comprimento(q0)
m0 = ponto_em(q0, L0 / 2)[0]; v.remendar(e0, [ponto_em(q0, L0 / 2 - 10)[0], (m0[0] + 1, m0[1] + 1), ponto_em(q0, L0 / 2 + 10)[0]])
assert v.rede.pts(e0)[0] == q0[0] and v.rede.pts(e0)[-1] == q0[-1] and abs(comprimento(v.rede.pts(e0)) - L0) < 3; v.desfazer()
# hierarquia das fontes: oficial > carta > não oficial; o que diverge vai para o relatório
r1 = v.por_nome("Rua 1 de Maio")
assert "erro" in v.atribuir(r1, nome="Rua X") and "erro" in v.atribuir(r1, fonte="qualquer", nome="Rua X")
v.atribuir(r1, fonte="não oficial: OpenStreetMap", nome="Rua Errada"); v.atribuir(r1, fonte="carta: MI 1234, 1980", nome="Rua Velha")
assert v.rede.arestas[r1[0]]["at"]["nome"] == "Rua 1 de Maio" and len(v.est["divergencias"]) == 2 * len(r1), v.est["divergencias"]
sem = v.nova_via([(X0 + 480, Y0 + 640), (X0 + 580, Y0 + 700)], tol=0.1)["id"]
v.atribuir(sem, fonte="não oficial: OpenStreetMap", nome="Rua Z"); v.atribuir(sem, fonte="carta: MI 1234, 1980", nome="Rua Y")
assert v.rede.arestas[sem]["at"]["nome"] == "Rua Y"; v.excluir(sem, "teste")
# base oficial por posição, com a geometria ignorada
at = QgsVectorLayer("LineString?crs=EPSG:31981&field=rev:string&field=nm:string", "cadastro", "memory"); QgsProject.instance().addMapLayer(at)
f = QgsFeature(at.fields()); f["rev"] = "calçada"; f["nm"] = "RUA 2 DE MAIO"; f.setGeometry(QgsGeometry.fromWkt(f"LineString({X0 - 50} {Y0 + 268}, {X0 + 760} {Y0 + 268})")); at.dataProvider().addFeature(f)
r2 = v.por_nome("Rua 2 de Maio"); pts = {e: v.rede.pts(e) for e in r2}
u = v.atributos_da_fonte("cadastro", "oficial: prefeitura", {"nome": "nm", "revestimento": ("rev", {"calçada": 4})}); print(u)
assert u["vias_por_atributo"]["nome"] == len(r2) and all(v.rede.pts(e) == p for e, p in pts.items())
assert all(v.rede.arestas[e]["at"]["revestimento"] == 3 for e in r2)  # o que se viu na imagem fica, com a divergência anotada
# geometria igual à do OpenStreetMap é acusada
q = v.rede.pts(max(v.rede.arestas, key=lambda e: comprimento(v.rede.pts(e))))
ti = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31981"), QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance())
nn = [dict(type="node", id=k, **dict(zip(("lon", "lat"), (lambda z: (z.x(), z.y()))(ti.transform(QgsPointXY(*z)))))) for k, z in enumerate(q)]
json.dump(dict(elements=nn + [dict(type="way", id=1, nodes=[n["id"] for n in nn], tags=dict(highway="residential"))]), open(v._arq("osm.json"), "w"))
assert any("OpenStreetMap" in x["descricao"] for x in v.validar()["resumo"]); os.remove(v._arq("osm.json"))
print(v.osm_perto(q[0]))
print(v.varrer(osm=False)); v.ponta_certa([x[0] for x in v._encontros()])
g = v.gravar(salvar=True); print(g); assert "erro" not in g, g
d = g["dsgtools"]; assert d["feita"] == TEM
if TEM: assert d["depois"] == dict(invalidas=0, vertices=0), d
if TEM:  # defeito posto no banco: vértice repetido e vértice tirado
    c = v._camada(v.est["destino"]); c.startEditing(); fs = list(c.getFeatures()); fs.sort(key=lambda f: -f.geometry().length())
    h = QgsGeometry(fs[0].geometry()); a0 = h.vertexAt(0); h.insertVertex(a0, 1); c.changeGeometry(fs[0].id(), h)
    p0, p1 = fs[1].geometry().vertexAt(0), fs[1].geometry().vertexAt(1); mx, my = (p0.x() + p1.x()) / 2, (p0.y() + p1.y()) / 2
    f = QgsFeature(c.fields()); f.setAttributes(fs[1].attributes()); f["id"] = "cruza"; f["fid"] = None
    f.setGeometry(QgsGeometry.fromWkt(f"MultiLineString(({mx - .0002} {my - .000115}, {mx - .00006} {my - .0000345}, {mx + .00006} {my + .0000345}, {mx + .0002} {my + .000115}))")); assert c.addFeature(f)
    med = lambda: {f["id"]: f.geometry().length() for f in c.getFeatures()}
    m0 = med(); v.est["gravadas"].append("cruza"); d = v.conferir_dsgtools(); print(d)
    m1 = med(); assert all(abs(m0[k] - m1[k]) < 1e-6 for k in m0), "vértice inserido no segmento errado: a linha mudou"
    assert d["antes"]["invalidas"] and d["antes"]["vertices"] and d["depois"] == dict(invalidas=0, vertices=0), d
    # linha que cruza a si mesma, ainda não salva: é apontada, sem derrubar a conferência
    f["id"] = "no"; f.setGeometry(QgsGeometry.fromWkt(f"MultiLineString(({mx} {my + .001}, {mx + .0002} {my + .0012}, {mx + .0002} {my + .001}, {mx} {my + .0012}))")); assert c.addFeature(f)
    v.est["gravadas"].append("no"); d = v.conferir_dsgtools(); print(d["sobrou"]); assert d["sobrou"]
    v.est["gravadas"].remove("no"); v.est["gravadas"].remove("cruza"); c.rollBack()
txt = open(g["relatorio"], encoding="utf-8").read(); assert "Fontes que discordam" in txt and "Conferência final com o DSGTools" in txt and "Rua Errada" in txt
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
cr = QgsProject.instance().mapLayersByName("aux_revisao_p")[0]; f = QgsFeature(cr.fields()); f["descricao"] = "via deslocada"
f.setGeometry(QgsGeometry.fromWkt("MultiPoint((%f %f))" % (b.center().x(), b.center().y()))); cr.dataProvider().addFeature(f)
fl = v.flags(); print(fl); print(v.fechar_flag(**{k: fl["flags"][0][k] for k in ("camada", "fid")}, justificativa="ajustada")); assert v.flags()["abertos"] == 0
print("TUDO CERTO", D)
