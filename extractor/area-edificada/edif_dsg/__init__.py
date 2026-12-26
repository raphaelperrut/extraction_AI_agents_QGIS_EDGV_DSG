# -*- coding: utf-8 -*-
"""Ferramentas do agente executor/corretor de área edificada (EDGV 3.0 Topo).

Uso, dentro do Python do QGIS (pelo execute_code do MCP ou pelo console):
    import sys; sys.path.insert(0, r"<pasta do pacote>")
    from edif_dsg import Edificada
    e = Edificada(r"<pasta de trabalho>")
"""
__version__ = "0.2.0"
from .agente import Edificada  # noqa: E402,F401
