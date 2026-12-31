# -*- coding: utf-8 -*-
"""Teste sem internet: usa a pasta criada pelo teste do executor, confere que o banco bom não tem erro e que os erros plantados aparecem.

    python extractor/area-edificada/testes/teste_sintetico.py <pasta>
    python reviewer/area-edificada/testes/teste_sintetico.py <pasta>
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
from edif_rev import Revisor  # noqa: E402
from erros_de_teste import TIPOS, conferir, plantar  # noqa: E402
if len(sys.argv) < 2 or not os.path.exists(os.path.join(sys.argv[1], "banco.gpkg")):
    sys.exit("Rode antes o teste do executor com uma pasta e passe a mesma pasta aqui.")
D, P = sys.argv[1], QgsProject.instance()
with open(os.path.join(D, "area.json")) as f:
    area = json.load(f)
P.addMapLayer(QgsRasterLayer(os.path.join(D, "imagem.tif"), "imagem"))
for n in ("infra_via_deslocamento_l", "infra_ferrovia_l", "elemnat_trecho_drenagem_l"):
    P.addMapLayer(QgsVectorLayer(os.path.join(D, n + ".gpkg"), n, "ogr"))


def revisa(banco, pasta, imagem=True):
    shutil.rmtree(pasta, ignore_errors=True)
    c = QgsVectorLayer(f"{banco}|layername=delimitador_area_edificada_l", "delimitador_area_edificada_l", "ogr")
    P.addMapLayer(c)
    r = Revisor(pasta)
    s = r.definir(c.id(), imagem="imagem", area=area)
    assert "erro" not in s, s
    v = r.verificar()
    if imagem:
        r.medir()
    return r, v


r, v = revisa(os.path.join(D, "banco.gpkg"), os.path.join(D, "revisao_bom"))
print("banco bom:", v["erros"], "erros;", v["poligono"])
assert v["erros"] == 0 and v["poligono"].startswith("igual"), v
dup = os.path.join(D, "poligono_repetido.gpkg")         # o mesmo polígono gravado duas vezes
shutil.copy(os.path.join(D, "banco.gpkg"), dup)
a = QgsVectorLayer(f"{dup}|layername=cobter_area_edificada_a", "a", "ogr")
q = QgsFeature(a.fields())
q.setGeometry(next(a.getFeatures()).geometry())
assert a.dataProvider().addFeatures([q])[0]
_, v = revisa(dup, os.path.join(D, "revisao_dup"), False)
print("polígono repetido:", v["por_codigo"], v["poligono"])
assert v["erros"] >= 1 and "P01" in str(v["por_codigo"]), v
# curva de nível: polígono fechado por ela, sem delimitador, é erro; delimitador em cima dela é para conferir; curva longe não gera nada
curva = QgsVectorLayer(os.path.join(D, "curva.gpkg"), "elemnat_curva_nivel_l", "ogr")
P.addMapLayer(curva)
z, v = revisa(os.path.join(D, "banco.gpkg"), os.path.join(D, "revisao_curva"), False)
print("delimitador perto da curva:", v["por_codigo"])
assert v["erros"] == 0 and v["por_codigo"].get("D08 conferir") == 1, v
sem = os.path.join(D, "sem_delimitador.gpkg")
shutil.copy(os.path.join(D, "banco.gpkg"), sem)
a = QgsVectorLayer(f"{sem}|layername=delimitador_area_edificada_l", "a", "ogr")
assert a.dataProvider().deleteFeatures([q.id() for q in a.getFeatures()])
z, v = revisa(sem, os.path.join(D, "revisao_sem"), False)
print("fechado pela curva:", v["por_codigo"])
assert v["por_codigo"].get("P05 erro") and "P03 erro" not in v["por_codigo"], v
P.removeMapLayer(curva.id())
z, v = revisa(sem, os.path.join(D, "revisao_sem2"), False)
print("o mesmo, sem a camada de curvas:", v["por_codigo"])
assert v["por_codigo"].get("P03 erro") and "P05 erro" not in v["por_codigo"], v
# fontes: vale a mais forte; diferença com dado não oficial só conta se ele traz algo, e nada disso vira erro sozinho
ref = QgsVectorLayer("Polygon?crs=EPSG:31981&field=osm_id:string", "favelas", "memory")
q = QgsFeature(ref.fields())
q.setGeometry(max((x["g"] for x in r._faces() if x["c"]), key=lambda g: g.area()))
ref.dataProvider().addFeature(q)
ref.updateExtents()
P.addMapLayer(ref)
assert "erro" in r.conferir_fontes([("favelas", "IBGE", "oficial")]), "aceitou o OpenStreetMap como dado oficial"
z = r.conferir_fontes([("favelas", "OSM", "nao_oficial")])
assert z["a_confirmar"] == 1 and z["erros"] == 0, z
assert "erro" in r.imagem_google()
assert "erro" in r.gravar_flags(), "tinha de recusar com triagem e janelas pendentes"


def um_por_vez(bom, minimo):
    """Um tipo de erro por vez, porque a área é pequena para todos juntos. Só os de regra."""
    ruim, gab, perdidos, n, fora = os.path.join(D, "com_erros.gpkg"), os.path.join(D, "gabarito.json"), [], 0, []
    for cod, t in TIPOS.items():
        if t[1]:
            continue
        if os.path.exists(ruim):
            os.remove(ruim)
        if not plantar(bom, ruim, gab, area, semente=3, so=[cod])["erros"]:
            fora.append(cod)
            continue
        r, v = revisa(ruim, os.path.join(D, "revisao_ruim"), False)
        g = r.gravar_flags(mesmo_com_pendencias=True, salvar=True)
        assert g["area_edificada_intacta"], g
        c = conferir(gab, ruim)
        n += c["erros"]
        perdidos += c["perdidos"]
    print("erros de regra plantados:", n, "| achados:", n - len(perdidos), "| não couberam:", fora)
    for x in perdidos:
        print("  perdido:", x["cod"], x["erro"])
    assert n > minimo and not perdidos


print("áreas unidas")
um_por_vez(os.path.join(D, "banco.gpkg"), 15)
q = os.path.join(D, "banco_por_quadra.gpkg")
r, v = revisa(q, os.path.join(D, "revisao_quadra"))
assert v["erros"] == 0 and v["centroide"] == "um por quadra", v
print("um centroide por quadra")
um_por_vez(q, 12)
# pergunta que o executor deixou na feição: vai para a triagem
duv = os.path.join(D, "com_duvida.gpkg")
shutil.copy(os.path.join(D, "banco.gpkg"), duv)
c = QgsVectorLayer(f"{duv}|layername=delimitador_area_edificada_l", "x", "ogr")
assert c.startEditing() and c.changeAttributeValue(next(c.getFeatures()).id(), c.fields().indexOf("observacao"), "duvida: simulada, confira") and c.commitChanges()
r, v = revisa(duv, os.path.join(D, "revisao_duvida"), False)[:2]
assert [x["desc"].endswith(": simulada, confira") for x in r.est["ap"] if x["cod"] == "Q01"] == [True], r.est["ap"]
print("Teste concluído sem erro.")
sys.stdout.flush()
os._exit(0)
