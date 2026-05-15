# -*- coding: utf-8 -*-
"""Dashboard: Planejamento de Voo — classifica talhões por janela ideal de voo (dias de ciclo)."""

from datetime import date
from qgis.PyQt.QtCore import QVariant
from qgis.core import (
    QgsProcessingParameterField, QgsProcessingParameterNumber,
    QgsField, QgsVectorLayer, QgsFeature,
)
from .dashboard_base import DashboardBase


class DashboardVoo(DashboardBase):

    DATE_FIELD_TABLE  = 'DATE_FIELD_TABLE'
    JANELA_INICIO     = 'JANELA_INICIO'
    JANELA_FIM        = 'JANELA_FIM'
    OUT_COL_DATA_PLANT   = 'DATA_PLANT'
    OUT_COL_DIAS_PLANTIO = 'DIAS_POS_PLANTIO'
    COR_IDEAL      = '#2E8B57'
    COR_AGUARDANDO = '#FFD700'
    COR_ENCERRADA  = '#DC143C'
    COR_FUTURA     = '#1E90FF'
    COR_ERRO       = '#A9A9A9'

    def initAlgorithm_especifico(self, config):
        self.addParameter(QgsProcessingParameterField(
            self.DATE_FIELD_TABLE, 'Campo: Data Início do Ciclo (Plantio ou Último Corte) — na Planilha',
            parentLayerParameterName=self.INPUT_TABLE, type=QgsProcessingParameterField.Any
        ))
        self.addParameter(QgsProcessingParameterNumber(
            self.JANELA_INICIO, 'Início da Janela Ideal (dias de ciclo)',
            QgsProcessingParameterNumber.Integer, defaultValue=90, minValue=1
        ))
        self.addParameter(QgsProcessingParameterNumber(
            self.JANELA_FIM, 'Fim da Janela Ideal (dias de ciclo)',
            QgsProcessingParameterNumber.Integer, defaultValue=150, minValue=1
        ))

    def checkParameterValues(self, parameters, context):
        ji = self.parameterAsInt(parameters, self.JANELA_INICIO, context)
        jf = self.parameterAsInt(parameters, self.JANELA_FIM, context)
        if ji >= jf:
            return False, f"Janela inválida: início ({ji}) deve ser menor que fim ({jf})."
        return super().checkParameterValues(parameters, context)

    def _build_lookup_table(self, parameters, context, feedback,
                             table_layer, field_fazenda, field_talhao):
        date_field = self.parameterAsString(parameters, self.DATE_FIELD_TABLE, context)
        if date_field not in table_layer.fields().names():
            raise KeyError(f"Campo '{date_field}' não encontrado na planilha.")
        latest = {}
        for feat in table_layer.getFeatures():
            if feedback.isCanceled(): return None
            chave = self._build_key(feat[field_fazenda], feat[field_talhao])
            if not chave: continue
            d = self._parse_date(feat[date_field])
            if not d: continue
            if chave not in latest or d > latest[chave]['date']:
                latest[chave] = {'date': d, 'feature': QgsFeature(feat)}
        if not latest:
            raise Exception("Nenhum registro com data válida encontrado na planilha.")
        feedback.pushInfo(f"{len(latest)} talhões únicos encontrados na planilha.")
        return {k: v['feature'] for k, v in latest.items()}

    def _required_extra_fields(self, parameters, context):
        df = self.parameterAsString(parameters, self.DATE_FIELD_TABLE, context)
        return {f"Data Início do Ciclo ('{df}')": df}

    def _build_status_layer(self, parameters, context, feedback, camada_wgs84, col_mapa):
        janela_inicio = self.parameterAsInt(parameters, self.JANELA_INICIO, context)
        janela_fim    = self.parameterAsInt(parameters, self.JANELA_FIM, context)
        date_field    = self.parameterAsString(parameters, self.DATE_FIELD_TABLE, context)
        hoje          = date.today()

        camada_status = QgsVectorLayer(
            f"polygon?crs={camada_wgs84.crs().authid()}", "voo_status", "memory")
        prov = camada_status.dataProvider()
        prov.addAttributes([
            QgsField(self.OUT_COL_FAZENDA,      QVariant.String),
            QgsField(self.OUT_COL_NOME,         QVariant.String),
            QgsField(self.OUT_COL_TALHAO,       QVariant.String),
            QgsField(self.OUT_COL_AREA,         QVariant.Double),
            QgsField(self.OUT_COL_DATA_PLANT,   QVariant.String),
            QgsField(self.OUT_COL_DIAS_PLANTIO, QVariant.Int),
            QgsField(self.OUT_COL_STATUS,       QVariant.String),
            QgsField(self.OUT_COL_COR,          QVariant.String),
        ])
        camada_status.updateFields()

        feats = []
        for f in camada_wgs84.getFeatures():
            if feedback.isCanceled(): return None, None, None, None
            nf = QgsFeature(camada_status.fields())
            nf.setGeometry(f.geometry())
            nf[self.OUT_COL_FAZENDA] = self._normalize_part(f[col_mapa['fazenda']])
            nf[self.OUT_COL_NOME]    = str(f[col_mapa['nome_fazenda']]) if f[col_mapa['nome_fazenda']] else nf[self.OUT_COL_FAZENDA]
            nf[self.OUT_COL_TALHAO]  = self._normalize_part(f[col_mapa['talhao']])
            try:    nf[self.OUT_COL_AREA] = float(f[col_mapa['area']])
            except: nf[self.OUT_COL_AREA] = 0.0

            dp = self._parse_date(f[date_field])
            nf[self.OUT_COL_DATA_PLANT] = dp.strftime('%d/%m/%Y') if dp else str(f[date_field] or '')
            status, cor, dias = "Sem data", self.COR_ERRO, None
            if dp:
                dias = (hoje - dp).days
                if dp > hoje:
                    status, cor, dias = "Data Futura", self.COR_FUTURA, (dp - hoje).days * -1
                elif janela_inicio <= dias <= janela_fim:
                    status, cor = "No Periodo Ideal", self.COR_IDEAL
                elif dias < janela_inicio:
                    status, cor = "Aguardando Janela", self.COR_AGUARDANDO
                else:
                    status, cor = "Janela Encerrada", self.COR_ENCERRADA
            elif f[date_field]:
                status = "Data invalida"
            nf[self.OUT_COL_DIAS_PLANTIO] = int(dias) if dias is not None else None
            nf[self.OUT_COL_STATUS] = status
            nf[self.OUT_COL_COR]    = cor
            feats.append(nf)

        prov.addFeatures(feats)
        replacements = {
            "__COR_PERIODO_IDEAL__":    f"'{self.COR_IDEAL}'",
            "__COR_AGUARDANDO__":       f"'{self.COR_AGUARDANDO}'",
            "__COR_JANELA_ENCERRADA__": f"'{self.COR_ENCERRADA}'",
            "__COR_ERRO_DATA__":        f"'{self.COR_ERRO}'",
        }
        return camada_status, self._get_html_template(), replacements, "PLANEJAMENTO_VOO"

    def name(self):           return 'dashboard_voo'
    def displayName(self):    return '\u2708\ufe0f  Dashboard: Planejamento de Voo'
    def createInstance(self): return DashboardVoo()

    def shortHelpString(self):
        return ("<p>Dashboard de <b>Planejamento de Voo</b> — classifica talhões por "
                "janela ideal de dias de ciclo (pós-plantio ou pós-corte).</p>")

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
.kpi-unit{font-size:11px;color:#999;}
.grid-charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(360px,1fr));gap:12px;margin-bottom:12px;}
.chart-container{background:#fff;padding:14px;border-radius:8px;box-shadow:0 2px 4px rgba(0,0,0,.05);min-height:300px;position:relative;}
#map{height:420px;border-radius:8px;box-shadow:0 2px 4px rgba(0,0,0,.05);border:1px solid #ddd;margin-bottom:12px;}
</style>
</head>
<body>
<header>
  <h2>&#9992;&#65039; __TITULO__</h2>
  <div class="filters">
    <select id="fazendaFilter"></select>
    <select id="statusFilter"></select>
    <button onclick="resetFilters()">&#128260; Limpar</button>
  </div>
</header>
<div class="container">

  <div class="section-toggle" onclick="toggleSection('secKpis')">
    <span>&#128202; Indicadores</span><span class="toggle-icon" id="icon-secKpis">&#9660;</span>
  </div>
  <div id="secKpis" class="collapsible">
    <div class="kpis">
      <div class="card" style="border-left-color:__COR_PERIODO_IDEAL__">
        <strong>No Per&#237;odo Ideal</strong>
        <div id="kpiAreaIdeal" class="kpi-value">&mdash;</div><div class="kpi-unit">hectares</div>
      </div>
      <div class="card" style="border-left-color:__COR_AGUARDANDO__">
        <strong>Aguardando Janela</strong>
        <div id="kpiAreaAguardando" class="kpi-value">&mdash;</div><div class="kpi-unit">hectares</div>
      </div>
      <div class="card" style="border-left-color:__COR_JANELA_ENCERRADA__">
        <strong>Janela Encerrada</strong>
        <div id="kpiAreaEncerrada" class="kpi-value">&mdash;</div><div class="kpi-unit">hectares</div>
      </div>
      <div class="card">
        <strong>Talh&#245;es Filtrados</strong>
        <div id="kpiTalhao" class="kpi-value">&mdash;</div><div class="kpi-unit">talh&#245;es</div>
      </div>
    </div>
  </div>

  <div class="section-toggle" onclick="toggleSection('secGraficos')">
    <span>&#128200; Gr&#225;ficos</span><span class="toggle-icon" id="icon-secGraficos">&#9660;</span>
  </div>
  <div id="secGraficos" class="collapsible">
    <div class="grid-charts">
      <div class="chart-container"><canvas id="chartStatus"></canvas></div>
      <div class="chart-container"><canvas id="chartFazenda"></canvas></div>
    </div>
  </div>

  <div id="map"></div>
  <div class="footer-gen">Gerado em __GERADO_EM__ &middot; Dashboards Agr&#237;colas para QGIS</div>
</div>
<script>
const geojsonData    = __GEOJSON_DATA__;
const rawData        = geojsonData.features;
const COR_IDEAL      = __COR_PERIODO_IDEAL__;
const COR_AGUARDANDO = __COR_AGUARDANDO__;
const COR_ENCERRADA  = __COR_JANELA_ENCERRADA__;
const LABEL_IDEAL      = 'No Per\u00edodo Ideal';
const LABEL_AGUARDANDO = 'Aguardando Janela';
const LABEL_ENCERRADA  = 'Janela Encerrada';

let map = L.map('map');
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'\u00a9 OpenStreetMap contributors'}).addTo(map);
let geoLayer, chartStatusInstance=null, chartFazendaInstance=null;

function toggleSection(id){
    const el=document.getElementById(id), icon=document.getElementById('icon-'+id);
    el.classList.toggle('collapsed');
    if(icon) icon.textContent=el.classList.contains('collapsed')?'\u25b6':'\u25bc';
    if(!el.classList.contains('collapsed')) setTimeout(()=>[chartStatusInstance,chartFazendaInstance].forEach(c=>c&&c.resize()),50);
}
initFilters(); updateDashboard();
function initFilters(){
    populate('fazendaFilter','FAZENDA','Todas as Fazendas');
    populate('statusFilter', 'STATUS', 'Todos os Status');
}
function populate(id,field,allLabel){
    const sel=document.getElementById(id);
    const vals=[...new Set(rawData.map(f=>f.properties[field]))].filter(v=>v!=null&&v!=='').sort();
    sel.innerHTML=`<option value="">${allLabel}</option>`;
    vals.forEach(v=>{const o=document.createElement('option');o.value=v;o.text=v;sel.appendChild(o);});
    sel.onchange=updateDashboard;
}
function resetFilters(){
    ['fazendaFilter','statusFilter'].forEach(id=>document.getElementById(id).value='');
    updateDashboard();
}
function updateDashboard(){
    const fz=document.getElementById('fazendaFilter').value;
    const st=document.getElementById('statusFilter').value;
    const filtered=rawData.filter(f=>(!fz||f.properties.FAZENDA===fz)&&(!st||f.properties.STATUS===st));
    let porStatus={[LABEL_IDEAL]:0,[LABEL_AGUARDANDO]:0,[LABEL_ENCERRADA]:0}, porFaz={};
    filtered.forEach(f=>{
        const a=parseFloat(f.properties.AREA_HA||0), s=f.properties.STATUS, fz=f.properties.FAZENDA||'N/I';
        if(porStatus[s]!==undefined) porStatus[s]+=a;
        if(!porFaz[fz]) porFaz[fz]={[LABEL_IDEAL]:0,[LABEL_AGUARDANDO]:0,[LABEL_ENCERRADA]:0};
        if(porFaz[fz][s]!==undefined) porFaz[fz][s]+=a;
    });
    document.getElementById('kpiAreaIdeal').innerText      = porStatus[LABEL_IDEAL].toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2});
    document.getElementById('kpiAreaAguardando').innerText = porStatus[LABEL_AGUARDANDO].toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2});
    document.getElementById('kpiAreaEncerrada').innerText  = porStatus[LABEL_ENCERRADA].toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2});
    document.getElementById('kpiTalhao').innerText         = filtered.length;

    if(geoLayer) map.removeLayer(geoLayer);
    geoLayer=L.geoJSON({type:'FeatureCollection',features:filtered},{
        style:f=>({color:'#555',weight:2,opacity:1,fillColor:f.properties.COR_HEX,fillOpacity:0.8}),
        onEachFeature:(f,l)=>{
            const p=f.properties;
            const dias=(p.DIAS_POS_PLANTIO!=null&&p.DIAS_POS_PLANTIO>=0)?`${p.DIAS_POS_PLANTIO} dias`:'N/D';
            l.bindPopup(`<div style="font-family:'Lato',sans-serif;font-size:13px;">
                <h4 style="margin:0 0 8px 0;font-weight:300;font-size:15px;">${p.FAZENDA||''} \u2014 ${p.NOME_FAZENDA||'N/I'}</h4>
                <b>Talh\u00e3o:</b> ${p.TALHAO||'-'}<br>
                <b>Status:</b> <span style="color:${p.COR_HEX};font-weight:700;">${p.STATUS||'-'}</span><br>
                <b>Data In\u00edcio do Ciclo:</b> ${p.DATA_PLANT||'-'}<br>
                <b>Dias de Ciclo:</b> ${dias}<br>
                <b>\u00c1rea:</b> ${parseFloat(p.AREA_HA||0).toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2})} ha
                </div>`);
        }
    }).addTo(map);
    if(filtered.length>0) map.fitBounds(geoLayer.getBounds()); else map.setView([-21.5,-50.5],9);

    if(chartStatusInstance) chartStatusInstance.destroy();
    chartStatusInstance=new Chart(document.getElementById('chartStatus'),{
        type:'doughnut',
        data:{labels:[LABEL_IDEAL,LABEL_AGUARDANDO,LABEL_ENCERRADA],
              datasets:[{data:[porStatus[LABEL_IDEAL],porStatus[LABEL_AGUARDANDO],porStatus[LABEL_ENCERRADA]],
                         backgroundColor:[COR_IDEAL,COR_AGUARDANDO,COR_ENCERRADA],borderColor:'#fff',borderWidth:2}]},
        options:{responsive:true,maintainAspectRatio:false,
            plugins:{title:{display:true,text:'\u00c1rea por Status (ha)',font:{size:14},color:'#333'},
                tooltip:{callbacks:{label:ctx=>{const v=ctx.raw||0,t=ctx.chart.data.datasets[0].data.reduce((a,b)=>a+b,0)||1;
                    return `${ctx.label}: ${v.toLocaleString('pt-BR',{maximumFractionDigits:2})} ha (${(v/t*100).toFixed(1)}%)`;}}}}
        }
    });

    if(chartFazendaInstance) chartFazendaInstance.destroy();
    const fazLabels=Object.keys(porFaz).sort();
    chartFazendaInstance=new Chart(document.getElementById('chartFazenda'),{
        type:'bar',
        data:{labels:fazLabels,datasets:[
            {label:LABEL_IDEAL,      data:fazLabels.map(fz=>porFaz[fz][LABEL_IDEAL]),      backgroundColor:COR_IDEAL},
            {label:LABEL_AGUARDANDO, data:fazLabels.map(fz=>porFaz[fz][LABEL_AGUARDANDO]), backgroundColor:COR_AGUARDANDO},
            {label:LABEL_ENCERRADA,  data:fazLabels.map(fz=>porFaz[fz][LABEL_ENCERRADA]),  backgroundColor:COR_ENCERRADA}
        ]},
        options:{responsive:true,maintainAspectRatio:false,
            plugins:{title:{display:true,text:'\u00c1rea por Fazenda e Status (ha)',font:{size:14},color:'#333'}},
            scales:{y:{stacked:true,beginAtZero:true,title:{display:true,text:'\u00c1rea (ha)'}},x:{stacked:true}}
        }
    });
}
</script>
</body>
</html>"""
