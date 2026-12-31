# -*- coding: utf-8 -*-
"""Teste sem internet: imagem local, linha simulada certa (nenhuma flag) e com erros conhecidos, prioridade das fontes e consulta que só vira pergunta."""
import json
import math
import os
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from osgeo import gdal, osr
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsField, QgsGeometry,
                       QgsPointXY, QgsProject, QgsRasterLayer, QgsVectorLayer)
from qgis.PyQt.QtCore import QMetaType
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


def orto():
    """Ortoimagem local de um cinza só: o teste não lê a imagem, mas o revisor exige uma que sirva para produção."""
    arq = os.path.join(D, "orto.tif")
    if not os.path.exists(arq):
        ds = gdal.GetDriverByName("GTiff").Create(arq, 340, 190, 3)
        ds.SetGeoTransform((X0 - 200, 10, 0, Y0 + H + 200, 0, -10))
        sr = osr.SpatialReference()
        sr.ImportFromEPSG(31981)
        ds.SetProjection(sr.ExportToWkt())
        for b in (1, 2, 3):
            ds.GetRasterBand(b).Fill(120)
    PROJ.addMapLayer(QgsRasterLayer(arq, "ortoimagem"))


def dnit(bitola="Métrica"):
    """DNIT simulado: traçado grosseiro, uns 40 m ao lado."""
    arq = os.path.join(D, "dnit.geojson")
    fs = [([(-200, 540), (3200, 460)], "Teste - Prova"), ([(x, y + 30) for x, y in RAMAL], "Ramal de Prova")]
    with open(arq, "w", encoding="utf-8") as f:
        json.dump(dict(type="FeatureCollection", features=[dict(type="Feature", geometry=dict(type="LineString", coordinates=[(p.x(), p.y()) for p in geo(l)]),
                  properties=dict(Linha=n, Concessionaria="RMS", Bitola=bitola, Sentido="Ambos")) for l, n in fs]), f)
    return arq


def monta(estraga):
    """Devolve a camada de ferrovias; estraga(linhas) altera a lista [(pontos, atributos)]."""
    PROJ.clear()
    orto()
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


def osm(caminho, dy=1.5):
    """Consulta simulada: as linhas certas, desenhadas por outra pessoa (dy metros ao lado), e a planejada."""
    nos, vias = [], []
    t = dict(railway="rail", gauge="1000", electrified="no", operator="Rumo Malha Sul", name="Linha Teste-Prova")
    for tags, pts in ((t, [(-50, 500), (1000, 500), (2600, 500)]), (dict(t, bridge="yes", **{"bridge:name": "Viaduto de Prova"}), [(2600, 500), (2700, 500)]),
                      (t, [(2700, 500), (2800, 500)]), (dict(t, tunnel="yes"), [(2800, 500), (2900, 500)]), (t, [(2900, 500), (3050, 500)]), (dict(t, name="Ramal de Prova"), RAMAL), (dict(railway="proposed", name="Ferrovia Projetada"), PLANEJADA)):
        i = len(nos)
        nos += [dict(type="node", id=i + k + 1, lon=p.x(), lat=p.y()) for k, p in enumerate(geo([(x, y + dy) for x, y in pts]))]
        vias.append(dict(type="way", id=len(vias) + 1, nodes=list(range(i + 1, len(nos) + 1)), tags=tags))
    with open(caminho, "w", encoding="utf-8") as f:
        json.dump(dict(elements=nos + vias), f)
    ruas = [[(2650, 300), (2650, 700)], [(2850, 300), (2850, 700)]]  # uma por baixo do viaduto, outra por cima do túnel
    n = [dict(type="node", id=9000 + i, lon=p.x(), lat=p.y()) for i, p in enumerate(geo([q for r in ruas for q in r]))]
    with open(os.path.join(os.path.dirname(caminho), "consulta_osm_entorno.json"), "w", encoding="utf-8") as f:
        json.dump(dict(elements=n + [dict(type="way", id=9100 + i, nodes=[9000 + 2 * i, 9001 + 2 * i], tags=dict(highway="primary")) for i in range(len(ruas))]), f)


def revisa(nome, consulta=True, **k):
    r = Revisor(os.path.join(D, nome))
    print(r.definir(imagem="ortoimagem", area="aux_moldura_a"))
    r.usar_dnit(dnit(**k))
    if consulta:      # no lugar de consultar_osm(), que precisa de internet
        osm(os.path.join(D, nome, "consulta_osm.json"))
        r.est["consultas"].append("há túnel, viaduto ou linha planejada que a imagem não resolve?")
    r.verificar()
    x = r.comparar_fonte()
    assert "erro" not in x, x
    g = r.gravar_flags(mesmo_com_pendencias=True, salvar=True)
    assert g["camada_de_ferrovias_intacta"], g
    return {x["cod"] for x in r.est["ap"]}, g, r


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


def tex(r, cod):
    return [x["desc"] for x in r.est["ap"] if x["cod"] == cod]


# 1. imagem: sem imagem para; Google é recusado e só passa com teste=True, com aviso no relatório; sem fonte, avisa
monta(lambda linhas: None)
r = Revisor(os.path.join(D, "imagem"))
assert "peça" in r.definir(area="aux_moldura_a")["erro"]
PROJ.addMapLayer(QgsRasterLayer("type=xyz&url=https://mt1.google.com/vt/lyrs%3Ds%26x%3D{x}%26y%3D{y}%26z%3D{z}&zmax=19", "Satélite", "wms"))
assert "não pode ser usada na produção" in r.definir(imagem="Satélite", area="aux_moldura_a")["erro"]
assert "teste" in r.definir(imagem="Satélite", area="aux_moldura_a", teste=True)
assert "TESTE" in open(r.relatorio(), encoding="utf-8").read()
assert "teste" not in r.definir(imagem="ortoimagem", area="aux_moldura_a") and "erro" in r.comparar_fonte() and "erro" in r.consultar_osm("")

# 2. banco certo: só com o DNIT nada aparece; com a consulta, no máximo a pergunta do túnel curto (101 ou 102)
cods, g, r = revisa("so_dnit", consulta=False)
assert cods <= {"R12"}, (cods, r.est["ap"])
assert "não consultado" in open(g["relatorio"], encoding="utf-8").read()
cods, g, r = revisa("certa")
assert cods <= {"F08", "R12"}, cods

# 3. prioridade: o DNIT diz larga, o banco segue o OpenStreetMap: vale o DNIT. A carta só fala onde o DNIT cala
cods, g, r = revisa("dnit_manda", bitola="Larga")
assert tex(r, "F03") and all("DNIT diz 3" in t and "o banco segue o OpenStreetMap, fonte mais fraca" in t for t in tex(r, "F03")), tex(r, "F03")
c = camada("Carta 1980", "LineString", [("nome", "string"), ("eletrificada", "integer"), ("bitola", "integer"), ("tipo_elemento_viario", "integer"), ("nome_elemento_viario", "string")])
fs = []
for pts, at in (([(-50, 520), (3050, 520)], ["Linha Velha", 1, 3, 97, None]), ([(500, 1200), (1500, 1200)], ["Ramal Extinto", 2, 1, 97, None]), ([(1400, 520), (1480, 520)], [None, None, None, 302, "Viaduto Velho"])):
    f = QgsFeature(c.fields())
    f.setGeometry(QgsGeometry.fromPolylineXY(geo(pts)))
    f.setAttributes(at)
    fs.append(f)
c.dataProvider().addFeatures(fs)
r = Revisor(os.path.join(D, "carta"))
r.definir(imagem="ortoimagem", area="aux_moldura_a")
r.usar_dnit(dnit())
assert "erro" not in r.usar_carta("Carta 1980")
r.comparar_fonte()
assert {x["campo"] for x in r.est["ap"] if x["cod"] == "F03"} == {"eletrificada"} and all("carta antiga diz 1" in t for t in tex(r, "F03")), tex(r, "F03")
assert any("Ramal Extinto" in t for t in tex(r, "F01")) and any("carta antiga traz viaduto" in t for t in tex(r, "F04")), r.est["ap"]
assert any(b["campo"] == "nome" for b in r.est["brigas"])      # DNIT e carta discordam do nome: o banco segue o DNIT, sem flag
n = next(x["n"] for x in r.est["ap"] if x["cod"] == "F01")
r.confirmar(n, linha=[(X0 + 500, Y0 + 1195), (X0 + 1500, Y0 + 1190)])
assert next(x for x in r.est["ap"] if x["n"] == n)["tipo"] == "l"

# 4. a consulta só pergunta, e a linha dela não vai para as flags; linha copiada dela é erro
monta(lambda linhas: linhas.pop(2))
cods, g, r = revisa("falta")
assert "F01" in cods and all(x["tipo"] == "a" for x in r.est["ap"] if x["cod"] == "F01"), r.est["ap"]
monta(lambda linhas: linhas[2][0].__setitem__(slice(None), RAMAL))
r = Revisor(os.path.join(D, "copia"))
r.definir(imagem="ortoimagem", area="aux_moldura_a")
osm(os.path.join(D, "copia", "consulta_osm.json"), 0.0)
r.est["consultas"].append("alguma linha foi copiada?")
r.comparar_fonte()
assert [x["grav"] for x in r.est["ap"] if x["cod"] == "F12"] == ["erro"], r.est["ap"]

# 5. erros de linha, de atributo e de viaduto e túnel
monta(erros)
cods, g, r = revisa("errada")
print(sorted(cods), g["flags"])
falta = {"R05", "G05", "R09", "F05", "R03", "A01", "A02", "N01", "F03"} - cods
assert not falta, falta
assert cods & {"G08", "G06"}, cods
monta(obras_erradas)
cods, g, r = revisa("obras_erradas")
assert {"F09", "F04", "F03", "A03"} <= cods, cods
monta(obras_trocadas)
cods, g, r = revisa("obras_trocadas")
assert {"F08", "A07"} <= cods or {"F08", "F09"} <= cods, cods
# pergunta que o executor deixou na feição: vai para a triagem
c = monta(lambda l: None)
d = c.dataProvider()
d.addAttributes([QgsField("observacao", QMetaType.Type.QString)])
c.updateFields()
d.changeAttributeValues({next(c.getFeatures()).id(): {c.fields().indexOf("observacao"): "duvida: simulada, confira"}})
cods, g, r = revisa("duvida")
assert [x["desc"] for x in r.est["ap"] if x["cod"] == "Q01"] == ["Dúvida do executor: simulada, confira"], r.est["ap"]
print("OK")
sys.stdout.flush()
os._exit(0)
