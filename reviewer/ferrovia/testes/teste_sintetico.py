# -*- coding: utf-8 -*-
"""Teste sem internet: linha simulada, primeiro certa (nenhuma flag), depois com erros conhecidos, inclusive uma ferrovia planejada, um viaduto e um túnel."""
import json
import math
import os
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry,
                       QgsPointXY, QgsProject, QgsVectorLayer)
app = QgsApplication([], False)
app.initQgis()
from ferrovia_rev import Revisor

D = tempfile.mkdtemp()
PROJ = QgsProject.instance()
T = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31981"), QgsCoordinateReferenceSystem("EPSG:4674"), PROJ)
X0, Y0, L, H = 748000.0, 7735000.0, 3000.0, 1500.0
TREM = dict(nome="Linha Teste-Prova", tipo=7, situacao_fisica=3, posicao_relativa=2, nr_linhas=1, eletrificada=2, bitola=1, em_arruamento=2, jurisdicao=1, administracao=7,
            concessionaria="Rumo Malha Sul S.A.", tipo_elemento_viario=97, material_construcao_elemento_viario=97, visivel=1, limite_legal=97, limite_especial=2, em_litigio=2)
VIADUTO = dict(tipo_elemento_viario=302, material_construcao_elemento_viario=2, posicao_relativa=3, nome_elemento_viario="Viaduto de Prova")
TUNEL = dict(tipo_elemento_viario=101, material_construcao_elemento_viario=0, posicao_relativa=6)
TEXTO = ("id", "geocodigo", "nome", "concessionaria", "observacao", "nome_elemento_viario", "texto_edicao")
NUMERO = ("carga_suport_maxima", "gabarito_vertical", "largura", "vao_livre")
RAMAL = [(1000 + 900 * math.sin(a / 20), 500 + 900 * (1 - math.cos(a / 20))) for a in range(17)]
PLANEJADA = [(200, 1300), (2800, 1350)]


def geo(pts):
    return [T.transform(QgsPointXY(X0 + x, Y0 + y)) for x, y in pts]


def camada(nome, tipo, campos):
    c = QgsVectorLayer(f"{tipo}?crs=EPSG:4674&" + "&".join(f"field={k}:{t}" for k, t in campos), nome, "memory")
    PROJ.addMapLayer(c)
    return c


def monta(estraga):
    """Devolve a camada de ferrovias; estraga(linhas) altera a lista [(pontos, atributos)]."""
    PROJ.clear()
    linhas = [[[(0, 500), (1000, 500)], dict(TREM)], [[(1000, 500), (2000, 500), (2600, 500)], dict(TREM)], [list(RAMAL), dict(TREM, nome="Ramal de Prova")],
              [[(2600, 500), (2700, 500)], dict(TREM, **VIADUTO)], [[(2700, 500), (2800, 500)], dict(TREM)], [[(2800, 500), (2900, 500)], dict(TREM, **TUNEL)], [[(2900, 500), (3000, 500)], dict(TREM)]]
    estraga(linhas)
    c = camada("infra_ferrovia_l", "MultiLineString", [(k, "string") for k in TEXTO] + [(k, "integer") for k in TREM if k not in TEXTO] + [(k, "double") for k in NUMERO])
    fs = []
    for pts, at in linhas:
        f = QgsFeature(c.fields())
        f.setGeometry(QgsGeometry.fromMultiPolylineXY([geo(pts)]))
        for k, v in dict(at, id=str(uuid.uuid4())).items():
            f[k] = v
        fs.append(f)
    c.dataProvider().addFeatures(fs)
    m = camada("aux_moldura_a", "Polygon", [("mi", "string")])
    f = QgsFeature(m.fields())
    # moldura densificada para acompanhar as pontas das linhas
    lado = [(L * k / 40, 0) for k in range(40)] + [(L, H * k / 30) for k in range(30)] + [(L - L * k / 40, H) for k in range(40)] + [(0, H - H * k / 30) for k in range(31)]
    f.setGeometry(QgsGeometry.fromPolygonXY([geo(lado)]))
    m.dataProvider().addFeatures([f])
    for s, t in (("p", "MultiPoint"), ("l", "MultiLineString"), ("a", "MultiPolygon")):
        camada(f"aux_revisao_{s}", t, [("id", "string"), ("descricao", "string"), ("corrigido", "integer"), ("justificativa", "string"), ("subfase_id", "integer"), ("observacao", "string")])
    return c


def osm(caminho):
    """Fonte simulada: as linhas certas e a planejada."""
    nos, vias = [], []
    t = dict(railway="rail", gauge="1000", electrified="no", operator="Rumo Malha Sul", name="Linha Teste-Prova")
    for tags, pts in ((t, [(-50, 500), (1000, 500), (2600, 500)]), (dict(t, bridge="yes", **{"bridge:name": "Viaduto de Prova"}), [(2600, 500), (2700, 500)]),
                      (t, [(2700, 500), (2800, 500)]), (dict(t, tunnel="yes"), [(2800, 500), (2900, 500)]), (t, [(2900, 500), (3050, 500)]), (dict(t, name="Ramal de Prova"), RAMAL), (dict(railway="proposed", name="Ferrovia Projetada"), PLANEJADA)):
        i = len(nos)
        nos += [dict(type="node", id=i + k + 1, lon=p.x(), lat=p.y()) for k, p in enumerate(geo(pts))]
        vias.append(dict(type="way", id=len(vias) + 1, nodes=list(range(i + 1, len(nos) + 1)), tags=tags))
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(dict(elements=nos + vias), f)
    ruas = [[(2650, 300), (2650, 700)], [(2850, 300), (2850, 700)]]  # uma por baixo do viaduto, outra por cima do túnel
    n = [dict(type="node", id=9000 + i, lon=p.x(), lat=p.y()) for i, p in enumerate(geo([q for r in ruas for q in r]))]
    with open(os.path.join(os.path.dirname(caminho), "osm_entorno.json"), "w", encoding="utf-8") as f:
        json.dump(dict(elements=n + [dict(type="way", id=9100 + i, nodes=[9000 + 2 * i, 9001 + 2 * i], tags=dict(highway="primary")) for i in range(len(ruas))]), f)


def revisa(nome):
    r = Revisor(os.path.join(D, nome))
    print(r.definir(area="aux_moldura_a"))
    osm(os.path.join(D, nome, "osm.json"))
    r.verificar()
    r.comparar_fonte()
    g = r.gravar_flags(mesmo_com_pendencias=True, salvar=True)
    assert g["camada_de_ferrovias_intacta"], g
    return {x["cod"] for x in r.est["ap"]}, g


def erros(linhas):
    a, b, ramal = linhas[:3]
    ramal[0][0] = (1005, 506)                                                                       # solta do entroncamento
    b[0][1:1] = [(1500, 503), (1510, 497), (1520, 503), (1530, 497)]                                # ziguezague
    b[0].insert(-1, (2500, 540))                                                                    # quebra
    linhas.append([[(2000, 500), (2040, 508), (2100, 530), (2140, 555)], dict(TREM)])               # ramal menor que 250 m
    linhas.append([list(PLANEJADA), dict(TREM, nome=None)])                                         # planejada, desenhada como construída
    linhas.append([[(300, 500), (330, 515), (770, 515), (800, 500)], dict(TREM)])                   # desvio a 15 m, à parte
    a[1]["bitola"] = 3                                                                              # diferente da fonte
    b[1]["eletrificada"] = 9                                                                        # fora do domínio
    ramal[1].update(concessionaria=None, nome="RAMAL DE PROVA")                                     # contra a regra oficial; caixa alta


def obras_erradas(linhas):
    linhas[3][0][1] = linhas[4][0][0] = (2660, 500)                                                 # viaduto acaba 40 m antes
    linhas[3][1].update(nome_elemento_viario="Viaduto Errado", posicao_relativa=2)
    linhas[5][1].update(tipo_elemento_viario=97, posicao_relativa=2, material_construcao_elemento_viario=97)  # túnel não informado


def obras_trocadas(linhas):
    linhas[3][1].update(tipo_elemento_viario=203)                                                   # ponte sem rio embaixo
    linhas[5][1].update(tipo_elemento_viario=302, posicao_relativa=3)                               # túnel dado como viaduto
    linhas[6][1].update(VIADUTO)                                                                    # emendado no túnel trocado: sobra


monta(lambda linhas: None)
cods, g = revisa("certa")
assert cods <= {"F08"}, cods  # o túnel de 100 m sob a rua pede confirmação: 101 ou 102
monta(erros)
cods, g = revisa("errada")
print(sorted(cods), g["flags"])
falta = {"R05", "G05", "R09", "F05", "R03", "A01", "A02", "N01", "F03"} - cods
assert not falta, falta
assert cods & {"G08", "G06"}, cods
monta(obras_erradas)
cods, g = revisa("obras_erradas")
assert {"F09", "F04", "F03", "A03"} <= cods, cods
monta(obras_trocadas)
cods, g = revisa("obras_trocadas")
assert {"F08", "A07"} <= cods or {"F08", "F09"} <= cods, cods
print("OK")
sys.stdout.flush()
os._exit(0)
