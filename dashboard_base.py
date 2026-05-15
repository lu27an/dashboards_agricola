# -*- coding: utf-8 -*-
"""
DashboardBase — Classe base abstrata para os dashboards agrícolas.

Concentra toda a lógica compartilhada entre os três dashboards:
  - Parâmetros comuns (polígonos, planilha, área, simplificação, título)
  - Chave composta FAZENDA+TALHAO
  - SIRGAS 2000 automático por centróide
  - Junção manual em memória com diagnóstico detalhado
  - Correção de geometrias, cálculo de área, reprojeção WGS 84
  - Conversão de serial Excel para data
  - Escrita do HTML com paleta, fontes Lato, timestamp e título dinâmico

Cada dashboard filho implementa apenas:
  - initAlgorithm_especifico()  → parâmetros exclusivos do tipo
  - _build_lookup_table()       → montar dicionário de junção (REQUIRES_TABLE=True)
  - _required_extra_fields()    → campos adicionais obrigatórios
  - _build_status_layer()       → classificar e colorir os talhões
  - _get_html_template()        → HTML específico de cada dashboard
  - name / displayName / shortHelpString → metadados
"""

import os
import traceback
from datetime import datetime, date as date_type
import subprocess
import sys
import math

from qgis.PyQt.QtCore import QVariant, QDate
from qgis.core import (
    QgsProcessing,
    QgsProcessingAlgorithm,
    QgsProcessingException,
    QgsProcessingParameterVectorLayer,
    QgsProcessingParameterField,
    QgsProcessingParameterNumber,
    QgsProcessingParameterString,
    QgsProcessingParameterEnum,
    QgsProcessingParameterFolderDestination,
    QgsProcessingOutputHtml,
    QgsVectorFileWriter,
    QgsCoordinateReferenceSystem,
    QgsField,
    QgsVectorLayer,
    QgsFeature,
    QgsFields,
    QgsCoordinateTransform,
    QgsMessageLog,
    Qgis
)
import processing

# Data-base do Excel (serial 0 = 30/12/1899 no modo Windows)
_EXCEL_EPOCH = datetime(1899, 12, 30)


class DashboardBase(QgsProcessingAlgorithm):
    """Classe base abstrata — não instanciar diretamente."""

    # ------------------------------------------------------------------ #
    #  True  → dashboard com join (polígonos + planilha) ex: Voo
    #  False → todos os dados já nos polígonos ex: Variedades, Restituição
    # ------------------------------------------------------------------ #
    REQUIRES_TABLE = True

    # ------------------------------------------------------------------ #
    #  Parâmetros comuns
    # ------------------------------------------------------------------ #
    INPUT_POLYGONS          = 'INPUT_POLYGONS'
    POLY_FIELD_FAZENDA      = 'POLY_FIELD_FAZENDA'
    POLY_FIELD_TALHAO       = 'POLY_FIELD_TALHAO'
    POLY_FIELD_NOME_FAZENDA = 'POLY_FIELD_NOME_FAZENDA'
    POLY_FIELD_AREA         = 'POLY_FIELD_AREA'
    INPUT_TABLE             = 'INPUT_TABLE'
    TABLE_FIELD_FAZENDA     = 'TABLE_FIELD_FAZENDA'
    TABLE_FIELD_TALHAO      = 'TABLE_FIELD_TALHAO'
    TABLE_FIELD_AREA        = 'TABLE_FIELD_AREA'
    DASHBOARD_TITLE         = 'DASHBOARD_TITLE'
    PALETTE_CHOICE          = 'PALETTE_CHOICE'
    SIMPLIFY_TOLERANCE      = 'SIMPLIFY_TOLERANCE'
    OUTPUT_FOLDER           = 'OUTPUT_FOLDER'
    OUTPUT_HTML             = 'OUTPUT_HTML'

    # Paletas: (primária, secundária, label no dropdown)
    PALETAS = [
        ('#1A3A5C', '#5B9BD5', '🔵 Azul  — Dark Blue / Light Blue'),
        ('#1B5E20', '#81C784', '🟢 Verde — Dark Green / Light Green'),
        ('#E65100', '#FFB74D', '🟠 Laranja — Dark Orange / Light Orange'),
        ('#37474F', '#90A4AE', '⬛ Cinza — Dark Grey / Light Grey'),
    ]

    # Colunas fixas de saída (presentes em todos os GeoJSONs gerados)
    OUT_COL_FAZENDA = 'FAZENDA'
    OUT_COL_NOME    = 'NOME_FAZENDA'
    OUT_COL_TALHAO  = 'TALHAO'
    OUT_COL_AREA    = 'AREA_HA'
    OUT_COL_STATUS  = 'STATUS'
    OUT_COL_COR     = 'COR_HEX'

    # ================================================================== #
    #  initAlgorithm — parâmetros comuns + hook para específicos
    # ================================================================== #
    def initAlgorithm(self, config=None):

        # ── Polígonos ──────────────────────────────────────────────────
        self.addParameter(QgsProcessingParameterVectorLayer(
            self.INPUT_POLYGONS,
            '🗺️  Camada de Talhões (polígonos)',
            [QgsProcessing.TypeVectorPolygon]
        ))
        self.addParameter(QgsProcessingParameterField(
            self.POLY_FIELD_FAZENDA,
            'Campo: Código / ID da Fazenda',
            parentLayerParameterName=self.INPUT_POLYGONS,
            type=QgsProcessingParameterField.Any
        ))
        self.addParameter(QgsProcessingParameterField(
            self.POLY_FIELD_TALHAO,
            'Campo: Número do Talhão',
            parentLayerParameterName=self.INPUT_POLYGONS,
            type=QgsProcessingParameterField.Any
        ))
        self.addParameter(QgsProcessingParameterField(
            self.POLY_FIELD_NOME_FAZENDA,
            'Campo: Nome por Extenso da Fazenda — opcional, usado no popup do mapa',
            parentLayerParameterName=self.INPUT_POLYGONS,
            type=QgsProcessingParameterField.Any,
            optional=True
        ))
        self.addParameter(QgsProcessingParameterField(
            self.POLY_FIELD_AREA,
            'Campo: Área (ha) — opcional, calculada automaticamente se não informado',
            parentLayerParameterName=self.INPUT_POLYGONS,
            type=QgsProcessingParameterField.Numeric,
            optional=True
        ))

        # ── Planilha — apenas para dashboards com join ─────────────────
        if self.REQUIRES_TABLE:
            self.addParameter(QgsProcessingParameterVectorLayer(
                self.INPUT_TABLE,
                '📋  Planilha de Dados (CSV, XLSX, ODS...)',
                [QgsProcessing.TypeVector]
            ))
            self.addParameter(QgsProcessingParameterField(
                self.TABLE_FIELD_FAZENDA,
                'Campo: Código / ID da Fazenda (na Planilha)',
                parentLayerParameterName=self.INPUT_TABLE,
                type=QgsProcessingParameterField.Any
            ))
            self.addParameter(QgsProcessingParameterField(
                self.TABLE_FIELD_TALHAO,
                'Campo: Número do Talhão (na Planilha)',
                parentLayerParameterName=self.INPUT_TABLE,
                type=QgsProcessingParameterField.Any
            ))
            self.addParameter(QgsProcessingParameterField(
                self.TABLE_FIELD_AREA,
                'Campo: Área (ha) na Planilha — opcional, tem prioridade sobre o campo dos polígonos',
                parentLayerParameterName=self.INPUT_TABLE,
                type=QgsProcessingParameterField.Numeric,
                optional=True
            ))

        # ── Parâmetros específicos do dashboard filho ──────────────────
        self.initAlgorithm_especifico(config)

        # ── Aparência e saída ──────────────────────────────────────────
        self.addParameter(QgsProcessingParameterString(
            self.DASHBOARD_TITLE,
            '✏️  Título do Dashboard — aparece no cabeçalho e na aba do navegador',
            optional=True,
            defaultValue=''
        ))
        self.addParameter(QgsProcessingParameterEnum(
            self.PALETTE_CHOICE,
            '🎨  Paleta de Cores',
            options=[p[2] for p in self.PALETAS],
            defaultValue=0
        ))
        self.addParameter(QgsProcessingParameterNumber(
            self.SIMPLIFY_TOLERANCE,
            '⚡  Velocidade de carregamento do mapa  '
            '(0 = qualidade máxima | 1–5 = carregamento mais rápido)',
            type=QgsProcessingParameterNumber.Double,
            defaultValue=0.5,
            minValue=0.0,
            maxValue=20.0
        ))
        self.addParameter(QgsProcessingParameterFolderDestination(
            self.OUTPUT_FOLDER,
            '📁  Pasta de Saída para o arquivo HTML'
        ))
        self.addOutput(QgsProcessingOutputHtml(
            self.OUTPUT_HTML,
            'Dashboard HTML gerado'
        ))

    def initAlgorithm_especifico(self, config):
        """Hook para parâmetros exclusivos do dashboard filho."""
        pass

    # ================================================================== #
    #  Métodos auxiliares compartilhados
    # ================================================================== #

    def _normalize_part(self, value):
        """Normaliza parte da chave composta: remove decimais espúrios e espaços."""
        if value is None:
            return ""
        try:
            return str(int(float(value))).strip()
        except (ValueError, TypeError):
            return str(value).strip()

    def _build_key(self, fazenda_val, talhao_val):
        """
        Chave composta FAZENDA+TALHAO.
        Ex: fazenda 31001 + talhão 101 → '31001101'
        """
        pf = self._normalize_part(fazenda_val)
        pt = self._normalize_part(talhao_val)
        if not pf or not pt:
            return ""
        return pf + pt

    def _parse_date(self, date_value):
        """
        Converte vários formatos de data para objeto date do Python.
        Suporta: QDate, ISO 8601 com ou sem hora, formatos BR/US,
        e serial numérico do Excel (ex: 45678 → 14/01/2025).
        """
        if not date_value:
            return None

        # QDate do Qt
        if isinstance(date_value, QDate):
            return date_value.toPyDate() if date_value.isValid() else None

        # Serial numérico do Excel (int ou float sem separadores)
        try:
            serial = float(date_value)
            if 1 <= serial <= 2958465:   # intervalo válido: 1900–9999
                converted = (_EXCEL_EPOCH + __import__('datetime').timedelta(days=serial)).date()
                return converted
        except (ValueError, TypeError):
            pass

        # String — normaliza removendo componente de hora
        date_str = str(date_value).strip().split('T')[0].split(' ')[0]
        for fmt in ['%Y/%m/%d', '%d/%m/%Y', '%Y-%m-%d', '%d-%m-%Y']:
            try:
                return datetime.strptime(date_str, fmt).date()
            except ValueError:
                continue
        return None

    def _get_sirgas_crs(self, layer, context, feedback):
        """
        Detecta zona UTM pelo centróide e retorna (QgsCoordinateReferenceSystem, zona_desc).
        Sul  (18S–25S): EPSG 31978–31985 | Norte(19N–22N): EPSG 31972–31975
        Fallback: EPSG:31983 (UTM 23S)
        zona_desc é usado no reporte do cálculo de área.
        """
        try:
            centroid = layer.extent().center()
            transform = QgsCoordinateTransform(
                layer.crs(),
                QgsCoordinateReferenceSystem("EPSG:4674"),
                context.transformContext()
            )
            c = transform.transform(centroid)
            lon, lat = c.x(), c.y()
            zone = math.floor((lon + 180) / 6) + 1
            hemi = 'S' if lat < 0 else 'N'

            if lat < 0:
                table = {18:31978, 19:31979, 20:31980, 21:31981,
                         22:31982, 23:31983, 24:31984, 25:31985}
            else:
                table = {19:31972, 20:31973, 21:31974, 22:31975}

            epsg = table.get(zone)
            if epsg:
                crs = QgsCoordinateReferenceSystem(f"EPSG:{epsg}")
                if crs.isValid():
                    zona_desc = f"UTM {zone}{hemi} · EPSG:{epsg}"
                    feedback.pushInfo(
                        f"Projeção detectada: SIRGAS 2000 / {zona_desc} "
                        f"(centróide lon={lon:.2f}°, lat={lat:.2f}°)"
                    )
                    return crs, zona_desc

            feedback.pushWarning(
                f"Zona UTM {zone} fora do mapeamento SIRGAS. "
                f"Usando fallback EPSG:31983 (UTM 23S)."
            )
        except Exception as e:
            feedback.pushWarning(f"Falha ao detectar CRS SIRGAS: {e}. Usando EPSG:31983.")

        return QgsCoordinateReferenceSystem("EPSG:31983"), "UTM 23S · EPSG:31983 (fallback)"

    def _open_folder(self, path):
        """Abre a pasta de saída no explorador do sistema operacional."""
        try:
            if sys.platform == 'win32':
                os.startfile(os.path.realpath(path))
            elif sys.platform == 'darwin':
                subprocess.run(['open', path], timeout=5)
            else:
                subprocess.run(['xdg-open', path], timeout=5)
        except Exception as e:
            QgsMessageLog.logMessage(
                f"Não foi possível abrir a pasta: {e}", "Dashboard", Qgis.Warning
            )

    # ================================================================== #
    #  Pipeline de processamento
    # ================================================================== #

    def _join_layers(self, polygons_layer, lookup_table,
                     poly_field_fazenda, poly_field_talhao,
                     table_layer, feedback):
        """
        Junção manual em memória por chave composta FAZENDA+TALHAO.
        - Avisa sobre colisão de nomes de campos
        - Mensagem de erro diagnóstica mostra exemplos reais das chaves
        Retorna camada unida ou lança Exception.
        """
        poly_field_names  = polygons_layer.fields().names()
        table_field_names = table_layer.fields().names()

        # Detectar colisões de nomes (campos existentes em ambas as camadas)
        colisoes = [n for n in table_field_names if n in poly_field_names]
        if colisoes:
            feedback.pushWarning(
                f"Campos com nomes iguais em polígonos e planilha "
                f"(a versão da planilha será ignorada): {', '.join(colisoes)}"
            )

        final_fields = QgsFields()
        final_fields.extend(polygons_layer.fields())
        for field in table_layer.fields():
            if field.name() not in poly_field_names:
                final_fields.append(QgsField(
                    field.name(), field.type(), field.typeName(),
                    field.length(), field.precision(), field.comment()
                ))

        camada_unida = QgsVectorLayer(
            f"Polygon?crs={polygons_layer.crs().authid()}", "camada_unida", "memory"
        )
        provider = camada_unida.dataProvider()
        provider.addAttributes(final_fields)
        camada_unida.updateFields()

        features_to_add = []
        sem_match = 0
        exemplos_sem_match = []   # primeiros 3 exemplos de chave sem correspondência

        for poly_feat in polygons_layer.getFeatures():
            if feedback.isCanceled():
                feedback.pushInfo("Processamento cancelado pelo usuário.")
                return None

            chave = self._build_key(
                poly_feat[poly_field_fazenda],
                poly_feat[poly_field_talhao]
            )
            if chave in lookup_table:
                table_feat = lookup_table[chave]
                new_feat = QgsFeature(final_fields)
                new_feat.setGeometry(poly_feat.geometry())
                for f in polygons_layer.fields():
                    new_feat[f.name()] = poly_feat.attribute(f.name())
                for f in table_layer.fields():
                    if f.name() not in poly_field_names:
                        new_feat[f.name()] = table_feat.attribute(f.name())
                features_to_add.append(new_feat)
            else:
                sem_match += 1
                if len(exemplos_sem_match) < 3 and chave:
                    exemplos_sem_match.append(
                        f"'{poly_feat[poly_field_fazenda]}'+'{poly_feat[poly_field_talhao]}'→'{chave}'"
                    )

        provider.addFeatures(features_to_add)

        if sem_match > 0:
            feedback.pushWarning(
                f"{sem_match} polígono(s) sem correspondência na planilha — "
                f"ignorados. Exemplos de chave não encontrada: "
                f"{'; '.join(exemplos_sem_match)}"
            )

        if camada_unida.featureCount() == 0:
            # Amostrar chaves da planilha para diagnóstico
            chaves_planilha = list(lookup_table.keys())[:3]
            raise QgsProcessingException(
                f"Nenhuma correspondência encontrada entre polígonos e planilha.\n"
                f"Chaves tentadas nos polígonos (ex): {'; '.join(exemplos_sem_match) or 'nenhuma chave válida gerada'}\n"
                f"Chaves disponíveis na planilha (ex): {'; '.join(chaves_planilha)}\n"
                f"Dica: a chave é FAZENDA+TALHAO concatenados — ex: fazenda '31001' + talhão '101' = '31001101'."
            )

        feedback.pushInfo(
            f"Junção concluída — {camada_unida.featureCount()} talhão(ões) correspondido(s)."
        )
        return camada_unida

    def _fix_and_reproject(self, camada, sirgas_crs, context, feedback):
        """Corrige geometrias inválidas e reprojeta para SIRGAS 2000."""
        camada_ok = processing.run(
            "native:fixgeometries",
            {"INPUT": camada, "OUTPUT": "memory:"},
            context=context, feedback=feedback
        )["OUTPUT"]
        return processing.run(
            "native:reprojectlayer",
            {"INPUT": camada_ok, "TARGET_CRS": sirgas_crs, "OUTPUT": "memory:"},
            context=context, feedback=feedback
        )["OUTPUT"]

    def _ensure_area(self, camada, poly_field_area, table_field_area,
                     zona_desc, context, feedback):
        """
        Garante coluna de área em hectares com 3 níveis de prioridade:
          1. Campo da planilha (TABLE_FIELD_AREA) — prioridade máxima
          2. Campo do polígono (POLY_FIELD_AREA)  — segunda opção
          3. Cálculo automático via SIRGAS 2000   — sempre métrico, nunca falha
        Nos casos 1 e 2: warn para confirmar que o valor está em ha.
        No caso 3: camada já está em zona_desc (metros) → /10000 = ha garantido.
        """
        campos = camada.fields().names()

        # ── Prioridade 1: campo da planilha ────────────────────────────
        if table_field_area and table_field_area in campos:
            feedback.pushInfo(
                f"Área: usando campo '{table_field_area}' da planilha (prioridade 1)."
            )
            feedback.pushWarning(
                f"Verifique se '{table_field_area}' está em hectares (ha) — "
                f"o plugin usa o valor como está, sem conversão."
            )
            return camada, table_field_area

        if table_field_area and table_field_area not in campos:
            feedback.pushWarning(
                f"Campo de área '{table_field_area}' não encontrado na planilha. "
                f"Tentando campo dos polígonos."
            )

        # ── Prioridade 2: campo do polígono ────────────────────────────
        if poly_field_area and poly_field_area in campos:
            feedback.pushInfo(
                f"Área: usando campo '{poly_field_area}' dos polígonos (prioridade 2)."
            )
            feedback.pushWarning(
                f"Verifique se '{poly_field_area}' está em hectares (ha) — "
                f"o plugin usa o valor como está, sem conversão."
            )
            return camada, poly_field_area

        if poly_field_area and poly_field_area not in campos:
            feedback.pushWarning(
                f"Campo de área '{poly_field_area}' não encontrado nos polígonos. "
                f"Calculando automaticamente."
            )

        # ── Prioridade 3: cálculo automático — métrico garantido ───────
        feedback.pushInfo(
            f"Área: cálculo automático sobre SIRGAS 2000 / {zona_desc} "
            f"(unidade métrica: m² → ha = area($geometry) / 10000)."
        )
        nome = self.OUT_COL_AREA
        camada_com_area = processing.run(
            "native:fieldcalculator",
            {
                'INPUT':           camada,
                'FIELD_NAME':      nome,
                'FIELD_TYPE':      0,
                'FIELD_LENGTH':    12,
                'FIELD_PRECISION': 4,
                'FORMULA':         'area($geometry) / 10000',
                'OUTPUT':          'memory:'
            },
            context=context, feedback=feedback
        )['OUTPUT']
        feedback.pushInfo(
            f"✔ Área calculada em ha — SIRGAS 2000 / {zona_desc}."
        )
        return camada_com_area, nome

    def _simplify_and_wgs84(self, camada, simplify_tolerance, context, feedback):
        """Simplifica geometrias (opcional) e reprojeta para WGS 84."""
        if simplify_tolerance > 0:
            feedback.pushInfo(
                f"Otimizando geometrias para o navegador (tolerância {simplify_tolerance}m)..."
            )
            camada = processing.run(
                "native:simplifygeometries",
                {"INPUT": camada, "METHOD": 0,
                 "TOLERANCE": simplify_tolerance, "OUTPUT": "memory:"},
                context=context, feedback=feedback
            )["OUTPUT"]

        feedback.pushInfo("Reprojetando para WGS 84 (padrão web)...")
        return processing.run(
            "native:reprojectlayer",
            {"INPUT": camada,
             "TARGET_CRS": QgsCoordinateReferenceSystem("EPSG:4326"),
             "OUTPUT": "memory:"},
            context=context, feedback=feedback
        )["OUTPUT"]

    def _get_palette_css(self, palette_index):
        """
        Bloco <link>+<style> com paleta de cores e fontes Lato.
        Injetado antes de </head> em todos os dashboards.
        """
        primary, secondary, _ = self.PALETAS[palette_index]
        return f"""
<link rel="preconnect" href="https://fonts.googleapis.com">
<link href="https://fonts.googleapis.com/css2?family=Lato:wght@300;400;700&display=swap" rel="stylesheet">
<style>
    /* ── Paleta injetada pelo QGIS ─────────────────────────── */
    :root {{
        --color-primary:           {primary};
        --color-secondary:         {secondary};
        --color-primary-navy-blue: {primary};
        --font-family-base:        'Lato', sans-serif;
    }}
    /* ── Tipografia Lato ──────────────────────────────────── */
    body                       {{ font-family: 'Lato', sans-serif; font-weight: 400; }}
    h1, h2                     {{ font-family: 'Lato', sans-serif; font-weight: 300; }}
    h3, h4, .kpi-label,
    .card strong, strong, b    {{ font-family: 'Lato', sans-serif; font-weight: 700; }}
    /* ── Estrutura visual ─────────────────────────────────── */
    header                     {{ background: {primary} !important; }}
    .kpi .value,
    .card .kpi-value           {{ color: {primary} !important; }}
    .card                      {{ border-left-color: {secondary} !important; }}
    .filters button            {{ background: {primary} !important; color: #fff !important; }}
    /* ── Rodapé ───────────────────────────────────────────── */
    .footer-gen {{
        text-align: center;
        font-size: 11px;
        color: #999;
        padding: 8px 0 12px 0;
        border-top: 1px solid #e0e0e0;
        margin-top: 12px;
    }}
    /* ── Botão Exportar PDF ────────────────────────────────── */
    .btn-pdf {{
        position: fixed;
        bottom: 18px;
        right: 18px;
        z-index: 9999;
        background: {primary};
        color: #fff;
        border: none;
        border-radius: 8px;
        padding: 10px 18px;
        font-size: 13px;
        font-weight: 700;
        cursor: pointer;
        box-shadow: 0 3px 8px rgba(0,0,0,.25);
        font-family: 'Lato', sans-serif;
    }}
    .btn-pdf:hover {{ opacity: 0.9; }}
    /* ── Impressão / PDF (A4) ─────────────────────────────── */
    @media print {{
        @page {{ size: A4 landscape; margin: 8mm; }}
        body {{ background: #fff !important; -webkit-print-color-adjust: exact; print-color-adjust: exact; }}
        header {{ position: relative !important; }}
        .btn-pdf, .filters, .section-toggle {{ display: none !important; }}
        .collapsible {{ display: block !important; }}
        .container {{ max-width: 100% !important; padding: 0 !important; }}
        .kpis {{ grid-template-columns: repeat(4, 1fr) !important; }}
        .grid-charts {{ grid-template-columns: 1fr 1fr !important; }}
        .chart-container, #map {{ break-inside: avoid; page-break-inside: avoid; }}
        #map {{ height: 380px !important; }}
        .card {{ box-shadow: none !important; border: 1px solid #ddd; }}
    }}
</style>"""

    def _write_html(self, camada, pasta_saida, prefixo,
                    template, replacements, context, feedback,
                    palette_index=0, titulo=''):
        """
        Grava GeoJSON, substitui placeholders, injeta paleta/fontes/rodapé e salva HTML.
        Placeholders reservados (injetados aqui, não nos filhos):
          __GEOJSON_DATA__   → dados geográficos
          __TITULO__         → título do dashboard
          __GERADO_EM__      → data/hora de geração (visível no rodapé)
        Retorna o caminho do arquivo HTML gerado.
        """
        if not os.path.exists(pasta_saida):
            os.makedirs(pasta_saida)

        # Gravar GeoJSON temporário
        temp_path = os.path.join(pasta_saida, "_temp_dashboard.geojson")
        options = QgsVectorFileWriter.SaveVectorOptions()
        options.driverName   = "GeoJSON"
        options.fileEncoding = "UTF-8"
        err_code, err_msg, _, _ = QgsVectorFileWriter.writeAsVectorFormatV3(
            camada, temp_path, context.transformContext(), options
        )
        if err_code != QgsVectorFileWriter.NoError:
            raise QgsProcessingException(f"Não foi possível gravar o arquivo de dados geográficos (código {err_code}): {err_msg}")

        with open(temp_path, 'r', encoding='utf-8') as f:
            geojson_data = f.read()
        os.remove(temp_path)

        # Timestamp legível para o rodapé
        now            = datetime.now()
        timestamp_file = now.strftime('%Y%m%d_%H%M%S')
        timestamp_br   = now.strftime('%d/%m/%Y às %H:%M')

        # Substituições padrão
        html_final = template.replace("__GEOJSON_DATA__", geojson_data)
        html_final = html_final.replace("__TITULO__",     titulo or prefixo.replace('_', ' ').title())
        html_final = html_final.replace("__GERADO_EM__",  timestamp_br)

        # Substituições específicas de cada dashboard filho
        for placeholder, valor in replacements.items():
            html_final = html_final.replace(placeholder, valor)

        # Injetar paleta + fontes Lato antes de </head>
        palette_css = self._get_palette_css(palette_index)
        html_final  = html_final.replace("</head>", f"{palette_css}\n</head>")

        # Injetar botão flutuante de Exportar PDF antes de </body>
        btn_pdf = '<button class="btn-pdf" onclick="window.print()">\U0001f5a8\ufe0f Exportar PDF</button>'
        html_final = html_final.replace("</body>", f"{btn_pdf}\n</body>")

        # Salvar com timestamp no nome
        html_path = os.path.join(pasta_saida, f"{prefixo}_{timestamp_file}.html")
        with open(html_path, 'w', encoding='utf-8') as f:
            f.write(html_final)

        return html_path

    # ================================================================== #
    #  processAlgorithm — orquestrador central
    # ================================================================== #
    def processAlgorithm(self, parameters, context, feedback):
        try:
            feedback.pushInfo(f"▶ Iniciando: {self.displayName()}...")
            feedback.setProgress(0)

            # ── Leitura de parâmetros comuns ───────────────────────────
            polygons_layer          = self.parameterAsVectorLayer(parameters, self.INPUT_POLYGONS, context)
            poly_field_fazenda      = self.parameterAsString(parameters, self.POLY_FIELD_FAZENDA, context)
            poly_field_talhao       = self.parameterAsString(parameters, self.POLY_FIELD_TALHAO, context)
            poly_field_nome_fazenda = self.parameterAsString(parameters, self.POLY_FIELD_NOME_FAZENDA, context)
            poly_field_area         = self.parameterAsString(parameters, self.POLY_FIELD_AREA, context)
            simplify_tolerance      = self.parameterAsDouble(parameters, self.SIMPLIFY_TOLERANCE, context)
            pasta_saida             = self.parameterAsString(parameters, self.OUTPUT_FOLDER, context)
            palette_index           = self.parameterAsInt(parameters, self.PALETTE_CHOICE, context)
            titulo                  = self.parameterAsString(parameters, self.DASHBOARD_TITLE, context).strip()

            # ── 1 e 2: Lookup + Junção ─────────────────────────────────
            if self.REQUIRES_TABLE:
                table_layer         = self.parameterAsVectorLayer(parameters, self.INPUT_TABLE, context)
                table_field_fazenda = self.parameterAsString(parameters, self.TABLE_FIELD_FAZENDA, context)
                table_field_talhao  = self.parameterAsString(parameters, self.TABLE_FIELD_TALHAO, context)
                table_field_area    = self.parameterAsString(parameters, self.TABLE_FIELD_AREA, context)

                feedback.pushInfo(
                    f"Chave de junção: polígonos [{poly_field_fazenda}+{poly_field_talhao}]"
                    f"  ↔  planilha [{table_field_fazenda}+{table_field_talhao}]"
                )
                feedback.pushInfo("1/7 ── Lendo planilha e montando dicionário de junção...")
                lookup_table = self._build_lookup_table(
                    parameters, context, feedback,
                    table_layer, table_field_fazenda, table_field_talhao
                )
                if lookup_table is None:
                    return {}
                feedback.setProgress(15)

                feedback.pushInfo("2/7 ── Realizando junção por chave composta...")
                camada_para_processar = self._join_layers(
                    polygons_layer, lookup_table,
                    poly_field_fazenda, poly_field_talhao,
                    table_layer, feedback
                )
                if camada_para_processar is None:
                    return {}
            else:
                feedback.pushInfo("1-2/7 ── Dados já na camada de polígonos (sem planilha).")
                camada_para_processar = polygons_layer
                table_field_area      = ''   # sem planilha, não há campo de área tabular

            feedback.setProgress(25)

            # ── 3: SIRGAS 2000 ─────────────────────────────────────────
            feedback.pushInfo("3/7 ── Verificando zona UTM, corrigindo e reprojetando (SIRGAS 2000)...")
            sirgas_crs, zona_desc = self._get_sirgas_crs(camada_para_processar, context, feedback)
            camada_sirgas         = self._fix_and_reproject(camada_para_processar, sirgas_crs, context, feedback)
            feedback.setProgress(40)

            # ── 4: Área ───────────────────────────────────────────────
            feedback.pushInfo("4/7 ── Calculando / verificando área dos talhões...")
            camada_com_area, col_area_final = self._ensure_area(
                camada_sirgas, poly_field_area, table_field_area, zona_desc, context, feedback
            )
            feedback.setProgress(52)

            # ── 5: Verificação de campos ──────────────────────────────
            feedback.pushInfo("5/7 ── Verificando estrutura de campos...")
            disponiveis = camada_com_area.fields().names()
            obrigatorios = {
                f"Código da Fazenda ('{poly_field_fazenda}')": poly_field_fazenda,
                f"Número do Talhão ('{poly_field_talhao}')":   poly_field_talhao,
                f"Área ('{col_area_final}')":                   col_area_final,
            }
            for label, col in self._required_extra_fields(parameters, context).items():
                obrigatorios[label] = col

            faltando = [l for l, c in obrigatorios.items() if c not in disponiveis]
            if faltando:
                raise QgsProcessingException(
                    f"Campos obrigatórios não encontrados na camada:\n"
                    f"  Faltando: {chr(10).join('  • ' + l for l in faltando)}\n"
                    f"  Campos disponíveis: {', '.join(disponiveis)}"
                )
            feedback.setProgress(62)

            # ── 6: Simplificação + WGS84 ──────────────────────────────
            feedback.pushInfo("6/7 ── Otimizando e reprojetando para WGS 84...")
            camada_wgs84 = self._simplify_and_wgs84(
                camada_com_area, simplify_tolerance, context, feedback
            )
            feedback.setProgress(78)

            # ── 7: Status + HTML ──────────────────────────────────────
            feedback.pushInfo("7/7 ── Classificando talhões e gerando HTML...")
            col_mapa = {
                'fazenda':      poly_field_fazenda,
                'nome_fazenda': poly_field_nome_fazenda or poly_field_fazenda,
                'talhao':       poly_field_talhao,
                'area':         col_area_final,
            }
            camada_status, template, replacements, prefixo = self._build_status_layer(
                parameters, context, feedback, camada_wgs84, col_mapa
            )
            if camada_status is None:
                return {}

            html_path = self._write_html(
                camada_status, pasta_saida, prefixo,
                template, replacements, context, feedback,
                palette_index=palette_index,
                titulo=titulo
            )
            feedback.setProgress(100)

            feedback.pushInfo(f"✅ Dashboard gerado com sucesso: {html_path}")
            self._open_folder(pasta_saida)
            return {self.OUTPUT_HTML: html_path}

        except QgsProcessingException:
            raise   # já é amigável — propagar sem envolver
        except Exception as e:
            msg = f"Erro: {str(e)}\n\nTraceback completo:\n{traceback.format_exc()}"
            QgsMessageLog.logMessage(msg, "Dashboards Agrícolas", Qgis.Critical)
            raise QgsProcessingException(
                f"Ocorreu um erro inesperado durante a geração do dashboard.\n"
                f"Mensagem: {e}\n\n"
                f"Consulte o painel 'Log de Mensagens' do QGIS para mais detalhes."
            )

    # ================================================================== #
    #  Métodos ABSTRATOS — implementar nas subclasses
    # ================================================================== #
    def _build_lookup_table(self, parameters, context, feedback,
                            table_layer, field_fazenda, field_talhao):
        """Monta {chave: QgsFeature}. Retorna dict ou None se cancelado."""
        raise NotImplementedError

    def _required_extra_fields(self, parameters, context):
        """Retorna {label: coluna} com campos obrigatórios além dos comuns."""
        return {}

    def _build_status_layer(self, parameters, context, feedback,
                             camada_wgs84, col_mapa):
        """Classifica talhões. Retorna (camada, template, replacements, prefixo)."""
        raise NotImplementedError

    def _get_html_template(self):
        """Retorna o template HTML string deste dashboard."""
        raise NotImplementedError

    # ================================================================== #
    #  Metadados — grupo compartilhado
    # ================================================================== #
    def group(self):
        return 'Dashboards Agrícolas'

    def groupId(self):
        return 'dashboardsagricolas'
