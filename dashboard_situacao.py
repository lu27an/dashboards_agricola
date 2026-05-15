# -*- coding: utf-8 -*-
"""
Dashboard: Situação dos Talhões
Acompanha a situação cultural de cada talhão (ex: Cana Planta, 1º Corte,
Reforma, Bicada, Plantio, Colheita...) com paleta automática de cores,
gráficos de área por situação (horizontal) e estágios, filtros dinâmicos e KPIs.

Segue exatamente o mesmo padrão arquitetural dos outros dashboards:
  - REQUIRES_TABLE = True
  - Herda pipeline completo de DashboardBase
"""

import json
from qgis.PyQt.QtCore import QVariant
from qgis.core import (
    QgsProcessingParameterField,
    QgsField,
    QgsVectorLayer,
    QgsFeature,
)
from .dashboard_base import DashboardBase


class DashboardSituacao(DashboardBase):
    """Dashboard de Situação dos Talhões — acompanha CP, 1C, 2C, Reforma, Plantio etc."""

    REQUIRES_TABLE   = True
    FIELD_SITUACAO   = 'FIELD_SITUACAO'
    FIELD_ESTAGIO    = 'FIELD_ESTAGIO'
    FIELD_OBSERVACAO = 'FIELD_OBSERVACAO'
    
    OUT_COL_SITUACAO = 'SITUACAO'
    OUT_COL_ESTAGIO  = 'ESTAGIO'
    OUT_COL_OBS      = 'OBSERVACAO'

    PALETA_SITUACAO = [
        '#1565C0','#2E7D32','#E65100','#6A1B9A','#00838F',
        '#AD1457','#558B2F','#4527A0','#00695C','#BF360C',
        '#283593','#F57F17','#37474F','#880E4F','#1B5E20',
        '#4A148C','#006064','#D84315','#0D47A1','#33691E',
    ]
    COR_PADRAO = '#9E9E9E'

    def name(self):
        return 'dashboardsituacao'

    def displayName(self):
        return '\U0001f4cb  Dashboard: Situação dos Talhões'

    def createInstance(self):
        return DashboardSituacao()

    def shortHelpString(self):
        return "Gera um dashboard HTML interativo focado na Situação (ex: Cana Planta, Colheita) e no Estágio Fenológico."

    def initAlgorithm_especifico(self, config):
        self.addParameter(QgsProcessingParameterField(
            self.FIELD_SITUACAO,
            'Campo: Situação (ex: Cana Planta, Reforma)',
            parentLayerParameterName=self.INPUT_TABLE,
            type=QgsProcessingParameterField.Any
        ))
        self.addParameter(QgsProcessingParameterField(
            self.FIELD_ESTAGIO,
            'Campo: Estágio Fenológico (Opcional)',
            parentLayerParameterName=self.INPUT_TABLE,
            type=QgsProcessingParameterField.Any,
            optional=True
        ))
        self.addParameter(QgsProcessingParameterField(
            self.FIELD_OBSERVACAO,
            'Campo: Observações (Opcional)',
            parentLayerParameterName=self.INPUT_TABLE,
            type=QgsProcessingParameterField.Any,
            optional=True
        ))

    def _build_lookup_table(self, parameters, context, feedback,
                             table_layer, field_fazenda, field_talhao):
        lookup = {}
        for feat in table_layer.getFeatures():
            if feedback.isCanceled():
                return None
            chave = self._build_key(feat[field_fazenda], feat[field_talhao])
            if chave:
                lookup[chave] = QgsFeature(feat)
        if not lookup:
            raise Exception("Nenhuma linha com chave fazenda+talhão válida na planilha.")
        feedback.pushInfo(f"{len(lookup)} talhão(ões) lidos da planilha.")
        return lookup

    def _required_extra_fields(self, parameters, context):
        fld_sit = self.parameterAsString(parameters, self.FIELD_SITUACAO, context)
        result = {
            f"Situação ('{fld_sit}')": fld_sit,
        }
        return result

    def _build_status_layer(self, parameters, context, feedback, camada_wgs84, col_mapa):
        fld_sit = self.parameterAsString(parameters, self.FIELD_SITUACAO, context)
        fld_est = self.parameterAsString(parameters, self.FIELD_ESTAGIO, context)
        fld_obs = self.parameterAsString(parameters, self.FIELD_OBSERVACAO, context)

        # Coletar situações únicas para paleta de cores
        situacoes_unicas = set()
        for feat in camada_wgs84.getFeatures():
            sit = feat.attribute(fld_sit)
            if sit is not None and str(sit).strip():
                situacoes_unicas.add(str(sit).strip())

        cores_map = {}
        for i, sit in enumerate(sorted(list(situacoes_unicas))):
            cores_map[sit] = self.PALETA_SITUACAO[i % len(self.PALETA_SITUACAO)]

        camada_status = QgsVectorLayer(
            f"polygon?crs={camada_wgs84.crs().authid()}", "situacao_status", "memory")
        prov = camada_status.dataProvider()
        prov.addAttributes([
            QgsField(self.OUT_COL_FAZENDA,  QVariant.String),
            QgsField(self.OUT_COL_NOME,     QVariant.String),
            QgsField(self.OUT_COL_TALHAO,   QVariant.String),
            QgsField(self.OUT_COL_AREA,     QVariant.Double),
            QgsField(self.OUT_COL_SITUACAO, QVariant.String),
            QgsField(self.OUT_COL_ESTAGIO,  QVariant.String),
            QgsField(self.OUT_COL_OBS,      QVariant.String),
            QgsField(self.OUT_COL_STATUS,   QVariant.String),
            QgsField(self.OUT_COL_COR,      QVariant.String),
        ])
        camada_status.updateFields()

        feats = []
        for f in camada_wgs84.getFeatures():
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

            sit_val = str(f.attribute(fld_sit) or '').strip() if fld_sit else ''
            est_val = str(f.attribute(fld_est) or '').strip() if fld_est else ''
            obs_val = str(f.attribute(fld_obs) or '').strip() if fld_obs else ''

            nf[self.OUT_COL_SITUACAO] = sit_val
            nf[self.OUT_COL_ESTAGIO]  = est_val
            nf[self.OUT_COL_OBS]      = obs_val
            nf[self.OUT_COL_STATUS]   = sit_val or 'Não Informado'
            nf[self.OUT_COL_COR]      = cores_map.get(sit_val, self.COR_PADRAO)
            feats.append(nf)

        prov.addFeatures(feats)

        replacements = {
            '__CORES_SITUACAO_JS__': json.dumps(cores_map),
            '__COR_PADRAO_JS__': f"'{self.COR_PADRAO}'"
        }
        return camada_status, self._get_html_template(), replacements, "SITUACAO_TALHOES"

    def _get_html_template(self):
        return self.HTML_TEMPLATE

    HTML_TEMPLATE = """<!DOCTYPE html>
<html lang="pt-BR">
<head>
<meta charset="UTF-8">
<meta name="viewport" content="width=device-width,initial-scale=1.0">
<title>Dashboard de Situação dos Talhões</title>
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
.kpi-unit{font-size:11px;color:#999;}
.grid-charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:12px;margin-bottom:12px;}
.chart-container{background:#fff;padding:14px;border-radius:8px;box-shadow:0 2px 4px rgba(0,0,0,.05);min-height:340px;position:relative;}
#map{height:460px;border-radius:8px;box-shadow:0 2px 4px rgba(0,0,0,.05);border:1px solid #ddd;margin-bottom:12px;}
.footer-gen{font-size:11px;color:#999;text-align:center;margin-top:15px;padding-bottom:15px;}
</style>
</head>
<body>
<header>
  <h2>🌿 Dashboard de Situação dos Talhões</h2>
  <div class="filters">
    <select id="fazendaFilter"></select>
    <select id="situacaoFilter"></select>
    <select id="estagioFilter"></select>
    <button onclick="resetFilters()">🔄 Limpar</button>
  </div>
</header>
<div class="container">

  <div class="section-toggle" onclick="toggleSection('secKpis')">
    <span>📊 Indicadores</span><span class="toggle-icon" id="icon-secKpis">▼</span>
  </div>
  <div id="secKpis" class="collapsible">
    <div class="kpis">
      <div class="card">
        <strong>Área Total (ha)</strong>
        <div id="kpiAreaTotal" class="kpi-value">—</div><div class="kpi-unit">hectares</div>
      </div>
      <div class="card">
        <strong>Talhões Filtrados</strong>
        <div id="kpiTalhao" class="kpi-value">—</div><div class="kpi-unit">talhões</div>
      </div>
      <div class="card">
        <strong>Situações Distintas</strong>
        <div id="kpiSituacoes" class="kpi-value">—</div><div class="kpi-unit">tipos</div>
      </div>
      <div class="card">
        <strong>Maior Situação</strong>
        <div id="kpiMaiorSit" class="kpi-value" style="font-size:16px;">—</div>
        <div id="kpiMaiorSitArea" class="kpi-unit">—</div>
      </div>
    </div>
  </div>

  <div class="section-toggle" onclick="toggleSection('secGraficos')">
    <span>📈 Gráficos de Situação e Estágio</span><span class="toggle-icon" id="icon-secGraficos">▼</span>
  </div>
  <div id="secGraficos" class="collapsible">
    <div class="grid-charts">
      <!-- Gráfico Horizontal: Área por Situação -->
      <div class="chart-container"><canvas id="chartSituacao"></canvas></div>
      <!-- Gráfico: Estágios por Situação -->
      <div class="chart-container"><canvas id="chartEstagiosSit"></canvas></div>
    </div>
  </div>

  <div id="map"></div>
  <div class="footer-gen">Gerado automaticamente · Dashboards Agrícolas para QGIS</div>
</div>
<script>
// INJEÇÃO DINÂMICA PELO QGIS
const geojsonData    = __GEOJSON_DATA__;
const rawData        = geojsonData.features;
const CORES_SITUACAO = __CORES_SITUACAO_JS__;
const COR_PADRAO     = __COR_PADRAO_JS__;
const CORES_ESTAGIOS = ['#1f77b4', '#ff7f0e', '#2ca02c', '#d62728', '#9467bd', '#8c564b', '#e377c2', '#7f7f7f', '#bcbd22', '#17becf'];

function corDaSit(s){ return CORES_SITUACAO[s] || COR_PADRAO; }

let map = L.map('map');
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'© OpenStreetMap contributors'}).addTo(map);
let geoLayer, chartSitInstance=null, chartEstagiosSitInstance=null;

function toggleSection(id){
    const el=document.getElementById(id), icon=document.getElementById('icon-'+id);
    el.classList.toggle('collapsed');
    if(icon) icon.textContent=el.classList.contains('collapsed')?'▶':'▼';
    if(!el.classList.contains('collapsed')) {
        setTimeout(()=>{
            if(chartSitInstance) chartSitInstance.resize();
            if(chartEstagiosSitInstance) chartEstagiosSitInstance.resize();
        },50);
    }
}

initFilters(); updateDashboard();

function initFilters(){
    populate('fazendaFilter', 'FAZENDA',  'Todas as Fazendas');
    populate('situacaoFilter','SITUACAO', 'Todas as Situações');
    populate('estagioFilter', 'ESTAGIO',  'Todos os Estágios');
}
function populate(id,field,allLabel){
    const sel=document.getElementById(id);
    const vals=[...new Set(rawData.map(f=>f.properties[field]))].filter(v=>v!=null&&v!=='').sort();
    if(!vals.length){sel.style.display='none';return;}
    sel.innerHTML=`<option value="">${allLabel}</option>`;
    vals.forEach(v=>{const o=document.createElement('option');o.value=v;o.text=v;sel.appendChild(o);});
    sel.onchange=updateDashboard;
}
function resetFilters(){
    ['fazendaFilter','situacaoFilter','estagioFilter'].forEach(id=>{
        const el=document.getElementById(id); if(el) el.value='';
    });
    updateDashboard();
}
function getFiltered(){
    const fz=document.getElementById('fazendaFilter')?.value||'';
    const si=document.getElementById('situacaoFilter')?.value||'';
    const es=document.getElementById('estagioFilter')?.value||'';
    return rawData.filter(f=>
        (!fz||f.properties.FAZENDA===fz)&&
        (!si||f.properties.SITUACAO===si)&&
        (!es||f.properties.ESTAGIO===es)
    );
}

function updateDashboard(){
    const filtered=getFiltered();
    let total=0, porSit={}, porSitEst={};
    let allEstagios = new Set();
    
    filtered.forEach(f=>{
        const a=parseFloat(f.properties.AREA_HA||0);
        const s=f.properties.SITUACAO||'Não Informado';
        const e=f.properties.ESTAGIO||'Não Informado';
        
        total+=a; 
        
        porSit[s]=(porSit[s]||0)+a; 
        
        if (e !== 'Não Informado' && e !== '') allEstagios.add(e);
        if(!porSitEst[s]) porSitEst[s] = {};
        porSitEst[s][e] = (porSitEst[s][e] || 0) + a;
    });
    
    document.getElementById('kpiAreaTotal').innerText = total.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2});
    document.getElementById('kpiTalhao').innerText    = filtered.length;
    const sits=Object.keys(porSit).filter(s => s !== 'Não Informado');
    document.getElementById('kpiSituacoes').innerText = sits.length;
    
    if(sits.length){
        const m=sits.reduce((a,b)=>porSit[a]>porSit[b]?a:b);
        document.getElementById('kpiMaiorSit').innerText     = m;
        document.getElementById('kpiMaiorSitArea').innerText = porSit[m].toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2})+' ha';
    } else {
        document.getElementById('kpiMaiorSit').innerText='—';
        document.getElementById('kpiMaiorSitArea').innerText='—';
    }
    
    if(geoLayer) map.removeLayer(geoLayer);
    geoLayer=L.geoJSON({type:'FeatureCollection',features:filtered},{
        style:f=>({color:'#555',weight:2,opacity:1,fillColor:corDaSit(f.properties.SITUACAO),fillOpacity:0.8}),
        onEachFeature:(f,l)=>{
            const p=f.properties;
            const obs=p.OBSERVACAO?`<br><b>Observação:</b> ${p.OBSERVACAO}`:'';
            const est=p.ESTAGIO?`<br><b>Estágio:</b> ${p.ESTAGIO}`:'';
            l.bindPopup(`<div style="font-family:'Lato',sans-serif;font-size:13px;min-width:180px;">
                <h4 style="margin:0 0 8px 0;font-weight:300;font-size:15px;">${p.FAZENDA||''} — ${p.NOME_FAZENDA||'N/I'}</h4>
                <b>Talhão:</b> ${p.TALHAO||'-'}<br>
                <b>Situação:</b> <span style="color:${corDaSit(p.SITUACAO)};font-weight:700;">${p.SITUACAO||'-'}</span>
                ${est}${obs}<br>
                <b>Área:</b> ${parseFloat(p.AREA_HA||0).toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2})} ha
                </div>`);
        }
    }).addTo(map);
    if(filtered.length>0) map.fitBounds(geoLayer.getBounds());

    if(chartSitInstance) chartSitInstance.destroy();
    const sitLabels = Object.keys(porSit).sort((a,b) => porSit[b] - porSit[a]); 
    
    chartSitInstance = new Chart(document.getElementById('chartSituacao'), {
        type: 'bar',
        data: {
            labels: sitLabels,
            datasets: [{
                data: sitLabels.map(s => porSit[s]),
                backgroundColor: sitLabels.map(s => corDaSit(s)),
                borderRadius: 4
            }]
        },
        options: {
            indexAxis: 'y',
            responsive: true, maintainAspectRatio: false,
            plugins: {
                title: { display: true, text: 'Área por Situação (ha)', font: { size: 14 }, color: '#333' },
                legend: { display: false },
                tooltip: { callbacks: { label: ctx => `Área: ${ctx.raw.toLocaleString('pt-BR', { maximumFractionDigits: 2 })} ha` } }
            },
            scales: {
                x: { beginAtZero: true, title: { display: true, text: 'Área (ha)' } },
                y: { ticks: { autoSkip: false, font: {size: 11} } }
            }
        }
    });

    if(chartEstagiosSitInstance) chartEstagiosSitInstance.destroy();
    const estagiosArray = Array.from(allEstagios).sort();
    
    chartEstagiosSitInstance = new Chart(document.getElementById('chartEstagiosSit'), {
        type: 'bar',
        data: {
            labels: sitLabels,
            datasets: estagiosArray.map((est, index) => ({
                label: est,
                data: sitLabels.map(sit => (porSitEst[sit] || {})[est] || 0),
                backgroundColor: CORES_ESTAGIOS[index % CORES_ESTAGIOS.length]
            }))
        },
        options: {
            responsive: true, maintainAspectRatio: false,
            plugins: {
                title: { display: true, text: 'Estágios presentes por Situação (ha)', font: { size: 14 }, color: '#333' },
                legend: { position: 'bottom', labels: { font: { size: 11 }, boxWidth: 12 } },
                tooltip: { callbacks: { label: ctx => `${ctx.dataset.label}: ${ctx.raw.toLocaleString('pt-BR', { maximumFractionDigits: 2 })} ha` } }
            },
            scales: {
                x: { stacked: true, ticks: { font: {size: 11} } },
                y: { stacked: true, beginAtZero: true, title: { display: true, text: 'Área (ha)' } }
            }
        }
    });
}
</script>
</body>
</html>
"""


