# -*- coding: utf-8 -*-
"""Teste sem internet: linha com desvio, linha planejada, em obra, removida e fora de uso, com um DNIT de mentira; viaduto e túnel."""
import json
import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qgis.core import QgsApplication, QgsProject, QgsVectorLayer
app = QgsApplication([], False)
app.initQgis()
from ferrovia_dsg import Ferrovia

D = tempfile.mkdtemp()
X, Y, G = -48.0, -15.0, 1 / 111000.0   # 1 metro em graus, o bastante para o teste
nos, vias = [], []


def way(tags, pts):
    ids = []
    for x, y in pts:
        chave = (round(X + x * G, 9), round(Y + y * G, 9))
        n = next((k for k in nos if (k["lon"], k["lat"]) == chave), None)
        if n is None:
            n = dict(type="node", id=len(nos) + 1, lon=chave[0], lat=chave[1])
            nos.append(n)
        ids.append(n["id"])
    vias.append(dict(type="way", id=1000 + len(vias), nodes=ids, tags=tags))


T = dict(railway="rail", gauge="1000", electrified="no")
way(dict(T, name="Linha Teste-Prova", usage="main"), [(-100, 500), (300, 500)])
way(dict(T, name="Linha Teste-Prova", usage="main"), [(300, 500), (900, 500)])
way(dict(T, name="Linha Teste-Prova", usage="main"), [(900, 500), (1400, 500)])
way(dict(T, name="Linha Teste-Prova", usage="main", bridge="yes"), [(1400, 500), (1500, 500)])  # ponte na fonte, rua embaixo: viaduto
way(dict(T, name="Linha Teste-Prova", usage="main"), [(1500, 500), (2100, 500)])
way(dict(T, service="siding"), [(300, 500), (330, 505), (870, 505), (900, 500)])          # desvio a 5 m: vira nr_linhas
way({"railway": "proposed", "name": "Ferrovia Projetada"}, [(300, 500), (1200, 1200)])       # planejada: fora
way({"railway": "rail", "name": "Contorno Planejado"}, [(100, 100), (1900, 100)])            # planejada só no nome: fora
way({"railway": "construction", "construction": "rail"}, [(100, 200), (1900, 200)])          # em obra: fora, até haver prova
way({"railway": "razed"}, [(100, 800), (1900, 800)])                                         # trilhos retirados: fora
way({"railway": "disused", "gauge": "1000", "electrified": "no", "name": "Ramal Velho"}, [(900 + 900 * math.sin(a / 20), 500 + 900 * (1 - math.cos(a / 20))) for a in range(17)])
v = Ferrovia(os.path.join(D, "tarefa"))
v.criar_banco(os.path.join(D, "b.gpkg"))
PROJ = QgsProject.instance()
im = QgsVectorLayer("Polygon?crs=EPSG:4674", "fundo", "memory")
PROJ.addMapLayer(im)
r = v.definir(imagem="fundo", destino="infra_ferrovia_l", area=[X, Y, X + 2000 * G, Y + 1000 * G])
assert not r.get("erro"), r
with open(os.path.join(D, "tarefa", "osm.json"), "w", encoding="utf-8") as f:
    json.dump(dict(elements=nos + vias), f)
ferro = len(vias)
way({"highway": "primary", "name": "Rua de Baixo"}, [(1450, 300), (1450, 620)])
way({"highway": "residential", "name": "Rua sem Dado"}, [(1200, 300), (1200, 530)])
with open(os.path.join(D, "tarefa", "osm_entorno.json"), "w", encoding="utf-8") as f:
    json.dump(dict(elements=nos + vias[ferro:]), f)
dn = os.path.join(D, "dnit.geojson")
with open(dn, "w", encoding="utf-8") as f:
    json.dump(dict(type="FeatureCollection", features=[dict(type="Feature", geometry=dict(type="LineString", coordinates=[[X - 200 * G, Y + 560 * G], [X + 2200 * G, Y + 450 * G]]),
              properties=dict(Linha="Teste - Prova", Concessionaria="RMS", Bitola="Métrica", Sentido="Ambos"))]), f)
v.usar_dnit(dn)
print(v.montar_rede())
nomes = {r["at"]["nome"] for r in v.rede.arestas.values()}
assert "Ferrovia Projetada" not in nomes and "Contorno Planejado" not in nomes, nomes
assert len(v.est["planejadas"]) == 4, [(x["condicao"], x["nome"]) for x in v.est["planejadas"]]
v.atributos_dnit()
print(v.juntar_linhas())
R = v.rede.arestas
principal = [r for r in R.values() if r["at"]["nome"] == "Linha Teste-Prova"]
assert {r["at"]["concessionaria"] for r in principal} == {"Rumo Malha Sul S.A."} and {r["at"]["bitola"] for r in principal} == {1}, principal
assert 2 in {r["at"]["nr_linhas"] for r in principal} and 1 in {r["at"]["nr_linhas"] for r in principal}
velho = [r for r in R.values() if r["at"]["nome"] == "Ramal Velho"]
assert velho and velho[0]["at"]["situacao_fisica"] == 1, velho
v.existe(list(R), "teste")
for d in v.divergencias():
    print(d)
# viaduto da fonte: tipo sugerido pelo que passa embaixo, pontas corrigidas; túnel visto só na imagem; rua a decidir
ob = v.obras()
assert len(ob["por_olhar"]) == 1 and len(ob["cruzamentos_por_decidir"]) == 1, ob
viaduto = ob["por_olhar"][0]
assert ob["obras"][viaduto]["tipo"] == 203 and ob["obras"][viaduto]["sugestao"][0] == 302, ob
assert "erro" in v.gravar(), "gravou com viaduto por conferir"
assert not v.obra(viaduto, 302, "tabuleiro sobre a rua", nome="Viaduto de Prova", material=2).get("erro")
assert abs(v.ajustar_obra(viaduto, inicio=10, fim=-5)["m"] - 92) <= 1  # 97 m, menos 10, mais 5
v.sem_obra(ob["cruzamentos_por_decidir"][0]["n"], "passagem em nível")
longa = max(R, key=lambda e: abs(R[e]["at"]["tipo_elemento_viario"] - 97) < 1 and v.rede.pts(e)[-1][0] - v.rede.pts(e)[0][0])
assert not v.obra(longa, 101, "a linha some no morro e reaparece", de=100, ate=180).get("erro")
assert not v.obras()["por_olhar"] and not v.obras()["cruzamentos_por_decidir"], v.obras()
v.finalizar_geometria()
x = v.validar()
assert not x["erros"], x
g = v.gravar(mesmo_com_pendencias=True, salvar=True)
c = QgsVectorLayer(os.path.join(D, "b.gpkg") + "|layername=infra_ferrovia_l", "x", "ogr")
assert g["salvo"] and c.featureCount() == g["vias"] >= 3, g
tipos = {f["tipo_elemento_viario"]: f for f in c.getFeatures()}
assert {97, 101, 302} == set(tipos), set(tipos)
assert (tipos[302]["nome_elemento_viario"], tipos[302]["material_construcao_elemento_viario"], tipos[302]["posicao_relativa"], tipos[101]["posicao_relativa"]) == ("Viaduto de Prova", 2, 3, 6)
print("OK", g["vias"], "trechos")
sys.stdout.flush()
os._exit(0)
