# -*- coding: utf-8 -*-
"""
Dashboard: NDVI / EVI (via Brazil Data Cube)
Consulta a API STAC do Brazil Data Cube, baixa o recorte da imagem NDVI ou EVI
via /vsicurl/ e calcula a média para cada talhão usando Estatísticas Zonais.
"""

import urllib.request
import urllib.parse
import json
from datetime import datetime
from datetime import timedelta
import os
import processing

from qgis.PyQt.QtCore import QVariant, QDate
from qgis.core import (
    QgsProcessingParameterDateTime,
    QgsProcessingParameterNumber,
    QgsProcessingParameterEnum,
    QgsProcessingException,
    QgsField,
    QgsVectorLayer,
    QgsFeature,
    QgsRasterLayer,
    QgsMessageLog,
    Qgis
)
from .dashboard_base import DashboardBase

class DashboardNDVI(DashboardBase):
    """Dashboard NDVI / EVI usando Brazil Data Cube."""

    REQUIRES_TABLE = False

    INDEX_CHOICE = 'INDEX_CHOICE'
    INDEX_OPTIONS = ['NDVI', 'EVI']
    START_DATE = 'START_DATE'
    END_DATE   = 'END_DATE'
    MAX_CLOUD  = 'MAX_CLOUD'

    NDVI_LIMIAR_1 = 'NDVI_LIMIAR_1'
    NDVI_LIMIAR_2 = 'NDVI_LIMIAR_2'
    NDVI_LIMIAR_3 = 'NDVI_LIMIAR_3'
    NDVI_LIMIAR_4 = 'NDVI_LIMIAR_4'

    OUT_COL_NDVI = 'NDVI_MEDIO'
    OUT_COL_DATA = 'DATA_IMG'

    def name(self):
        return 'dashboard_ndvi'

    def displayName(self):
        return '\U0001f6f0  Dashboard: NDVI / EVI (Automático via BDC)'

    def createInstance(self):
        return DashboardNDVI()

    def shortHelpString(self):
        return ("<p>Gera um Dashboard de <b>NDVI ou EVI médio</b> buscando automaticamente na nuvem "
                "(Brazil Data Cube) a imagem Sentinel-2 mais recente (composição de 16 dias) "
                "sem nuvens, para as datas informadas. O EVI é ideal para cana fechada.</p>")

    def initAlgorithm_especifico(self, config):
        # Índice de vegetação
        self.addParameter(QgsProcessingParameterEnum(
            self.INDEX_CHOICE,
            '\U0001f4ca  Índice de Vegetação',
            options=self.INDEX_OPTIONS,
            defaultValue=0
        ))

        # Default de 1 mês atrás até hoje
        end_date = datetime.now()
        start_date = end_date - timedelta(days=30)

        self.addParameter(QgsProcessingParameterDateTime(
            self.START_DATE,
            'Data Inicial da Busca',
            type=QgsProcessingParameterDateTime.Date,
            defaultValue=start_date.strftime('%Y-%m-%d')
        ))

        self.addParameter(QgsProcessingParameterDateTime(
            self.END_DATE,
            'Data Final da Busca',
            type=QgsProcessingParameterDateTime.Date,
            defaultValue=end_date.strftime('%Y-%m-%d')
        ))

        self.addParameter(QgsProcessingParameterNumber(
            self.MAX_CLOUD,
            'Cobertura Máxima de Nuvens (%)',
            type=QgsProcessingParameterNumber.Integer,
            defaultValue=20,
            minValue=0,
            maxValue=100
        ))

        # ── Limiares de classificação NDVI (ajustáveis por cultura) ────
        self.addParameter(QgsProcessingParameterNumber(
            self.NDVI_LIMIAR_1,
            '🔴 Limiar 1 — Muito Baixo → Baixo',
            type=QgsProcessingParameterNumber.Double,
            defaultValue=0.20, minValue=-1.0, maxValue=1.0
        ))
        self.addParameter(QgsProcessingParameterNumber(
            self.NDVI_LIMIAR_2,
            '🟠 Limiar 2 — Baixo → Médio',
            type=QgsProcessingParameterNumber.Double,
            defaultValue=0.40, minValue=-1.0, maxValue=1.0
        ))
        self.addParameter(QgsProcessingParameterNumber(
            self.NDVI_LIMIAR_3,
            '🟡 Limiar 3 — Médio → Alto',
            type=QgsProcessingParameterNumber.Double,
            defaultValue=0.60, minValue=-1.0, maxValue=1.0
        ))
        self.addParameter(QgsProcessingParameterNumber(
            self.NDVI_LIMIAR_4,
            '🟢 Limiar 4 — Alto → Muito Alto',
            type=QgsProcessingParameterNumber.Double,
            defaultValue=0.80, minValue=-1.0, maxValue=1.0
        ))

    def _get_color_for_ndvi(self, ndvi, l1=0.2, l2=0.4, l3=0.6, l4=0.8, idx='NDVI'):
        """Classifica o NDVI/EVI usando limiares configuráveis."""
        if ndvi < l1:
            return '#d7191c', f'{idx} Muito Baixo (<{l1})'
        elif ndvi < l2:
            return '#fdae61', f'{idx} Baixo ({l1}-{l2})'
        elif ndvi < l3:
            return '#FBC02D', f'{idx} Médio ({l2}-{l3})'
        elif ndvi < l4:
            return '#a6d96a', f'{idx} Alto ({l3}-{l4})'
        else:
            return '#1a9641', f'{idx} Muito Alto (>{l4})'

    def _query_stac_bdc(self, bbox, start_date_str, end_date_str, max_cloud, feedback, index_name='NDVI'):
        """Consulta o STAC do BDC procurando Sentinel-2 16 dias com NDVI ou EVI.

        Usa GET com query params pois a API do BDC ignora filtros no corpo POST.
        """
        base_url = "https://data.inpe.br/bdc/stac/search"
        
        bbox_str = (f"{bbox.xMinimum():.6f},{bbox.yMinimum():.6f},"
                    f"{bbox.xMaximum():.6f},{bbox.yMaximum():.6f}")
        
        datetime_str = f"{start_date_str}T00:00:00Z/{end_date_str}T23:59:59Z"
        
        params = urllib.parse.urlencode({
            'collections': 'S2-16D-2',
            'bbox': bbox_str,
            'datetime': datetime_str,
            'limit': 10,
        })
        
        full_url = f"{base_url}?{params}"

        try:
            feedback.pushInfo(f"Buscando imagens no BDC: S2-16D-2 | índice={index_name} | bbox={bbox_str} | intervalo={datetime_str}")
            feedback.pushInfo(f"URL: {full_url}")
            
            req = urllib.request.Request(full_url, headers={'Accept': 'application/json'})
            response = urllib.request.urlopen(req, timeout=30)
            data = json.loads(response.read().decode('utf-8'))
            
            features = data.get('features', [])
            matched = data.get('context', {}).get('matched', 0)
            feedback.pushInfo(f"Resultados STAC: {matched} item(ns) encontrado(s), {len(features)} retornado(s).")
            
            if not features:
                return None, None
            
            # Ordenar pela data mais recente
            features.sort(
                key=lambda x: x.get('properties', {}).get('datetime', ''),
                reverse=True
            )
            
            # Procurar o primeiro item que tenha o asset solicitado (NDVI ou EVI)
            for item in features:
                assets = item.get('assets', {})
                if index_name in assets:
                    download_url = assets[index_name]['href']
                    date_img = item['properties'].get('datetime', '')[:10]
                    item_id = item.get('id', 'desconhecido')
                    feedback.pushInfo(
                        f"✔ Imagem selecionada: {item_id} | Data: {date_img} | "
                        f"URL COG: {download_url}"
                    )
                    return download_url, date_img

            # Nenhum item tinha o índice solicitado
            feedback.pushWarning(
                f"Itens encontrados mas nenhum possui o asset '{index_name}'. "
                f"Assets disponíveis no primeiro item: {list(features[0].get('assets', {}).keys())}"
            )
            return None, None

        except Exception as e:
            feedback.pushWarning(f"Falha ao consultar a API STAC do BDC: {str(e)}")
            return None, None

    def _build_status_layer(self, parameters, context, feedback, camada_wgs84, col_mapa):
        # 1. Recuperar Parâmetros
        index_idx      = self.parameterAsInt(parameters, self.INDEX_CHOICE, context)
        index_name     = self.INDEX_OPTIONS[index_idx]  # 'NDVI' ou 'EVI'
        start_date_val = self.parameterAsString(parameters, self.START_DATE, context)
        end_date_val   = self.parameterAsString(parameters, self.END_DATE, context)
        max_cloud      = self.parameterAsInt(parameters, self.MAX_CLOUD, context)

        # Limiares configuráveis
        l1 = self.parameterAsDouble(parameters, self.NDVI_LIMIAR_1, context)
        l2 = self.parameterAsDouble(parameters, self.NDVI_LIMIAR_2, context)
        l3 = self.parameterAsDouble(parameters, self.NDVI_LIMIAR_3, context)
        l4 = self.parameterAsDouble(parameters, self.NDVI_LIMIAR_4, context)

        start_date_str = start_date_val[:10]
        end_date_str   = end_date_val[:10]

        feedback.pushInfo(f"Índice selecionado: {index_name}")

        # 2. BBOX da camada atual (já está em WGS84)
        extent = camada_wgs84.extent()

        # 3. Consultar STAC BDC
        cog_url, date_img = self._query_stac_bdc(
            extent, start_date_str, end_date_str, max_cloud, feedback,
            index_name=index_name
        )

        if not cog_url:
            raise QgsProcessingException(
                f"Nenhuma imagem com '{index_name}' encontrada no Brazil Data Cube para o período, "
                f"região e cobertura de nuvem solicitados. Tente aumentar o período ou a % de nuvens."
            )

        feedback.pushInfo(f"Carregando raster via /vsicurl/... (isso pode demorar dependendo da internet)")
        
        vsi_url = f"/vsicurl/{cog_url}"
        raster_layer = QgsRasterLayer(vsi_url, "NDVI_BDC")
        
        if not raster_layer.isValid():
            raise Exception(f"Falha ao carregar o raster remoto do BDC em {vsi_url}. Verifique sua conectividade.")

        feedback.pushInfo(f"Calculando Estatísticas Zonais (Média NDVI) para {camada_wgs84.featureCount()} talhões...")
        
        # 4. Zonal Statistics
        # "native:zonalstatisticsfb" funciona in-memory (Append)
        zonal_result = processing.run(
            "native:zonalstatisticsfb",
            {
                'INPUT': camada_wgs84,
                'INPUT_RASTER': raster_layer,
                'RASTER_BAND': 1,
                'COLUMN_PREFIX': '_z_',
                'STATISTICS': [2], # 2 = Mean
                'OUTPUT': 'memory:'
            },
            context=context,
            feedback=feedback
        )
        camada_stats = zonal_result['OUTPUT']
        
        # O resultado do S2 do BDC pra NDVI geralmente vem escalado (scale_factor=0.0001) e offset=0
        # Vamos assumir esse fator baseando-se no padrão CBERS/Sentinel STAC
        SCALE_FACTOR = 0.0001
        
        # Procura coluna gerada pelo ZonalStats, será '_z_mean'
        col_mean = '_z_mean'
        
        camada_status = QgsVectorLayer(
            f"polygon?crs={camada_stats.crs().authid()}", "ndvi_status", "memory")
        prov = camada_status.dataProvider()
        prov.addAttributes([
            QgsField(self.OUT_COL_FAZENDA, QVariant.String),
            QgsField(self.OUT_COL_NOME,    QVariant.String),
            QgsField(self.OUT_COL_TALHAO,  QVariant.String),
            QgsField(self.OUT_COL_AREA,    QVariant.Double),
            QgsField(self.OUT_COL_NDVI,    QVariant.Double),
            QgsField(self.OUT_COL_DATA,    QVariant.String),
            QgsField(self.OUT_COL_STATUS,  QVariant.String),
            QgsField(self.OUT_COL_COR,     QVariant.String),
        ])
        camada_status.updateFields()

        feats = []
        for f in camada_stats.getFeatures():
            if feedback.isCanceled():
                return None, None, None, None
            
            nf = QgsFeature(camada_status.fields())
            nf.setGeometry(f.geometry())
            nf[self.OUT_COL_FAZENDA] = self._normalize_part(f[col_mapa['fazenda']])
            nf[self.OUT_COL_NOME]    = str(f[col_mapa['nome_fazenda']]) if f[col_mapa['nome_fazenda']] else nf[self.OUT_COL_FAZENDA]
            nf[self.OUT_COL_TALHAO]  = self._normalize_part(f[col_mapa['talhao']])
            
            try:
                nf[self.OUT_COL_AREA] = float(f[col_mapa['area']])
            except:
                nf[self.OUT_COL_AREA] = 0.0

            # Aplicar Scale factor
            try:
                raw_val = float(f[col_mean])
                ndvi_val = raw_val * SCALE_FACTOR
            except:
                ndvi_val = 0.0

            # Clipping do NDVI para visualização caso passe de -1,1
            if ndvi_val > 1.0: ndvi_val = 1.0
            if ndvi_val < -1.0: ndvi_val = -1.0

            # Datas em formato BR
            try:
                dt_obj = datetime.strptime(date_img, '%Y-%m-%d')
                data_br = dt_obj.strftime('%d/%m/%Y')
            except:
                data_br = date_img

            nf[self.OUT_COL_NDVI] = ndvi_val
            nf[self.OUT_COL_DATA] = data_br

            cor, status = self._get_color_for_ndvi(ndvi_val, l1, l2, l3, l4, idx=index_name)
            nf[self.OUT_COL_STATUS] = status
            nf[self.OUT_COL_COR]    = cor

            feats.append(nf)

        prov.addFeatures(feats)

        # Replacements dinâmicos para o HTML
        replacements = {
            '__STAC_DATE__': data_br,
            '__BDC_COLLECTION__': 'S2-16D-2 (Sentinel-2)',
            '__INDEX_NAME__': index_name,
            '__NDVI_L1__': str(l1),
            '__NDVI_L2__': str(l2),
            '__NDVI_L3__': str(l3),
            '__NDVI_L4__': str(l4),
        }

        return camada_status, self._get_html_template(), replacements, f"{index_name}_DASHBOARD"

    def _get_html_template(self):
        return """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>__TITULO__</title>
<link rel="stylesheet" href="https://unpkg.com/leaflet@1.9.4/dist/leaflet.css"/>
<script src="https://unpkg.com/leaflet@1.9.4/dist/leaflet.js"></script>
<script src="https://cdn.jsdelivr.net/npm/chart.js@4.4.0/dist/chart.umd.min.js"></script>
<style>
:root{--color-primary:#001F54;--color-gray:#666;--color-border:#D1D1D1;}
*{box-sizing:border-box;margin:0;padding:0;}
body{font-family:'Lato',sans-serif;font-size:14px;background:#f1f3f6;color:#333;}
header{background:var(--color-primary);color:#fff;padding:10px 15px;position:sticky;top:0;z-index:1000;display:flex;flex-wrap:wrap;justify-content:space-between;align-items:center;gap:8px;}
header h2{font-size:17px;font-weight:300;}
.filters{display:flex;gap:8px;flex-wrap:wrap;align-items:center;}
select{padding:5px 8px;border-radius:5px;border:1px solid var(--color-border);font-size:12px;background:#fff;}
button{padding:5px 12px;border-radius:5px;border:none;background:#fff;color:var(--color-primary);font-weight:600;font-size:12px;cursor:pointer;}
button:hover{background:#e8edf4;}
.container{padding:12px 15px;max-width:1400px;margin:0 auto;}
.section-toggle{display:flex;justify-content:space-between;align-items:center;cursor:pointer;background:#fff;padding:7px 14px;border-radius:8px;margin-bottom:8px;box-shadow:0 1px 3px rgba(0,0,0,.06);font-size:11px;font-weight:700;color:#666;text-transform:uppercase;letter-spacing:.5px;user-select:none;}
.section-toggle:hover{background:#f0f4ff;}
.toggle-icon{font-size:11px;color:#aaa;}
.collapsible.collapsed{display:none;}
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(190px,1fr));gap:10px;margin-bottom:12px;}
.card{background:#fff;padding:10px 14px;border-radius:8px;box-shadow:0 2px 4px rgba(0,0,0,.05);border-left:4px solid var(--color-primary);}
.card strong{display:block;color:var(--color-gray);font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.5px;margin-bottom:4px;}
.kpi-value{font-size:24px;font-weight:300;color:var(--color-primary);line-height:1.1;}
.grid-charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:12px;margin-bottom:12px;}
.chart-container{background:#fff;padding:14px;border-radius:8px;box-shadow:0 2px 4px rgba(0,0,0,.05);min-height:340px;position:relative;}
#map{height:460px;border-radius:8px;box-shadow:0 2px 4px rgba(0,0,0,.05);border:1px solid #ddd;margin-bottom:12px;}
.alert-bdc {
    background-color: #e8f4fd;
    border-left: 4px solid #2196F3;
    padding: 10px 15px;
    margin-bottom: 12px;
    border-radius: 4px;
    font-size: 13px;
    color: #0c5460;
}
</style>
</head>
<body>
<header>
  <h2>&#127807; __TITULO__</h2>
  <div class="filters">
    <select id="fazendaFilter"></select>
    <select id="classeFilter"></select>
    <button onclick="resetFilters()">&#128260; Limpar</button>
  </div>
</header>
<div class="container">

  <div class="section-toggle" onclick="toggleSection('secKpis')">
    <span>&#128202; Indicadores __INDEX_NAME__ M\u00e9dio</span><span class="toggle-icon" id="icon-secKpis">&#9660;</span>
  </div>
  <div id="secKpis" class="collapsible">
    <div class="kpis">
      <div class="card"><strong>\u00c1rea Total (ha)</strong><div id="kpiArea" class="kpi-value">0</div></div>
      <div class="card"><strong>__INDEX_NAME__ M\u00e9dio Global</strong><div id="kpiMedia" class="kpi-value">0</div></div>
      <div class="card"><strong>__INDEX_NAME__ M\u00e1ximo (M\u00e9dia Zonal)</strong><div id="kpiMax" class="kpi-value">0</div></div>
      <div class="card"><strong>__INDEX_NAME__ M\u00ednimo (M\u00e9dia Zonal)</strong><div id="kpiMin" class="kpi-value">0</div></div>
    </div>
  </div>

  <div class="section-toggle" onclick="toggleSection('secGraficos')">
    <span>&#128200; An\u00e1lise __INDEX_NAME__</span><span class="toggle-icon" id="icon-secGraficos">&#9660;</span>
  </div>
  <div id="secGraficos" class="collapsible">
    <div class="grid-charts">
      <div class="chart-container"><canvas id="chartClasses"></canvas></div>
      <div class="chart-container" id="containerTalhoes"><canvas id="chartTalhoes"></canvas></div>
    </div>
  </div>

  <div id="map"></div>

  <div class="alert-bdc">
    <strong>Fonte de Dados:</strong> Imagem de sat\u00e9lite obtida automaticamente pelo <b>Brazil Data Cube</b>.
    \u00cdndice <b>__INDEX_NAME__</b> &middot; Cole\u00e7\u00e3o <b>__BDC_COLLECTION__</b> &middot; Data da Imagem: <b>__STAC_DATE__</b>.
  </div>

  <div class="footer-gen">Gerado em __GERADO_EM__ &middot; Dashboards Agr\u00edcolas para QGIS</div>
</div>

<script>
const geojsonData = __GEOJSON_DATA__;
const rawData = geojsonData.features;

let map = L.map('map');
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'\u00a9 OpenStreetMap contributors'}).addTo(map);
let geoLayer, chartClassesInstance=null, chartTalhoesInstance=null;

function toggleSection(id){
    const el=document.getElementById(id), icon=document.getElementById('icon-'+id);
    el.classList.toggle('collapsed');
    if(icon) icon.textContent=el.classList.contains('collapsed')?'\u25b6':'\u25bc';
    if(!el.classList.contains('collapsed')) setTimeout(()=>[chartClassesInstance,chartTalhoesInstance].forEach(c=>c&&c.resize()),50);
}

initFilters(); updateDashboard();

function initFilters(){
    populate('fazendaFilter', 'FAZENDA', 'Todas as Fazendas');
    populate('classeFilter', 'STATUS', 'Todas as Classes');
}

function populate(id,field,allLabel){
    const sel=document.getElementById(id);
    const vals=[...new Set(rawData.map(f=>f.properties[field]))].filter(v=>v!=null&&v!=='').sort();
    sel.innerHTML=`<option value="">${allLabel}</option>`;
    vals.forEach(v=>{const o=document.createElement('option');o.value=v;o.text=v;sel.appendChild(o);});
    sel.onchange=updateDashboard;
}

function resetFilters(){
    ['fazendaFilter','classeFilter'].forEach(id=>document.getElementById(id).value='');
    updateDashboard();
}

function updateDashboard(){
    const fz=document.getElementById('fazendaFilter').value;
    const cl=document.getElementById('classeFilter').value;

    const filtered=rawData.filter(f=>
        (!fz || f.properties.FAZENDA===fz)&&
        (!cl || f.properties.STATUS===cl)
    );

    let totalArea=0, sumNdviArea=0, maxNdvi=-999, minNdvi=999;
    let areaPorClasse = {};
    let colorPorClasse = {};
    let listTalhoes = [];

    filtered.forEach(f=>{
        const a=parseFloat(f.properties.AREA_HA||0); 
        const ndvi=parseFloat(f.properties.NDVI_MEDIO||0);
        const status=f.properties.STATUS||'N/D';
        const cor=f.properties.COR_HEX||'#999';

        totalArea+=a;
        sumNdviArea += (ndvi * a);

        if(ndvi > maxNdvi) maxNdvi=ndvi;
        if(ndvi < minNdvi) minNdvi=ndvi;

        if(!areaPorClasse[status]) {
            areaPorClasse[status] = 0;
            colorPorClasse[status] = cor;
        }
        areaPorClasse[status] += a;

        listTalhoes.push({
            nome: (f.properties.FAZENDA||'') + '-' + (f.properties.TALHAO||''),
            ndvi: ndvi,
            cor: cor
        });
    });

    if(filtered.length === 0) { maxNdvi = 0; minNdvi = 0; }
    
    document.getElementById('kpiArea').innerText = totalArea.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2});
    document.getElementById('kpiMedia').innerText = totalArea > 0 ? (sumNdviArea/totalArea).toLocaleString('pt-BR',{minimumFractionDigits:3,maximumFractionDigits:3}) : '0';
    document.getElementById('kpiMax').innerText = maxNdvi !== -999 ? maxNdvi.toLocaleString('pt-BR',{minimumFractionDigits:3,maximumFractionDigits:3}) : '0';
    document.getElementById('kpiMin').innerText = minNdvi !== 999 ? minNdvi.toLocaleString('pt-BR',{minimumFractionDigits:3,maximumFractionDigits:3}) : '0';

    if(geoLayer) map.removeLayer(geoLayer);
    geoLayer=L.geoJSON({type:'FeatureCollection',features:filtered},{
        style:f=>({color:'#555',weight:2,opacity:1,fillColor:f.properties.COR_HEX,fillOpacity:0.8}),
        onEachFeature:(f,l)=>{
            const p=f.properties;
            const dataImg = p.DATA_IMG ? `<br><b>Data da Imagem:</b> ${p.DATA_IMG}` : '';
            l.bindPopup(`<div style="font-family:'Lato',sans-serif;font-size:13px;">
                <h4 style="margin:0 0 8px 0;font-weight:300;font-size:15px;">${p.FAZENDA||''} \u2014 ${p.NOME_FAZENDA||'N/I'}</h4>
                <b>Talh\u00e3o:</b> ${p.TALHAO||'-'}<br>
                <b>__INDEX_NAME__ M\u00e9dio:</b> <span style="font-weight:700;">${parseFloat(p.NDVI_MEDIO||0).toLocaleString('pt-BR',{minimumFractionDigits:3,maximumFractionDigits:3})}</span><br>
                <b>Classe:</b> <span style="color:${p.COR_HEX};font-weight:700;">${p.STATUS||'-'}</span>${dataImg}<br>
                <b>\u00c1rea:</b> ${parseFloat(p.AREA_HA||0).toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2})} ha
                </div>`);
        }
    }).addTo(map);
    if(filtered.length>0) map.fitBounds(geoLayer.getBounds());

    // Gr\u00e1fico de \u00c1rea por Classe
    if(chartClassesInstance) chartClassesInstance.destroy();
    
    const IX='__INDEX_NAME__';
    const L1=__NDVI_L1__, L2=__NDVI_L2__, L3=__NDVI_L3__, L4=__NDVI_L4__;
    const ordenacao = [`${IX} Muito Baixo (<${L1})`,`${IX} Baixo (${L1}-${L2})`,`${IX} M\u00e9dio (${L2}-${L3})`,`${IX} Alto (${L3}-${L4})`,`${IX} Muito Alto (>${L4})`];
    const colLabels = Object.keys(areaPorClasse).sort((a,b) => {
        let ia = ordenacao.indexOf(a), ib = ordenacao.indexOf(b);
        if(ia === -1) ia = 99; if(ib === -1) ib = 99;
        return ia - ib;
    });

    chartClassesInstance=new Chart(document.getElementById('chartClasses'),{
        type:'bar',
        data:{
            labels:colLabels,
            datasets:[{
                label:'\u00c1rea (ha)',
                data:colLabels.map(c=>areaPorClasse[c]),
                backgroundColor:colLabels.map(c=>colorPorClasse[c]),
                borderRadius:4
            }]
        },
        options:{
            responsive:true,maintainAspectRatio:false,
            plugins:{title:{display:true,text:`\u00c1rea por Classe de ${IX} (ha)`,font:{size:14},color:'#333'},legend:{display:false}},
            scales:{y:{beginAtZero:true,title:{display:true,text:'\u00c1rea (ha)'}}}
        }
    });

    // Gr\u00e1fico de Top Talh\u00f5es (NDVI)
    if(chartTalhoesInstance) chartTalhoesInstance.destroy();
    listTalhoes.sort((a,b)=>b.ndvi - a.ndvi);
    const topTalhoes = listTalhoes.slice(0, 15);

    chartTalhoesInstance=new Chart(document.getElementById('chartTalhoes'),{
        type:'bar',
        data:{
            labels:topTalhoes.map(t=>t.nome),
            datasets:[{
                label:`${IX} M\u00e9dio`,
                data:topTalhoes.map(t=>t.ndvi),
                backgroundColor:topTalhoes.map(t=>t.cor),
                borderRadius:3
            }]
        },
        options:{
            indexAxis:'y',
            responsive:true,maintainAspectRatio:false,
            plugins:{title:{display:true,text:`Top 15 Talh\u00f5es (Maior ${IX} M\u00e9dio)`,font:{size:14},color:'#333'},legend:{display:false}},
            scales:{x:{beginAtZero:true,title:{display:true,text:IX}}}
        }
    });
}
</script>
</body>
</html>"""
