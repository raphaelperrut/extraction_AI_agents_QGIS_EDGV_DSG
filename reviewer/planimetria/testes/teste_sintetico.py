# -*- coding: utf-8 -*-
"""Teste sem internet do revisor: usa os arquivos do teste sintético do executor.

    python <executor>/testes/teste_sintetico.py <pasta>
    python teste_sintetico.py <pasta>
"""
import json
import os
import shutil
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from qgis.core import QgsApplication, QgsProject, QgsRasterLayer, QgsVectorLayer
app = QgsApplication([], False)
app.initQgis()
from plan_rev import Revisor  # noqa: E402
from erros_de_teste import conferir, plantar  # noqa: E402
D = sys.argv[1]
P = QgsProject.instance()
P.addMapLayer(QgsRasterLayer(os.path.join(D, "imagem.tif"), "imagem"))
for n in ("infra_via_deslocamento_l", "cobter_massa_dagua_a", "cobter_area_edificada_a"):
    P.addMapLayer(QgsVectorLayer(os.path.join(D, n + ".gpkg"), n, "ogr"))
with open(os.path.join(D, "area.json")) as f:
    area = json.load(f)


def abre(banco):
    c = QgsVectorLayer(banco + "|layername=infra_elemento_energia_p", "infra_elemento_energia_p", "ogr")
    P.addMapLayer(c)
    return c.id()


def limpa():
    for c in list(P.mapLayers().values()):
        if ".gpkg|" in c.source():
            P.removeMapLayer(c.id())


def revisa(banco, pasta):
    shutil.rmtree(os.path.join(D, pasta), ignore_errors=True)
    r = Revisor(os.path.join(D, pasta))
    s = r.definir(abre(banco), imagem="imagem", area=area)
    assert not s.get("erro"), s
    return r, r.verificar(), r.medir()


r, v, m = revisa(os.path.join(D, "banco.gpkg"), "rev_certo")
assert v["erros"] == 0 and m["erros"] == 0, (v, m, r.est["ap"])
r.descartar([x["n"] for x in r.est["ap"] if x["sit"] == "triar"], "teste: banco certo")
print("banco certo:", v, m, [(x["cod"], x["desc"]) for x in r.est["ap"]])
assert r.gravar_flags().get("erro"), "gravou sem olhar"
x = r.ver_feicoes()
for i in range(2, x["paginas"] + 1):
    r.ver_feicoes(i)
r.marcar_vista(list(r.janelas()["centros"]))
g = r.gravar_flags(mesmo_com_pendencias=True, salvar=True)  # sem internet, a conferência com fontes fica por fazer
assert g.get("total") == 0 and g["planimetria_intacta"] and not g["mudou_desde_o_inicio"], g
limpa()

ruim, gab = os.path.join(D, "erros.gpkg"), os.path.join(D, "gabarito.json")
for z in (ruim, gab):
    if os.path.exists(z):
        os.remove(z)
p = plantar(os.path.join(D, "banco.gpkg"), ruim, gab, area, semente=7)
print(p)
limpa()
r, v, m = revisa(ruim, "rev_erros")
t = r.triagem()
if t["a_triar"]:
    assert os.path.exists(t["arquivo"]), t
    r.confirmar([x["n"] for x in r.est["ap"] if x["sit"] == "triar"])
x = r.ver_feicoes()
for i in range(2, x["paginas"] + 1):
    r.ver_feicoes(i)
r.marcar_vista(list(r.janelas()["centros"]))
g = r.gravar_flags(mesmo_com_pendencias=True, salvar=True)  # sem internet, a conferência com fontes fica por fazer
assert g["planimetria_intacta"], g
c = conferir(gab, ruim)
for x in c["perdidos"]:
    print("perdido", x["cod"], x["erro"], x["depois"], x["feicoes"])
print({k: c[k] for k in ("erros", "achados", "por_regra", "por_imagem", "total_flags")})
regra = [x["cod"] for x in c["perdidos"] if not x["visual"]]
assert not regra, f"erro de regra não achado: {regra}"
print("ok", flush=True)
os._exit(0)
