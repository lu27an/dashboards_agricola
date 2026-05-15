# -*- coding: utf-8 -*-
"""
Dashboard Planejamento de Voo - Plugin QGIS
Ponto de entrada do plugin.
"""

def classFactory(iface):
    """
    Carrega a classe principal do plugin.
    :param iface: Interface QGIS (QgisInterface)
    :return: Instância do plugin
    """
    from .plugin_main import DashboardPlanejamentoVoo
    return DashboardPlanejamentoVoo(iface)
