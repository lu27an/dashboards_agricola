# -*- coding: utf-8 -*-
"""
Dashboard: Maturação (Delta NDVI via Brazil Data Cube)
Busca duas imagens NDVI em datas distintas no BDC, calcula a diferença
(Recente − Antigo) e exibe o Delta NDVI médio por talhão.
Valores negativos indicam perda de vigor (maturação → tons quentes).
Valores positivos indicam vegetação contínua (→ tons verdes).
"""

import urllib.request
import urllib.parse
import json
from datetime import datetime, timedelta
import os
import processing

from qgis.PyQt.QtCore import QVariant
from qgis.core import (
    QgsProcessingParameterDateTime,
    QgsProcessingParameterNumber,
    QgsProcessingException,
    QgsField,
    QgsVectorLayer,
    QgsFeature,
    QgsRasterLayer,
    QgsMessageLog,
    Qgis
)
from .dashboard_base import DashboardBase


class DashboardMaturacao(DashboardBase):
    """Dashboard de Maturação — Delta NDVI entre duas datas."""

    REQUIRES_TABLE = False

    DATE_RECENT = 'DATE_RECENT'
    DATE_OLD    = 'DATE_OLD'
    MAX_CLOUD   = 'MAX_CLOUD'

    OUT_COL_DELTA = 'DELTA_NDVI'
    OUT_COL_DATA_REC = 'DATA_RECENTE'
    OUT_COL_DATA_ANT = 'DATA_ANTIGA'

    def name(self):
        return 'dashboard_maturacao'

    def displayName(self):
        return '\U0001f342  Dashboard: Maturação (Delta NDVI)'

    def createInstance(self):
        return DashboardMaturacao()

    def shortHelpString(self):
        return (
            "<p>Avalia a <b>secagem/maturação</b> da cana comparando duas imagens "
            "NDVI em datas diferentes (Brazil Data Cube).</p>"
            "<p><b>Delta = Recente − Antigo</b>: valores negativos indicam "
            "perda de vigor (maturação). Valores positivos indicam vegetação "
            "contínua ou em crescimento.</p>"
        )

    def initAlgorithm_especifico(self, config):
        end_date = datetime.now()
        start_recente = end_date - timedelta(days=30)
        start_antigo  = end_date - timedelta(days=90)

        self.addParameter(QgsProcessingParameterDateTime(
            self.DATE_RECENT,
            '📅 Data da Imagem Recente',
            type=QgsProcessingParameterDateTime.Date,
            defaultValue=start_recente.strftime('%Y-%m-%d')
        ))
        self.addParameter(QgsProcessingParameterDateTime(
            self.DATE_OLD,
            '📅 Data da Imagem Antiga',
            type=QgsProcessingParameterDateTime.Date,
            defaultValue=start_antigo.strftime('%Y-%m-%d')
        ))
        self.addParameter(QgsProcessingParameterNumber(
            self.MAX_CLOUD,
            'Cobertura Máxima de Nuvens (%)',
            type=QgsProcessingParameterNumber.Integer,
            defaultValue=20, minValue=0, maxValue=100
        ))

    # ================================================================== #
    #  Consulta STAC — reutiliza a mesma lógica do dashboard_ndvi
    # ================================================================== #
    def _query_stac_bdc(self, bbox, target_date_str, max_cloud, feedback):
        """Busca a imagem NDVI mais próxima de target_date_str."""
        base_url = "https://data.inpe.br/bdc/stac/search"

        bbox_str = (f"{bbox.xMinimum():.6f},{bbox.yMinimum():.6f},"
                    f"{bbox.xMaximum():.6f},{bbox.yMaximum():.6f}")

        # Janela de ±30 dias em torno da data-alvo
        try:
            dt = datetime.strptime(target_date_str, '%Y-%m-%d')
        except ValueError:
            dt = datetime.now()
        start = (dt - timedelta(days=30)).strftime('%Y-%m-%d')
        end   = (dt + timedelta(days=30)).strftime('%Y-%m-%d')
        datetime_str = f"{start}T00:00:00Z/{end}T23:59:59Z"

        params = urllib.parse.urlencode({
            'collections': 'S2-16D-2',
            'bbox': bbox_str,
            'datetime': datetime_str,
            'limit': 10,
        })
        full_url = f"{base_url}?{params}"

        try:
            feedback.pushInfo(f"  STAC: buscando NDVI próximo a {target_date_str} | bbox={bbox_str}")
            feedback.pushInfo(f"  URL: {full_url}")

            req = urllib.request.Request(full_url, headers={'Accept': 'application/json'})
            response = urllib.request.urlopen(req, timeout=30)
            data = json.loads(response.read().decode('utf-8'))

            features = data.get('features', [])
            if not features:
                return None, None

            # Ordenar pela proximidade com a data-alvo
            features.sort(
                key=lambda x: abs(
                    (datetime.strptime(x['properties'].get('datetime', '')[:10], '%Y-%m-%d') - dt).days
                )
            )

            for item in features:
                assets = item.get('assets', {})
                if 'NDVI' in assets:
                    url = assets['NDVI']['href']
                    date_img = item['properties'].get('datetime', '')[:10]
                    feedback.pushInfo(f"  ✔ Imagem: {item.get('id', '?')} | Data: {date_img}")
                    return url, date_img

            feedback.pushWarning("Itens encontrados mas sem asset 'NDVI'.")
            return None, None

        except Exception as e:
            feedback.pushWarning(f"Falha na API STAC: {e}")
            return None, None

    # ================================================================== #
    #  Cor do Delta NDVI
    # ================================================================== #
    def _get_color_for_delta(self, delta):
        """Classifica o Delta NDVI em faixas de maturação."""
        if delta <= -0.15:
            return '#d7191c', 'Maturação Intensa (Δ ≤ −0.15)'
        elif delta <= -0.05:
            return '#fdae61', 'Maturação Moderada (−0.15 < Δ ≤ −0.05)'
        elif delta <= 0.05:
            return '#FBC02D', 'Estável (−0.05 < Δ ≤ 0.05)'
        elif delta <= 0.15:
            return '#a6d96a', 'Vegetação Crescendo (0.05 < Δ ≤ 0.15)'
        else:
            return '#1a9641', 'Vegetação Intensa (Δ > 0.15)'

    # ================================================================== #
    #  _build_status_layer
    # ================================================================== #
    def _build_status_layer(self, parameters, context, feedback, camada_wgs84, col_mapa):
        date_recent_val = self.parameterAsString(parameters, self.DATE_RECENT, context)[:10]
        date_old_val    = self.parameterAsString(parameters, self.DATE_OLD, context)[:10]
        max_cloud       = self.parameterAsInt(parameters, self.MAX_CLOUD, context)

        extent = camada_wgs84.extent()

        # ── Buscar imagem RECENTE ──────────────────────────────────────
        feedback.pushInfo("Passo 1/4 — Buscando imagem RECENTE no Brazil Data Cube...")
        url_rec, date_rec = self._query_stac_bdc(extent, date_recent_val, max_cloud, feedback)
        if not url_rec:
            raise QgsProcessingException(
                f"Não foi encontrada imagem NDVI próxima à data recente ({date_recent_val}). "
                "Tente aumentar a cobertura de nuvens ou ajustar a data."
            )

        # ── Buscar imagem ANTIGA ───────────────────────────────────────
        feedback.pushInfo("Passo 2/4 — Buscando imagem ANTIGA no Brazil Data Cube...")
        url_old, date_old = self._query_stac_bdc(extent, date_old_val, max_cloud, feedback)
        if not url_old:
            raise QgsProcessingException(
                f"Não foi encontrada imagem NDVI próxima à data antiga ({date_old_val}). "
                "Tente aumentar a cobertura de nuvens ou ajustar a data."
            )

        # ── Carregar rasters ───────────────────────────────────────────
        feedback.pushInfo("Passo 3/4 — Carregando rasters via /vsicurl/...")
        raster_rec = QgsRasterLayer(f"/vsicurl/{url_rec}", "NDVI_Recente")
        raster_old = QgsRasterLayer(f"/vsicurl/{url_old}", "NDVI_Antigo")

        if not raster_rec.isValid():
            raise QgsProcessingException(
                "Falha ao carregar a imagem recente do BDC. Verifique sua conexão com a internet."
            )
        if not raster_old.isValid():
            raise QgsProcessingException(
                "Falha ao carregar a imagem antiga do BDC. Verifique sua conexão com a internet."
            )

        # ── Estatísticas Zonais para cada raster ───────────────────────
        feedback.pushInfo("Passo 4/4 — Calculando estatísticas zonais e Delta NDVI...")

        zonal_rec = processing.run(
            "native:zonalstatisticsfb",
            {'INPUT': camada_wgs84, 'INPUT_RASTER': raster_rec,
             'RASTER_BAND': 1, 'COLUMN_PREFIX': '_rec_',
             'STATISTICS': [2], 'OUTPUT': 'memory:'},
            context=context, feedback=feedback
        )['OUTPUT']

        zonal_both = processing.run(
            "native:zonalstatisticsfb",
            {'INPUT': zonal_rec, 'INPUT_RASTER': raster_old,
             'RASTER_BAND': 1, 'COLUMN_PREFIX': '_old_',
             'STATISTICS': [2], 'OUTPUT': 'memory:'},
            context=context, feedback=feedback
        )['OUTPUT']

        # ── Scale factor (S2-16D-2 NDVI: 0.0001) ──────────────────────
        SCALE = 0.0001

        # ── Construir camada de saída ──────────────────────────────────
        camada_status = QgsVectorLayer(
            f"polygon?crs={zonal_both.crs().authid()}", "maturacao_status", "memory")
        prov = camada_status.dataProvider()
        prov.addAttributes([
            QgsField(self.OUT_COL_FAZENDA,   QVariant.String),
            QgsField(self.OUT_COL_NOME,      QVariant.String),
            QgsField(self.OUT_COL_TALHAO,    QVariant.String),
            QgsField(self.OUT_COL_AREA,      QVariant.Double),
            QgsField(self.OUT_COL_DELTA,     QVariant.Double),
            QgsField(self.OUT_COL_DATA_REC,  QVariant.String),
            QgsField(self.OUT_COL_DATA_ANT,  QVariant.String),
            QgsField(self.OUT_COL_STATUS,    QVariant.String),
            QgsField(self.OUT_COL_COR,       QVariant.String),
        ])
        camada_status.updateFields()

        # Formatar datas BR
        try:
            data_rec_br = datetime.strptime(date_rec, '%Y-%m-%d').strftime('%d/%m/%Y')
        except Exception:
            data_rec_br = date_rec
        try:
            data_old_br = datetime.strptime(date_old, '%Y-%m-%d').strftime('%d/%m/%Y')
        except Exception:
            data_old_br = date_old

        feats = []
        for f in zonal_both.getFeatures():
            if feedback.isCanceled():
                return None, None, None, None

            nf = QgsFeature(camada_status.fields())
            nf.setGeometry(f.geometry())
            nf[self.OUT_COL_FAZENDA] = self._normalize_part(f[col_mapa['fazenda']])
            nf[self.OUT_COL_NOME]    = str(f[col_mapa['nome_fazenda']]) if f[col_mapa['nome_fazenda']] else nf[self.OUT_COL_FAZENDA]
            nf[self.OUT_COL_TALHAO]  = self._normalize_part(f[col_mapa['talhao']])

            try:
                nf[self.OUT_COL_AREA] = float(f[col_mapa['area']])
            except Exception:
                nf[self.OUT_COL_AREA] = 0.0

            try:
                val_rec = float(f['_rec_mean']) * SCALE
                val_old = float(f['_old_mean']) * SCALE
                delta = val_rec - val_old
            except Exception:
                delta = 0.0

            # Clipping
            delta = max(-2.0, min(2.0, delta))

            nf[self.OUT_COL_DELTA]    = round(delta, 4)
            nf[self.OUT_COL_DATA_REC] = data_rec_br
            nf[self.OUT_COL_DATA_ANT] = data_old_br

            cor, status = self._get_color_for_delta(delta)
            nf[self.OUT_COL_STATUS] = status
            nf[self.OUT_COL_COR]    = cor
            feats.append(nf)

        prov.addFeatures(feats)

        replacements = {
            '__DATA_RECENTE__': data_rec_br,
            '__DATA_ANTIGA__':  data_old_br,
        }

        return camada_status, self._get_html_template(), replacements, "MATURACAO_DELTA"

    # ================================================================== #
    #  HTML Template
    # ================================================================== #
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
.grid-charts{display:grid;grid-template-columns:repeat(auto-fit,minmax(380px,1fr));gap:12px;margin-bottom:12px;}
.chart-container{background:#fff;padding:14px;border-radius:8px;box-shadow:0 2px 4px rgba(0,0,0,.05);min-height:340px;position:relative;}
#map{height:460px;border-radius:8px;box-shadow:0 2px 4px rgba(0,0,0,.05);border:1px solid #ddd;margin-bottom:12px;}
.alert-bdc{background-color:#e8f4fd;border-left:4px solid #2196F3;padding:10px 15px;margin-bottom:12px;border-radius:4px;font-size:13px;color:#0c5460;}
</style>
</head>
<body>
<header>
  <h2>&#127810; __TITULO__</h2>
  <div class="filters">
    <select id="fazendaFilter"></select>
    <select id="classeFilter"></select>
    <button onclick="resetFilters()">&#128260; Limpar</button>
  </div>
</header>
<div class="container">

  <div class="section-toggle" onclick="toggleSection('secKpis')">
    <span>&#128202; Indicadores de Matura\u00e7\u00e3o</span><span class="toggle-icon" id="icon-secKpis">&#9660;</span>
  </div>
  <div id="secKpis" class="collapsible">
    <div class="kpis">
      <div class="card"><strong>\u00c1rea Total (ha)</strong><div id="kpiArea" class="kpi-value">0</div></div>
      <div class="card"><strong>Delta NDVI M\u00e9dio</strong><div id="kpiDeltaMedia" class="kpi-value">0</div></div>
      <div class="card" style="border-left-color:#d7191c;"><strong>Talh\u00f5es em Matura\u00e7\u00e3o</strong><div id="kpiMaturacao" class="kpi-value">0</div></div>
      <div class="card" style="border-left-color:#1a9641;"><strong>Talh\u00f5es Vegetando</strong><div id="kpiVegetando" class="kpi-value">0</div></div>
    </div>
  </div>

  <div class="section-toggle" onclick="toggleSection('secGraficos')">
    <span>&#128200; An\u00e1lise Delta NDVI</span><span class="toggle-icon" id="icon-secGraficos">&#9660;</span>
  </div>
  <div id="secGraficos" class="collapsible">
    <div class="grid-charts">
      <div class="chart-container"><canvas id="chartClasses"></canvas></div>
      <div class="chart-container"><canvas id="chartTalhoes"></canvas></div>
    </div>
  </div>

  <div id="map"></div>

  <div class="alert-bdc">
    <strong>Fonte de Dados:</strong> Brazil Data Cube (S2-16D-2).
    Imagem Recente: <b>__DATA_RECENTE__</b> &middot; Imagem Antiga: <b>__DATA_ANTIGA__</b>.
    Delta = NDVI Recente \u2212 NDVI Antigo.
  </div>

  <div class="footer-gen">Gerado em __GERADO_EM__ &middot; Dashboards Agr\u00edcolas para QGIS</div>
</div>

<script>
const geojsonData = __GEOJSON_DATA__;
const rawData = geojsonData.features;

let map = L.map('map');
L.tileLayer('https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png',{attribution:'\u00a9 OpenStreetMap contributors'}).addTo(map);
let geoLayer, chartClassesInst=null, chartTalhoesInst=null;

function toggleSection(id){
    const el=document.getElementById(id), icon=document.getElementById('icon-'+id);
    el.classList.toggle('collapsed');
    if(icon) icon.textContent=el.classList.contains('collapsed')?'\u25b6':'\u25bc';
    if(!el.classList.contains('collapsed')) setTimeout(()=>[chartClassesInst,chartTalhoesInst].forEach(c=>c&&c.resize()),50);
}

initFilters(); updateDashboard();

function initFilters(){
    populate('fazendaFilter', 'FAZENDA', 'Todas as Fazendas');
    populate('classeFilter',  'STATUS',  'Todas as Classes');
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

    let totalArea=0, sumDelta=0, nMat=0, nVeg=0;
    let areaPorClasse={}, colorPorClasse={};
    let listTalhoes=[];

    filtered.forEach(f=>{
        const a=parseFloat(f.properties.AREA_HA||0);
        const delta=parseFloat(f.properties.DELTA_NDVI||0);
        const status=f.properties.STATUS||'N/D';
        const cor=f.properties.COR_HEX||'#999';

        totalArea+=a;
        sumDelta+=delta*a;
        if(delta<-0.05) nMat++;
        if(delta>0.05)  nVeg++;

        if(!areaPorClasse[status]){areaPorClasse[status]=0; colorPorClasse[status]=cor;}
        areaPorClasse[status]+=a;

        listTalhoes.push({
            nome:(f.properties.FAZENDA||'')+'-'+(f.properties.TALHAO||''),
            delta:delta, cor:cor
        });
    });

    document.getElementById('kpiArea').innerText=totalArea.toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2});
    document.getElementById('kpiDeltaMedia').innerText=totalArea>0?(sumDelta/totalArea).toLocaleString('pt-BR',{minimumFractionDigits:4,maximumFractionDigits:4}):'0';
    document.getElementById('kpiMaturacao').innerText=nMat;
    document.getElementById('kpiVegetando').innerText=nVeg;

    if(geoLayer) map.removeLayer(geoLayer);
    geoLayer=L.geoJSON({type:'FeatureCollection',features:filtered},{
        style:f=>({color:'#555',weight:2,opacity:1,fillColor:f.properties.COR_HEX,fillOpacity:0.8}),
        onEachFeature:(f,l)=>{
            const p=f.properties;
            l.bindPopup(`<div style="font-family:'Lato',sans-serif;font-size:13px;">
                <h4 style="margin:0 0 8px 0;font-weight:300;font-size:15px;">${p.FAZENDA||''} \u2014 ${p.NOME_FAZENDA||'N/I'}</h4>
                <b>Talh\u00e3o:</b> ${p.TALHAO||'-'}<br>
                <b>Delta NDVI:</b> <span style="color:${p.COR_HEX};font-weight:700;">${parseFloat(p.DELTA_NDVI||0).toLocaleString('pt-BR',{minimumFractionDigits:4,maximumFractionDigits:4})}</span><br>
                <b>Classe:</b> ${p.STATUS||'-'}<br>
                <b>Img Recente:</b> ${p.DATA_RECENTE||'-'} &middot; <b>Img Antiga:</b> ${p.DATA_ANTIGA||'-'}<br>
                <b>\u00c1rea:</b> ${parseFloat(p.AREA_HA||0).toLocaleString('pt-BR',{minimumFractionDigits:2,maximumFractionDigits:2})} ha
                </div>`);
        }
    }).addTo(map);
    if(filtered.length>0) map.fitBounds(geoLayer.getBounds());

    // Gráfico 1: Área por Classe
    if(chartClassesInst) chartClassesInst.destroy();
    const ordClasses=['Matura\u00e7\u00e3o Intensa (\u0394 \u2264 \u22120.15)','Matura\u00e7\u00e3o Moderada (\u22120.15 < \u0394 \u2264 \u22120.05)','Est\u00e1vel (\u22120.05 < \u0394 \u2264 0.05)','Vegeta\u00e7\u00e3o Crescendo (0.05 < \u0394 \u2264 0.15)','Vegeta\u00e7\u00e3o Intensa (\u0394 > 0.15)'];
    const clLabels=Object.keys(areaPorClasse).sort((a,b)=>{
        let ia=ordClasses.indexOf(a),ib=ordClasses.indexOf(b);
        if(ia===-1)ia=99;if(ib===-1)ib=99;return ia-ib;
    });
    chartClassesInst=new Chart(document.getElementById('chartClasses'),{
        type:'bar',
        data:{labels:clLabels,datasets:[{label:'\u00c1rea (ha)',data:clLabels.map(c=>areaPorClasse[c]),backgroundColor:clLabels.map(c=>colorPorClasse[c]),borderRadius:4}]},
        options:{responsive:true,maintainAspectRatio:false,
            plugins:{title:{display:true,text:'\u00c1rea por Classe de Matura\u00e7\u00e3o (ha)',font:{size:14},color:'#333'},legend:{display:false}},
            scales:{y:{beginAtZero:true,title:{display:true,text:'\u00c1rea (ha)'}}}
        }
    });

    // Gráfico 2: Top talhões por Delta (mais negativos primeiro = maturando mais)
    if(chartTalhoesInst) chartTalhoesInst.destroy();
    listTalhoes.sort((a,b)=>a.delta-b.delta);
    const top=listTalhoes.slice(0,15);
    chartTalhoesInst=new Chart(document.getElementById('chartTalhoes'),{
        type:'bar',
        data:{labels:top.map(t=>t.nome),datasets:[{label:'Delta NDVI',data:top.map(t=>t.delta),backgroundColor:top.map(t=>t.cor),borderRadius:3}]},
        options:{indexAxis:'y',responsive:true,maintainAspectRatio:false,
            plugins:{title:{display:true,text:'Top 15 Talh\u00f5es (Maior Queda de NDVI)',font:{size:14},color:'#333'},legend:{display:false}},
            scales:{x:{title:{display:true,text:'Delta NDVI'}}}
        }
    });
}
</script>
</body>
</html>"""
