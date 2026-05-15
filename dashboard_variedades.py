# -*- coding: utf-8 -*-
"""Dashboard: Variedades e Estágios Fenológicos — une polígonos com planilha de atributos."""

import json
from qgis.PyQt.QtCore import QVariant
from qgis.core import (
    QgsProcessingParameterField, QgsField, QgsVectorLayer, QgsFeature,
)
from .dashboard_base import DashboardBase


class DashboardVariedades(DashboardBase):

    REQUIRES_TABLE  = True
    FIELD_VARIEDADE = 'FIELD_VARIEDADE'
    FIELD_ESTAGIO   = 'FIELD_ESTAGIO'
    FIELD_ULT_CORTE = 'FIELD_ULT_CORTE'
    OUT_COL_VARIEDADE = 'VARIEDADE'
    OUT_COL_ESTAGIO   = 'ESTAGIO'
    OUT_COL_ULT_CORTE = 'ULT_CORTE'

    PALETA_CORES = [
        '#2E8B57','#FF8C00','#9932CC','#FF1493','#1E90FF','#DAA520','#FF6347','#4682B4',
        '#B22222','#32CD32','#6A5ACD','#20B2AA','#A0522D','#C71585','#008B8B','#556B2F',
        '#CD5C5C','#696969','#8A2BE2','#7FFF00','#D2691E','#FF7F50','#6495ED','#DC143C',
        '#00FF7F','#C0C0C0','#8B0000','#BA55D3','#F08080','#00FFFF','#FFD700','#ADFF2F',
        '#9ACD32','#9370DB','#00BFFF','#BDB76B','#F4A460','#F0E68C','#87CEEB','#D8BFD8',
    ]
    COR_PADRAO = '#A9A9A9'
    COR_NAVY   = '#001F54'

    def initAlgorithm_especifico(self, config):
        self.addParameter(QgsProcessingParameterField(
            self.FIELD_VARIEDADE, 'Campo: Variedade da Cana (na Planilha)',
            parentLayerParameterName=self.INPUT_TABLE, type=QgsProcessingParameterField.Any
        ))
        self.addParameter(QgsProcessingParameterField(
            self.FIELD_ESTAGIO, 'Campo: Estágio Fenológico — ex: CP, 1C, 2C... (na Planilha)',
            parentLayerParameterName=self.INPUT_TABLE, type=QgsProcessingParameterField.Any
        ))
        self.addParameter(QgsProcessingParameterField(
            self.FIELD_ULT_CORTE, 'Campo: Data do Último Corte (na Planilha) — opcional',
            parentLayerParameterName=self.INPUT_TABLE,
            type=QgsProcessingParameterField.Any, optional=True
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
            f"Variedade ('{self.parameterAsString(parameters, self.FIELD_VARIEDADE, context)}')":
                self.parameterAsString(parameters, self.FIELD_VARIEDADE, context),
            f"Estágio ('{self.parameterAsString(parameters, self.FIELD_ESTAGIO, context)}')":
                self.parameterAsString(parameters, self.FIELD_ESTAGIO, context),
        }

    def _build_status_layer(self, parameters, context, feedback, camada_wgs84, col_mapa):
        field_var     = self.parameterAsString(parameters, self.FIELD_VARIEDADE, context)
        field_estagio = self.parameterAsString(parameters, self.FIELD_ESTAGIO, context)
        field_ult     = self.parameterAsString(parameters, self.FIELD_ULT_CORTE, context)

        todas_variedades = sorted({
            str(f[field_var]).strip() for f in camada_wgs84.getFeatures() if f[field_var]
        })
        variedade_color_map = {
            v: self.PALETA_CORES[i % len(self.PALETA_CORES)]
            for i, v in enumerate(todas_variedades)
        }
        feedback.pushInfo(f"{len(variedade_color_map)} variedade(s) mapeada(s).")

        camada_status = QgsVectorLayer(
            f"polygon?crs={camada_wgs84.crs().authid()}", "variedades_status", "memory")
        prov = camada_status.dataProvider()
        prov.addAttributes([
            QgsField(self.OUT_COL_FAZENDA,   QVariant.String),
            QgsField(self.OUT_COL_NOME,      QVariant.String),
            QgsField(self.OUT_COL_TALHAO,    QVariant.String),
            QgsField(self.OUT_COL_AREA,      QVariant.Double),
            QgsField(self.OUT_COL_VARIEDADE, QVariant.String),
            QgsField(self.OUT_COL_ESTAGIO,   QVariant.String),
            QgsField(self.OUT_COL_ULT_CORTE, QVariant.String),
            QgsField(self.OUT_COL_STATUS,    QVariant.String),
            QgsField(self.OUT_COL_COR,       QVariant.String),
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
            variedade = str(f[field_var]     or '').strip()
            estagio   = str(f[field_estagio] or '').strip()
            ult_corte = ''
            if field_ult and f[field_ult] is not None:
                d = self._parse_date(f[field_ult])
                ult_corte = d.strftime('%d/%m/%Y') if d else str(f[field_ult]).strip()
            nf[self.OUT_COL_VARIEDADE] = variedade
            nf[self.OUT_COL_ESTAGIO]   = estagio
            nf[self.OUT_COL_ULT_CORTE] = ult_corte
            nf[self.OUT_COL_STATUS]    = variedade or 'Não informado'
            nf[self.OUT_COL_COR]       = variedade_color_map.get(variedade, self.COR_PADRAO)
            feats.append(nf)

        prov.addFeatures(feats)
        replacements = {
            '__PALETA_CORES_JS__':  json.dumps(self.PALETA_CORES),
            '__COR_NAVY_BLUE_JS__': f"'{self.COR_NAVY}'",
        }
        return camada_status, self._get_html_template(), replacements, "VARIEDADES_ESTAGIOS"

    def name(self):           return 'dashboard_variedades'
    def displayName(self):    return '\U0001f331  Dashboard: Variedades e Est\u00e1gios'
    def createInstance(self): return DashboardVariedades()

    def shortHelpString(self):
        return ("<p>Dashboard de <b>Variedades e Est\u00e1gios Fenol\u00f3gicos</b> com "
                "paleta autom\u00e1tica de 40 cores e Top 15 variedades clic\u00e1vel.</p>")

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
.kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(180px,1fr));gap:10px;margin-bottom:12px;}
.card{background:#fff;padding:10px 14px;border-radius:8px;box-shadow:0 2px 4px rgba(0,0,0,.05);border-left:4px solid var(--color-primary);}
.card strong{display:block;color:var(--color-gray);font-size:10px;font-weight:700;text-transform:uppercase;letter-spacing:.5px;margin-bottom:4px;}
.kpi-value{font-size:24px;font-weight:300;color:var(--color-primary);line-height:1.1;}
.grid-charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:12px;margin-bottom:12px;}
.chart-container{background:#fff;padding:14px;border-radius:8px;box-shadow:0 2px 4px rgba(0,0,0,.05);min-height:340px;position:relative;}
#map{height:420px;border-radius:8px;box-shadow:0 2px 4px rgba(0,0,0,.05);border:1px solid #ddd;margin-bottom:12px;}
</style>
</head>
<body>
<header>
  <h2>&#127793; __TITULO__</h2>
  <div class="filters">
    <select id="fazendaFilter"></select>
    <select id="estagioFilter"></select>
    <select id="variedadeFilter"></select>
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
      <div class="card"><strong>Fazendas</strong><div id="kpiFazenda" class="kpi-value">0</div></div>
      <div class="card"><strong>Talh\u00f5es</strong><div id="kpiTalhao" class="kpi-value">0</div></div>
      <div class="card"><strong>Variedades</strong><div id="kpiVariedade" class="kpi-value">0</div></div>
    </div>
  </div>

  <div class="section-toggle" onclick="toggleSection('secGraficos')">
    <span>&#128200; Gr\u00e1ficos</span><span class="toggle-icon" id="icon-secGraficos">&#9660;</span>
  </div>
  <div id="secGraficos" class="collapsible">
    <div class="grid-charts">
      <div class="chart-container"><canvas id="chartEstagio"></canvas></div>
      <div class="chart-container" id="containerVariedade"><canvas id="chartVariedade"></canvas></div>
    </div>
  </div>

  <div id="map"></div>
  <div class="footer-gen">Gerado em __GERADO_EM__ &middot; Dashboards Agr\u00edcolas para QGIS</div>
</div>
<script>
const geojsonData      = __GEOJSON_DATA__;
const rawData          = geojsonData.features;
const PALETA_CORES_JS  = __PALETA_CORES_JS__;
const COR_NAVY_BLUE_JS = __COR_NAVY_BLUE_JS__;
const TOP_N = 15;

let map = L.map('map');
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'\u00a9 OpenStreetMap contributors'}).addTo(map);
let geoLayer, chartEstInstance=null, chartVarInstance=null;

function toggleSection(id){
    const el=document.getElementById(id), icon=document.getElementById('icon-'+id);
    el.classList.toggle('collapsed');
    if(icon) icon.textContent=el.classList.contains('collapsed')?'\u25b6':'\u25bc';
    if(!el.classList.contains('collapsed')) setTimeout(()=>[chartEstInstance,chartVarInstance].forEach(c=>c&&c.resize()),50);
}
initFilters(); updateDashboard();
function initFilters(){
    populate('fazendaFilter',  'FAZENDA',   'Todas as Fazendas');
    populate('estagioFilter',  'ESTAGIO',   'Todos os Est\u00e1gios');
    populate('variedadeFilter','VARIEDADE', 'Todas as Variedades');
}
function populate(id,field,allLabel){
    const sel=document.getElementById(id);
    const vals=[...new Set(rawData.map(f=>f.properties[field]))].filter(v=>v!=null&&v!=='').sort();
    sel.innerHTML=`<option value="">${allLabel}</option>`;
    vals.forEach(v=>{const o=document.createElement('option');o.value=v;o.text=v;sel.appendChild(o);});
    sel.onchange=updateDashboard;
}
function resetFilters(){
    ['fazendaFilter','estagioFilter','variedadeFilter'].forEach(id=>document.getElementById(id).value='');
    updateDashboard();
}
function updateDashboard(){
    const fz=document.getElementById('fazendaFilter').value;
    const est=document.getElementById('estagioFilter').value;
    const va=document.getElementById('variedadeFilter').value;
    const filtered=rawData.filter(f=>
        (!fz  ||f.properties.FAZENDA===fz)&&
        (!est ||f.properties.ESTAGIO===est)&&
        (!va  ||f.properties.VARIEDADE===va)
    );
    let totalArea=0,porVar={},coresVar={},porEst={};
    filtered.forEach(f=>{
        const a=parseFloat(f.properties.AREA_HA||0); totalArea+=a;
        const v=f.properties.VARIEDADE||'N/I'; porVar[v]=(porVar[v]||0)+a;
        if(!coresVar[v]) coresVar[v]=f.properties.COR_HEX;
        const e=f.properties.ESTAGIO||'N/I'; porEst[e]=(porEst[e]||0)+a;
    });
    document.getElementById('kpiArea').innerText     = totalArea.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2});
    document.getElementById('kpiTalhao').innerText   = filtered.length;
    document.getElementById('kpiFazenda').innerText  = [...new Set(filtered.map(f=>f.properties.FAZENDA))].filter(v=>v).length;
    document.getElementById('kpiVariedade').innerText= [...new Set(filtered.map(f=>f.properties.VARIEDADE))].filter(v=>v).length;

    if(geoLayer) map.removeLayer(geoLayer);
    geoLayer=L.geoJSON({type:'FeatureCollection',features:filtered},{
        style:f=>({color:'#555',weight:2,opacity:1,fillColor:f.properties.COR_HEX,fillOpacity:0.8}),
        onEachFeature:(f,l)=>{
            const p=f.properties, uc=p.ULT_CORTE||'-';
            l.bindPopup(`<div style="font-family:'Lato',sans-serif;font-size:13px;">
                <h4 style="margin:0 0 8px 0;font-weight:300;font-size:15px;">${p.FAZENDA||''} \u2014 ${p.NOME_FAZENDA||'N/I'}</h4>
                <b>Talh\u00e3o:</b> ${p.TALHAO||'-'}<br>
                <b>Variedade:</b> <span style="color:${p.COR_HEX};font-weight:700;">${p.VARIEDADE||'-'}</span><br>
                <b>Est\u00e1gio:</b> ${p.ESTAGIO||'-'}<br>
                <b>\u00daltimo Corte:</b> ${uc}<br>
                <b>\u00c1rea:</b> ${parseFloat(p.AREA_HA||0).toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2})} ha
                </div>`);
        }
    }).addTo(map);
    if(filtered.length>0) map.fitBounds(geoLayer.getBounds());

    // Grafico 1: Estagio
    if(chartEstInstance) chartEstInstance.destroy();
    const estLabels=Object.keys(porEst).sort();
    chartEstInstance=new Chart(document.getElementById('chartEstagio'),{
        type:'bar',
        data:{labels:estLabels,datasets:[{label:'\u00c1rea (ha)',data:estLabels.map(e=>porEst[e]),backgroundColor:COR_NAVY_BLUE_JS,borderRadius:4}]},
        options:{responsive:true,maintainAspectRatio:false,
            plugins:{title:{display:true,text:'\u00c1rea por Est\u00e1gio Fenol\u00f3gico (ha)',font:{size:14},color:'#333'}},
            scales:{y:{beginAtZero:true,title:{display:true,text:'\u00c1rea (ha)'}}}
        }
    });

    // Grafico 2: Top N variedades — altura dinamica para exibir todos os rotulos
    if(chartVarInstance) chartVarInstance.destroy();
    let varArr=Object.entries(porVar).map(([label,area])=>({label,area})).sort((a,b)=>b.area-a.area);
    let topVar=[], outras={label:'Outras',area:0,items:[]};
    if(varArr.length>TOP_N){
        topVar=varArr.slice(0,TOP_N);
        varArr.slice(TOP_N).forEach(i=>{outras.area+=i.area;outras.items.push(i);});
        if(outras.items.length) topVar.push(outras);
    } else topVar=varArr;

    // 32 px por barra garante que todos os rotulos aparecam
    const altMin=Math.max(340, topVar.length*32+60);
    const cont=document.getElementById('containerVariedade');
    if(cont) cont.style.minHeight=altMin+'px';

    const varLabels=topVar.map(v=>v.label);
    const varRaw=topVar.map(v=>v.area);
    const varPerc=varRaw.map(a=>totalArea>0?(a/totalArea*100):0);
    const varColors=topVar.map((v,i)=>v.label==='Outras'?'#bbb':coresVar[v.label]||PALETA_CORES_JS[i%PALETA_CORES_JS.length]);
    chartVarInstance=new Chart(document.getElementById('chartVariedade'),{
        type:'bar',
        data:{labels:varLabels,datasets:[{label:'% da \u00c1rea',data:varPerc,backgroundColor:varColors,borderColor:'#fff',borderWidth:1,borderRadius:3}]},
        options:{
            indexAxis:'y',responsive:true,maintainAspectRatio:false,
            onClick:(evt,els)=>{
                if(!els.length) return;
                const lbl=chartVarInstance.data.labels[els[0].index];
                if(lbl!=='Outras'){document.getElementById('variedadeFilter').value=lbl;updateDashboard();}
            },
            plugins:{
                title:{display:true,text:`Top ${TOP_N} Variedades \u2014 % da \u00c1rea (clique para filtrar)`,font:{size:14},color:'#333'},
                tooltip:{callbacks:{label:function(ctx){
                    const item=topVar[ctx.dataIndex];
                    if(item.label==='Outras'&&item.items.length){
                        const lines=[`Outras: ${parseFloat(ctx.raw).toFixed(1)}% (${item.area.toLocaleString('pt-BR',{maximumFractionDigits:2})} ha)`];
                        item.items.forEach(i=>{const p=totalArea>0?(i.area/totalArea*100):0;lines.push(`  \u00b7 ${i.label}: ${p.toFixed(1)}%`);});
                        return lines;
                    }
                    return `${item.label}: ${parseFloat(ctx.raw).toFixed(1)}% (${varRaw[ctx.dataIndex].toLocaleString('pt-BR',{maximumFractionDigits:2})} ha)`;
                }}}
            },
            scales:{
                x:{beginAtZero:true,max:100,title:{display:true,text:'% da \u00c1rea'},ticks:{callback:v=>v+'%'}},
                y:{ticks:{autoSkip:false,font:{size:11}}}
            }
        }
    });
}
</script>
</body>
</html>"""
