# -*- coding: utf-8 -*-
"""Dashboard: Restituição de Linhas de Plantio — une polígonos com planilha de atributos."""

from qgis.PyQt.QtCore import QVariant
from qgis.core import (
    QgsProcessingParameterField, QgsProcessingParameterString,
    QgsField, QgsVectorLayer, QgsFeature,
)
from .dashboard_base import DashboardBase


class DashboardRestituicao(DashboardBase):

    REQUIRES_TABLE         = True
    FIELD_ESTAGIO          = 'FIELD_ESTAGIO'
    FIELD_RESTITUICAO      = 'FIELD_RESTITUICAO'
    CODIGO_COM_RESTITUICAO = 'CODIGO_COM_RESTITUICAO'
    CODIGO_SEM_RESTITUICAO = 'CODIGO_SEM_RESTITUICAO'
    OUT_COL_ESTAGIO     = 'ESTAGIO'
    OUT_COL_RESTITUICAO = 'RESTITUICAO'
    COR_COM       = '#2E8B57'
    COR_SEM       = '#FF8C00'
    COR_NAO_CLASS = '#A9A9A9'

    def initAlgorithm_especifico(self, config):
        self.addParameter(QgsProcessingParameterField(
            self.FIELD_ESTAGIO,
            'Campo: Estágio Fenológico — ex: CP, 1C, 2C... (na Planilha)',
            parentLayerParameterName=self.INPUT_TABLE, type=QgsProcessingParameterField.Any
        ))
        self.addParameter(QgsProcessingParameterField(
            self.FIELD_RESTITUICAO,
            'Campo: Status de Restituição — contém os códigos abaixo (na Planilha)',
            parentLayerParameterName=self.INPUT_TABLE, type=QgsProcessingParameterField.Any
        ))
        self.addParameter(QgsProcessingParameterString(
            self.CODIGO_COM_RESTITUICAO,
            'Código: Com Restituição — valor exato no campo acima', defaultValue='2LIN'
        ))
        self.addParameter(QgsProcessingParameterString(
            self.CODIGO_SEM_RESTITUICAO,
            'Código: Sem Restituição — valor exato no campo acima', defaultValue='ADEF'
        ))

    def _build_lookup_table(self, parameters, context, feedback,
                             table_layer, field_fazenda, field_talhao):
        lookup = {}
        for feat in table_layer.getFeatures():
            if feedback.isCanceled(): return None
            chave = self._build_key(feat[field_fazenda], feat[field_talhao])
            if chave: lookup[chave] = QgsFeature(feat)
        if not lookup:
            raise Exception("Nenhuma linha com chave fazenda+talhão válida na planilha.")
        feedback.pushInfo(f"{len(lookup)} talhão(ões) lidos da planilha.")
        return lookup

    def _required_extra_fields(self, parameters, context):
        return {
            f"Estágio ('{self.parameterAsString(parameters, self.FIELD_ESTAGIO, context)}')":
                self.parameterAsString(parameters, self.FIELD_ESTAGIO, context),
            f"Restituição ('{self.parameterAsString(parameters, self.FIELD_RESTITUICAO, context)}')":
                self.parameterAsString(parameters, self.FIELD_RESTITUICAO, context),
        }

    def _build_status_layer(self, parameters, context, feedback, camada_wgs84, col_mapa):
        field_est  = self.parameterAsString(parameters, self.FIELD_ESTAGIO, context)
        field_rest = self.parameterAsString(parameters, self.FIELD_RESTITUICAO, context)
        cod_com    = self.parameterAsString(parameters, self.CODIGO_COM_RESTITUICAO, context).strip()
        cod_sem    = self.parameterAsString(parameters, self.CODIGO_SEM_RESTITUICAO, context).strip()
        LABEL_COM       = 'Com Restituição'
        LABEL_SEM       = 'Sem Restituição'
        LABEL_NAO_CLASS = 'Não Classificado'

        camada_status = QgsVectorLayer(
            f"polygon?crs={camada_wgs84.crs().authid()}", "restituicao_status", "memory")
        prov = camada_status.dataProvider()
        prov.addAttributes([
            QgsField(self.OUT_COL_FAZENDA,     QVariant.String),
            QgsField(self.OUT_COL_NOME,        QVariant.String),
            QgsField(self.OUT_COL_TALHAO,      QVariant.String),
            QgsField(self.OUT_COL_AREA,        QVariant.Double),
            QgsField(self.OUT_COL_ESTAGIO,     QVariant.String),
            QgsField(self.OUT_COL_RESTITUICAO, QVariant.String),
            QgsField(self.OUT_COL_STATUS,      QVariant.String),
            QgsField(self.OUT_COL_COR,         QVariant.String),
        ])
        camada_status.updateFields()

        feats = []
        n_nao = 0
        for f in camada_wgs84.getFeatures():
            if feedback.isCanceled(): return None, None, None, None
            nf = QgsFeature(camada_status.fields())
            nf.setGeometry(f.geometry())
            nf[self.OUT_COL_FAZENDA] = self._normalize_part(f[col_mapa['fazenda']])
            nf[self.OUT_COL_NOME]    = str(f[col_mapa['nome_fazenda']]) if f[col_mapa['nome_fazenda']] else nf[self.OUT_COL_FAZENDA]
            nf[self.OUT_COL_TALHAO]  = self._normalize_part(f[col_mapa['talhao']])
            try:    nf[self.OUT_COL_AREA] = float(f[col_mapa['area']])
            except: nf[self.OUT_COL_AREA] = 0.0
            estagio   = str(f[field_est]  or '').strip()
            cod_valor = str(f[field_rest] or '').strip()
            nf[self.OUT_COL_ESTAGIO]     = estagio
            nf[self.OUT_COL_RESTITUICAO] = cod_valor
            if cod_valor == cod_com:
                status, cor = LABEL_COM, self.COR_COM
            elif cod_valor == cod_sem:
                status, cor = LABEL_SEM, self.COR_SEM
            else:
                status, cor = LABEL_NAO_CLASS, self.COR_NAO_CLASS
                n_nao += 1
            nf[self.OUT_COL_STATUS] = status
            nf[self.OUT_COL_COR]    = cor
            feats.append(nf)

        prov.addFeatures(feats)
        if n_nao > 0:
            feedback.pushWarning(
                f"{n_nao} talhão(ões) com código fora de '{cod_com}'/'{cod_sem}' — "
                f"classificados como '{LABEL_NAO_CLASS}'.")

        replacements = {
            '__CAMPO_RESTITUICAO__': self.OUT_COL_RESTITUICAO,
            '__CODIGO_COM__':        f"'{cod_com}'",
            '__CODIGO_SEM__':        f"'{cod_sem}'",
            '__COR_COM__':           f"'{self.COR_COM}'",
            '__COR_SEM__':           f"'{self.COR_SEM}'",
            '__COR_NAO_CLASS__':     f"'{self.COR_NAO_CLASS}'",
        }
        return camada_status, self._get_html_template(), replacements, "RESTITUICAO_LINHAS"

    def name(self):           return 'dashboard_restituicao'
    def displayName(self):    return '\U0001f4d0  Dashboard: Restituição de Linhas'
    def createInstance(self): return DashboardRestituicao()

    def shortHelpString(self):
        return ("<p>Dashboard de <b>Restituição de Linhas</b> com breakdown por estágio "
                "fenológico e categoria 'Não Classificado'.</p>")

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
:root{--color-primary:#001F54;--color-gray:#666;--color-border:#D1D1D1;
      --color-com:__COR_COM__;--color-sem:__COR_SEM__;}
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
.grid-charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:12px;margin-bottom:12px;}
.chart-container{background:#fff;padding:14px;border-radius:8px;box-shadow:0 2px 4px rgba(0,0,0,.05);min-height:300px;position:relative;}
#map{height:420px;border-radius:8px;box-shadow:0 2px 4px rgba(0,0,0,.05);border:1px solid #ddd;margin-bottom:12px;}
</style>
</head>
<body>
<header>
  <h2>&#128208; __TITULO__</h2>
  <div class="filters">
    <select id="fazendaFilter"></select>
    <select id="estagioFilter"></select>
    <select id="restituicaoFilter"></select>
    <button onclick="resetFilters()">&#128260; Limpar</button>
  </div>
</header>
<div class="container">

  <div class="section-toggle" onclick="toggleSection('secKpis')">
    <span>&#128202; Indicadores</span><span class="toggle-icon" id="icon-secKpis">&#9660;</span>
  </div>
  <div id="secKpis" class="collapsible">
    <div class="kpis">
      <div class="card"><strong>\u00c1rea Total (ha)</strong><div id="kpiArea" class="kpi-value">0</div></div>
      <div class="card" style="border-left-color:__COR_COM__"><strong>\u00c1rea Com Restitui\u00e7\u00e3o (ha)</strong><div id="kpiAreaCom" class="kpi-value">0</div></div>
      <div class="card" style="border-left-color:__COR_SEM__"><strong>\u00c1rea Sem Restitui\u00e7\u00e3o (ha)</strong><div id="kpiAreaSem" class="kpi-value">0</div></div>
      <div class="card"><strong>Talh\u00f5es Filtrados</strong><div id="kpiTalhao" class="kpi-value">0</div></div>
    </div>
  </div>

  <div class="section-toggle" onclick="toggleSection('secGraficos')">
    <span>&#128200; Gr\u00e1ficos</span><span class="toggle-icon" id="icon-secGraficos">&#9660;</span>
  </div>
  <div id="secGraficos" class="collapsible">
    <div class="grid-charts">
      <div class="chart-container"><canvas id="chartEstagio"></canvas></div>
      <div class="chart-container"><canvas id="chartRestituicao"></canvas></div>
    </div>
  </div>

  <div id="map"></div>
  <div class="footer-gen">Gerado em __GERADO_EM__ &middot; Dashboards Agr\u00edcolas para QGIS</div>
</div>
<script>
const geojsonData          = __GEOJSON_DATA__;
const rawData              = geojsonData.features;
const CAMPO_REST_JS        = "__CAMPO_RESTITUICAO__";
const COR_COM_JS           = __COR_COM__;
const COR_SEM_JS           = __COR_SEM__;
const COR_NAO_JS           = __COR_NAO_CLASS__;
const CODIGO_COM           = __CODIGO_COM__;
const CODIGO_SEM           = __CODIGO_SEM__;
const LABEL_COM            = 'Com Restitui\u00e7\u00e3o';
const LABEL_SEM            = 'Sem Restitui\u00e7\u00e3o';
const LABEL_NAO            = 'N\u00e3o Classificado';

let map = L.map('map');
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'\u00a9 OpenStreetMap contributors'}).addTo(map);
let geoLayer, chartRestInstance=null, chartEstInstance=null;

function toggleSection(id){
    const el=document.getElementById(id), icon=document.getElementById('icon-'+id);
    el.classList.toggle('collapsed');
    if(icon) icon.textContent=el.classList.contains('collapsed')?'\u25b6':'\u25bc';
    if(!el.classList.contains('collapsed')) setTimeout(()=>[chartRestInstance,chartEstInstance].forEach(c=>c&&c.resize()),50);
}
initFilters(); updateDashboard();
function initFilters(){
    populate('fazendaFilter',    'FAZENDA', 'Todas as Fazendas');
    populate('estagioFilter',    'ESTAGIO', 'Todos os Est\u00e1gios');
    populate('restituicaoFilter','STATUS',  'Todos os Status');
}
function populate(id,field,allLabel){
    const sel=document.getElementById(id);
    const vals=[...new Set(rawData.map(f=>f.properties[field]))].filter(v=>v!=null&&v!=='').sort();
    sel.innerHTML=`<option value="">${allLabel}</option>`;
    vals.forEach(v=>{const o=document.createElement('option');o.value=v;o.text=v;sel.appendChild(o);});
    sel.onchange=updateDashboard;
}
function resetFilters(){
    ['fazendaFilter','estagioFilter','restituicaoFilter'].forEach(id=>document.getElementById(id).value='');
    updateDashboard();
}
function updateDashboard(){
    const fz=document.getElementById('fazendaFilter').value;
    const est=document.getElementById('estagioFilter').value;
    const re=document.getElementById('restituicaoFilter').value;
    const filtered=rawData.filter(f=>
        (!fz  ||f.properties.FAZENDA===fz)&&
        (!est ||f.properties.ESTAGIO===est)&&
        (!re  ||f.properties.STATUS===re)
    );
    let totalArea=0, porStatus={[LABEL_COM]:0,[LABEL_SEM]:0,[LABEL_NAO]:0}, porEst={};
    filtered.forEach(f=>{
        const a=parseFloat(f.properties.AREA_HA||0); totalArea+=a;
        const lbl=f.properties.STATUS||LABEL_NAO;
        if(porStatus[lbl]!==undefined) porStatus[lbl]+=a; else porStatus[LABEL_NAO]+=a;
        const e=f.properties.ESTAGIO||'N/I';
        if(!porEst[e]) porEst[e]={[LABEL_COM]:0,[LABEL_SEM]:0,[LABEL_NAO]:0};
        if(porEst[e][lbl]!==undefined) porEst[e][lbl]+=a; else porEst[e][LABEL_NAO]+=a;
    });
    document.getElementById('kpiArea').innerText    = totalArea.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2});
    document.getElementById('kpiAreaCom').innerText = porStatus[LABEL_COM].toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2});
    document.getElementById('kpiAreaSem').innerText = porStatus[LABEL_SEM].toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2});
    document.getElementById('kpiTalhao').innerText  = filtered.length;

    if(geoLayer) map.removeLayer(geoLayer);
    geoLayer=L.geoJSON({type:'FeatureCollection',features:filtered},{
        style:f=>({color:'#555',weight:2,opacity:1,fillColor:f.properties.COR_HEX,fillOpacity:0.8}),
        onEachFeature:(f,l)=>{
            const p=f.properties;
            l.bindPopup(`<div style="font-family:'Lato',sans-serif;font-size:13px;">
                <h4 style="margin:0 0 8px 0;font-weight:300;font-size:15px;">${p.FAZENDA||''} \u2014 ${p.NOME_FAZENDA||'N/I'}</h4>
                <b>Talh\u00e3o:</b> ${p.TALHAO||'-'}<br>
                <b>Est\u00e1gio:</b> ${p.ESTAGIO||'-'}<br>
                <b>Restitui\u00e7\u00e3o:</b> <span style="color:${p.COR_HEX};font-weight:700;">${p.STATUS||'-'}</span>
                <span style="color:#999;font-size:11px;"> (${p[CAMPO_REST_JS]||'-'})</span><br>
                <b>\u00c1rea:</b> ${parseFloat(p.AREA_HA||0).toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2})} ha
                </div>`);
        }
    }).addTo(map);
    if(filtered.length>0) map.fitBounds(geoLayer.getBounds());

    // Pizza
    if(chartRestInstance) chartRestInstance.destroy();
    const pLabels=[LABEL_COM,LABEL_SEM,LABEL_NAO], pData=pLabels.map(l=>porStatus[l]);
    const pColors=[COR_COM_JS,COR_SEM_JS,COR_NAO_JS];
    const idxs=pData.map((_,i)=>i).filter(i=>pData[i]>0);
    chartRestInstance=new Chart(document.getElementById('chartRestituicao'),{
        type:'pie',
        data:{labels:idxs.map(i=>pLabels[i]),datasets:[{data:idxs.map(i=>pData[i]),backgroundColor:idxs.map(i=>pColors[i]),borderColor:'#fff',borderWidth:2}]},
        options:{responsive:true,maintainAspectRatio:false,
            plugins:{title:{display:true,text:'\u00c1rea por Status de Restitui\u00e7\u00e3o (ha)',font:{size:14},color:'#333'},
                tooltip:{callbacks:{label:ctx=>{const v=ctx.raw||0,pct=totalArea>0?(v/totalArea*100).toFixed(1):0;
                    return `${ctx.label}: ${v.toLocaleString('pt-BR',{maximumFractionDigits:2})} ha (${pct}%)`;}}}}
        }
    });

    // Barras empilhadas por estagio
    if(chartEstInstance) chartEstInstance.destroy();
    const estLabels=Object.keys(porEst).sort();
    chartEstInstance=new Chart(document.getElementById('chartEstagio'),{
        type:'bar',
        data:{labels:estLabels,datasets:[
            {label:LABEL_COM, data:estLabels.map(e=>porEst[e][LABEL_COM]), backgroundColor:COR_COM_JS},
            {label:LABEL_SEM, data:estLabels.map(e=>porEst[e][LABEL_SEM]), backgroundColor:COR_SEM_JS},
            {label:LABEL_NAO, data:estLabels.map(e=>porEst[e][LABEL_NAO]), backgroundColor:COR_NAO_JS}
        ]},
        options:{responsive:true,maintainAspectRatio:false,
            plugins:{title:{display:true,text:'\u00c1rea por Est\u00e1gio e Status (ha)',font:{size:14},color:'#333'}},
            scales:{y:{stacked:true,beginAtZero:true,title:{display:true,text:'\u00c1rea (ha)'}},x:{stacked:true}}
        }
    });
}
</script>
</body>
</html>"""
