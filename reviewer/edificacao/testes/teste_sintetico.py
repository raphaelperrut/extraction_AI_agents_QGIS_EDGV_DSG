# -*- coding: utf-8 -*-
"""Teste sem internet do revisor: usa os arquivos do teste sintético do extrator.

    python <extrator>/testes/teste_sintetico.py <pasta>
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
from edificacao_rev import Revisor  # noqa: E402
from erros_de_teste import conferir, plantar  # noqa: E402
D = sys.argv[1]
P = QgsProject.instance()
P.addMapLayer(QgsRasterLayer(os.path.join(D, "imagem.tif"), "imagem"))
for n in ("infra_via_deslocamento_l", "cobter_massa_dagua_a", "cobter_area_edificada_a"):
    P.addMapLayer(QgsVectorLayer(os.path.join(D, n + ".gpkg"), n, "ogr"))
with open(os.path.join(D, "area.json")) as f:
    area = json.load(f)


def abre(banco):
    c = QgsVectorLayer(banco + "|layername=constr_edificacao_p", "constr_edificacao_p", "ogr")
    P.addMapLayer(c)
    return c.id()


def limpa():
    for n in ("constr_edificacao_p", "constr_edificacao_a", "constr_deposito_p", "constr_deposito_a", "aux_revisao_p", "aux_revisao_l", "aux_revisao_a"):
        for c in P.mapLayersByName(n):
            P.removeMapLayer(c.id())


def fontes(r):
    """A fonte do teste: a escola, como viria do IBGE; uma fonte não oficial que discorda não pode gerar dúvida."""
    r.est["fontes"] = [dict(p=[740700.0, 7736330.0], nome="Escola Municipal Nova", tipo=518, classe="E", fonte="IBGE", origem="oficial", ref="1", endereco=None, m2=None, texto=""),
                         dict(p=[740705.0, 7736330.0], nome="Outro Nome", tipo=518, classe="E", fonte="OSM", origem="nao_oficial", ref="2", endereco=None, m2=None, texto="")]
    r.est["fontes_lidas"], r._novos = ["IBGE", "OSM"], []
    r._ch_fontes()
    x = r._entra(r._codigos("F"))
    r._feito("fontes")
    return x


shutil.rmtree(os.path.join(D, "rev_certo"), ignore_errors=True)
r = Revisor(os.path.join(D, "rev_certo"))
s = r.definir(abre(os.path.join(D, "banco.gpkg")), imagem="imagem", area=area)
assert s["edificacoes"] == 5 and s["depositos"] == 1 and s["dentro_da_area_edificada"] == 1, s
v = r.verificar()
assert v["erros"] == 0 and v["por_codigo"] == {"Q01 conferir": 1}, (v, r.est["ap"])
assert fontes(r)["a_confirmar"] == 0, r.est["ap"]
m = r.medir()
assert m["a_confirmar"] == 0, (m, r.est["ap"])
# contorno copiado do OpenStreetMap é acusado; diferença para ele, não
k = next(k for k, x in r.f.items() if x["forma"] == "a")
r._osm_contornos, r._novos = [r.f[k]["pts"]], []
r._ch_copia()
assert [x["cod"] for x in r._novos] == ["F05"], r._novos
r._osm_contornos, r._novos = [[[x + 1.5, y] for x, y in r.f[k]["pts"]]], []
r._ch_copia()
assert not r._novos
r._osm_contornos = []
assert "erro" in r.imagem_google() and "erro" in r.conferir_fontes() and "erro" in r.consultar_osm("")
assert "erro" in r.gravar_flags(), "gravou sem olhar as janelas"
r.marcar_vista(list(r.janelas()["centros"]))
assert "erro" in r.gravar_flags(), "gravou sem responder à pergunta do executor"
r.descartar([x["n"] for x in r.est["ap"] if x["cod"] == "Q01"], "simulado")
g = r.gravar_flags(salvar=True)
assert g["total"] == 0 and g["edificacao_intacta"] and not g["mudou_desde_o_inicio"], g
limpa()

ruim, gab = os.path.join(D, "erros.gpkg"), os.path.join(D, "gabarito.json")
for z in (ruim, gab):
    if os.path.exists(z):
        os.remove(z)
print(plantar(os.path.join(D, "banco.gpkg"), ruim, gab, area, semente=7))
limpa()
shutil.rmtree(os.path.join(D, "rev_erros"), ignore_errors=True)
r = Revisor(os.path.join(D, "rev_erros"))
r.definir(abre(ruim), imagem="imagem", area=area)
r.verificar(), fontes(r), r.medir()
t = r.triagem()
if t["a_triar"]:
    assert os.path.exists(t["arquivo"]), t
    r.confirmar([x["n"] for x in r.est["ap"] if x["sit"] == "triar"])
assert os.path.exists(r.ver()["arquivo"])
r.marcar_vista(list(r.janelas()["centros"]))
g = r.gravar_flags(salvar=True)
assert g["edificacao_intacta"], g
c = conferir(gab, ruim)
for x in c["perdidos"]:
    print("perdido", x["cod"], x["erro"], x["depois"], x["feicoes"])
print({k: c[k] for k in ("erros", "achados", "por_regra", "por_imagem", "total_flags")}, "a mais:", c["a_mais"])
assert c["achados"] == c["erros"], "erro plantado não achado"
print("ok", flush=True)
os._exit(0)
