# -*- coding: utf-8 -*-
"""Teste sem internet. Rode antes o teste_sintetico.py do agente executor com uma pasta e passe a mesma pasta aqui:

    teste_sintetico.py <pasta>

Revisa o banco limpo (nenhum erro certo), insere erros numa cópia, revisa de novo e confere com o gabarito.
"""
import json, os, sys
A = os.path.dirname(os.path.abspath(__file__))
sys.path[:0] = [os.path.join(A, ".."), A]
from qgis.core import QgsApplication, QgsProject, QgsRasterLayer, QgsVectorLayer
app = QgsApplication([], False)
app.initQgis()
from hid_rev import Revisor
from erros_de_teste import plantar, conferir
D = sys.argv[1]
area = json.load(open(os.path.join(D, "area.json")))
QgsProject.instance().addMapLayer(QgsRasterLayer(os.path.join(D, "imagem.tif"), "imagem"))


def revisa(banco, pasta):
    c = QgsVectorLayer(f"{banco}|layername=elemnat_trecho_drenagem_l", "elemnat_trecho_drenagem_l", "ogr")
    QgsProject.instance().addMapLayer(c)
    r = Revisor(pasta)
    s = r.definir(c.id(), imagem="imagem", area=area)
    assert "erro" not in s, s
    r.usar_mdt(os.path.join(D, "mdt.tif"))
    v = r.verificar()
    print(v)
    return r, v


import shutil
for p in ("rev_limpo", "rev_erros"):
    shutil.rmtree(os.path.join(D, p), ignore_errors=True)
r, v = revisa(os.path.join(D, "banco.gpkg"), os.path.join(D, "rev_limpo"))
for x in r.est["ap"]:
    print("  ", x["cod"], x["grav"], x["desc"])
assert v["erros"] == 0, "o banco limpo não pode ter erro certo"
copia, gab = os.path.join(D, "com_erros.gpkg"), os.path.join(D, "gabarito.json")
for a in (copia, gab):
    if os.path.exists(a):
        os.remove(a)
print("inseridos:", plantar(os.path.join(D, "banco.gpkg"), copia, gab, area, semente=5))
r, v = revisa(copia, os.path.join(D, "rev_erros"))
assert "erro" in r.gravar_flags(), "tem de recusar com janela e triagem por ver"
g = r.gravar_flags(mesmo_com_pendencias=True, salvar=True)
print(g)
assert g["camada_de_hidrografia_intacta"] if "camada_de_hidrografia_intacta" in g else all(x for k, x in g.items() if "intacta" in k), g
c = conferir(gab, copia)
print({k: x for k, x in c.items() if k not in ("linhas", "a_mais")})
nr = [p for p in c["perdidos"] if not p["visual"]]
print("perdidos que as regras deviam achar:", [(p["cod"], p["erro"], p["antes"], p["depois"]) for p in nr])
assert not nr
print("TUDO CERTO")
