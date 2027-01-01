# -*- coding: utf-8 -*-
"""Método padrão, do banco às flags, com um claude de mentira: sem internet e sem gastar tokens. python-qgis testes/teste_padrao.py"""
import json
import os
import re
import stat
import subprocess
import sys
import tempfile

import numpy as np
from osgeo import gdal, osr
from qgis.core import QgsApplication, QgsFeature, QgsGeometry, QgsProject, QgsRasterLayer, QgsVectorFileWriter, QgsVectorLayer

app = QgsApplication([], False)
app.initQgis()
AQUI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, AQUI)
from via_rev import Revisor  # noqa: E402

D, X, Y = tempfile.mkdtemp(prefix="via padrao "), 750000.0, 7730000.0
# bairro de 2 x 2 km, imagem de 2 m por pixel: telhado claro, rua escura de 12 m a cada 200 m
rng = np.random.default_rng(3)
a = np.stack([np.full((1000, 1000), v, float) for v in (190, 150, 130)]) + rng.normal(0, 25, (3, 1000, 1000))
for k in range(100, 2000, 200):
    for n in range(3):
        a[n, (2000 - k) // 2 - 3:(2000 - k) // 2 + 3, :] = a[n, :, k // 2 - 3:k // 2 + 3] = 90
ds = gdal.GetDriverByName("GTiff").Create(os.path.join(D, "img.tif"), 1000, 1000, 3, gdal.GDT_Byte)
ds.SetGeoTransform((X, 2, 0, Y + 2000, 0, -2))
s = osr.SpatialReference()
s.ImportFromEPSG(31981)
ds.SetProjection(s.ExportToWkt())
[ds.GetRasterBand(k + 1).WriteArray(a[k].clip(0, 255).astype(np.uint8)) for k in range(3)]
ds = None


def grava(arq, nome, tipo, campos, feicoes, novo):
    m = QgsVectorLayer(f"{tipo}?crs=EPSG:31981" + "".join("&field=" + c for c in campos), nome, "memory")
    l = []
    for wkt, at in feicoes:
        f = QgsFeature(m.fields())
        f.setGeometry(QgsGeometry.fromWkt(wkt))
        for k, v in at.items():
            f[k] = v
        l.append(f)
    assert m.dataProvider().addFeatures(l)[0]
    o = QgsVectorFileWriter.SaveVectorOptions()
    o.driverName, o.layerName = "GPKG", nome
    o.actionOnExistingFile = QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteFile if novo else QgsVectorFileWriter.ActionOnExistingFile.CreateOrOverwriteLayer
    r = QgsVectorFileWriter.writeAsVectorFormatV3(m, arq, QgsProject.instance().transformContext(), o)
    assert r[0] == 0, r


linha = lambda *p: "LineString(" + ", ".join(f"{X + x} {Y + y}" for x, y in p) + ")"
H, V = {k: f"Rua Horizontal {n}" for k, n in zip(range(100, 2000, 200), "Um Dois Tres Quatro Cinco Seis Sete Oito Nove Dez".split())}, {k: f"Rua Vertical {n}" for k, n in zip(range(100, 2000, 200), "Um Dois Tres Quatro Cinco Seis Sete Oito Nove Dez".split())}
nos = [0] + list(range(100, 2000, 200)) + [2000]
faces, vias = [], []
for dic, h in ((H, True), (V, False)):
    for k, nome in dic.items():
        for p, q in zip(nos, nos[1:]):
            for d in (-7, 7):
                faces.append((linha(*[(t, k + d) if h else (k + d, t) for t in (p + (8 if p else 0), q - (8 if q < 2000 else 0))]), dict(NM_TIP_LOG="RUA", NM_TIT_LOG=None, NM_LOG=nome[4:].upper())))
            if h and k == 900 and p in (700, 900, 1100):
                continue                                   # erro 1: 600 m da Rua Horizontal Cinco não foram extraídos
            pts = [(t, k) if h else (k, t) for t in (p, q)]
            if h and k == 1300 and p == 500:
                pts = [(500, 1300), (520, 1322), (680, 1322), (700, 1300)]     # erro 2: linha 22 m fora da rua
            vias.append((linha(*pts), dict(tipo=5, revestimento=1 if h and k == 1700 and p == 900 else 3, nr_faixas="2", nr_pistas="1", canteiro_divisorio=2, trafego=1, jurisdicao=3, situacao_fisica=3, tipo_elemento_viario=9999, nome=nome)))   # erro 3: um trecho de terra no meio da rua de asfalto
vias.append((linha((700, 300), (900, 500)), dict(tipo=5, revestimento=3, nr_faixas="2", nr_pistas="1", canteiro_divisorio=2, nome=None)))              # erro 4: linha que corta o quarteirão
campos = [m["nome"] + (":string" if "char" in m["tipo"] else ":integer") for m in Revisor(os.path.join(D, "x")).modelos["2.0"]["atributos"]] + ["observacao:string"]
P = os.path.join(D, "plano")
B, tarefa = os.path.join(P, "A01-1"), os.path.join(P, "A01-1", "tarefa")
os.makedirs(tarefa)
banco, area = os.path.join(B, "A01-1.gpkg"), os.path.join(B, "area.gpkg")
grava(banco, "infra_via_deslocamento_l", "LineString", campos, vias, True)
for t, g in (("p", "MultiPoint"), ("l", "MultiLineString"), ("a", "MultiPolygon")):
    grava(banco, f"aux_revisao_{t}", g, ["descricao:string", "corrigido:integer", "subfase_id:integer", "justificativa:string", "observacao:string"], [], False)
grava(area, "divisa_vizinhos", "Point", ["bloco:string"], [(f"Point({X} {Y})", dict(bloco="A01-2"))], True)            # o executor deixa esta camada junto da moldura
grava(area, "area_do_bloco", "Polygon", ["nome:string"], [(f"Polygon(({X} {Y}, {X + 2000} {Y}, {X + 2000} {Y + 2000}, {X} {Y + 2000}, {X} {Y}))", dict(nome="A01-1"))], False)
grava(os.path.join(D, "f.gpkg"), "f", "LineString", ["NM_TIP_LOG:string", "NM_TIT_LOG:string", "NM_LOG:string"], faces, True)
gdal.VectorTranslate(os.path.join(tarefa, "ibge_faces.geojson"), os.path.join(D, "f.gpkg"), format="GeoJSON", dstSRS="EPSG:4674", reproject=True)
with open(os.path.join(P, "plano.json"), "w", encoding="utf-8") as f:
    json.dump(dict(escala=50000, crs="EPSG:31981", imagem=[os.path.join(D, "img.tif")], ordem=["A01-1", "A01-2"], blocos={"A01-1": dict(situacao="pronto"), "A01-2": dict(situacao="livre")}), f)

# claude de mentira: confirma tudo, aponta uma falta por cima de via (o programa tem de recusar) e uma sobra de verdade; a primeira resposta vem fora do formato
os.makedirs(os.path.join(D, "bin"))
with open(os.path.join(D, "bin", "claude.py"), "w", encoding="utf-8") as f:
    f.write(r'''
import json, os, re, sys
t = sys.stdin.read()
figs = re.findall(r"^.*\.png$", t, re.M)
assert figs and all(os.path.exists(x) for x in figs), figs
conta = os.path.join(os.path.dirname(os.path.abspath(__file__)), "n.txt")
n = int(open(conta).read()) + 1 if os.path.exists(conta) else 1
open(conta, "w").write(str(n))
if n == 1:
    r = "não sei"
elif "Achados:" in t:
    r = json.dumps({"achados": {k: "sim" for k in re.findall(r"^(\d+): ", t.split("Achados:")[1], re.M)}})
else:
    casos = re.findall(r"^(\d+): ", t.split("Casos com figura")[1], re.M)
    r = "Segue:\n" + json.dumps({"achados": [dict(janela="A1", que="falta", pontos=[[0, 100], [900, 100]], texto="por cima"), dict(janela="B1", que="sobra", pontos=POS, texto="corta o quarteirao"), dict(janela="Z9", que="falta", pontos=[[1, 2], [3, 4]])], "casos": {k: "erro" for k in casos}})
print(json.dumps(dict(is_error=False, result=r, total_cost_usd=.01, usage=dict(input_tokens=10, output_tokens=5))))
''')
exe = os.path.join(D, "bin", "claude.bat" if os.name == "nt" else "claude")
with open(exe, "w") as f:
    f.write(f'@"{sys.executable}" "%~dp0claude.py"\n' if os.name == "nt" else f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/claude.py"\n')
os.chmod(exe, os.stat(exe).st_mode | stat.S_IXUSR)

# onde a janela B1 mostra a linha que corta o quarteirão
c = QgsVectorLayer(banco + "|layername=infra_via_deslocamento_l", "infra_via_deslocamento_l", "ogr")
m = QgsVectorLayer(area + "|layername=area_do_bloco", "area_do_bloco", "ogr")
QgsProject.instance().addMapLayers([c, m, QgsRasterLayer(os.path.join(D, "img.tif"), "img")])
r = Revisor(os.path.join(D, "r"), escala=50000)
assert "erro" not in r.definir(imagem="img", area="area_do_bloco")
q = r._quadros_area()
assert sorted(q) == ["A1", "A2", "B1", "B2"], q
x, y, lado = q["B1"]
pos = [[round((px - x + lado / 2) / lado * 1000), round((y + lado / 2 - py) / lado * 1000)] for px, py in ((X + 720, Y + 320), (X + 880, Y + 480))]
with open(os.path.join(D, "bin", "claude.py"), encoding="utf-8") as f:
    t = f.read()
with open(os.path.join(D, "bin", "claude.py"), "w", encoding="utf-8") as f:
    f.write(t.replace("POS", repr(pos)))
QgsProject.instance().clear()
del r, c, m

amb = dict(os.environ, VIA_PATH=os.path.join(D, "bin") + os.pathsep + os.environ.get("PATH", ""), PYTHONUTF8="1", PYTHONIOENCODING="utf-8")
roda = lambda *z: subprocess.run([sys.executable, os.path.join(AQUI, "padrao.py"), *z], env=amb, capture_output=True, text=True, encoding="utf-8")
o = roda("rodar", "--plano", P)
print(o.stdout, o.stderr[-800:])
assert o.returncode == 0 and "[1] A01-1" in o.stdout and "sem dado do IBGE" not in o.stdout
with open(os.path.join(B, "revisao_via", "resultado.json"), encoding="utf-8") as f:
    R = json.load(f)
assert R["vias_intactas"] and R["tokens"] == 45, R        # três chamadas: a que veio fora do formato também conta
F = []
for t in "pla":
    k = QgsVectorLayer(f"{banco}|layername=aux_revisao_{t}", "k", "ogr")
    F += [(t, str(f["descricao"]), str(f["observacao"]), QgsGeometry(f.geometry())) for f in k.getFeatures()]
for f in F:
    if " A01" in f[2]:
        continue                                           # campo vazio: não é o que se testa aqui
    print(f[0], f[2], "|", f[1])
assert len(F) == R["flags"]


def acha(rx, wkt=None):
    return [f for f in F if re.search(rx, f[1]) and (wkt is None or f[3].distance(QgsGeometry.fromWkt(wkt)) < 30)]


assert len(acha(r"Falta.*Rua Horizontal Cinco")) == 1, "os dois lados da rua, em três quarteirões, são uma falta só"
assert acha("o eixo passa a cerca de 2[0-4] m", linha((520, 1322), (680, 1322)))
assert acha("revestimento: 1 neste trecho, mas 3")
assert acha("Via que não se vê na imagem: corta o quarteirao", linha((700, 300), (900, 500)))
assert not acha("por cima")
with open(os.path.join(B, "revisao_via", "revisao", "relatorio_revisao.md"), encoding="utf-8") as f:
    t = f.read()
assert "Vias revisadas" in t and "Método padrão" in t and "IBGE Faces" in t
o = roda("rodar", "--plano", P)
assert "Nada a fazer" in o.stdout
o = roda("resumo", "--plano", P)
assert "| A01-1 |" in o.stdout
# banco solto, e refazer não duplica flag
o = roda("rodar", "--banco", banco, "--imagem", os.path.join(D, "img.tif"), "--area", area, "--saida", os.path.join(D, "solta"), "--fonte", os.path.join(tarefa, "ibge_faces.geojson"), "--escala", "50000")
assert o.returncode == 0, o.stdout + o.stderr
n = sum(QgsVectorLayer(f"{banco}|layername=aux_revisao_{t}", "k", "ogr").featureCount() for t in "pla")
assert n == len(F), (n, len(F))
assert roda("rodar", "--banco", "nao.gpkg", "--imagem", "x.tif", "--area", area, "--saida", D).returncode == 1
print("TUDO CERTO")
sys.stdout.flush()
os._exit(0)
