# -*- coding: utf-8 -*-
"""Teste sem internet: malha de ruas simulada, primeiro certa (nenhuma flag), depois com erros conhecidos."""
import os
import sys
import tempfile
import uuid

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), ".."))
from qgis.core import (QgsApplication, QgsCoordinateReferenceSystem, QgsCoordinateTransform, QgsFeature, QgsGeometry,
                       QgsPointXY, QgsProject, QgsVectorLayer)
app = QgsApplication([], False)
app.initQgis()
from via_rev import Revisor

D = tempfile.mkdtemp()
PROJ = QgsProject.instance()
T = QgsCoordinateTransform(QgsCoordinateReferenceSystem("EPSG:31981"), QgsCoordinateReferenceSystem("EPSG:4674"), PROJ)
X0, Y0, P, N = 748000.0, 7735000.0, 120.0, 5   # malha de 5 x 5 ruas a cada 120 m
RUA = dict(tipo=5, revestimento=3, trafego=1, administracao=0, jurisdicao=0, nr_faixas="2", nr_pistas="1", canteiro_divisorio=2,
           situacao_fisica=3, em_litigio=2, limite_especial=2, limite_legal=97, material_construcao_elemento_viario=97,
           posicao_pista_elemento_viario=97, tipo_elemento_viario=97, visivel=1)
TEXTO = ("id", "geocodigo", "nome", "sigla", "concessionaria", "observacao", "nr_faixas", "nr_pistas", "nome_elemento_viario", "texto_edicao")
NUMERO = ("carga_suport_maxima", "gabarito_vertical", "largura", "vao_livre", "ordem_simbologia")


def geo(pts):
    return [T.transform(QgsPointXY(X0 + x, Y0 + y)) for x, y in pts]


def camada(nome, tipo, campos):
    c = QgsVectorLayer(f"{tipo}?crs=EPSG:4674&" + "&".join(f"field={k}:{t}" for k, t in campos), nome, "memory")
    PROJ.addMapLayer(c)
    return c


def monta(estraga):
    """Devolve a camada de vias; estraga(ruas) altera a lista [(pontos, atributos)]."""
    PROJ.clear()
    ruas, fim = [], P * (N - 1)
    for i in range(N):
        for k in range(N - 1):
            ruas.append([[(k * P, i * P), ((k + 1) * P, i * P)], dict(RUA, nome=f"Rua Horizontal {'ABCDE'[i]}")])
            ruas.append([[(i * P, k * P), (i * P, (k + 1) * P)], dict(RUA, nome=f"Rua Vertical {'ABCDE'[i]}")])
        for p in ([(-40, i * P), (0, i * P)], [(fim, i * P), (fim + 40, i * P)]):
            ruas.append([p, dict(RUA, nome=f"Rua Horizontal {'ABCDE'[i]}")])
        for p in ([(i * P, -40), (i * P, 0)], [(i * P, fim), (i * P, fim + 40)]):
            ruas.append([p, dict(RUA, nome=f"Rua Vertical {'ABCDE'[i]}")])
    estraga(ruas)
    c = camada("infra_via_deslocamento_l", "MultiLineString", [(k, "string") for k in TEXTO] + [(k, "integer") for k in RUA if k not in TEXTO] + [(k, "double") for k in NUMERO])
    fs = []
    for pts, at in ruas:
        f = QgsFeature(c.fields())
        f.setGeometry(QgsGeometry.fromMultiPolylineXY([geo(pts)]))
        for k, v in dict(at, id=str(uuid.uuid4())).items():
            f[k] = v
        fs.append(f)
    c.dataProvider().addFeatures(fs)
    m = camada("aux_moldura_a", "Polygon", [("mi", "string")])
    f = QgsFeature(m.fields())
    a, b = -40, fim + 40
    # moldura densificada para acompanhar as pontas das ruas
    lado = [(-40 + (b - a) * k / 40, a) for k in range(40)] + [(b, a + (b - a) * k / 40) for k in range(40)] + \
           [(b - (b - a) * k / 40, b) for k in range(40)] + [(a, b - (b - a) * k / 40) for k in range(41)]
    f.setGeometry(QgsGeometry.fromPolygonXY([geo(lado)]))
    m.dataProvider().addFeatures([f])
    for s, t in (("p", "MultiPoint"), ("l", "MultiLineString"), ("a", "MultiPolygon")):
        camada(f"aux_revisao_{s}", t, [("id", "string"), ("descricao", "string"), ("corrigido", "integer"), ("justificativa", "string"), ("subfase_id", "integer"), ("observacao", "string")])
    return c


def revisa(nome):
    r = Revisor(os.path.join(D, nome))
    print(r.definir(area="aux_moldura_a"))
    r.verificar()
    g = r.gravar_flags(mesmo_com_pendencias=True, salvar=True)
    assert g["camada_de_vias_intacta"], g
    return {x["cod"] for x in r.est["ap"] if x["sit"] == "flag"}, g


def nada(ruas):
    pass


def erros(ruas):
    acha = lambda p: next(x for x in ruas if x[0] == p)
    acha([(120, 120), (240, 120)])[0][1] = (235, 120)                                   # solta do cruzamento
    x = acha([(240, 240), (360, 240)])
    x[0][1:1] = [(270, 246), (280, 234), (290, 246), (300, 234)]                        # ziguezague
    ruas.append([[(420, 360), (420, 410)], dict(RUA, nome="Rua Curta")])                # sem saída, menor que 250 m
    ruas.append([list(x) for x in [acha([(0, 240), (0, 360)])[0]]] + [dict(RUA, nome="Rua Vertical A")])  # repetida
    acha([(120, 240), (120, 360)])[1]["revestimento"] = 9                               # fora do domínio
    acha([(360, 0), (360, 120)])[1]["trafego"] = 2                                      # contra a regra oficial
    acha([(240, 0), (240, 120)])[1]["nome"] = "R. Vertical C"                           # abreviado


monta(nada)
cods, g = revisa("certa")
assert not cods, cods
c = monta(erros)
cods, g = revisa("errada")
falta = {"R05", "G05", "R09", "R01", "A01", "A02", "N01"} - cods
print(sorted(cods), g["flags"])
assert not falta, falta
print("OK")
sys.stdout.flush()
os._exit(0)
