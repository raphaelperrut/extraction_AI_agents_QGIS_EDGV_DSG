# -*- coding: utf-8 -*-
"""Linha tortuosa, grupo isolado, contorno, rotatória, linha repetida e avenida com córrego: cada erro plantado dá uma flag, e a versão certa não dá nenhuma. python-qgis testes/teste_tracado.py"""
import json
import math
import os
import sys

import numpy as np
from qgis.core import QgsApplication

app = QgsApplication([], False)
app.initQgis()
AQUI = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..")
sys.path.insert(0, AQUI)
from via_rev import tracado as D  # noqa: E402

with open(os.path.join(AQUI, "via_rev", "dados", "parametros.json"), encoding="utf-8") as f:
    PAR = json.load(f)
dentro = lambda p: 0 <= p[0] <= 4000 and 0 <= p[1] <= 4000
borda = lambda p: min(p[0], p[1], 4000 - p[0], 4000 - p[1])


def corre(linhas, le=None):
    vias = {i + 1: dict(id=str(i), pts=[tuple(map(float, q)) for q in p], at=dict(dict(tipo=3, nome=None, sigla=None, tipo_elemento_viario=97), **a), partes=1) for i, (p, a) in enumerate(linhas)}
    l = D.tortuosas(vias, PAR, dentro) + D.isolados(vias, PAR, 50000, dentro, borda) + D.contornos(vias, dentro) + D.faces(vias, PAR, dentro)
    l += D.corregos(vias, le, PAR, dentro) if le else []
    assert all(x["grav"] == "confirmar" and set(x["vias"]) <= set(vias) for x in l), l
    return sorted(x["cod"] for x in l)


EST = ([(0, 1000), (2000, 1000)], dict(tipo=2, sigla="MS-001")), ([(2000, 1000), (4000, 1000)], dict(tipo=2, sigla="MS-001"))
assert corre(EST) == []
# G08: serpenteia a cada 60 m; curva longa não conta
assert corre([*EST, ([(2000, 1000)] + [(2000 + (12 if k % 2 else -12), 1000 + 50 * k) for k in range(1, 20)] + [(2000, 4000)], {})]) == ["G08"]
assert corre([*EST, ([(2000, 1000)] + [(2000 + 300 * math.sin(k / 10 * math.pi), 1000 + 150 * k) for k in range(1, 20)] + [(2000, 4000)], {})]) == []
# R12: grupo solto de 1,2 km; menor que 500 m fica com a R09; o que sai da área não conta
assert corre([*EST, ([(1000, 2000), (1600, 2000)], {}), ([(1600, 2000), (1600, 2600)], {})]) == ["R12"]
assert corre([*EST, ([(1000, 2000), (1300, 2000)], {})]) == []
assert corre([*EST, ([(1000, 2000), (1000, 4000)], {})]) == []
# R13: sai da estrada e volta a ela; com uma casa no fim de um ramal, ou ligando duas vias, não
volta = [([(0, 1000), (1000, 1000)], dict(tipo=2, sigla="MS-001")), ([(1000, 1000), (1500, 1000)], dict(tipo=2, sigla="MS-001")), ([(1500, 1000), (4000, 1000)], dict(tipo=2, sigla="MS-001"))]
assert corre([*volta, ([(1000, 1000), (1000, 1400), (1500, 1400), (1500, 1000)], {})]) == ["R13"]
assert corre([*volta, ([(1000, 1000), (1000, 1400)], {}), ([(1000, 1400), (1500, 1400), (1500, 1000)], {}), ([(1000, 1400), (1000, 2000)], {})]) == []
# R14: anel de 60 m; de 160 m fica
anel = lambda r: [([(2000 + r * math.cos(t), 2000 + r * math.sin(t)) for t in np.linspace(a, a + math.pi / 2, 7)], dict(tipo=5)) for a in np.arange(4) * math.pi / 2]
bracos = lambda r: [([(2000 + r * x, 2000 + r * y), (2000 + 2000 * x, 2000 + 2000 * y)], dict(tipo=5)) for x, y in ((1, 0), (0, 1), (-1, 0), (0, -1))]
assert corre(anel(30) + bracos(30)) == ["R14"]
assert corre(anel(80) + bracos(80)) == []
# R15: duas linhas a 12 m uma da outra
assert "R15" in corre([([(0, 2000), (1000, 2000)], {}), ([(1000, 2000), (1400, 2000)], {}), ([(1000, 2000), (1020, 2012), (1380, 2012), (1400, 2000)], {}), ([(1400, 2000), (4000, 2000)], {})])


# R16: córrego de 30 m entre duas pistas claras, na linha y = 2000
def imagem(faixa, verde):
    def le(x, y):
        d = np.abs(y - 2000)
        return np.where(d < faixa, .1, np.where(d < faixa + 12, .55, .8)), np.where(d < faixa, verde, -.15)
    return le


uma = [([(400 * k, 2000), (400 * (k + 1), 2000)], dict(tipo=5, nome="Avenida do Córrego")) for k in range(10)]
duas = [([(400 * k, y), (400 * (k + 1), y)], dict(tipo=5, nome="Avenida do Córrego")) for k in range(10) for y in (1979, 2021)]
assert corre(uma, imagem(15, .2)) == ["R16"]
assert corre(duas, imagem(15, .2)) == [], corre(duas, imagem(15, .2))
assert corre(uma, lambda x, y: (np.where(np.abs(y - 2000) < 8, .3, .8), np.full(x.shape, -.15))) == []          # rua comum: asfalto escuro entre telhados
assert corre([(p, dict(a, nome="Rua do Córrego")) for p, a in uma], imagem(15, .2)) == []                        # só avenida
print("TUDO CERTO")
sys.stdout.flush()
os._exit(0)
