# -*- coding: utf-8 -*-
"""Teste sem internet: vale simulado com um córrego, um afluente, mata ciliar e um açude com barragem.

Rode no Python do QGIS. Para guardar os arquivos (o teste do revisor usa), passe uma pasta: teste_sintetico.py <pasta>
"""
import json, math, os, sys, tempfile
sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
import numpy as np
from osgeo import gdal, osr
from qgis.core import QgsApplication, QgsProject, QgsRasterLayer, QgsCoordinateReferenceSystem, QgsCoordinateTransform
app = QgsApplication([], False)
app.initQgis()
from hid_dsg import Hidro
D = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
os.makedirs(D, exist_ok=True)
X0, Y0, L = 794000.0, 8857000.0, 3000.0                    # EPSG:31982, área de 3 x 3 km


def eixo(y):                                                # córrego principal, corre de norte para sul
    return 1500 + 120 * np.sin(y / 420.0)


def afluente(x):                                            # chega ao principal em y = 1500
    return 1500 + (x - eixo(1500)) * 0.35


def raster(nome, bandas, r, tipo):
    s = osr.SpatialReference()
    s.ImportFromEPSG(31982)
    h, w = bandas[0].shape
    ds = gdal.GetDriverByName("GTiff").Create(os.path.join(D, nome), w, h, len(bandas), tipo)
    ds.SetGeoTransform((X0, r, 0, Y0 + h * r, 0, -r))
    ds.SetProjection(s.ExportToWkt())
    for i, b in enumerate(bandas):
        ds.GetRasterBand(i + 1).WriteArray(b)
    return os.path.join(D, nome)


def malha(r):
    n = int(L / r)
    x = (np.arange(n) + .5) * r
    return np.meshgrid(x, x[::-1])


ACUDE = (2150.0, 60.0)                                      # x do centro e raio, no eixo do afluente
x, y = malha(30.0)
dp = np.abs(x - eixo(y))
da = np.where(x > eixo(1500), np.abs(y - afluente(x)) / math.hypot(1, .35), 9999)
mdt = np.minimum(200 + y * 0.02 + dp * 0.06, 200 + 1500 * 0.02 + np.maximum(x - eixo(1500), 0) * 0.025 + da * 0.06)
arq_mdt = raster("mdt.tif", [mdt.astype(np.float32)], 30.0, gdal.GDT_Float32)
x, y = malha(1.5)
rng = np.random.default_rng(1)
dp = np.abs(x - eixo(y))
da = np.where(x > eixo(1500), np.abs(y - afluente(x)) / math.hypot(1, .35), 9999)
img = np.empty(x.shape + (3,), np.float32)
img[:] = (165, 140, 105)                                    # pasto seco
img[(dp < 25) | ((da < 20) & (x < 2850))] = (45, 75, 40)    # mata ciliar
cx, raio = ACUDE
img[np.hypot(x - cx, y - afluente(cx)) < raio] = (35, 60, 85)
img = np.clip(img + rng.normal(0, 5, img.shape), 0, 255).astype(np.uint8)
arq_img = raster("imagem.tif", [img[:, :, b] for b in range(3)], 1.5, gdal.GDT_Byte)

h = Hidro(os.path.join(D, "tarefa"))
print(h.criar_banco(os.path.join(D, "banco.gpkg"))["modelo"])
r = QgsRasterLayer(arq_img, "imagem")
QgsProject.instance().addMapLayer(r)
t = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31982"), QgsCoordinateReferenceSystem("EPSG:4326"), QgsProject.instance())
b = t.transformBoundingBox(r.extent().buffered(-150))
area = [b.xMinimum(), b.yMinimum(), b.xMaximum(), b.yMaximum()]
json.dump(area, open(os.path.join(D, "area.json"), "w"))
s = h.definir(imagem="imagem", area=area)
assert "erro" not in s, s
u = h.usar_mdt(arq_mdt)
assert "erro" not in u, u
d = h.drenagem_do_mdt()
print(d)
assert "erro" not in d, d


def trechos():
    return {k: [(p[0] - X0, p[1] - Y0) for p in h.rede.pts(k)] for k in h.rede.arestas}


def desvio():                                               # distância de cada vértice ao curso verdadeiro mais próximo
    q = [min(abs(a - eixo(b)), abs(b - afluente(a)) if a > eixo(1500) - 30 else 9999) for p in trechos().values() for a, b in p]
    return float(np.percentile(q, 90))


print("trechos:", len(trechos()), "| 90% dos vértices a menos de", round(desvio(), 1), "m do curso verdadeiro")
assert len(trechos()) >= 3 and desvio() < 15

P = lambda a, b_: [X0 + a, Y0 + b_]
v = h.ver(centro=P(cx, afluente(cx)), lado=400)
assert os.path.exists(v["arquivo"] if "arquivo" in v else v["png"]), v
m = h.novo("massa_dagua", [P(cx + raio * math.cos(a), afluente(cx) + raio * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 40, endpoint=False)], tipo=10)
print(m)
assert "erro" not in m, m
bx = cx - raio
ba = h.novo("barragem", [P(bx, afluente(cx) - 45), P(bx, afluente(cx) + 45)], tipo=1, material_construcao=23)
assert "erro" not in ba, ba
# elementos hidrográficos: a geometria sai do tipo e do número de pontos
R_ = lambda y, w, k: [P(float(eixo(y)) + w * math.cos(a), y + w * math.sin(a)) for a in np.linspace(0, 2 * math.pi, k, endpoint=False)]
L_ = lambda y, w: [P(float(eixo(y)) - w, y), P(float(eixo(y)) + w, y)]
M_ = lambda *ys: [P(float(eixo(y)), y) for y in ys]
for nome, classe, pts, at, geo in (
        ("ilha", "ilha", [P(cx + 30 * math.cos(a), afluente(cx) + 30 * math.sin(a)) for a in np.linspace(0, 2 * math.pi, 20, endpoint=False)], dict(tipo=3, nome="Ilha do Teste"), "a"),
        ("corredeira", "elemento_hidrografico", M_(800, 840, 880), dict(tipo=12), "l"), ("corredeira curta", "elemento_hidrografico", M_(600), dict(tipo=12), "p"),
        ("corredeira larga", "elemento_hidrografico", R_(400, 40, 12), dict(tipo=12, geometria="a"), "a"), ("cachoeira", "elemento_hidrografico", M_(1000), dict(tipo=9), "p"),
        ("salto", "elemento_hidrografico", L_(1200, 15), dict(tipo=10), "l"), ("banco de areia", "elemento_hidrografico", R_(2200, 35, 16), dict(tipo=14), "a")):
    n_ = h.novo(classe, pts, **at)
    assert "erro" not in n_ and not n_["aviso"] and h.fe[n_["id"]]["g"] == geo, (nome, n_)
print(h.eixos())
print(h.sentido())
print(h.finalizar())
c = h.tracar_curvas()
print(c)
assert c["curvas"] > 3, c
x = h.atribuir(list(h.rede.arestas)[:1], tipo=77)
assert "domínio" in x.get("erro", ""), x
assert "erro" in h.atribuir(list(h.rede.arestas)[:1], regime=1), "o regime é sempre desconhecido"
assert all(r["at"]["regime"] == 0 for r in list(h.rede.arestas.values()) + list(h.fe.values()) if "regime" in r["at"])
va = h.validar()
print(va)
assert "erro" in h.gravar(), "gravar tem de recusar com janela por ver"
h.marcar_vista(list(h.janelas()["centros"]))
g = h.gravar(mesmo_com_pendencias=True, salvar=True)
print(g)
n = g["feicoes"]
assert n["elemnat_trecho_drenagem_l"] >= 3 and n["cobter_massa_dagua_a"] == 1 and n["infra_barragem_l"] == 1, g
assert n["elemnat_ilha_a"] == 1 and [n["elemnat_elemento_hidrografico_" + s] for s in "pla"] == [2, 2, 2], g
assert h.gravar(mesmo_com_pendencias=True, salvar=True)["feicoes"] == n, "regravar mudou a quantidade"
co = h.coerencia()
print(co)
h.carregar_do_destino()
assert h.validar()["erros"] == va["erros"] == 0, va
print("TUDO CERTO", D)
