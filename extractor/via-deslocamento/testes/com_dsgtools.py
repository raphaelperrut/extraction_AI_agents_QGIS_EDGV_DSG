# -*- coding: utf-8 -*-
"""Liga o DSGTools nos testes, se ele existir. DSGTOOLS_DIR: pasta que contém DsgTools/ (padrão: a dos complementos do QGIS)."""
import os
import sys


def liga():
    from qgis.core import QgsApplication
    pasta = os.environ.get("DSGTOOLS_DIR") or os.path.join(QgsApplication.qgisSettingsDirPath(), "python", "plugins")
    sys.path[:0] = [os.path.join(QgsApplication.pkgDataPath(), "python", "plugins")]
    from processing.core.Processing import Processing
    Processing.initialize()
    if not os.path.isdir(os.path.join(pasta, "DsgTools")):
        return False
    sys.path.insert(0, pasta)
    from DsgTools.core.DSGToolsProcessingAlgs.dsgtoolsProcessingAlgorithmProvider import DSGToolsProcessingAlgorithmProvider
    p = DSGToolsProcessingAlgorithmProvider()
    liga.guarda = p
    return bool(QgsApplication.processingRegistry().addProvider(p))
