# -*- coding: utf-8 -*-
"""Ferramentas do agente extrator/corretor de edificação (EDGV 3.0 Topo).

Uso, dentro do Python do QGIS (pelo execute_code do MCP ou pelo console):
    import sys; sys.path.insert(0, r"<pasta do pacote>")
    from edificacao_dsg import Edificacao
    e = Edificacao(r"<pasta de trabalho>")
"""
__version__ = "0.1.0"
from .agente import Edificacao  # noqa: E402,F401
