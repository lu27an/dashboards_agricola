# Dashboards Agrícolas — Plugin QGIS

Plugin para geração de **dashboards HTML interativos** de monitoramento agrícola diretamente do QGIS.
Cada dashboard é um arquivo `.html` standalone — abre em qualquer navegador, sem servidor, sem internet.

---

## Dashboards disponíveis

| Dashboard | Ícone | Entrada | O que mostra |
|---|---|---|---|
| **Planejamento de Voo** | ✈️ | Polígonos + Planilha | Status da janela ideal pós-plantio por talhão |
| **Variedades e Estágios** | 🌱 | Polígonos | Distribuição de variedades e estágios fenológicos |
| **Restituição de Linhas** | 📐 | Polígonos | Talhões com/sem restituição, por estágio |
| **Situação dos Talhões** | 📋 | Polígonos + Planilha | Acompanhamento cultural (CP, 1C, Reforma, etc.) |
| **NDVI / EVI (Automático)** | 🛰️ | Polígonos | Busca NDVI/EVI automático no Brazil Data Cube (Sentinel-2) |
| **Maturação (Delta NDVI)** | 🍂 | Polígonos | Diferença de vigor entre duas datas para avaliar secagem |
| **Infestações** | 🌿 | Polígonos + Planilha | Pressão de plantas daninhas (Folha Larga e Estreita) |

Todos os dashboards incluem: mapa Leaflet, gráficos Chart.js, filtros dinâmicos, KPIs de área,
título personalizável, paletas de cores, fonte Lato e rodapé com data/hora de geração.

---

## Instalação

### Via repositório QGIS (recomendado)
1. Abra o QGIS → **Plugins → Gerenciar e Instalar Plugins**
2. Busque por **Dashboards Agrícolas**
3. Clique em **Instalar**

### Instalação manual
1. Baixe ou clone este repositório: `https://github.com/lu27an/dashboards_agricola`
2. Copie a pasta `dashboards_agricolas` para o diretório de plugins do QGIS:
   - **Windows:** `C:\Users\<usuário>\AppData\Roaming\QGIS\QGIS3\profiles\default\python\plugins\`
   - **Linux:** `~/.local/share/QGIS/QGIS3/profiles/default/python/plugins/`
   - **macOS:** `~/Library/Application Support/QGIS/QGIS3/profiles/default/python/plugins/`
3. No QGIS: **Plugins → Gerenciar e Instalar Plugins → Instalados**
4. Ative **Dashboards Agrícolas**

---

## Detalhes dos Dashboards

### ✈️ Planejamento de Voo
Une a camada de polígonos (talhões) com uma planilha de datas de plantio e classifica cada
talhão pela janela ideal de mapeamento aéreo (dias pós-plantio).
- **Entradas:** Polígonos (Fazenda, Talhão) + Planilha (Data de Plantio).
- **Status:** Verde (Ideal), Amarelo (Aguardando), Vermelho (Encerrada).

### 🌱 Variedades e Estágios
Focado na distribuição espacial das culturas.
- **Entradas:** Polígonos com campos de Variedade e Estágio Fenológico.
- **Visualização:** Paleta automática de até 40 cores, ranking de variedades.

### 📐 Restituição de Linhas
Avaliação de qualidade de plantio/restituição.
- **Entradas:** Polígonos com campo de status de restituição (ex: 2LIN, ADEF).
- **Visualização:** Gráfico de pizza (Com vs Sem Restituição) e barras por estágio.

### 📋 Situação dos Talhões
Acompanhamento do ciclo cultural completo.
- **Entradas:** Polígonos + Planilha com campo de Situação (ex: CP, 1C, Reforma).
- **Visualização:** Gráfico de área por situação e filtros cruzados por estágio.

### 🛰️ NDVI / EVI (Automático via BDC)
Monitoramento de biomassa sem necessidade de carregar imagens locais.
- **Como funciona:** O plugin consulta o **Brazil Data Cube (INPE)**, baixa o recorte Sentinel-2 (16 dias) e calcula a média por talhão.
- **Parâmetros:** Data de busca, % máxima de nuvens e limiares de classificação.

### 🍂 Maturação (Delta NDVI)
Identifica áreas em processo de secagem para colheita.
- **Como funciona:** Compara duas imagens NDVI do BDC em datas diferentes.
- **Delta = Recente - Antigo:** Valores negativos indicam maturação/perda de vigor.

### 🌿 Infestações de Plantas Daninhas
Gestão de mato-competição.
- **Entradas:** Planilha com níveis de infestação (AL, ME, BA) para Folha Larga e Estreita.
- **Visualização:** Mapa de severidade, ranking de espécies e resumo executivo.

---

## Projeção e área

A área é calculada automaticamente em hectares usando **SIRGAS 2000** (datum oficial IBGE),
com zona UTM detectada pelo centróide da camada.

---

## Estrutura do plugin

```
dashboards_agricolas/
├── __init__.py               → Ponto de entrada do plugin
├── plugin_main.py            → Classe principal (registra o provider)
├── processing_provider.py    → Provider de Processing (registra os 7 algoritmos)
├── dashboard_base.py         → Classe base com lógica compartilhada
├── dashboard_voo.py          → Planejamento de Voo
├── dashboard_variedades.py   → Variedades e Estágios
├── dashboard_restituicao.py  → Restituição de Linhas
├── dashboard_situacao.py     → Situação dos Talhões
├── dashboard_ndvi.py         → NDVI / EVI (Automático)
├── dashboard_maturacao.py    → Maturação (Delta NDVI)
├── dashboard_infestacoes.py  → Infestações
├── metadata.txt              → Metadados do plugin (QGIS)
├── icon.png                  → Ícone 32×32px
└── README.md                 → Este arquivo
```

---

## Desenvolvimento

Para recarregar o plugin sem reiniciar o QGIS:
1. Instale o plugin **Plugin Reloader**
2. Configure-o para recarregar `dashboards_agricolas`

---

## Licença

GNU General Public License v2 ou superior
