# -*- coding: utf-8 -*-
"""Vários blocos ao mesmo tempo, sem janela: nove blocos simulados, rodados em paralelo, juntados e conferidos.

python-qgis testes/teste_blocos.py [pasta] [simultaneos]     padrão: pasta temporária, 2
"""
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time

import numpy as np
from osgeo import gdal, osr

AQUI = os.path.dirname(os.path.abspath(__file__))
RAIZ = os.path.dirname(AQUI)
D = os.path.abspath(sys.argv[1]) if len(sys.argv) > 1 else tempfile.mkdtemp()
N = int(sys.argv[2]) if len(sys.argv) > 2 else 2
X0, Y0, L = 750000.0, 7730000.0, 1000.0
gdal.UseExceptions()


def sj(*a, entrada=None):
    r = subprocess.run([sys.executable, os.path.join(RAIZ, "sem_janela.py"), *a], input=entrada, capture_output=True, text=True, encoding="utf-8")
    return r.returncode, r.stdout + r.stderr


def prepara():
    from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsRectangle, QgsVectorFileWriter, QgsVectorLayer
    app = QgsApplication([], False)
    app.initQgis()
    a = np.full((3000, 3000), 90, np.uint8) + np.random.default_rng(1).integers(0, 12, (3000, 3000), dtype=np.uint8)
    for k in range(6):                                       # ruas claras de 10 m, a cada 500 m
        c = 250 + 500 * k
        a[c - 5:c + 5, :] = a[:, c - 5:c + 5] = 200
    ds = gdal.GetDriverByName("GTiff").Create(os.path.join(D, "imagem.tif"), 3000, 3000, 1, gdal.GDT_Byte, ["COMPRESS=DEFLATE"])
    ds.SetGeoTransform((X0, 1, 0, Y0 + 3000, 0, -1))
    s = osr.SpatialReference()
    s.ImportFromEPSG(31981)
    ds.SetProjection(s.ExportToWkt())
    ds.GetRasterBand(1).WriteArray(a)
    ds = None
    c = QgsVectorLayer("Polygon?crs=EPSG:31981&field=nome:string", "grade", "memory")
    for i in range(3):
        for j in range(3):
            f = QgsFeature(c.fields())
            f["nome"] = f"{'ABC'[j]}{i + 1}"
            f.setGeometry(QgsGeometry.fromRect(QgsRectangle(X0 + i * L, Y0 + (2 - j) * L, X0 + (i + 1) * L, Y0 + (3 - j) * L)))
            c.dataProvider().addFeature(f)
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName = "GPKG"
    assert QgsVectorFileWriter.writeAsVectorFormatV3(c, os.path.join(D, "grade.gpkg"), QgsProject.instance().transformContext(), o)[0] == 0
    return app


# o "desenho do agente": as ruas da imagem com até 4 m de erro em cada bloco, para a divisa ter o que casar
CODIGO = '''
import random
from qgis.core import QgsProject
from via_dsg import Via
v = Via({pasta!r}, escala=25000)
v.criar_banco({banco!r})
r = v.definir(imagem="imagem", destino="infra_via_deslocamento_l", area="area_do_bloco"); assert "erro" not in r and "falta_imagem" not in r, r
o = v.ver(janela="A1"); assert "png" in o, o
i, j = {i}, {j}; random.seed(i * 3 + j); d = lambda: random.uniform(-4, 4)
x0, y0 = {X0} + i * 1000, {Y0} + (2 - j) * 1000
l = []
for k in (250, 750):
    a, b = d(), d(); l += [[(x0 - 20, y0 + k + a), (x0 + 1020, y0 + k + a)], [(x0 + k + b, y0 - 20), (x0 + k + b, y0 + 1020)]]
v.desenhar(l, tipo=5, nome=None)
v.atribuir("resto", revestimento=3, nr_faixas="2", nr_pistas="1", canteiro_divisorio=2)
c = v.casar_divisa(); print("divisa", c["casadas"], len(c.get("sem_par", [])))
v.finalizar_geometria(); v.transportes_procurados("imagem")
g = v.gravar(salvar=True, mesmo_com_pendencias=True); print({{k: g.get(k) for k in ("erro", "vias", "pendencias", "salvo")}}); assert g.get("salvo"), g
'''


def trabalhador(k, plano, rodadas, erros):
    while True:
        r, x = sj("blocos", "proximo", "--plano", plano, "--espera", "30")
        if r == 4:
            return
        if r == 2:
            continue
        if r:
            return erros.append(x)
        n = re.search(r"BLOCO (\S+)", x).group(1)
        t, p, s = time.time(), os.path.join(plano, n), os.path.join(plano, n, "sessao")
        r, y = sj("abrir", "--pasta", s, "--camada", os.path.join(D, "imagem.tif"), "--camada", os.path.join(p, "area.gpkg"))
        if r == 0:
            r, y = sj("rodar", "--pasta", s, "-", entrada=CODIGO.format(pasta=os.path.join(p, "tarefa"), banco=os.path.join(p, n + ".gpkg"), i=int(n[1]) - 1, j="ABC".index(n[0]), X0=X0, Y0=Y0))
        if r:
            sj("fechar", "--pasta", s, "--descartar")
            return erros.append(f"{n}: {y}")
        with open(os.path.join(s, "sessao.json"), encoding="utf-8") as f:
            pico = json.load(f)["pico_mb"]
        z = sj("fechar", "--pasta", s), sj("blocos", "pronto", "--plano", plano, "--bloco", n)
        if any(q[0] for q in z):
            return erros.append(f"{n}: {z}")
        rodadas.append((n, t, time.time(), pico))
        print(f"  {n}: {time.time() - t:.1f} s, pico {pico} MB; {y.strip().splitlines()[0]}")


app = prepara()
plano = os.path.join(D, "plano")
print(sj("blocos", "criar", "--plano", plano, "--grade", os.path.join(D, "grade.gpkg"), "--campo", "nome", "--simultaneos", str(N), "--imagem", os.path.join(D, "imagem.tif"))[1])
with open(os.path.join(plano, "plano.json"), encoding="utf-8") as f:
    viz = {n: set(b["vizinhos"]) for n, b in json.load(f)["blocos"].items()}
assert len(viz["B2"]) == 8 and viz["A1"] == {"A2", "B1", "B2"}, viz   # o canto conta
t, rodadas, erros = time.time(), [], []
l = [threading.Thread(target=trabalhador, args=(k, plano, rodadas, erros)) for k in range(N)]
[x.start() for x in l], [x.join() for x in l]
assert not erros, "\n".join(erros)
total, juntos = time.time() - t, 0
for i, a in enumerate(rodadas):
    for b in rodadas[i + 1:]:
        if a[1] < b[2] and b[1] < a[2]:
            juntos += 1
            assert b[0] not in viz[a[0]], f"vizinhos ao mesmo tempo: {a[0]} e {b[0]}"
assert len(rodadas) == 9 and (juntos or N == 1), rodadas
saida = os.path.join(D, "tudo.gpkg")
for _ in range(2):                                           # juntar de novo atualiza, não duplica
    r, x = sj("blocos", "juntar", "--plano", plano, "--saida", saida)
    assert r == 0, x
print(x)
from qgis.core import QgsGeometry, QgsVectorLayer  # noqa: E402
sys.path.insert(0, RAIZ)
import blocos  # noqa: E402
q = [QgsGeometry.fromWkt(f"MultiPolygon((({a} 0, {b} 0, {b} 50, {a} 50, {a} 0)))") for a, b in ((0, 100), (100, 200), (200, 300), (300, 400))]
l, k = blocos._emenda_areas([["A1", q[0], [1]], ["A2", q[1], [1]], ["A3", q[2], [2]], ["A4", q[3], [2]]], dict(A1=["A2"], A2=["A1", "A3"], A3=["A2"], A4=[]), 1.0, [0])
assert k == 1 and sorted(round(g.area()) for _, g, _ in l) == [5000, 5000, 10000], (k, l)   # atributo diferente ou bloco que não é vizinho: não une
c = QgsVectorLayer(saida + "|layername=infra_via_deslocamento_l", "x", "ogr")
print("vias juntas:", c.featureCount())
# grade de 6 por 6 ruas: 84 trechos entre cruzamentos e moldura; na divisa cada um volta a ser um só
assert c.featureCount() == 84 and "blocos prontos: 0" in x, x
print(f"TUDO CERTO. {len(rodadas)} blocos em {total:.0f} s, até {N} ao mesmo tempo; soma dos blocos {sum(b - a for _, a, b, _ in rodadas):.0f} s; pico de {max(p for *_, p in rodadas)} MB por sessão. {D}")
sys.stdout.flush()
os._exit(0)
