# -*- coding: utf-8 -*-
"""Ferramentas do agente revisor de Hidrografia (EDGV Topo). Rodam no Python do QGIS e só escrevem flags.

    from hid_rev import Revisor
    r = Revisor(r"C:\\trabalho\\folha1_revisao")
    print(r.situacao())
"""
from .revisor import Revisor  # noqa: F401

__version__ = "0.1.2"
