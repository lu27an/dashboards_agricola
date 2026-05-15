# -*- coding: utf-8 -*-
"""
Dashboard Planejamento de Voo
Classe principal do plugin - registra o provider de Processing.
"""

import os
from qgis.core import QgsApplication
from .processing_provider import DashboardProvider


class DashboardPlanejamentoVoo:
    """Classe principal do plugin QGIS."""

    def __init__(self, iface):
        self.iface = iface
        self.provider = None

    def initProcessing(self):
        """Registra o provider de Processing."""
        self.provider = DashboardProvider()
        QgsApplication.processingRegistry().addProvider(self.provider)

    def initGui(self):
        """Inicializa a interface gráfica e registra o provider."""
        self.initProcessing()

    def unload(self):
        """Remove o provider ao descarregar o plugin."""
        if self.provider:
            QgsApplication.processingRegistry().removeProvider(self.provider)
