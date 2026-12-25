# -*- coding: utf-8 -*-
"""Ferramentas do agente executor/corretor de via de deslocamento (EDGV 3.0 Topo).

Uso, dentro do Python do QGIS (pelo execute_code do MCP ou pelo console):
    import sys; sys.path.insert(0, r"<pasta do pacote>")
    from via_dsg import Via
    v = Via(r"<pasta de trabalho>")
"""
__version__ = "0.1.1"
from .agente import Via  # noqa: E402,F401
