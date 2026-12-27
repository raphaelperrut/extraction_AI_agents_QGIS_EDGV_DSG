# -*- coding: utf-8 -*-
"""Teste sem internet, nas duas versões da EDGV Topo: um terreno certo, o mesmo terreno estragado, a correção e a conferência.

Rode no Python do QGIS. Com o DSGTools instalado, testa também os pontos cotados e as rotinas finais; sem ele, testa o aviso.
Para guardar os arquivos (o teste do revisor não precisa deles), passe uma pasta: teste_sintetico.py <pasta>
"""
import os
import shutil
import sys
import tempfile

sys.path[:0] = [os.path.dirname(os.path.abspath(__file__)), os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")]
from qgis.core import QgsApplication  # noqa: E402
QgsApplication.setPrefixPath(os.environ.get("QGIS_PREFIX_PATH", sys.prefix), True)
app = QgsApplication([], False)
app.initQgis()
try:
    from processing.core.Processing import Processing
    Processing.initialize()
    from DsgTools.core.DSGToolsProcessingAlgs.dsgtoolsProcessingAlgorithmProvider import DSGToolsProcessingAlgorithmProvider
    prov = DSGToolsProcessingAlgorithmProvider()
    DSG = QgsApplication.processingRegistry().addProvider(prov)
except ImportError:
    DSG = False
import terreno  # noqa: E402
from final_dsg import VerificacaoFinal  # noqa: E402
from final_dsg.base import leia  # noqa: E402

D = sys.argv[1] if len(sys.argv) > 1 else tempfile.mkdtemp()
M = leia("modelo_edgv.json")


def cods(v):
    return {k for k in v["por_codigo"] if k[0] != "A"}


for versao in ("2.0", "1.4"):
    # 1. banco certo: nada a apontar, fora os pontos cotados que ainda não existem
    p = os.path.join(D, versao)
    for n in ("certo", "trabalho", "de_novo"):
        shutil.rmtree(os.path.join(p, n), ignore_errors=True)
    banco, mdt, img = terreno.cria(p, M, versao)
    terreno.abre(banco, mdt, img)
    v = VerificacaoFinal(os.path.join(p, "certo"))
    d = v.definir("imagem")
    assert d["modelo"].split()[-1].startswith(versao.replace("2.0", "1.1")), d
    r = v.verificar()
    assert cods(r) == {"P01"} and r["buracos"]["n"] == 0, (r, v.problemas())
    assert abs(v.cobertura()["soma_ha"] - v.cobertura()["area_ha"]) < 0.02 and 398 < v.cobertura()["area_ha"] < 402, v.cobertura()

    # 2. estragado: todos os códigos aparecem
    terreno.QgsProject.instance().clear()
    esperado = terreno.Banco(banco).estraga()
    terreno.abre(banco, mdt, img)
    v = VerificacaoFinal(os.path.join(p, "trabalho"))
    assert "erro" in v.definir("nao existe")
    v.definir("imagem", mdt="mdt")
    r = v.verificar()
    assert esperado <= set(r["por_codigo"]), (esperado - set(r["por_codigo"]), r)
    assert r["buracos"]["n"] == 3, r
    assert os.path.exists(v.ver(janela=v.janelas()["proximas"][0])["arquivo"]) and os.path.exists(v.ver_problemas()["arquivo"])

    # 3. o que não depende de olhar se corrige sozinho; o buraco grande sem centroide fica para a imagem
    r = v.corrigir()
    assert r["agora"]["buracos"]["n"] == 1 and not {"K01", "K03", "K04", "G03", "A03", "R07", "C02", "C03"} & set(r["agora"]["por_codigo"]), r
    b = v.problemas("C01")["problemas"][0]
    assert "erro" in v.corrigir([b["n"]]) and "erro" in v.preencher(b["n"], 197, "") and "erro" in v.preencher(b["n"], 7777, "x")
    assert v.preencher(b["n"], 197, "fileiras de plantio")["agora"]["buracos"]["n"] == 0
    n = len(v._de("cobter_vegetacao_a"))
    v.desfazer()
    assert v.verificar()["buracos"]["n"] == 1 and len(v._de("cobter_vegetacao_a")) == n - 1
    v.preencher(v.problemas("C01")["problemas"][0]["n"], 197, "fileiras de plantio")

    # 4. decisões
    ed = {k for x in v.problemas("R")["problemas"] if x["cod"] in ("R02", "R04") for k in x["feicoes"] if "edificacao_p" in k}
    v.excluir(sorted(ed), "não existe na imagem")
    v.excluir([v.problemas("C04")["problemas"][0]["feicoes"][-1]], "a imagem mostra brejo")
    v.corrigir([x["n"] for x in v.problemas("C05")["problemas"]], "campo na imagem")
    v.corrigir([x["n"] for x in v.problemas("K09")["problemas"]], "as curvas descem para o sul")
    assert "erro" in v.atributo("infra_via_deslocamento_l/1", "tipo", 7777, "x")
    v.atributo("infra_via_deslocamento_l/1", "tipo", 2, "DNIT")
    v.atributo("elemnat_curva_nivel_l/2", "cota", next(c for i, (_, c) in enumerate(terreno.curvas(mdt)) if i == 1), "curvas vizinhas")
    k10 = v.problemas("K10")["problemas"]
    assert k10 and v.encaminhar([x["n"] for x in k10], "ponte na imagem")["feito"] == len(k10)
    assert v.manter([x["n"] for x in v.problemas("K08")["problemas"] + v.problemas("M04")["problemas"]], "visto na imagem")["feito"] >= 2

    # 5. flags do revisor
    c = v._camada("aux_revisao_p")
    c.startEditing()
    f = terreno.QgsFeature(c.fields())
    f.setGeometry(terreno.Banco(banco)._geo("x_p", (300, 1050)))
    f["descricao"], f["corrigido"], f["observacao"] = "rua sem saída", 2, "final_rev [x] M04 em infra_via_deslocamento_l/8"
    c.addFeature(f)
    l = v.flags()
    assert l["abertos"] == 1 and l["flags"][0]["feicoes"], l
    assert v.fechar_flag("aux_revisao_p", l["flags"][0]["fid"], "mantida: existe na imagem")["fechado"] and v.flags()["abertos"] == 0

    # 6. pontos cotados e rotinas finais
    q = v.pontos_cotados("mdt")
    if DSG:
        assert q.get("inseridos", 0) >= 3, q
        assert "erro" in v.pontos_cotados("mdt")
    else:
        assert "DSGTools" in q["erro"]
    v.marcar_vista(list(v.janelas()["centros"]))
    r = v.finalizar(salvar=True)
    assert not r["nao_salvas"] and r["agora"]["buracos"]["n"] == 0 and not cods(r["agora"]) - {"P01", "K10", "K08", "M04"}, (r, v.problemas())
    if DSG:
        assert sum(r["dsgtools"]["depois"].values()) == 0, r["dsgtools"]
    else:
        assert any("DSGTools" in x for x in r["pendencias"])
    assert abs(v.cobertura()["soma_ha"] - v.cobertura()["area_ha"]) < 0.02
    with open(r["relatorio"], encoding="utf-8") as f:
        t = f.read()
    assert "TESTE" not in t and os.path.basename(r["relatorio"]) == "relatorio.md"
    # reabre o que foi salvo
    terreno.abre(banco, mdt, img)
    v = VerificacaoFinal(os.path.join(p, "de_novo"))
    v.definir("imagem")
    assert v.verificar()["buracos"]["n"] == 0
    print(versao, "ok", "com DSGTools" if DSG else "sem DSGTools", q.get("inseridos"))

# 7. imagem do Google só em teste
from qgis.core import QgsProject, QgsRasterLayer  # noqa: E402
QgsProject.instance().addMapLayer(QgsRasterLayer("type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}", "g", "wms"))
v = VerificacaoFinal(os.path.join(D, "google"))
assert "erro" in v.definir("g") and "erro" in v.imagem_google() and "erro" not in v.definir("g", teste=True)
print("tudo certo")
