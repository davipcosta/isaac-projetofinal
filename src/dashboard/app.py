"""Dashboard Streamlit da Gold: saneamento e mortalidade pós-neonatal nos municípios do Pará.

Uso: `make dashboard` (= `.venv/bin/streamlit run src/dashboard/app.py`). A tela só monta componentes do Streamlit e
figuras do Plotly a partir de `src.dashboard.data`, que lê o esquema `gold` em modo somente leitura e faz os cálculos
descritivos. Sem rede e sem escrita: o mapa usa a projeção `geo` do Plotly sem mapa de fundo, com a topologia-base
vazia do projeto (`src/dashboard/static/world_110m.json`, servida pelo Streamlit) no lugar da CDN do Plotly.

`main(config_path)` recebe o caminho do `config.yaml` (padrão: o da raiz do projeto, ou o da variável de ambiente
`src.dashboard.CONFIG_ENV_VAR`), para os testes poderem apontar para uma Gold sintética.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path

_RAIZ: Path = Path(__file__).resolve().parents[2]
if str(_RAIZ) not in sys.path:  # `streamlit run src/dashboard/app.py` põe só src/dashboard no sys.path
    sys.path[:0] = [str(_RAIZ)]

import logging  # noqa: E402
from typing import Any  # noqa: E402

import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
import streamlit as st  # noqa: E402

from src.config import Config, ConfigError, MetricaDashboard, load_config  # noqa: E402
from src.dashboard import CONFIG_ENV_VAR  # noqa: E402
from src.dashboard import data  # noqa: E402

logger = logging.getLogger(__name__)

DEFAULT_CONFIG: Path = _RAIZ / "config.yaml"
"""`config.yaml` da raiz do projeto, usado quando `main` não recebe caminho."""

COR_POS: str = "#B03A2E"
"""Cor da taxa pós-neonatal (desfecho) em todos os gráficos."""

COR_PRECOCE: str = "#95A5A6"
"""Cor da taxa neonatal precoce (contraste) em todos os gráficos."""

COR_FORA: str = "#E5E8EB"
"""Preenchimento dos municípios fora do filtro no mapa."""

COR_CONTORNO_FORA: str = "#AEB6BF"
"""Contorno dos municípios fora do filtro no mapa."""

PONTOS_ESCALA: int = 11
"""Pontos amostrados da escala sequencial ao recortá-la a partir de `dashboard.escala_inicio`."""

CORES_GRUPOS: tuple[str, ...] = tuple(px.colors.qualitative.Safe)
"""Paleta qualitativa (segura para daltonismo) dos grupos de prestador de H3."""

SEPARADORES: str = ",."
"""Separadores do Plotly: vírgula decimal e ponto de milhar (pt-BR)."""

ALTURA_MAPA: int = 640
ALTURA_GRAFICO: int = 420
ALTURA_MAPA_FICHA: int = 380

TAXAS: dict[str, str] = {"tx_mort_pos_neonatal": "Pós-neonatal (28–364 dias)",
                         "tx_mort_neonatal_precoce": "Neonatal precoce (0–6 dias, contraste)"}
"""Taxas municipais da Gold que podem ir ao eixo vertical das dispersões."""

ROTULOS_TABELA: dict[str, str] = {
    "cod_municipio": "Código IBGE", "nome_municipio": "Município", "grupo_prestador": "Prestador de água (SINISA)",
    "pct_dom_sem_rede_agua": "% sem rede de água", "quartil_sem_rede_agua": "Quartil água",
    "pct_dom_esgoto_precario": "% esgoto precário", "quartil_esgoto_precario": "Quartil esgoto",
    "nascidos_vivos": "Nascidos vivos", "obitos_pos_neonatal": "Óbitos pós-neonatais",
    "tx_mort_pos_neonatal": "Taxa pós-neonatal", "obitos_neonatal_precoce": "Óbitos neonatais precoces",
    "tx_mort_neonatal_precoce": "Taxa neonatal precoce",
}
"""Rótulos das colunas da tabela de municípios (o CSV usa os nomes das colunas da Gold)."""

_CSS: str = """
<style>
.block-container {padding-top: 2rem; padding-bottom: 2rem;}
.pergunta {border-left: 4px solid #1F5F8B; background: #F3F6F9; padding: .8rem 1.1rem; border-radius: .3rem;
           font-size: 1.02rem; line-height: 1.5; margin: .4rem 0 1rem 0;}
.pergunta b {color: #1F5F8B;}
</style>
"""


def main(config_path: str | Path | None = None) -> None:
    """Monta a página do dashboard.

    Args:
        config_path: Caminho do `config.yaml`; `None` usa o da raiz do projeto.
    """
    try:
        config = load_config(Path(config_path) if config_path else DEFAULT_CONFIG)
    except ConfigError as exc:
        st.set_page_config(page_title="Dashboard", layout="wide")
        st.error(f"Configuração inválida: {exc}")
        st.stop()
        return
    painel = config.dashboard
    st.set_page_config(page_title=painel.titulo, page_icon=":material/water_drop:", layout="wide",
                       initial_sidebar_state="expanded")
    st.markdown(_CSS, unsafe_allow_html=True)
    gold = _gold_ou_parar(config)
    _cabecalho(config)
    selecao = _filtros(config, gold)
    _kpis(config, gold, selecao)
    _mapa_e_ranking(config, gold, selecao)
    abas = st.tabs(["H1 · Água", "H2 · Esgoto", "H3 · Prestador de água", "Ficha do município",
                    "Tabela de municípios", "Limitações e fontes"])
    analises = data.analise_seguinte(painel.resultados_gold)
    with abas[0]:
        _aba_quartis(config, gold, selecao, "H1", "quartil_sem_rede_agua", "pct_dom_sem_rede_agua", analises)
    with abas[1]:
        _aba_quartis(config, gold, selecao, "H2", "quartil_esgoto_precario", "pct_dom_esgoto_precario", analises)
    with abas[2]:
        _aba_prestador(config, gold, selecao, analises)
    with abas[3]:
        _aba_ficha(config, gold)
    with abas[4]:
        _aba_tabela(selecao)
    with abas[5]:
        _aba_limitacoes(config)
    _rodape(config)


# --- Dados -----------------------------------------------------------------------------------------------------


@st.cache_data(show_spinner="Lendo a camada Gold…")
def _carregar(warehouse: str, assinatura: tuple[float, int]) -> data.GoldData:
    """Lê a Gold (em cache; a assinatura do arquivo invalida o cache depois de um novo `make run`)."""
    return data.load_gold(Path(warehouse))


def _gold_ou_parar(config: Config) -> data.GoldData:
    """Lê a Gold ou mostra uma mensagem orientando `make run` e interrompe a página (sem stack trace)."""
    warehouse = config.paths.warehouse
    try:
        if not warehouse.is_file():
            raise data.GoldIndisponivel(f"o banco {warehouse} não existe")
        estado = warehouse.stat()
        return _carregar(str(warehouse), (estado.st_mtime, estado.st_size))
    except (OSError, data.GoldIndisponivel) as exc:
        logger.warning("Dashboard sem Gold: %s", exc)
        st.title(config.dashboard.titulo)
        st.error(
            f"A camada Gold não está disponível ({exc}). Rode `make run` na raiz do projeto para construir as "
            "camadas do pipeline e recarregue esta página.",
            icon=":material/database:",
        )
        st.stop()
        raise  # st.stop() interrompe o script; nunca chega aqui


# --- Cabeçalho, filtros e KPIs ---------------------------------------------------------------------------------


def _cabecalho(config: Config) -> None:
    """Título, fontes, pergunta central e aviso de leitura descritiva."""
    painel = config.dashboard
    st.title(painel.titulo)
    st.caption(painel.subtitulo)
    st.markdown(f'<div class="pergunta"><b>Pergunta.</b> {painel.pergunta}</div>', unsafe_allow_html=True)
    st.warning(painel.aviso, icon=":material/info:")


def _filtros(config: Config, gold: data.GoldData) -> pd.DataFrame:
    """Filtros da barra lateral (grupo de prestador e mínimo de nascidos vivos); devolve os municípios selecionados."""
    painel = config.dashboard
    grupos = dict(zip(gold.grupos["id_tipo_prestador"].astype(int), gold.grupos["descricao"], strict=True))
    contagem = data.municipios_por_grupo(gold.municipios)
    with st.sidebar:
        st.header("Filtros")
        escolhidos = st.multiselect(
            "Prestador de água (SINISA 2023)", options=list(grupos), default=list(grupos),
            format_func=lambda g: f"{grupos[g]} ({contagem.get(g, 0)})", key="filtro_grupos",
            help="Grupos de prestador da Gold (H3). Os quartis e os grupos não são recalculados ao filtrar.",
        )
        nv_minimo = st.slider(
            "Mínimo de nascidos vivos no triênio", min_value=0, max_value=painel.nv_minimo_maximo,
            value=painel.nv_minimo_padrao, step=painel.nv_minimo_passo, key="filtro_nv",
            help="Oculta municípios com denominador pequeno, cujas taxas são instáveis. Não altera a Gold.",
        )
        selecao = data.filtrar(gold.municipios, escolhidos, nv_minimo)
        st.metric("Municípios selecionados", f"{len(selecao)} de {len(gold.municipios)}")
        st.caption("Os filtros mudam o mapa, os gráficos e a tabela. Os KPIs do topo são sempre do Pará inteiro.")
    return selecao


def _kpis(config: Config, gold: data.GoldData, selecao: pd.DataFrame) -> None:
    """KPIs do Pará (triênio 2021–2023) e, com filtro ativo, os da seleção numa linha abaixo."""
    mult = config.gold.multiplicador_taxa
    para = data.kpis(gold.municipios, mult)
    colunas = st.columns(5)
    cartoes = [
        ("Municípios", data.fmt_int(para["municipios"]), "Municípios do Pará na Gold."),
        ("Nascidos vivos", data.fmt_int(para["nascidos_vivos"]),
         "Nascidos vivos registrados de mães residentes, soma de 2021 a 2023 (Registro Civil, SIDRA 2612)."),
        ("Óbitos pós-neonatais", data.fmt_int(para["obitos_pos_neonatal"]),
         "Óbitos registrados de 28 a 364 dias de idade, soma de 2021 a 2023 (Registro Civil, SIDRA 2654)."),
        ("Taxa pós-neonatal", data.fmt_num(para["tx_pos_neonatal"]),
         "Σ óbitos pós-neonatais ÷ Σ nascidos vivos × 1.000 (taxa registrada agregada do Pará)."),
        ("Taxa neonatal precoce", data.fmt_num(para["tx_neonatal_precoce"]),
         "Σ óbitos de 0 a 6 dias ÷ Σ nascidos vivos × 1.000 — contraste de H1 e H2."),
    ]
    for coluna, (rotulo, valor, ajuda) in zip(colunas, cartoes, strict=True):
        coluna.metric(rotulo, valor, help=ajuda, border=True)
    st.caption("Pará, triênio 2021–2023 · taxas por 1.000 nascidos vivos, registradas no Registro Civil.")
    if len(selecao) != len(gold.municipios):
        sel = data.kpis(selecao, mult)
        st.caption(
            f"**Seleção atual:** {data.fmt_int(sel['municipios'])} municípios · {data.fmt_int(sel['nascidos_vivos'])} "
            f"nascidos vivos · {data.fmt_int(sel['obitos_pos_neonatal'])} óbitos pós-neonatais · taxa pós-neonatal "
            f"{data.fmt_num(sel['tx_pos_neonatal'])} · neonatal precoce {data.fmt_num(sel['tx_neonatal_precoce'])}"
        )


# --- Mapa e ranking --------------------------------------------------------------------------------------------


def _mapa_e_ranking(config: Config, gold: data.GoldData, selecao: pd.DataFrame) -> None:
    """Mapa coroplético com métrica selecionável e ranking dos municípios pela mesma métrica."""
    painel = config.dashboard
    metricas = {m.coluna: m for m in painel.metricas}
    st.subheader("Onde falta saneamento e onde a taxa registrada é maior")
    coluna = st.radio("Métrica do mapa e do ranking", options=list(metricas), horizontal=True,
                      format_func=lambda c: metricas[c].rotulo, key="metrica_mapa")
    metrica = metricas[coluna]
    esquerda, direita = st.columns([2.1, 1], gap="large")
    with esquerda:
        if selecao.empty:
            st.info("Nenhum município atende aos filtros. Amplie a seleção na barra lateral.")
        st.plotly_chart(_figura_mapa(gold, selecao, metrica, inicio=painel.escala_inicio), width="stretch",
                        key="mapa", config=_config_mapa(config))
        st.caption("Malha municipal do IBGE (qualidade intermediária). Passe o mouse sobre um município para ver os "
                   "valores; municípios fora do filtro aparecem em cinza.")
    with direita:
        ordem = st.radio("Ranking", options=["Maiores valores", "Menores valores"], horizontal=True,
                         key="ordem_ranking", label_visibility="collapsed")
        top = data.ranking(selecao, coluna, painel.ranking_n, crescente=ordem == "Menores valores")
        faixa = data.faixa_metrica(selecao, coluna)
        st.plotly_chart(_figura_ranking(top, metrica, ordem, faixa, inicio=painel.escala_inicio), width="stretch",
                        key="ranking", config={"displaylogo": False})


def _config_mapa(config: Config) -> dict[str, Any]:
    """Configuração do Plotly para os mapas: sem logo e sem zoom pela roda, e a topologia-base local.

    A projeção `geo` do Plotly sempre busca uma topologia-base (`world_110m.json`), mesmo com o mapa de fundo
    desligado; `topojsonURL` aponta para a cópia vazia do projeto servida pelo próprio Streamlit
    (`src/dashboard/static/`), em vez da CDN do Plotly (decisão 62).
    """
    return {"displaylogo": False, "scrollZoom": False, "topojsonURL": config.dashboard.topojson_url}


def _escala(metrica: MetricaDashboard, inicio: float) -> list[list[Any]]:
    """Escala sequencial da métrica recortada a partir de `inicio` (sem o trecho quase branco do começo).

    Args:
        metrica: Métrica do mapa (o nome da escala do Plotly vem do `config.yaml`).
        inicio: `dashboard.escala_inicio` (0 = escala inteira).

    Returns:
        Escala do Plotly (`[[posição, cor], ...]`) que vai de `inicio` a 1 da escala original.
    """
    passos = PONTOS_ESCALA - 1
    cores = px.colors.sample_colorscale(metrica.escala, [inicio + (1 - inicio) * i / passos for i in range(passos + 1)])
    return [[i / passos, cor] for i, cor in enumerate(cores)]


def _hover(frame: pd.DataFrame, metrica: MetricaDashboard) -> pd.DataFrame:
    """Textos (pt-BR) do tooltip de cada município: nome, métrica, nascidos vivos, taxas, exposições e grupo."""
    return pd.DataFrame({
        "nome": frame["nome_municipio"],
        "valor": frame[metrica.coluna].map(data.fmt_num),
        "nv": frame["nascidos_vivos"].map(data.fmt_int),
        "pos": frame["tx_mort_pos_neonatal"].map(data.fmt_num),
        "precoce": frame["tx_mort_neonatal_precoce"].map(data.fmt_num),
        "agua": frame["pct_dom_sem_rede_agua"].map(data.fmt_num),
        "esgoto": frame["pct_dom_esgoto_precario"].map(data.fmt_num),
        "grupo": frame["grupo_prestador"],
    })


def _template_hover(metrica: MetricaDashboard) -> str:
    """Template do tooltip do mapa (usa as colunas de `_hover`)."""
    return (
        "<b>%{customdata[0]}</b><br>"
        f"{metrica.rotulo}: <b>%{{customdata[1]}}</b> {metrica.unidade}<br>"
        "<br>Nascidos vivos 2021–2023: %{customdata[2]}"
        "<br>Taxa pós-neonatal: %{customdata[3]} por 1.000 NV"
        "<br>Taxa neonatal precoce: %{customdata[4]} por 1.000 NV"
        "<br>Sem rede geral de água: %{customdata[5]}%"
        "<br>Esgotamento precário: %{customdata[6]}%"
        "<br>Prestador: %{customdata[7]}<extra></extra>"
    )


def _figura_mapa(gold: data.GoldData, selecao: pd.DataFrame, metrica: MetricaDashboard,
                 destaque: str | None = None, altura: int = ALTURA_MAPA, *, inicio: float = 0.0) -> go.Figure:
    """Mapa coroplético (projeção `geo`, sem mapa de fundo): selecionados na escala da métrica, os demais em cinza.

    Com `destaque`, desenha só o município destacado na cor da taxa pós-neonatal e os demais em cinza (ficha).
    `inicio` recorta o começo da escala (`dashboard.escala_inicio`).
    """
    fig = go.Figure()
    if destaque is not None:
        foco = gold.municipios[gold.municipios["cod_municipio"] == destaque]
        fora = gold.municipios[gold.municipios["cod_municipio"] != destaque]
    else:
        foco = selecao
        fora = gold.municipios[~gold.municipios["cod_municipio"].isin(selecao["cod_municipio"])]
    if not fora.empty:
        fig.add_trace(go.Choropleth(
            geojson=data.orientacao_d3(data.feature_collection(fora, gold.geometrias, metrica.coluna)),
            locations=fora["cod_municipio"],
            z=[0] * len(fora), colorscale=[[0, COR_FORA], [1, COR_FORA]], showscale=False,
            marker={"line": {"color": COR_CONTORNO_FORA, "width": 0.6}}, customdata=_hover(fora, metrica),
            hovertemplate=_template_hover(metrica).replace("<extra></extra>", "<extra>fora da seleção</extra>"),
            name="Fora do filtro",
        ))
    if not foco.empty:
        destaque_trace = destaque is not None
        fig.add_trace(go.Choropleth(
            geojson=data.orientacao_d3(data.feature_collection(foco, gold.geometrias, metrica.coluna)),
            locations=foco["cod_municipio"],
            z=foco[metrica.coluna],
            colorscale=[[0, COR_POS], [1, COR_POS]] if destaque_trace else _escala(metrica, inicio),
            showscale=not destaque_trace,
            marker={"line": {"color": "#FFFFFF", "width": 0.5}}, customdata=_hover(foco, metrica),
            hovertemplate=_template_hover(metrica),
            colorbar={"title": {"text": metrica.unidade, "side": "right"}, "thickness": 14, "len": 0.8,
                      "tickformat": ",.1f", "outlinewidth": 0},
            name=metrica.rotulo,
        ))
    fig.update_geos(fitbounds="locations", visible=False, projection_type="mercator", bgcolor="rgba(0,0,0,0)")
    fig.update_layout(height=altura, margin={"l": 0, "r": 0, "t": 0, "b": 0}, separators=SEPARADORES,
                      paper_bgcolor="rgba(0,0,0,0)", dragmode=False,
                      hoverlabel={"bgcolor": "#FFFFFF", "font_size": 13, "bordercolor": "#AEB6BF"})
    return fig


def _figura_ranking(top: pd.DataFrame, metrica: MetricaDashboard, ordem: str,
                    faixa: tuple[float, float], *, inicio: float = 0.0) -> go.Figure:
    """Barras horizontais do ranking (1.º no topo), coloridas pela mesma escala e faixa de cores do mapa.

    Args:
        top: Saída de `data.ranking`.
        metrica: Métrica do mapa.
        ordem: Rótulo da ordem ("Maiores valores" ou "Menores valores").
        faixa: Mínimo e máximo da métrica entre os municípios selecionados (a faixa de cores do mapa).
        inicio: Fração em que começa a escala (`dashboard.escala_inicio`), a mesma do mapa.
    """
    rotulos = [f"{p}. {n}" for p, n in zip(top["posicao"], top["nome_municipio"], strict=True)]
    fig = go.Figure(go.Bar(
        x=top[metrica.coluna], y=rotulos, orientation="h",
        marker={"color": top[metrica.coluna], "colorscale": _escala(metrica, inicio), "cmin": faixa[0],
                "cmax": faixa[1], "line": {"width": 0}},
        text=top[metrica.coluna].map(data.fmt_num), textposition="outside", cliponaxis=False,
        textfont={"color": "#1B2631"}, hoverlabel={"bgcolor": "#FFFFFF"},
        customdata=top["nascidos_vivos"].map(data.fmt_int),
        hovertemplate="<b>%{y}</b><br>%{text} " + metrica.unidade + "<br>Nascidos vivos: %{customdata}<extra></extra>",
    ))
    fig.update_layout(
        title={"text": f"{ordem}: {metrica.rotulo.lower()}", "font": {"size": 15}},
        height=ALTURA_MAPA - 40, margin={"l": 0, "r": 40, "t": 40, "b": 50}, separators=SEPARADORES,
        yaxis={"autorange": "reversed", "tickfont": {"size": 12}},
        xaxis={"title": metrica.unidade, "showgrid": True, "gridcolor": "#EEF1F4", "zeroline": False},
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
    )
    return fig


# --- Abas das hipóteses ----------------------------------------------------------------------------------------


def _aba_quartis(config: Config, gold: data.GoldData, selecao: pd.DataFrame, hipotese: str, quartil: str,
                 exposicao: str, analises: dict[str, str]) -> None:
    """Aba de H1 ou H2: taxas agregadas por quartil (pós-neonatal × neonatal precoce), dispersão e análise seguinte."""
    painel = config.dashboard
    metrica = painel.metrica(exposicao)
    mult = config.gold.multiplicador_taxa
    st.markdown(f"**{hipotese}.** {painel.hipoteses[hipotese]}")
    tabela = data.taxas_por_quartil(selecao, quartil, exposicao, mult, config.gold.n_quantis)
    dif_pos = data.diferenca_extremos(tabela, "obitos_pos_neonatal", mult)
    dif_pre = data.diferenca_extremos(tabela, "obitos_neonatal_precoce", mult)
    c1, c2, c3 = st.columns(3)
    c1.metric("Q4 − Q1, taxa pós-neonatal", _sinal(dif_pos), border=True,
              help="Taxa agregada do quartil de pior saneamento menos a do de melhor (por 1.000 NV). Positivo = "
                   "gradiente esperado pela hipótese.")
    c2.metric("Q4 − Q1, taxa neonatal precoce", _sinal(dif_pre), border=True,
              help="Mesma diferença para o contraste. A hipótese espera gradiente maior na pós-neonatal.")
    c3.metric("Municípios na seleção", data.fmt_int(int(tabela["municipios"].sum())), border=True,
              help="Quartis da Gold (36 municípios cada no Pará inteiro); filtros não os recalculam.")
    esquerda, direita = st.columns(2, gap="large")
    with esquerda:
        st.plotly_chart(_figura_quartis(tabela, metrica, data.kpis(gold.municipios, mult)["tx_pos_neonatal"]),
                        width="stretch", key=f"quartis_{hipotese}", config={"displaylogo": False})
    with direita:
        eixo_y = st.radio("Taxa no eixo vertical", options=list(TAXAS), format_func=TAXAS.get, horizontal=True,
                          key=f"eixo_{hipotese}")
        st.plotly_chart(_figura_dispersao_quartis(selecao, exposicao, quartil, eixo_y, metrica), width="stretch",
                        key=f"dispersao_{hipotese}", config={"displaylogo": False})
    with st.expander("Números por quartil"):
        st.dataframe(_estilo_quartis(tabela), hide_index=True, width="stretch")
    _analise_seguinte(hipotese, analises)


def _sinal(valor: float | None) -> str:
    """Diferença com sinal explícito em pt-BR (`+0,68`, `−0,48`) ou `—`."""
    if valor is None:
        return "—"
    texto = data.fmt_num(abs(valor))
    return f"+{texto}" if valor > 0 else (f"−{texto}" if valor < 0 else texto)


def _rotulo_quartil(linha: Any) -> str:
    """Rótulo do eixo x: quartil e faixa de percentual dos municípios selecionados."""
    if linha.exposicao_min is None or pd.isna(linha.exposicao_min):
        return f"<b>Q{linha.quartil}</b><br>sem municípios"
    return (f"<b>Q{linha.quartil}</b><br>{data.fmt_num(linha.exposicao_min, 1)}–"
            f"{data.fmt_num(linha.exposicao_max, 1)}%<br>n = {linha.municipios}")


def _figura_quartis(tabela: pd.DataFrame, metrica: MetricaDashboard, taxa_para: float | None) -> go.Figure:
    """Barras das taxas agregadas por quartil: pós-neonatal e neonatal precoce lado a lado."""
    x = [_rotulo_quartil(linha) for linha in tabela.itertuples(index=False)]
    fig = go.Figure()
    for coluna, nome, cor in (("tx_pos_neonatal", "Pós-neonatal (28–364 dias)", COR_POS),
                              ("tx_neonatal_precoce", "Neonatal precoce (0–6 dias, contraste)", COR_PRECOCE)):
        fig.add_trace(go.Bar(
            x=x, y=tabela[coluna], name=nome, marker_color=cor, text=tabela[coluna].map(data.fmt_num),
            textposition="outside", cliponaxis=False,
            customdata=tabela[["municipios", "nascidos_vivos"]].map(data.fmt_int),
            hovertemplate=f"<b>{nome}</b><br>%{{text}} por 1.000 NV<br>%{{customdata[0]}} municípios · "
                          "%{customdata[1]} nascidos vivos<extra></extra>",
        ))
    if taxa_para is not None:
        fig.add_hline(y=taxa_para, line={"dash": "dot", "color": COR_POS, "width": 1},
                      annotation_text=f"Pará, pós-neonatal: {data.fmt_num(taxa_para)}",
                      annotation_position="top right", annotation_font={"color": COR_POS, "size": 11},
                      annotation_bgcolor="rgba(255,255,255,0.85)")
    fig.update_layout(
        title={"text": f"Taxas agregadas por quartil — {metrica.rotulo.lower()}", "font": {"size": 15}},
        barmode="group", bargap=0.25, height=ALTURA_GRAFICO, separators=SEPARADORES,
        legend={"orientation": "h", "y": -0.32, "x": 0}, margin={"l": 10, "r": 10, "t": 50, "b": 10},
        yaxis={"title": "por 1.000 nascidos vivos", "gridcolor": "#EEF1F4", "rangemode": "tozero"},
        xaxis={"title": "Quartil (1 = melhor saneamento · 4 = pior)", "tickfont": {"size": 12}},
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
    )
    return fig


def _tamanhos(nascidos: pd.Series, maximo: float) -> pd.Series:
    """Diâmetro dos pontos proporcional à raiz dos nascidos vivos (área ∝ nascidos vivos).

    Args:
        nascidos: Nascidos vivos dos municípios desenhados.
        maximo: Maior número de nascidos vivos da seleção (mesma escala para todas as séries do gráfico).
    """
    return 6 + 34 * (nascidos / max(maximo, 1.0)) ** 0.5


def _figura_dispersao_quartis(selecao: pd.DataFrame, exposicao: str, quartil: str, eixo_y: str,
                              metrica: MetricaDashboard) -> go.Figure:
    """Dispersão exposição × taxa municipal, ponto ∝ nascidos vivos, cor = quartil da Gold (escala da exposição)."""
    cores = px.colors.sample_colorscale(metrica.escala, [0.35, 0.55, 0.75, 0.95])
    fig = go.Figure()
    maximo = float(selecao["nascidos_vivos"].max()) if len(selecao) else 1.0
    for q in sorted(selecao[quartil].unique()):
        parte = selecao[selecao[quartil] == q]
        fig.add_trace(go.Scatter(
            x=parte[exposicao], y=parte[eixo_y], mode="markers", name=f"Q{q}",
            marker={"size": _tamanhos(parte["nascidos_vivos"], maximo),
                    "color": cores[(int(q) - 1) % len(cores)], "opacity": 0.75,
                    "line": {"color": "#FFFFFF", "width": 0.6}},
            customdata=pd.DataFrame({"nome": parte["nome_municipio"], "nv": parte["nascidos_vivos"].map(data.fmt_int),
                                     "x": parte[exposicao].map(data.fmt_num),
                                     "y": parte[eixo_y].map(data.fmt_num)}),
            hovertemplate="<b>%{customdata[0]}</b><br>" + metrica.rotulo + ": %{customdata[2]}%<br>"
                          + TAXAS[eixo_y] + ": %{customdata[3]} por 1.000 NV<br>Nascidos vivos: %{customdata[1]}"
                          "<extra>%{fullData.name}</extra>",
        ))
    fig.update_layout(
        title={"text": f"Municípios: {metrica.rotulo.lower()} × taxa (ponto ∝ nascidos vivos)", "font": {"size": 15}},
        height=ALTURA_GRAFICO, separators=SEPARADORES, legend={"title": "Quartil", "orientation": "h", "y": -0.22},
        margin={"l": 10, "r": 10, "t": 50, "b": 10},
        xaxis={"title": f"{metrica.rotulo} (%)", "gridcolor": "#EEF1F4"},
        yaxis={"title": "por 1.000 nascidos vivos", "gridcolor": "#EEF1F4", "rangemode": "tozero"},
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
    )
    return fig


def _estilo_quartis(tabela: pd.DataFrame) -> Any:
    """Tabela por quartil com rótulos e números em pt-BR."""
    exibida = tabela.rename(columns={
        "quartil": "Quartil", "municipios": "Municípios", "nascidos_vivos": "Nascidos vivos",
        "obitos_pos_neonatal": "Óbitos pós-neonatais", "obitos_neonatal_precoce": "Óbitos neonatais precoces",
        "tx_pos_neonatal": "Taxa pós-neonatal", "tx_neonatal_precoce": "Taxa neonatal precoce",
        "exposicao_min": "Faixa: mín. (%)", "exposicao_max": "Faixa: máx. (%)",
    })
    inteiras = ["Municípios", "Nascidos vivos", "Óbitos pós-neonatais", "Óbitos neonatais precoces"]
    decimais = ["Taxa pós-neonatal", "Taxa neonatal precoce", "Faixa: mín. (%)", "Faixa: máx. (%)"]
    return exibida.style.format(data.fmt_int, subset=inteiras).format(data.fmt_num, subset=decimais)


def _aba_prestador(config: Config, gold: data.GoldData, selecao: pd.DataFrame, analises: dict[str, str]) -> None:
    """Aba de H3: taxa agregada pós-neonatal e mediana do % sem rede por grupo de prestador (com o n)."""
    painel = config.dashboard
    mult = config.gold.multiplicador_taxa
    st.markdown(f"**H3.** {painel.hipoteses['H3']}")
    tabela = data.taxas_por_grupo(selecao, gold.grupos, mult)
    cores = {g: CORES_GRUPOS[i % len(CORES_GRUPOS)] for i, g in enumerate(gold.grupos["descricao"])}
    rotulos = [f"{_quebrar(d)}<br><b>n = {n}</b>" for d, n in zip(tabela["descricao"], tabela["municipios"],
                                                                  strict=True)]
    esquerda, direita = st.columns(2, gap="large")
    with esquerda:
        st.plotly_chart(_barras_grupo(tabela, rotulos, cores, "tx_pos_neonatal",
                                      "Taxa agregada pós-neonatal (por 1.000 NV)", "por 1.000 nascidos vivos"),
                        width="stretch", key="grupos_taxa", config={"displaylogo": False})
    with direita:
        st.plotly_chart(_barras_grupo(tabela, rotulos, cores, "mediana_pct_sem_rede_agua",
                                      "Mediana do % de domicílios sem rede geral de água", "% dos domicílios"),
                        width="stretch", key="grupos_agua", config={"displaylogo": False})
    st.caption("O critério de H3 compara só Companhia estadual (COSANPA), Serviço municipal e Empresa privada; "
               "\"Mais de um prestador\" e \"Sem informação no SINISA 2023\" aparecem por transparência.")
    st.plotly_chart(_dispersao_grupos(selecao, cores), width="stretch", key="dispersao_H3",
                    config={"displaylogo": False})
    with st.expander("Números por grupo de prestador"):
        exibida = tabela.loc[:, tabela.columns != "id_tipo_prestador"].rename(columns={
            "descricao": "Grupo", "municipios": "Municípios (n)", "nascidos_vivos": "Nascidos vivos",
            "obitos_pos_neonatal": "Óbitos pós-neonatais", "tx_pos_neonatal": "Taxa pós-neonatal",
            "mediana_pct_sem_rede_agua": "Mediana % sem rede de água",
        })
        st.dataframe(
            exibida.style.format(data.fmt_int, subset=["Municípios (n)", "Nascidos vivos", "Óbitos pós-neonatais"])
            .format(data.fmt_num, subset=["Taxa pós-neonatal", "Mediana % sem rede de água"]),
            hide_index=True, width="stretch",
        )
    _analise_seguinte("H3", analises)


def _quebrar(texto: str, largura: int = 16) -> str:
    """Quebra um rótulo em linhas de até `largura` caracteres (`<br>` do Plotly), sem cortar palavras."""
    linhas: list[str] = []
    for palavra in texto.split():
        if linhas and len(linhas[-1]) + 1 + len(palavra) <= largura:
            linhas[-1] = f"{linhas[-1]} {palavra}"
        else:
            linhas.append(palavra)
    return "<br>".join(linhas)


def _barras_grupo(tabela: pd.DataFrame, rotulos: list[str], cores: dict[str, str], coluna: str, titulo: str,
                  eixo: str) -> go.Figure:
    """Barras por grupo de prestador, com o n de cada grupo no rótulo."""
    fig = go.Figure(go.Bar(
        x=rotulos, y=tabela[coluna], marker_color=[cores[g] for g in tabela["descricao"]],
        text=tabela[coluna].map(data.fmt_num), textposition="outside", cliponaxis=False,
        hovertemplate="<b>%{x}</b><br>%{text}<extra></extra>",
    ))
    fig.update_layout(
        title={"text": titulo, "font": {"size": 15}}, height=ALTURA_GRAFICO, separators=SEPARADORES,
        margin={"l": 10, "r": 10, "t": 50, "b": 10}, showlegend=False,
        yaxis={"title": eixo, "gridcolor": "#EEF1F4", "rangemode": "tozero"},
        xaxis={"tickfont": {"size": 11}, "tickangle": 0},
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
    )
    return fig


def _dispersao_grupos(selecao: pd.DataFrame, cores: dict[str, str]) -> go.Figure:
    """Dispersão % sem rede × taxa pós-neonatal por município, cor = grupo de prestador, ponto ∝ nascidos vivos."""
    fig = go.Figure()
    maximo = float(selecao["nascidos_vivos"].max()) if len(selecao) else 1.0
    for grupo, cor in cores.items():
        parte = selecao[selecao["grupo_prestador"] == grupo]
        if parte.empty:
            continue
        fig.add_trace(go.Scatter(
            x=parte["pct_dom_sem_rede_agua"], y=parte["tx_mort_pos_neonatal"], mode="markers", name=grupo,
            marker={"size": _tamanhos(parte["nascidos_vivos"], maximo), "color": cor, "opacity": 0.8,
                    "line": {"color": "#FFFFFF", "width": 0.6}},
            customdata=pd.DataFrame({"nome": parte["nome_municipio"], "nv": parte["nascidos_vivos"].map(data.fmt_int),
                                     "x": parte["pct_dom_sem_rede_agua"].map(data.fmt_num),
                                     "y": parte["tx_mort_pos_neonatal"].map(data.fmt_num)}),
            hovertemplate="<b>%{customdata[0]}</b><br>Sem rede geral de água: %{customdata[2]}%<br>"
                          "Taxa pós-neonatal: %{customdata[3]} por 1.000 NV<br>Nascidos vivos: %{customdata[1]}"
                          "<extra>%{fullData.name}</extra>",
        ))
    fig.update_layout(
        title={"text": "Municípios: % sem rede de água × taxa pós-neonatal, por prestador (ponto ∝ nascidos vivos)",
               "font": {"size": 15}},
        height=ALTURA_GRAFICO + 40, separators=SEPARADORES, legend={"orientation": "h", "y": -0.25},
        margin={"l": 10, "r": 10, "t": 50, "b": 10},
        xaxis={"title": "Domicílios sem rede geral de água (%)", "gridcolor": "#EEF1F4"},
        yaxis={"title": "por 1.000 nascidos vivos", "gridcolor": "#EEF1F4", "rangemode": "tozero"},
        plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
    )
    return fig


def _analise_seguinte(hipotese: str, analises: dict[str, str]) -> None:
    """Texto "Análise seguinte" da hipótese, extraído de `lauda/08_resultados_gold.md` (não executada aqui)."""
    texto = analises.get(hipotese)
    if texto:
        st.info(f"**Análise seguinte ({hipotese})** — não executada aqui (o projeto termina na Gold): {texto}",
                icon=":material/arrow_forward:")
    else:
        st.warning(f"Texto \"Análise seguinte ({hipotese})\" não encontrado em lauda/08_resultados_gold.md.")


# --- Ficha, tabela, limitações e rodapé ------------------------------------------------------------------------


def _aba_ficha(config: Config, gold: data.GoldData) -> None:
    """Ficha de um município: exposições e quartis, grupo de prestador, contagens, taxas e localização."""
    painel = config.dashboard
    mult = config.gold.multiplicador_taxa
    para = data.kpis(gold.municipios, mult)
    nomes = gold.municipios.sort_values("nome_municipio")
    opcoes = list(nomes["cod_municipio"])
    rotulo = dict(zip(nomes["cod_municipio"], nomes["nome_municipio"], strict=True))
    padrao = data.municipio_padrao(gold.municipios)
    cod = st.selectbox("Município", options=opcoes, index=opcoes.index(padrao), format_func=rotulo.get,
                       key="ficha_municipio", help="Todos os 144 municípios (a ficha ignora os filtros).")
    f = data.ficha(gold.municipios, cod)
    esquerda, direita = st.columns([1.5, 1], gap="large")
    with esquerda:
        st.markdown(f"### {f['nome_municipio']}")
        st.caption(f"Código IBGE {f['cod_municipio']} · prestador de água: {f['grupo_prestador']}")
        a, b = st.columns(2)
        a.metric("Nascidos vivos", data.fmt_int(f["nascidos_vivos"]), border=True, help="Soma de 2021 a 2023.")
        b.metric("Óbitos pós-neonatais", data.fmt_int(f["obitos_pos_neonatal"]), border=True,
                 help=f"28 a 364 dias, soma de 2021 a 2023 ({data.fmt_int(f['obitos_neonatal_precoce'])} óbitos de "
                      "0 a 6 dias no mesmo período).")
        c, d = st.columns(2)
        c.metric("Taxa pós-neonatal", data.fmt_num(f["tx_mort_pos_neonatal"]), border=True,
                 delta=_delta_para(f["tx_mort_pos_neonatal"], para["tx_pos_neonatal"]), delta_color="inverse",
                 help=f"Por 1.000 nascidos vivos; a seta compara com o Pará ({data.fmt_num(para['tx_pos_neonatal'])}).")
        d.metric("Taxa neonatal precoce", data.fmt_num(f["tx_mort_neonatal_precoce"]), border=True,
                 delta=_delta_para(f["tx_mort_neonatal_precoce"], para["tx_neonatal_precoce"]), delta_color="inverse",
                 help=f"0 a 6 dias, por 1.000 nascidos vivos; a seta compara com o Pará "
                      f"({data.fmt_num(para['tx_neonatal_precoce'])}).")
        e, g, h = st.columns(3)
        e.metric("Sem rede de água", f"{data.fmt_num(f['pct_dom_sem_rede_agua'])}%", border=True,
                 help=f"Domicílios sem rede geral de água como forma principal. Quartil {f['quartil_sem_rede_agua']} "
                      f"de {config.gold.n_quantis} (1 = melhor acesso).")
        g.metric("Esgoto precário", f"{data.fmt_num(f['pct_dom_esgoto_precario'])}%", border=True,
                 help=f"Domicílios com esgotamento precário. Quartil {f['quartil_esgoto_precario']} de "
                      f"{config.gold.n_quantis} (1 = menos precário).")
        h.metric("Quartis água · esgoto", f"Q{f['quartil_sem_rede_agua']} · Q{f['quartil_esgoto_precario']}",
                 border=True, help="Quartis da Gold entre os 144 municípios (1 = melhor saneamento, 4 = pior).")
        st.caption(f"Pará: taxa pós-neonatal {data.fmt_num(para['tx_pos_neonatal'])} e neonatal precoce "
                   f"{data.fmt_num(para['tx_neonatal_precoce'])} por 1.000 nascidos vivos (2021–2023).")
        if f["nascidos_vivos"] < painel.nv_alerta_instavel:
            st.warning(f"Menos de {data.fmt_int(painel.nv_alerta_instavel)} nascidos vivos no triênio: poucos óbitos "
                       "mudam muito a taxa deste município (taxa instável).", icon=":material/warning:")
    with direita:
        st.plotly_chart(_figura_mapa(gold, gold.municipios, painel.metrica("tx_mort_pos_neonatal"), destaque=cod,
                                     altura=ALTURA_MAPA_FICHA),
                        width="stretch", key="mapa_ficha", config=_config_mapa(config))


def _delta_para(valor: float | None, referencia: float | None) -> str | None:
    """Texto pt-BR com sinal da diferença município − Pará (`data.diferenca_para`), ou `None` sem valor.

    Usa o hífen-menos ASCII: é por ele que o `st.metric` decide a seta e a cor do delta.
    """
    diferenca = data.diferenca_para(valor, referencia)
    if diferenca is None:
        return None
    return f"{_sinal(diferenca).replace('−', '-')} vs Pará"


def _aba_tabela(selecao: pd.DataFrame) -> None:
    """Tabela dos municípios selecionados, com busca pelo nome e download em CSV (sem a geometria)."""
    busca = st.text_input("Buscar município", key="busca_tabela", placeholder="Digite parte do nome",
                          help="Sem diferenciar maiúsculas nem acentos. Os filtros da barra lateral também valem.")
    tabela = data.tabela_municipios(data.buscar(selecao, busca))
    inteiras = ["quartil_sem_rede_agua", "quartil_esgoto_precario", "nascidos_vivos", "obitos_pos_neonatal",
                "obitos_neonatal_precoce"]
    decimais = ["pct_dom_sem_rede_agua", "pct_dom_esgoto_precario", "tx_mort_pos_neonatal", "tx_mort_neonatal_precoce"]
    st.dataframe(
        tabela.style.format(data.fmt_int, subset=inteiras).format(data.fmt_num, subset=decimais),
        hide_index=True, width="stretch", height=520,
        column_config={c: st.column_config.Column(ROTULOS_TABELA[c]) for c in tabela.columns},
    )
    st.download_button(
        f"Baixar CSV ({len(tabela)} municípios)", data=data.csv_bytes(tabela),
        file_name="municipios_saneamento_mortalidade_pa.csv", mime="text/csv", icon=":material/download:",
        help="Uma linha por município da tabela acima, com os nomes de coluna da Gold (sem a geometria).",
    )


def _aba_limitacoes(config: Config) -> None:
    """Limitações e fontes de dados (com a página pública de cada uma)."""
    st.markdown("#### Limitações")
    st.markdown("\n".join(f"- {texto}" for texto in config.dashboard.limitacoes))
    st.markdown("#### Fontes")
    st.markdown("\n".join(
        f"- **{f['orgao']}** — {f['descricao']} ([página]({f['pagina']}))" for f in data.fontes(config)
    ))


def _rodape(config: Config) -> None:
    """Fontes resumidas e a impressão digital da Gold (atual × referência versionada)."""
    hashes = data.hashes(config)
    atual, referencia = hashes["atual"], hashes["referencia"]
    if atual and referencia:
        situacao = "idêntica à referência" if atual == referencia else "diferente da referência"
    else:
        situacao = "comparação indisponível"
    st.divider()
    orgaos = sorted({f["orgao"] for f in data.fontes(config)})
    st.caption(
        f"Fontes: {'; '.join(orgaos)}. Dados lidos só do esquema gold de {config.paths.warehouse.name} "
        "(somente leitura). Leitura descritiva: nenhum teste estatístico ou modelo."
    )
    st.caption(
        f"Impressão digital da Gold — atual: `{atual or 'indisponível'}` · referência "
        f"({config.reproducao.referencia.name}): `{referencia or 'indisponível'}` · {situacao}."
    )


if __name__ == "__main__":
    main(os.environ.get(CONFIG_ENV_VAR) or None)
