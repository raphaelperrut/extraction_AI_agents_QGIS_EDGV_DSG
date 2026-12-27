# -*- coding: utf-8 -*-
"""Teste sem internet, nas duas versões da EDGV Topo: num terreno certo o revisor não acusa nada; no mesmo terreno estragado, acusa tudo, sem mexer nas camadas.

Rode no Python do QGIS: teste_sintetico.py [pasta]
"""
import os
import shutil
import sys
import tempfile

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")]
from qgis.core import QgsApplication, QgsProject, QgsRasterLayer  # noqa: E402
QgsApplication.setPrefixPath(os.environ.get("QGIS_PREFIX_PATH", sys.prefix), True)
app = QgsApplication([], False)
app.initQgis()
import terreno  # noqa: E402
from erros_de_teste import conferir, plantar  # noqa: E402
from final_rev import Revisor  # noqa: E402
from final_rev.base import leia  # noqa: E402

D = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
M = leia("modelo_edgv.json")

for versao in ("2.0", "1.4"):
    p = os.path.join(D, versao)
    shutil.rmtree(p, ignore_errors=True)
    banco, mdt, img = terreno.cria(p, M, versao)
    terreno.abre(banco, mdt, img)
    r = Revisor(os.path.join(p, "certo"))
    assert "erro" not in r.definir("imagem", mdt="mdt")
    v = r.verificar()
    assert {k for k in v["por_codigo"] if k[0] != "A"} == {"P01"} and v["buracos"]["n"] == 0, (v, r.apontamentos())

    # erros sorteados numa cópia
    QgsProject.instance().clear()
    copia = os.path.join(p, "copia.gpkg")
    plantar(banco, copia, os.path.join(p, "gabarito.json"), 7, so=("E01", "E03", "E04", "E05", "E06", "E10", "E15", "G02", "G04", "A02", "A03"))
    terreno.abre(copia, mdt, img)
    r = Revisor(os.path.join(p, "copia"))
    r.definir("imagem", mdt="mdt")
    r.verificar()
    r.gravar_flags(mesmo_com_pendencias=True, salvar=True)
    c = conferir(os.path.join(p, "gabarito.json"), copia)
    assert c["erros"] >= 7 and c["achados"] == c["erros"], [x for x in c["lista"] if not x["achado"]]

    # a leva conhecida
    QgsProject.instance().clear()
    esperado = terreno.Banco(banco).estraga()
    terreno.abre(banco, mdt, img)
    r = Revisor(os.path.join(p, "revisao"))
    r.definir("imagem", mdt="mdt", subfase_id=12)
    assert "erro" in r.gravar_flags()
    v = r.verificar()
    assert esperado <= set(v["por_codigo"]), esperado - set(v["por_codigo"])
    assert os.path.exists(r.triagem()["arquivo"]) and os.path.exists(r.ver(n=r.apontamentos("C01")["apontamentos"][0]["n"])["arquivo"])
    t = [x["n"] for x in r.apontamentos(sit="triar", limite=99)["apontamentos"]]
    assert "erro" in r.descartar(t[:1], "") and r.descartar(t[:1], "a imagem mostra que está certo")["descartados"] == 1
    r.confirmar(t[1:], "Conferir na imagem")
    w = r.ver(janela=r.janelas()["proximas"][0])["vista"]
    assert "erro" not in r.apontar("Falta uma rua aqui", linha=[[300, 300], [400, 400]], vista=w)
    assert "erro" in r.apontar("Longe", ponto=[0, 0])
    r.marcar_vista(list(r.janelas()["centros"]))
    g = r.gravar_flags()
    assert g["camadas_intactas"] and not g["falhas"] and g["flags"] > 20 and not g["pendencias"], g
    # o corretor trata uma; regravar respeita a tratada e troca as outras
    c = r._camada("aux_revisao_p")
    f = next(c.getFeatures())
    assert f["corrigido"] == 2 and f["subfase_id"] == 12 and f["observacao"].startswith("final_rev [revisao]")
    c.changeAttributeValue(f.id(), c.fields().indexOf("corrigido"), 1)
    h = r.gravar_flags(salvar=True)
    assert h["ja_tratadas"] == 1 and h["flags"] == g["flags"] - 1 and h["trocadas"] == g["flags"] - 1 and h["camadas_intactas"], h
    with open(r.relatorio()["arquivo"], encoding="utf-8") as a:
        assert "TESTE" not in a.read()
    assert not [n for n in r.est["camadas"] if r._cam(n).isEditable() and not n.startswith("aux_revisao")]
    print(versao, "ok", g["flags"], "flags")

QgsProject.instance().addMapLayer(QgsRasterLayer("type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}", "g", "wms"))
r = Revisor(os.path.join(D, "google"))
assert "erro" in r.definir("g") and "erro" in r.imagem_google() and "erro" not in r.definir("g", teste=True)
print("tudo certo")
