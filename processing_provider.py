# -*- coding: utf-8 -*-
"""Processing Provider — Dashboards Agrícolas."""
import os
from qgis.core import QgsProcessingProvider
from qgis.PyQt.QtGui import QIcon
from .dashboard_voo         import DashboardVoo
from .dashboard_variedades  import DashboardVariedades
from .dashboard_restituicao import DashboardRestituicao
from .dashboard_situacao    import DashboardSituacao
from .dashboard_ndvi        import DashboardNDVI
from .dashboard_maturacao   import DashboardMaturacao
from .dashboard_infestacoes import DashboardInfestacoes
class DashboardProvider(QgsProcessingProvider):
    def loadAlgorithms(self):
        self.addAlgorithm(DashboardVoo())
        self.addAlgorithm(DashboardVariedades())
        self.addAlgorithm(DashboardRestituicao())
        self.addAlgorithm(DashboardSituacao())
        self.addAlgorithm(DashboardNDVI())
        self.addAlgorithm(DashboardMaturacao())
        self.addAlgorithm(DashboardInfestacoes())
    def id(self): return 'dashboardsagricolas'
    def name(self): return 'Dashboards Agrícolas'
    def longName(self): return 'Dashboards Agrícolas — Planejamento de Voo, Variedades, Restituição, Situação, NDVI/EVI, Maturação e Infestações'
    def icon(self):
        icon_path = os.path.join(os.path.dirname(__file__), 'icon.png')
        if os.path.exists(icon_path): return QIcon(icon_path)
        return super().icon()
