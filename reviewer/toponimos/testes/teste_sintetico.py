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
from erros_de_teste import conferir, plantar  # noqa: E402
from topo_rev import Revisor  # noqa: E402
D = sys.argv[1]
P = QgsProject.instance()
for n in ("imagem", "carta", "mdt"):
    P.addMapLayer(QgsRasterLayer(os.path.join(D, n + ".tif"), n))
for n in ("cobter_massa_dagua_a", "cobter_area_edificada_a", "elemnat_ilha_p", "ibge"):
    P.addMapLayer(QgsVectorLayer(os.path.join(D, n + ".gpkg") + f"|layername={n}", n, "ogr"))
with open(os.path.join(D, "trabalho", "estado.json"), encoding="utf-8") as f:
    feito = json.load(f)
    area = [float(x) for x in (lambda b: (b.xMinimum(), b.yMinimum(), b.xMaximum(), b.yMaximum()))(__import__("qgis.core").core.QgsGeometry.fromWkt(feito["area"]).boundingBox())]
lidos = [x for x in feito["fontes"].values()]
feito = []


def ok(nome, cond, extra=""):
    print("ok  " if cond else "ERRO", nome, extra if not cond else "")
    feito.append(bool(cond))


def abre(banco):
    for n in ("llp_localidade_p", "llp_localidade_a", "elemnat_toponimo_fisiografico_natural_p", "elemnat_toponimo_fisiografico_natural_l", "aux_revisao_p", "aux_revisao_l", "aux_revisao_a"):
        for c in P.mapLayersByName(n):
            P.removeMapLayer(c.id())
    c = QgsVectorLayer(banco + "|layername=llp_localidade_p", "llp_localidade_p", "ogr")
    P.addMapLayer(c)
    return c.id()


def revisa(nome, banco):
    shutil.rmtree(os.path.join(D, nome), ignore_errors=True)
    r = Revisor(os.path.join(D, nome))
    s = r.definir(abre(banco), imagem="imagem", area=area, mdt="mdt")
    assert "erro" not in s, s
    v = r.verificar()
    r._poe_fontes([{k: x for k, x in y.items() if k != "sit"} for y in lidos], "fontes do teste")
    return r, v, r._depois_da_fonte("fontes do teste")


r, v, w = revisa("rev_certo", os.path.join(D, "banco.gpkg"))
print("     ", v, w)
ok("banco certo sem erro de regra", v["erros"] == 0, r.est["ap"])
ok("só a pergunta do executor a confirmar", v["por_codigo"] == {"Q01 conferir": 1}, r.est["ap"])
ok("fontes: só o que o teste do executor recusou ou mudou", {x["cod"] for x in r.est["ap"]} <= {"F01", "F03", "F04", "Q01"} and all("cita" in x["desc"] for x in r.est["ap"] if x["cod"] == "F04"), r.est["ap"])
ok("tipo da fonte oficial cobrado", any(x["cod"] == "F03" and "IBGE" in x["desc"] for x in r.est["ap"]), r.est["ap"])
ok("OpenStreetMap e Google não entram", "erro" in r.fontes() and "erro" in r.imagem_google())
r._novos, velha = [], r.f["L1"]["at"]["observacao"]
r.f["L1"]["at"]["observacao"] = "Fonte do nome: OSM"
r._ch_regras()
ok("fonte só de consulta acusada", any(x["cod"] == "A04" for x in r._novos), r._novos)
r.f["L1"]["at"]["observacao"] = velha
ok("gravar cobra pendência", "erro" in r.gravar_flags())
ok("folhas", os.path.exists(r.triagem()["arquivo"]) and os.path.exists(r.ver_toponimos()["arquivo"]) and os.path.exists(r.ver()["arquivo"]))
r.descartar([x["n"] for x in r.est["ap"]], "decidido no teste do executor")
r.conferidos(list(r.f))
g = r.gravar_flags(salvar=True)
ok("nenhuma flag no banco certo", g.get("total") == 0 and g["toponimos_intactos"], g)

b, gab = os.path.join(D, "com_erros.gpkg"), os.path.join(D, "gabarito.json")
for x in (b, gab):
    if os.path.exists(x):
        os.remove(x)
print("     ", plantar(os.path.join(D, "banco.gpkg"), b, gab, area, semente=7, so={"E02", "E04", "E05", "E06", "E07", "E08", "E10", "E12", "A01", "A07", "A08", "A09"}))
r, v, w = revisa("rev_erros", b)
r.confirmar([x["n"] for x in r.est["ap"] if x["sit"] == "triar" and x["cod"] in ("F04", "N02")])
r.apontar("Falta o nome da estrada de teste", ponto=[(r._area().centroid().asPoint().x()), r._area().centroid().asPoint().y()])
g = r.gravar_flags(True, salvar=True)
ok("camadas de topônimos intactas", g["toponimos_intactos"] and not g["mudou_desde_o_inicio"], g)
c = conferir(gab, b)
ok("erros plantados achados", c["achados"] == c["erros"], c["perdidos"])
n = g["total"]
g = r.gravar_flags(True, salvar=True)
ok("regravar não duplica", g["total"] == n and g["substituidas"] == n, g)
print(f"{sum(feito)} de {len(feito)} verificações certas; {c['achados']} de {c['erros']} erros achados")
sys.stdout.flush()
os._exit(0 if all(feito) else 1)
