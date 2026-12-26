# -*- coding: utf-8 -*-
"""Ferramentas do agente executor de Hidrografia (EDGV Topo). Rodam no Python do QGIS.

    from hid_dsg import Hidro
    h = Hidro(r"C:\\trabalho\\folha1")
    print(h.situacao())
"""
from .agente import Hidro  # noqa: F401

__version__ = "0.1.2"
