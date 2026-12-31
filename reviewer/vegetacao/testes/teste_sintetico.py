# -*- coding: utf-8 -*-
"""Teste sem internet: usa a pasta criada pelo teste do executor, confere que o banco bom não tem erro e que os erros plantados aparecem.

    python extractor/vegetacao/testes/teste_sintetico.py <pasta>
    python reviewer/vegetacao/testes/teste_sintetico.py <pasta>
"""
import json
import os
import shutil
import sys

A = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(A, ".."), A]
from qgis.core import QgsApplication, QgsFeature, QgsProject, QgsRasterLayer, QgsVectorLayer
app = QgsApplication([], False)
app.initQgis()
from veg_rev import Revisor  # noqa: E402
from erros_de_teste import TIPOS, conferir, plantar  # noqa: E402
if len(sys.argv) < 2 or not os.path.exists(os.path.join(sys.argv[1], "banco.gpkg")):
    sys.exit("Rode antes o teste do executor com uma pasta e passe a mesma pasta aqui.")
D, P = sys.argv[1], QgsProject.instance()
with open(os.path.join(D, "area.json")) as f:
    area = json.load(f)
P.addMapLayer(QgsRasterLayer(os.path.join(D, "imagem.tif"), "imagem"))
for n in ("infra_via_deslocamento_l", "infra_ferrovia_l", "elemnat_trecho_drenagem_l", "cobter_massa_dagua_a", "cobter_area_edificada_a"):
    P.addMapLayer(QgsVectorLayer(os.path.join(D, n + ".gpkg"), n, "ogr"))


def revisa(banco, pasta, imagem=True):
    shutil.rmtree(pasta, ignore_errors=True)
    c = QgsVectorLayer(f"{banco}|layername=delimitador_vegetacao_l", "delimitador_vegetacao_l", "ogr")
    P.addMapLayer(c)
    r = Revisor(pasta)
    s = r.definir(c.id(), imagem="imagem", area=area, bioma="cerrado")
    assert "erro" not in s, s
    v = r.verificar()
    m = r.medir() if imagem else None
    return r, v, m


bom = os.path.join(D, "banco.gpkg")
r, v, m = revisa(bom, os.path.join(D, "revisao_bom"))
print("banco bom:", v["erros"], "erros de regra;", m["a_confirmar"], "perguntas da imagem")
assert v["erros"] == 0 and v["a_confirmar"] == 0 and m["a_confirmar"] == 0, (v, m)
assert "erro" in r.gravar_flags(), "tinha de recusar com janelas por ver"
ruim, gab, perdidos, n, fora = os.path.join(D, "com_erros.gpkg"), os.path.join(D, "gabarito.json"), [], 0, []
for cod, t in TIPOS.items():                            # um tipo de erro por vez, porque a área é pequena para todos juntos
    for x in (ruim, ruim + "-wal", ruim + "-shm"):
        if os.path.exists(x):
            os.remove(x)
    if not plantar(bom, ruim, gab, area, semente=3, so=[cod])["erros"]:
        fora.append(cod)
        continue
    r, v, _ = revisa(ruim, os.path.join(D, "revisao_ruim"), t[1])
    g = r.gravar_flags(mesmo_com_pendencias=True, salvar=True)
    assert g["vegetacao_intacta"], g
    c = conferir(gab, ruim)
    n += c["erros"]
    perdidos += c["perdidos"]
print("erros plantados:", n, "| achados:", n - len(perdidos), "| não couberam:", fora)
for x in perdidos:
    print("  perdido:", x["cod"], x["erro"], "(só imagem)" if x["visual"] else "")
assert n > 20 and not [x for x in perdidos if not x["visual"]]
# polígonos fechados pela curva de nível: um delimitador sai do banco e uma curva fica no lugar exato dele
for x in (ruim, ruim + "-wal", ruim + "-shm"):
    if os.path.exists(x):
        os.remove(x)
shutil.copy(bom, ruim)
c = QgsVectorLayer(f"{ruim}|layername=delimitador_vegetacao_l", "x", "ogr")
f = max(c.getFeatures(), key=lambda f: f.geometry().length())
cn = QgsVectorLayer("MultiLineString?crs=EPSG:4674", "elemnat_curva_nivel_l", "memory")
q = QgsFeature()
q.setGeometry(f.geometry())
cn.dataProvider().addFeatures([q])
P.addMapLayer(cn)
r, v, _ = revisa(bom, os.path.join(D, "revisao_curva_bom"), False)
assert v["erros"] == 0 and v["a_confirmar"] == 0, "curva em cima do delimitador que existe não é erro"
assert "erro" in r.definir(P.mapLayersByName("delimitador_vegetacao_l")[-1].id(), area=area, linhas={"O": ["elemnat_curva_nivel_l"]})
assert c.dataProvider().deleteFeatures([f.id()])
r, v, _ = revisa(ruim, os.path.join(D, "revisao_curva"), False)
print("fechado pela curva:", v["por_codigo"], [x["desc"] for x in r.est["ap"]])
assert sum(x["cod"] == "P05" for x in r.est["ap"]) == 1 and any(x["cod"] == "C02" for x in r.est["ap"]) and not any(x["cod"] in ("P03", "P04") for x in r.est["ap"])
# pergunta que o executor deixou na feição: vai para a triagem
duv = os.path.join(D, "com_duvida.gpkg")
shutil.copy(os.path.join(D, "banco.gpkg"), duv)
c = QgsVectorLayer(f"{duv}|layername=delimitador_vegetacao_l", "x", "ogr")
assert c.startEditing() and c.changeAttributeValue(next(c.getFeatures()).id(), c.fields().indexOf("observacao"), "duvida: simulada, confira") and c.commitChanges()
r, v = revisa(duv, os.path.join(D, "revisao_duvida"), False)[:2]
assert [x["desc"].endswith(": simulada, confira") for x in r.est["ap"] if x["cod"] == "Q01"] == [True], r.est["ap"]
print("Teste concluído sem erro.")
sys.stdout.flush()
os._exit(0)
