"""Dashboard Streamlit da Gold: saneamento e mortalidade pós-neonatal nos municípios do Pará.

Uso: `make dashboard` (= `.venv/bin/streamlit run src/dashboard/app.py`). A tela segue o roteiro da apresentação final
(change `dashboard-apresentacao`): barra de navegação, barra de filtros no topo (sem barra lateral) e uma seção por
parte da apresentação — Introdução, Dados e ligações, H1, H2, H3 e Municípios —, na ordem e com os rótulos e
apresentadores de `dashboard.secoes`. Cada seção de hipótese tem cinco cartões: a hipótese, como medimos, onde, o que os
dados mostram e a leitura (com a parte descritiva do critério e a "Análise seguinte").

A tela só monta componentes do Streamlit e figuras do Plotly a partir de `src.dashboard.data`, que lê o esquema `gold`
em modo somente leitura e faz os cálculos descritivos. Sem rede e sem escrita: o mapa usa a projeção `geo` do Plotly
sem mapa de fundo, com a topologia-base vazia do projeto (`src/dashboard/static/world_110m.json`, servida pelo
Streamlit) no lugar da CDN do Plotly. Nenhuma figura tem linhas (só mapas coropléticos, barras e dispersões de pontos);
o estilo inspirado no Bootstrap 5 é CSS do próprio projeto (`src.dashboard.estilo`). Textos longos vêm de
`dashboard.conteudo`; textos vindos do manifesto ou do config vão para a tela escapados (`html.escape`) ou em tabelas.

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

import html  # noqa: E402
import logging  # noqa: E402
import re  # noqa: E402
from collections.abc import Callable, Iterator, Sequence  # noqa: E402
from contextlib import contextmanager  # noqa: E402
from dataclasses import dataclass  # noqa: E402
from typing import Any  # noqa: E402

import pandas as pd  # noqa: E402
import plotly.express as px  # noqa: E402
import plotly.graph_objects as go  # noqa: E402
import streamlit as st  # noqa: E402

from src.config import (  # noqa: E402
    REGRA_MAIS_DE_UM,
    REGRA_SEM_INFORMACAO,
    Config,
    ConfigError,
    MetricaDashboard,
    SecaoDashboard,
    load_config,
)
from src.dashboard import CONFIG_ENV_VAR, data, estilo  # noqa: E402

logger = logging.getLogger(__name__)

DEFAULT_CONFIG: Path = _RAIZ / "config.yaml"
"""`config.yaml` da raiz do projeto, usado quando `main` não recebe caminho."""

DOC_CRITERIO: str = "lauda/01_objetivo_e_recorte.md"
"""Documento em que o critério de cada hipótese foi fixado antes da análise (citado no cartão "Leitura")."""

COR_CONTORNO_FORA: str = "#ADB5BD"
"""Contorno dos municípios fora do filtro no mapa (gray-500 do Bootstrap)."""

COR_TEXTO: str = "#212529"
"""Cor do texto das figuras (body color do Bootstrap)."""

COR_GRADE: str = "#E9ECEF"
"""Cor das linhas de grade dos eixos (gray-200 do Bootstrap)."""

PONTOS_ESCALA: int = 11
"""Pontos amostrados de uma escala nomeada do Plotly ao recortá-la a partir de `dashboard.escala_inicio`."""

SEPARADORES: str = ",."
"""Separadores do Plotly: vírgula decimal e ponto de milhar (pt-BR)."""

ALTURA_MAPA: int = 600
ALTURA_MAPA_PAR: int = 470
ALTURA_GRAFICO: int = 420
ALTURA_MAPA_FICHA: int = 380

COLUNAS_QUARTIS: dict[str, tuple[str, str]] = {
    "H1": ("quartil_sem_rede_agua", "pct_dom_sem_rede_agua"),
    "H2": ("quartil_esgoto_precario", "pct_dom_esgoto_precario"),
}
"""Colunas da Gold de H1 e H2: (quartil gravado, percentual da exposição)."""

DESFECHO: str = "tx_mort_pos_neonatal"
"""Coluna do desfecho (taxa pós-neonatal) no fato da Gold."""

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

ESTADOS_CRITERIO: dict[str, tuple[str, str]] = {
    data.ATENDIDO: ("alert-success", "atendida — critério descritivo atendido, sem teste"),
    data.NAO_ATENDIDO: ("alert-secondary", "não atendida — hipótese não sustentada descritivamente"),
    data.INDISPONIVEL: ("alert-warning", "indisponível na seleção"),
}
"""Classe do alerta e rótulo de cada estado do critério (nunca "confirmada"/"refutada": não há teste aqui)."""

TITULOS_BLOCOS: tuple[str, ...] = ("A hipótese", "Como medimos", "Onde", "O que os dados mostram", "Leitura")
"""Os cinco blocos de cada seção de hipótese, nesta ordem (design D6)."""


@dataclass(frozen=True)
class Contexto:
    """O que toda seção usa: configuração, Gold, seleção dos filtros, textos e marcadores.

    Attributes:
        config: Configuração.
        gold: Gold lida (Pará inteiro).
        selecao: Municípios selecionados pelos filtros.
        assinatura: Data de modificação e tamanho do banco (chave dos caches).
        conteudo: Textos de `dashboard.conteudo` (`None` se ausentes ou inválidos).
        marcadores: Valores dos marcadores `{nome}` dos textos (Pará inteiro).
        analises: Texto "Análise seguinte" de cada hipótese (`lauda/08`).
    """

    config: Config
    gold: data.GoldData
    selecao: pd.DataFrame
    assinatura: tuple[float, int]
    conteudo: dict[str, Any] | None
    marcadores: dict[str, str]
    analises: dict[str, str]

    @property
    def filtrado(self) -> bool:
        """`True` se os filtros deixaram algum município de fora."""
        return len(self.selecao) != len(self.gold.municipios)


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
                       initial_sidebar_state="collapsed")
    st.markdown(estilo.CSS, unsafe_allow_html=True)
    gold, assinatura = _gold_ou_parar(config)
    _navbar(config)
    conteudo, erro = data.carregar_conteudo(painel.conteudo)
    if erro:
        st.warning(f"Textos das seções indisponíveis ({erro}). Números, gráficos e tabelas continuam; corrija o "
                   f"arquivo {painel.conteudo.name} e recarregue a página.", icon=":material/description:")
    selecao = _barra_filtros(config, gold)
    ctx = Contexto(config=config, gold=gold, selecao=selecao, assinatura=assinatura, conteudo=conteudo,
                   marcadores=data.marcadores(gold, config), analises=data.analise_seguinte(painel.resultados_gold))
    secoes: dict[str, Callable[[Contexto, SecaoDashboard], None]] = {
        "intro": _secao_intro, "dados": _secao_dados, "H1": _secao_quartis, "H2": _secao_quartis,
        "H3": _secao_prestador, "municipios": _secao_municipios,
    }
    abas = st.tabs([s.rotulo for s in painel.secoes])
    for secao, aba in zip(painel.secoes, abas, strict=True):
        with aba:
            secoes[secao.id](ctx, secao)
    _rodape(config)


# --- Dados -----------------------------------------------------------------------------------------------------


@st.cache_data(show_spinner="Lendo a camada Gold…")
def _carregar(warehouse: str, assinatura: tuple[float, int]) -> data.GoldData:
    """Lê a Gold (em cache; a assinatura do arquivo invalida o cache depois de um novo `make run`)."""
    return data.load_gold(Path(warehouse))


def _gold_ou_parar(config: Config) -> tuple[data.GoldData, tuple[float, int]]:
    """Lê a Gold ou mostra uma mensagem orientando `make run` e interrompe a página (sem stack trace)."""
    warehouse = config.paths.warehouse
    try:
        if not warehouse.is_file():
            raise data.GoldIndisponivel(f"o banco {warehouse} não existe")
        estado = warehouse.stat()
        assinatura = (estado.st_mtime, estado.st_size)
        return _carregar(str(warehouse), assinatura), assinatura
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


@st.cache_data(show_spinner=False, max_entries=64)
def _colecao(_gold: data.GoldData, assinatura: tuple[float, int], coluna: str,
             codigos: tuple[str, ...]) -> dict[str, Any]:
    """FeatureCollection (já na orientação do d3) dos municípios dados, em cache por (banco, métrica, códigos).

    O argumento `_gold` não entra na chave do cache (o Streamlit ignora parâmetros com `_`); a `assinatura` do banco
    faz esse papel. Evita refazer a cópia e a inversão dos ~670 KB de geometria a cada interação (sete mapas por
    página).
    """
    frame = _gold.municipios[_gold.municipios["cod_municipio"].isin(codigos)]
    return data.orientacao_d3(data.feature_collection(frame, _gold.geometrias, coluna))


def _geojson(ctx: Contexto, frame: pd.DataFrame, coluna: str) -> dict[str, Any]:
    """FeatureCollection em cache dos municípios de `frame` com a métrica `coluna`."""
    return _colecao(ctx.gold, ctx.assinatura, coluna, tuple(frame["cod_municipio"]))


# --- Peças de layout (Bootstrap) -------------------------------------------------------------------------------


def _esc(texto: Any) -> str:
    """Texto escapado para HTML."""
    return html.escape(str(texto))


def _md_html(texto: str) -> str:
    """Texto escapado para HTML, com `**negrito**` e `` `código` `` do markdown dos textos convertidos em tags."""
    seguro = _esc(texto)
    seguro = re.sub(r"\*\*(.+?)\*\*", r"<b>\1</b>", seguro)
    return re.sub(r"`(.+?)`", r"<code>\1</code>", seguro)


def _html(conteudo: str) -> None:
    """Injeta um trecho HTML montado pelo app (todo texto variável já escapado)."""
    st.markdown(conteudo, unsafe_allow_html=True)


def _badge(texto: str, classe: str = "text-bg-secondary", *, pill: bool = False) -> str:
    """HTML de um `.badge` do Bootstrap (texto escapado)."""
    return f'<span class="badge {classe}{" rounded-pill" if pill else ""}">{_esc(texto)}</span>'


@contextmanager
def _cartao(chave: str, titulo: str, *, sub: str = "", badges: Sequence[str] = ()) -> Iterator[None]:
    """Cartão do Bootstrap: contêiner com chave `card_<chave>` (estilizado pelo CSS) e `.card-header`.

    Args:
        chave: Sufixo único da chave do contêiner.
        titulo: Título do cabeçalho.
        sub: Subtítulo do cabeçalho, em cinza.
        badges: HTML de badges (`_badge`) alinhados à direita no cabeçalho.
    """
    with st.container(key=f"{estilo.PREFIXO_CARTAO}{chave}"):
        partes = [f"<span>{_esc(titulo)}</span>"]
        if sub:
            partes.append(f'<span class="card-sub">{_esc(sub)}</span>')
        if badges:
            partes.append(f'<span class="ms-auto">{" ".join(badges)}</span>')
        _html(f'<div class="card-header">{"".join(partes)}</div>')
        yield


def _alerta(classe: str, titulo: str, corpo_html: str) -> None:
    """`.alert` do Bootstrap com título; `corpo_html` já vem escapado."""
    _html(f'<div class="alert {classe}"><span class="alert-heading">{_esc(titulo)}</span>{corpo_html}</div>')


def _navbar(config: Config) -> None:
    """Barra de navegação escura com o título e o subtítulo das fontes (`dashboard.titulo`/`subtitulo`)."""
    painel = config.dashboard
    _html(f'<nav class="bs-navbar"><span class="navbar-brand">{_esc(painel.titulo)}</span>'
          f'<span class="navbar-text">{_esc(painel.subtitulo)}</span></nav>')


def _cabecalho_secao(ctx: Contexto, secao: SecaoDashboard, descricao: str) -> None:
    """Cabeçalho da seção: posição na apresentação, rótulo, descrição e o apresentador (se houver)."""
    secoes = ctx.config.dashboard.secoes
    posicao = next(i for i, s in enumerate(secoes, start=1) if s.id == secao.id)
    quem = (_badge(f"Apresenta: {secao.apresentador}", "text-bg-dark", pill=True) if secao.apresentador
            else _badge("Consulta livre", "text-bg-light", pill=True))
    _html(f'<div class="secao-header"><div><div class="secao-kicker">Seção {posicao} de {len(secoes)} · '
          f'{_esc(descricao)}</div><div class="secao-titulo">{_esc(secao.rotulo)}</div></div>'
          f'<div class="ms-auto">{quem}</div></div>')


def _texto(ctx: Contexto, *chaves: str) -> str:
    """Texto de `conteudo.yaml` (com os marcadores preenchidos) ou vazio, se o conteúdo não estiver disponível."""
    valor: Any = ctx.conteudo
    for chave in chaves:
        if not isinstance(valor, dict) or chave not in valor:
            return ""
        valor = valor[chave]
    return data.preencher(valor, ctx.marcadores) if isinstance(valor, str) else ""


def _textos(ctx: Contexto, *chaves: str) -> list[str]:
    """Lista de textos de `conteudo.yaml` (marcadores preenchidos), ou vazia."""
    valor: Any = ctx.conteudo
    for chave in chaves:
        if not isinstance(valor, dict) or chave not in valor:
            return []
        valor = valor[chave]
    return [data.preencher(t, ctx.marcadores) for t in valor] if isinstance(valor, list) else []


def _paragrafos(textos: Sequence[str], classe: str = "") -> None:
    """Parágrafos HTML (texto escapado, negrito e código do markdown preservados)."""
    if textos:
        _html("".join(f'<p class="{classe}">{_md_html(t)}</p>' for t in textos if t))


def _lista(textos: Sequence[str], classe: str = "lista-leitura") -> None:
    """Lista HTML (`<ul>`) dos textos dados (escapados)."""
    if textos:
        _html(f'<ul class="{classe}">' + "".join(f"<li>{_md_html(t)}</li>" for t in textos) + "</ul>")


def _sinal(valor: float | None) -> str:
    """Diferença com sinal explícito em pt-BR (`+0,68`, `−0,48`) ou `—`."""
    if valor is None:
        return "—"
    texto = data.fmt_num(abs(valor))
    return f"+{texto}" if valor > 0 else (f"−{texto}" if valor < 0 else texto)


def _layout_base(fig: go.Figure, **layout: Any) -> go.Figure:
    """Fonte, separadores pt-BR, fundo transparente e grade clara (paleta do Bootstrap) em qualquer figura."""
    fig.update_layout(separators=SEPARADORES, font={"family": estilo.FONTE, "color": COR_TEXTO},
                      plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
                      hoverlabel={"bgcolor": "#FFFFFF", "font_size": 13, "bordercolor": "#ADB5BD"}, **layout)
    return fig


def _plotly(fig: go.Figure, chave: str, config: dict[str, Any] | None = None) -> None:
    """Exibe uma figura do Plotly ocupando a largura do contêiner, sem o logo do Plotly."""
    st.plotly_chart(fig, width="stretch", key=chave, config=config or {"displaylogo": False})


# --- Barra de filtros e KPIs -----------------------------------------------------------------------------------


def _barra_filtros(config: Config, gold: data.GoldData) -> pd.DataFrame:
    """Barra de filtros no topo (grupo de prestador e mínimo de nascidos vivos); devolve os municípios selecionados."""
    painel = config.dashboard
    grupos = dict(zip(gold.grupos["id_tipo_prestador"].astype(int), gold.grupos["descricao"], strict=True))
    contagem = data.municipios_por_grupo(gold.municipios)
    with _cartao("filtros", "Filtros", sub="valem para mapas, gráficos, critérios e tabela de todas as seções"):
        c1, c2, c3 = st.columns([2.3, 1.5, 1], gap="large", vertical_alignment="center")
        with c1:
            escolhidos = st.multiselect(
                "Prestador de água (SINISA 2023)", options=list(grupos), default=list(grupos),
                format_func=lambda g: f"{grupos[g]} ({contagem.get(g, 0)})", key="filtro_grupos",
                help="Grupos de prestador da Gold (H3). Os quartis e os grupos não são recalculados ao filtrar.",
            )
        with c2:
            nv_minimo = st.slider(
                "Mínimo de nascidos vivos no triênio", min_value=0, max_value=painel.nv_minimo_maximo,
                value=painel.nv_minimo_padrao, step=painel.nv_minimo_passo, key="filtro_nv",
                help="Oculta municípios com denominador pequeno, cujas taxas são instáveis. Não altera a Gold.",
            )
        selecao = data.filtrar(gold.municipios, escolhidos, nv_minimo)
        with c3:
            st.metric("Municípios selecionados", f"{len(selecao)} de {len(gold.municipios)}")
        st.caption("Os KPIs da Introdução são sempre do Pará inteiro; a ficha do município ignora os filtros.")
    return selecao


def _kpis_para(ctx: Contexto) -> None:
    """KPIs do Pará (triênio 2021–2023) e, com filtro ativo, os da seleção numa linha abaixo."""
    mult = ctx.config.gold.multiplicador_taxa
    para = data.kpis(ctx.gold.municipios, mult)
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
    for coluna, (rotulo, valor, ajuda) in zip(st.columns(5), cartoes, strict=True):
        coluna.metric(rotulo, valor, help=ajuda, border=True)
    st.caption("Pará, triênio 2021–2023 · taxas por 1.000 nascidos vivos, registradas no Registro Civil.")
    if ctx.filtrado:
        sel = data.kpis(ctx.selecao, mult)
        st.caption(
            f"**Seleção atual:** {data.fmt_int(sel['municipios'])} municípios · {data.fmt_int(sel['nascidos_vivos'])} "
            f"nascidos vivos · {data.fmt_int(sel['obitos_pos_neonatal'])} óbitos pós-neonatais · taxa pós-neonatal "
            f"{data.fmt_num(sel['tx_pos_neonatal'])} · neonatal precoce {data.fmt_num(sel['tx_neonatal_precoce'])}"
        )


# --- Seção: Introdução -----------------------------------------------------------------------------------------


def _secao_intro(ctx: Contexto, secao: SecaoDashboard) -> None:
    """Introdução: contexto, pergunta e recorte, hipóteses, KPIs do Pará, aviso, mapa panorama e limitações."""
    painel = ctx.config.dashboard
    _cabecalho_secao(ctx, secao, "contexto, pergunta e panorama")
    _paragrafos([_texto(ctx, "introducao", "lead")], "lead")
    esquerda, direita = st.columns([1.3, 1], gap="medium")
    with esquerda, _cartao("intro_contexto", "Por que o componente pós-neonatal"):
        _paragrafos(_textos(ctx, "introducao", "contexto"))
    with direita:
        with _cartao("intro_pergunta", "Pergunta central"):
            _paragrafos([painel.pergunta], "lead")
        with _cartao("intro_recorte", "Recorte"):
            _lista(_textos(ctx, "introducao", "recorte"))
    _cartoes_hipoteses(ctx)
    _kpis_para(ctx)
    st.warning(painel.aviso, icon=":material/info:")
    with _cartao("intro_panorama", "Panorama do Pará", sub="onde falta saneamento e onde a taxa registrada é maior"):
        _mapa_e_ranking(ctx)
    with _cartao("intro_limitacoes", "Limitações gerais"):
        _lista(list(painel.limitacoes))


def _cartoes_hipoteses(ctx: Contexto) -> None:
    """As três hipóteses em cartões: rótulo da seção, enunciado (`dashboard.hipoteses`) e apresentador."""
    painel = ctx.config.dashboard
    for coluna, hipotese in zip(st.columns(3, gap="medium"), painel.hipoteses, strict=True):
        secao = painel.secao(hipotese)
        rodape = f"Apresenta: {secao.apresentador}" if secao.apresentador else "Sem apresentador"
        with coluna:
            _html(f'<div class="bs-card hipotese"><div class="card-header">{_badge(hipotese, "text-bg-primary")}'
                  f'<span>{_esc(secao.rotulo)}</span></div><div class="card-body">{_esc(painel.hipoteses[hipotese])}'
                  f'</div><div class="card-footer">{_esc(rodape)}</div></div>')


# --- Mapas -----------------------------------------------------------------------------------------------------


def _config_mapa(config: Config) -> dict[str, Any]:
    """Configuração do Plotly para os mapas: sem logo e sem zoom pela roda, e a topologia-base local.

    A projeção `geo` do Plotly sempre busca uma topologia-base (`world_110m.json`), mesmo com o mapa de fundo
    desligado; `topojsonURL` aponta para a cópia vazia do projeto servida pelo próprio Streamlit
    (`src/dashboard/static/`), em vez da CDN do Plotly (decisão 62).
    """
    return {"displaylogo": False, "scrollZoom": False, "topojsonURL": config.dashboard.topojson_url}


def _escala(ctx: Contexto, metrica: MetricaDashboard) -> list[list[Any]]:
    """Escala de cores da métrica (lista do config inteira; escala nomeada recortada em `escala_inicio`)."""
    return data.escala_cores(metrica.escala, ctx.config.dashboard.escala_inicio, PONTOS_ESCALA)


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


def _template_hover(metrica: MetricaDashboard | None) -> str:
    """Template do tooltip do mapa (usa as colunas de `_hover`); sem métrica, omite a linha de destaque."""
    destaque = f"{metrica.rotulo}: <b>%{{customdata[1]}}</b> {metrica.unidade}<br><br>" if metrica else ""
    return (
        "<b>%{customdata[0]}</b><br>" + destaque
        + "Nascidos vivos 2021–2023: %{customdata[2]}"
        "<br>Taxa pós-neonatal: %{customdata[3]} por 1.000 NV"
        "<br>Taxa neonatal precoce: %{customdata[4]} por 1.000 NV"
        "<br>Sem rede geral de água: %{customdata[5]}%"
        "<br>Esgotamento precário: %{customdata[6]}%"
        "<br>Prestador: %{customdata[7]}<extra></extra>"
    )


def _traco_fora(ctx: Contexto, fora: pd.DataFrame, metrica: MetricaDashboard, *,
                legenda: bool = False) -> go.Choropleth:
    """Municípios fora do filtro, em cinza neutro (`dashboard.cores.fora`)."""
    cor = ctx.config.dashboard.cores.fora
    return go.Choropleth(
        geojson=_geojson(ctx, fora, metrica.coluna), locations=fora["cod_municipio"],
        z=[0] * len(fora), colorscale=[[0, cor], [1, cor]], showscale=False, showlegend=legenda,
        marker={"line": {"color": COR_CONTORNO_FORA, "width": 0.6}}, customdata=_hover(fora, metrica),
        hovertemplate=_template_hover(metrica).replace("<extra></extra>", "<extra>fora da seleção</extra>"),
        name=f"Fora do filtro ({len(fora)})",
    )


def _layout_mapa(fig: go.Figure, altura: int, **layout: Any) -> go.Figure:
    """Projeção `geo` sem mapa de fundo, enquadrada nos municípios, sem arrastar nem dar zoom."""
    fig.update_geos(fitbounds="locations", visible=False, projection_type="mercator", bgcolor="rgba(0,0,0,0)")
    return _layout_base(fig, height=altura, margin={"l": 0, "r": 0, "t": 0, "b": 0}, dragmode=False, **layout)


def _mapa(ctx: Contexto, metrica: MetricaDashboard | None = None, *, destaque: str | None = None,
          altura: int = ALTURA_MAPA) -> go.Figure:
    """Figura de mapa em cache: `metrica=None` é o mapa categórico dos grupos de H3; senão, `_figura_mapa`.

    A chave do cache é a assinatura do banco, a raiz do config, os códigos selecionados, as cores e o recorte da
    escala, a métrica, o destaque e a altura; trocar de aba ou de métrica e voltar não remonta os ~700 KB de cada mapa.
    """
    painel = ctx.config.dashboard
    chave = (ctx.assinatura, str(ctx.config.root), tuple(ctx.selecao["cod_municipio"]), painel.cores,
             painel.escala_inicio)
    return _mapa_cache(ctx, chave, metrica, destaque, altura)


@st.cache_data(show_spinner=False, max_entries=48)
def _mapa_cache(_ctx: Contexto, chave: tuple[Any, ...], metrica: MetricaDashboard | None, destaque: str | None,
                altura: int) -> go.Figure:
    """Monta a figura do mapa (em cache; `_ctx` fica fora da chave, representado por `chave`)."""
    if metrica is None:
        return _figura_mapa_grupos(_ctx)
    return _figura_mapa(_ctx, metrica, destaque=destaque, altura=altura)


def _figura_mapa(ctx: Contexto, metrica: MetricaDashboard, *, destaque: str | None = None,
                 altura: int = ALTURA_MAPA) -> go.Figure:
    """Mapa coroplético (projeção `geo`, sem mapa de fundo): selecionados na escala da métrica, os demais em cinza.

    Com `destaque`, desenha só o município destacado na cor do desfecho (`dashboard.cores.desfecho`) e os demais em
    cinza (ficha do município, que ignora os filtros).
    """
    municipios = ctx.gold.municipios
    if destaque is not None:
        foco = municipios[municipios["cod_municipio"] == destaque]
        fora = municipios[municipios["cod_municipio"] != destaque]
    else:
        foco = ctx.selecao
        fora = municipios[~municipios["cod_municipio"].isin(ctx.selecao["cod_municipio"])]
    fig = go.Figure()
    if not fora.empty:
        fig.add_trace(_traco_fora(ctx, fora, metrica))
    if not foco.empty:
        cor = ctx.config.dashboard.cores.desfecho
        fig.add_trace(go.Choropleth(
            geojson=_geojson(ctx, foco, metrica.coluna), locations=foco["cod_municipio"], z=foco[metrica.coluna],
            colorscale=[[0, cor], [1, cor]] if destaque is not None else _escala(ctx, metrica),
            showscale=destaque is None,
            marker={"line": {"color": "#FFFFFF", "width": 0.5}}, customdata=_hover(foco, metrica),
            hovertemplate=_template_hover(metrica),
            colorbar={"title": {"text": metrica.unidade, "side": "right"}, "thickness": 14, "len": 0.8,
                      "tickformat": ",.1f", "outlinewidth": 0},
            name=metrica.rotulo,
        ))
    return _layout_mapa(fig, altura)


def _figura_mapa_grupos(ctx: Contexto) -> go.Figure:
    """Mapa categórico de H3: um traço por grupo de prestador (cor de `dashboard.cores.grupos`), legenda com o n."""
    municipios, selecao = ctx.gold.municipios, ctx.selecao
    metrica = ctx.config.dashboard.metrica("pct_dom_sem_rede_agua")
    fig = go.Figure()
    fora = municipios[~municipios["cod_municipio"].isin(selecao["cod_municipio"])]
    if not fora.empty:
        fig.add_trace(_traco_fora(ctx, fora, metrica, legenda=True))
    for grupo, cor in _cores_grupos(ctx).items():
        parte = selecao[selecao["id_tipo_prestador"] == grupo]
        if parte.empty:
            continue
        descricao = str(parte["grupo_prestador"].iloc[0])
        fig.add_trace(go.Choropleth(
            geojson=_geojson(ctx, parte, metrica.coluna), locations=parte["cod_municipio"], z=[1] * len(parte),
            colorscale=[[0, cor], [1, cor]], showscale=False, showlegend=True,
            marker={"line": {"color": "#FFFFFF", "width": 0.5}}, customdata=_hover(parte, metrica),
            hovertemplate=_template_hover(None), name=f"{descricao} ({len(parte)})",
        ))
    return _layout_mapa(fig, ALTURA_MAPA, legend={"title": {"text": "Prestador de água (n na seleção)"},
                                                  "x": 0.0, "y": 0.0, "xanchor": "left", "yanchor": "bottom",
                                                  "bgcolor": "rgba(255,255,255,0.85)", "bordercolor": "#DEE2E6",
                                                  "borderwidth": 1})


def _cores_grupos(ctx: Contexto) -> dict[int, str]:
    """Cor de cada grupo de prestador (id → cor), na ordem de `gold.grupos_prestador` e `dashboard.cores.grupos`."""
    ids = [g.id for g in ctx.config.gold.grupos_prestador]
    return dict(zip(ids, ctx.config.dashboard.cores.grupos, strict=True))


def _contorno_ranking(ctx: Contexto, metrica: MetricaDashboard) -> str:
    """Contorno das barras do ranking: a cor do desfecho na taxa pós-neonatal; nas demais, a cor final da escala."""
    if metrica.coluna == DESFECHO:
        return ctx.config.dashboard.cores.desfecho
    return str(_escala(ctx, metrica)[-1][1])


def _mapa_e_ranking(ctx: Contexto) -> None:
    """Mapa panorama com métrica selecionável e ranking dos municípios pela mesma métrica."""
    painel = ctx.config.dashboard
    metricas = {m.coluna: m for m in painel.metricas}
    coluna = st.radio("Métrica do mapa e do ranking", options=list(metricas), horizontal=True,
                      format_func=lambda c: metricas[c].rotulo, key="metrica_mapa")
    metrica = metricas[coluna]
    esquerda, direita = st.columns([2.1, 1], gap="large")
    with esquerda:
        if ctx.selecao.empty:
            st.info("Nenhum município atende aos filtros. Amplie a seleção na barra de filtros.")
        _plotly(_mapa(ctx, metrica), "mapa", _config_mapa(ctx.config))
        st.caption("Malha municipal do IBGE (qualidade intermediária). Passe o mouse sobre um município para ver os "
                   "valores; municípios fora do filtro aparecem em cinza.")
    with direita:
        ordem = st.radio("Ranking", options=["Maiores valores", "Menores valores"], horizontal=True,
                         key="ordem_ranking", label_visibility="collapsed")
        top = data.ranking(ctx.selecao, coluna, painel.ranking_n, crescente=ordem == "Menores valores")
        faixa = data.faixa_metrica(ctx.selecao, coluna)
        _plotly(_figura_ranking(ctx, top, metrica, ordem, faixa), "ranking")


def _figura_ranking(ctx: Contexto, top: pd.DataFrame, metrica: MetricaDashboard, ordem: str,
                    faixa: tuple[float, float]) -> go.Figure:
    """Barras horizontais do ranking (1.º no topo), na mesma escala e faixa de cores do mapa, com contorno de 1 px.

    Args:
        ctx: Contexto.
        top: Saída de `data.ranking`.
        metrica: Métrica do mapa.
        ordem: Rótulo da ordem ("Maiores valores" ou "Menores valores").
        faixa: Mínimo e máximo da métrica entre os municípios selecionados (a faixa de cores do mapa).
    """
    rotulos = [f"{p}. {n}" for p, n in zip(top["posicao"], top["nome_municipio"], strict=True)]
    fig = go.Figure(go.Bar(
        x=top[metrica.coluna], y=rotulos, orientation="h",
        marker={"color": top[metrica.coluna], "colorscale": _escala(ctx, metrica), "cmin": faixa[0],
                "cmax": faixa[1], "line": {"width": 1, "color": _contorno_ranking(ctx, metrica)}},
        text=top[metrica.coluna].map(data.fmt_num), textposition="outside", cliponaxis=False,
        textfont={"color": COR_TEXTO}, customdata=top["nascidos_vivos"].map(data.fmt_int),
        hovertemplate="<b>%{y}</b><br>%{text} " + metrica.unidade + "<br>Nascidos vivos: %{customdata}<extra></extra>",
    ))
    return _layout_base(
        fig, title={"text": f"{ordem}: {metrica.rotulo.lower()}", "font": {"size": 15}, "x": 0, "xanchor": "left"},
        height=ALTURA_MAPA - 20, margin={"l": 0, "r": 45, "t": 40, "b": 50},
        yaxis={"autorange": "reversed", "tickfont": {"size": 12}},
        xaxis={"title": metrica.unidade, "showgrid": True, "gridcolor": COR_GRADE, "zeroline": False},
    )


# --- Seção: Dados e ligações -----------------------------------------------------------------------------------


def _secao_dados(ctx: Contexto, secao: SecaoDashboard) -> None:
    """Dados e ligações: arquivos brutos da Bronze (manifesto), chave comum, diagrama e regras de ligação."""
    config = ctx.config
    _cabecalho_secao(ctx, secao, "fontes, arquivos brutos e como se ligam")
    _paragrafos([_texto(ctx, "dados", "lead")], "lead")
    arquivos, avisos = data.arquivos_bronze(config)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Fontes", data.fmt_int(len(config.sources)), border=True, help="Fontes declaradas no config.yaml.")
    c2.metric("Arquivos brutos", data.fmt_int(len(arquivos)), border=True,
              help="Arquivos listados no manifesto da Bronze (um por fonte, ou um por ano no Registro Civil).")
    c3.metric("Tamanho total (bytes)", data.fmt_int(int(arquivos["size_bytes"].sum())), border=True,
              help=f"Soma de size_bytes no manifesto da Bronze: {data.fmt_bytes(int(arquivos['size_bytes'].sum()))}.")
    c4.metric("Chave comum", "cod_municipio", border=True,
              help=f"Código IBGE do município ({len(str(ctx.gold.municipios['cod_municipio'].iloc[0]))} dígitos).")
    if arquivos.empty:
        st.warning("O manifesto da Bronze não pôde ser lido: a lista de arquivos brutos não está disponível. As "
                   "demais seções não dependem dele.", icon=":material/folder_off:")
    for aviso in avisos:
        st.warning(aviso, icon=":material/warning:")
    campos = _campos_codigo(ctx)
    _cartao_chave(ctx, arquivos, campos)
    with _cartao("dados_diagrama", "Do arquivo bruto à Gold", sub="Bronze → Silver → Gold, ligadas por cod_municipio"):
        ligacoes = (ctx.conteudo or {}).get("dados", {}).get("ligacoes", {})
        st.graphviz_chart(data.diagrama_ligacao(config, ligacoes, campos), width="stretch")
        st.caption("Setas verdes: junção pela chave cod_municipio. Setas tracejadas: tabelas de domínio (categorias, "
                   "naturezas, prestadores) referenciadas por chave estrangeira. Setas pontilhadas: tabelas de domínio "
                   "gravadas a partir da fonte. A tabela de atendimento do SINISA fica na Silver e não entra na Gold.")
    _html('<div class="secao-kicker" style="margin-top:.5rem">Fontes e arquivos brutos da Bronze</div>')
    fontes = list(config.sources)
    for par in range(0, len(fontes), 2):
        colunas = st.columns(2, gap="medium")
        for coluna, fonte in zip(colunas, fontes[par:par + 2], strict=False):
            with coluna:
                _cartao_fonte(ctx, fonte, arquivos[arquivos["source_id"] == fonte.id], campos.get(fonte.id))
    with _cartao("dados_regras", "Regras de ligação"):
        _lista(_textos(ctx, "dados", "regras_ligacao"))


def _campos_codigo(ctx: Contexto) -> dict[str, str | None]:
    """Campo do código IBGE de cada fonte: do config; na falta dele, o `campo_codigo` de `conteudo.yaml`."""
    campos = data.campos_codigo(ctx.config)
    fontes = (ctx.conteudo or {}).get("dados", {}).get("fontes", {})
    return {f: c or (fontes.get(f) or {}).get("campo_codigo") for f, c in campos.items()}


def _cartao_chave(ctx: Contexto, arquivos: pd.DataFrame, campos: dict[str, str | None]) -> None:
    """Cartão da chave comum: texto e tabela fonte → campo do código, municípios cobertos e arquivos."""
    cobertura = data.cobertura_fontes(ctx.gold, ctx.config)
    total = len(ctx.gold.municipios)
    tabela = pd.DataFrame([{
        "Fonte": f.id, "Órgão": f.agency.split(" — ")[0], "Campo do código IBGE": campos.get(f.id) or "—",
        "Municípios cobertos": f"{cobertura[f.id]} de {total}",
        "Arquivos": int((arquivos["source_id"] == f.id).sum()),
    } for f in ctx.config.sources])
    with _cartao("dados_chave", "Chave comum: cod_municipio", badges=[_badge("VARCHAR(7)", "text-bg-light")]):
        _paragrafos([_texto(ctx, "dados", "chave")])
        st.dataframe(tabela, hide_index=True, width="stretch")


def _cartao_fonte(ctx: Contexto, fonte: Any, arquivos: pd.DataFrame, campo: str | None) -> None:
    """Cartão de uma fonte: descrição e página (config), uso no projeto (conteúdo), campo do código e arquivos."""
    cobertura = data.cobertura_fontes(ctx.gold, ctx.config)[fonte.id]
    badges = [_badge(fonte.format, "text-bg-primary"),
              _badge(f"{len(arquivos)} arquivo{'s' if len(arquivos) != 1 else ''}", "text-bg-secondary")]
    with _cartao(f"fonte_{fonte.id}", fonte.id, sub=fonte.agency.split(" — ")[0], badges=badges):
        _paragrafos([fonte.description])
        uso = _texto(ctx, "dados", "fontes", fonte.id, "uso")
        if uso:
            _paragrafos([f"**Uso no projeto.** {uso}"])
        st.markdown(f"Código IBGE no campo `{campo or '—'}` · municípios cobertos: **{cobertura} de "
                    f"{len(ctx.gold.municipios)}** · [página da fonte]({fonte.page})")
        if arquivos.empty:
            st.info("Não há arquivo desta fonte no manifesto da Bronze.", icon=":material/folder_off:")
            return
        exibida = pd.DataFrame({
            "Arquivo": arquivos["filename"], "Tamanho (bytes)": arquivos["size_bytes"].map(data.fmt_int),
            "Coleta (UTC)": arquivos["collected_at_utc"], "sha256": arquivos["sha256"].map(data.sha_abreviado),
            "URL": arquivos["url"], "Formato": arquivos["format"],
        })
        st.dataframe(exibida, hide_index=True, width="stretch",
                     column_config={"Tamanho (bytes)": st.column_config.Column(width="small"),
                                    "sha256": st.column_config.Column(width="small"),
                                    "URL": st.column_config.LinkColumn("URL", width="medium")})


# --- Seções H1 e H2 (quartis) ----------------------------------------------------------------------------------


def _secao_quartis(ctx: Contexto, secao: SecaoDashboard) -> None:
    """Seção de H1 ou H2 em cinco cartões: hipótese, como medimos, onde, o que os dados mostram e leitura."""
    hipotese = secao.id
    quartil, exposicao = COLUNAS_QUARTIS[hipotese]
    mult = ctx.config.gold.multiplicador_taxa
    tabela = data.taxas_por_quartil(ctx.selecao, quartil, exposicao, mult, ctx.config.gold.n_quantis)
    _cabecalho_secao(ctx, secao, "hipótese em profundidade")
    _bloco_hipotese(ctx, hipotese)
    with _cartao(f"{hipotese}_medimos", f"2 · {TITULOS_BLOCOS[1]}"):
        _medida_censo(ctx, hipotese, quartil)
    with _cartao(f"{hipotese}_onde", f"3 · {TITULOS_BLOCOS[2]}"):
        _paragrafos([_texto(ctx, "hipoteses", hipotese, "onde")], "text-muted")
        esquerda, direita = st.columns(2, gap="medium")
        for coluna, metrica in ((esquerda, ctx.config.dashboard.metrica(exposicao)),
                                (direita, ctx.config.dashboard.metrica(DESFECHO))):
            with coluna:
                _html(f'<div class="small text-muted"><b>{_esc(metrica.rotulo)}</b> ({_esc(metrica.unidade)})</div>')
                _plotly(_mapa(ctx, metrica, altura=ALTURA_MAPA_PAR), f"mapa_{hipotese}_{metrica.coluna}",
                        _config_mapa(ctx.config))
    with _cartao(f"{hipotese}_dados", f"4 · {TITULOS_BLOCOS[3]}", sub=_sub_selecao(ctx)):
        _dados_quartis(ctx, hipotese, tabela, quartil, exposicao)
    criterio = data.criterio_quartis(tabela, mult)
    detalhe = (f"Q4 − Q1 pós-neonatal: <b>{_sinal(criterio.valores.get('dif_pos'))}</b> · Q4 − Q1 neonatal precoce: "
               f"<b>{_sinal(criterio.valores.get('dif_precoce'))}</b> (por {data.fmt_int(mult)} nascidos vivos).")
    _bloco_leitura(ctx, hipotese, criterio, _texto(ctx, "criterio", "quartis"), detalhe)


def _sub_selecao(ctx: Contexto) -> str:
    """Subtítulo dos cartões de dados: Pará inteiro ou a seleção atual."""
    if ctx.filtrado:
        return f"seleção atual: {len(ctx.selecao)} de {len(ctx.gold.municipios)} municípios"
    return f"Pará inteiro: {len(ctx.gold.municipios)} municípios"


def _bloco_hipotese(ctx: Contexto, hipotese: str) -> None:
    """Cartão 1: enunciado, mecanismo esperado e o que sustentaria ou refutaria a hipótese (`lauda/01`)."""
    with _cartao(f"{hipotese}_hipotese", f"1 · {TITULOS_BLOCOS[0]}", badges=[_badge(hipotese, "text-bg-primary")]):
        _paragrafos([ctx.config.dashboard.hipoteses[hipotese]], "lead")
        _paragrafos([_texto(ctx, "hipoteses", hipotese, "mecanismo")])
        sustenta, refuta = st.columns(2, gap="medium")
        with sustenta:
            _alerta("alert-success", "O que a sustentaria", _md_html(_texto(ctx, "hipoteses", hipotese, "sustentaria")))
        with refuta:
            _alerta("alert-light", "O que a contrariaria", _md_html(_texto(ctx, "hipoteses", hipotese, "refutaria")))


def _medida_censo(ctx: Contexto, hipotese: str, quartil: str) -> None:
    """Cartão 2 de H1/H2: tabela e categorias do SIDRA (do config), desfecho, contraste, quartis e taxa agregada."""
    config = ctx.config
    medida = data.como_medimos(config, hipotese)
    saida = data.desfecho(config)
    anos = saida["anos"]
    mult = data.fmt_int(config.gold.multiplicador_taxa)
    n_quartil = data.municipios_por_quartil(ctx.gold.municipios, quartil, config.gold.n_quantis)
    categorias = "".join(f"<li>{_badge(str(c), 'text-bg-light')} {_esc(d)}</li>" for c, d in medida["categorias"])
    regra = ("% sem rede = 1 − (categoria abaixo ÷ Total)" if hipotese == "H1"
             else "% precário = (soma das categorias abaixo) ÷ Total")
    _paragrafos([_texto(ctx, "hipoteses", hipotese, "como_medimos")])
    esquerda, direita = st.columns(2, gap="medium")
    with esquerda:
        _html(f'<div class="bs-card"><div class="card-header">Exposição {_badge("Censo 2022", "text-bg-primary")}</div>'
              f'<div class="card-body">Tabela SIDRA <b>{medida["tabela_sidra"]}</b> (fonte '
              f'<code>{_esc(medida["fonte"])}</code>), Total = categoria <b>{medida["total"]}</b>.<br>'
              f'{_esc(regra)}:<ul>{categorias}</ul></div></div>')
    with direita:
        pos, pre = saida["pos"], saida["precoce"]
        _html(f'<div class="bs-card"><div class="card-header">Desfecho e contraste '
              f'{_badge("Registro Civil", "text-bg-pink")}</div><div class="card-body">'
              f'<b>Desfecho:</b> óbitos da SIDRA <b>{saida["tabela_obitos"]}</b>, faixa '
              f'{_badge(str(pos["codigo"]), "text-bg-light")} '
              f'{_esc(pos["descricao"])}, ÷ nascidos vivos da SIDRA <b>{saida["tabela_nascidos"]}</b> × {mult}.<br>'
              f'<b>Contraste:</b> faixa {_badge(str(pre["codigo"]), "text-bg-light")} {_esc(pre["descricao"])}, mesmo '
              f'denominador.<br><b>Período:</b> soma de {min(anos)} a {max(anos)}.<br><b>Quartis da Gold:</b> '
              f'{config.gold.n_quantis} grupos com {", ".join(str(n) for n in n_quartil)} municípios (Pará inteiro).'
              f'<br><b>Taxa agregada:</b> Σ óbitos ÷ Σ nascidos vivos × {mult}.</div></div>')


def _dados_quartis(ctx: Contexto, hipotese: str, tabela: pd.DataFrame, quartil: str, exposicao: str) -> None:
    """Cartão 4 de H1/H2: KPIs (Q4 − Q1 e taxa do Pará), barras por quartil, dispersão e tabela por quartil."""
    mult = ctx.config.gold.multiplicador_taxa
    metrica = ctx.config.dashboard.metrica(exposicao)
    para = data.kpis(ctx.gold.municipios, mult)
    dif_pos = data.diferenca_extremos(tabela, "obitos_pos_neonatal", mult)
    dif_pre = data.diferenca_extremos(tabela, "obitos_neonatal_precoce", mult)
    c1, c2, c3, c4 = st.columns(4)
    c1.metric("Q4 − Q1, taxa pós-neonatal", _sinal(dif_pos), border=True,
              help="Taxa agregada do quartil de pior saneamento menos a do de melhor (por 1.000 NV). Positivo = "
                   "gradiente esperado pela hipótese.")
    c2.metric("Q4 − Q1, taxa neonatal precoce", _sinal(dif_pre), border=True,
              help="Mesma diferença para o contraste. A hipótese espera gradiente maior na pós-neonatal.")
    c3.metric("Taxa pós-neonatal do Pará", data.fmt_num(para["tx_pos_neonatal"]), border=True,
              help="Referência: Σ óbitos pós-neonatais ÷ Σ nascidos vivos × 1.000 dos 144 municípios.")
    c4.metric("Municípios na seleção", data.fmt_int(int(tabela["municipios"].sum())), border=True,
              help="Quartis da Gold (36 municípios cada no Pará inteiro); filtros não os recalculam.")
    esquerda, direita = st.columns(2, gap="large")
    with esquerda:
        _plotly(_figura_quartis(ctx, tabela, metrica, para["tx_pos_neonatal"]), f"quartis_{hipotese}")
    with direita:
        eixo_y = st.radio("Taxa no eixo vertical", options=list(TAXAS), format_func=TAXAS.get, horizontal=True,
                          key=f"eixo_{hipotese}")
        _plotly(_figura_dispersao_quartis(ctx, exposicao, quartil, eixo_y, metrica), f"dispersao_{hipotese}")
    st.markdown("**Números por quartil**")
    st.dataframe(_estilo_quartis(tabela), hide_index=True, width="stretch")


def _rotulo_quartil(linha: Any) -> str:
    """Rótulo do eixo x: quartil e faixa de percentual dos municípios selecionados."""
    if linha.exposicao_min is None or pd.isna(linha.exposicao_min):
        return f"<b>Q{linha.quartil}</b><br>sem municípios"
    return (f"<b>Q{linha.quartil}</b><br>{data.fmt_num(linha.exposicao_min, 1)}–"
            f"{data.fmt_num(linha.exposicao_max, 1)}%<br>n = {linha.municipios}")


def _figura_quartis(ctx: Contexto, tabela: pd.DataFrame, metrica: MetricaDashboard,
                    taxa_para: float | None) -> go.Figure:
    """Barras das taxas agregadas por quartil: pós-neonatal (rosa) e neonatal precoce (cinza) lado a lado.

    Sem linha de referência: a taxa do Pará vai para o título do eixo vertical (e para um KPI ao lado).
    """
    cores = ctx.config.dashboard.cores
    x = [_rotulo_quartil(linha) for linha in tabela.itertuples(index=False)]
    fig = go.Figure()
    for coluna, nome, cor in (("tx_pos_neonatal", TAXAS["tx_mort_pos_neonatal"], cores.desfecho),
                              ("tx_neonatal_precoce", TAXAS["tx_mort_neonatal_precoce"], cores.contraste)):
        fig.add_trace(go.Bar(
            x=x, y=tabela[coluna], name=nome, marker_color=cor, text=tabela[coluna].map(data.fmt_num),
            textposition="outside", cliponaxis=False,
            customdata=tabela[["municipios", "nascidos_vivos"]].map(data.fmt_int),
            hovertemplate=f"<b>{nome}</b><br>%{{text}} por 1.000 NV<br>%{{customdata[0]}} municípios · "
                          "%{customdata[1]} nascidos vivos<extra></extra>",
        ))
    return _layout_base(
        fig, title={"text": f"Taxas agregadas por quartil — {metrica.rotulo.lower()}", "font": {"size": 15}},
        barmode="group", bargap=0.25, height=ALTURA_GRAFICO,
        legend={"orientation": "h", "y": -0.3, "x": 0,
                "title": {"text": f"Pará, pós-neonatal: <b>{data.fmt_num(taxa_para)}</b> por 1.000 NV",
                          "side": "top"}},
        margin={"l": 10, "r": 10, "t": 50, "b": 10},
        yaxis={"title": "por 1.000 nascidos vivos", "gridcolor": COR_GRADE, "rangemode": "tozero"},
        xaxis={"title": "Quartil (1 = melhor saneamento · 4 = pior)", "tickfont": {"size": 12}},
    )


def _tamanhos(nascidos: pd.Series, maximo: float) -> pd.Series:
    """Diâmetro dos pontos proporcional à raiz dos nascidos vivos (área ∝ nascidos vivos).

    Args:
        nascidos: Nascidos vivos dos municípios desenhados.
        maximo: Maior número de nascidos vivos da seleção (mesma escala para todas as séries do gráfico).
    """
    return 6 + 34 * (nascidos / max(maximo, 1.0)) ** 0.5


def _cores_quartis(ctx: Contexto, metrica: MetricaDashboard, n_quantis: int) -> list[str]:
    """Uma cor por quartil, amostrada da escala da exposição (do meio para o fim, para os pontos ficarem visíveis)."""
    pontos = [0.35 + 0.6 * i / max(n_quantis - 1, 1) for i in range(n_quantis)]
    return px.colors.sample_colorscale(data.escala_cores(metrica.escala, 0.0, PONTOS_ESCALA), pontos)


def _figura_dispersao_quartis(ctx: Contexto, exposicao: str, quartil: str, eixo_y: str,
                              metrica: MetricaDashboard) -> go.Figure:
    """Dispersão exposição × taxa municipal (só pontos), ponto ∝ nascidos vivos, cor = quartil da Gold."""
    selecao = ctx.selecao
    cores = _cores_quartis(ctx, metrica, ctx.config.gold.n_quantis)
    fig = go.Figure()
    maximo = float(selecao["nascidos_vivos"].max()) if len(selecao) else 1.0
    for q in sorted(selecao[quartil].unique()):
        parte = selecao[selecao[quartil] == q]
        fig.add_trace(go.Scatter(
            x=parte[exposicao], y=parte[eixo_y], mode="markers", name=f"Q{q}",
            marker={"size": _tamanhos(parte["nascidos_vivos"], maximo),
                    "color": cores[(int(q) - 1) % len(cores)], "opacity": 0.8,
                    "line": {"color": "#FFFFFF", "width": 0.6}},
            customdata=pd.DataFrame({"nome": parte["nome_municipio"], "nv": parte["nascidos_vivos"].map(data.fmt_int),
                                     "x": parte[exposicao].map(data.fmt_num),
                                     "y": parte[eixo_y].map(data.fmt_num)}),
            hovertemplate="<b>%{customdata[0]}</b><br>" + metrica.rotulo + ": %{customdata[2]}%<br>"
                          + TAXAS[eixo_y] + ": %{customdata[3]} por 1.000 NV<br>Nascidos vivos: %{customdata[1]}"
                          "<extra>%{fullData.name}</extra>",
        ))
    return _layout_base(
        fig, title={"text": f"Municípios: {metrica.rotulo.lower()} × taxa", "font": {"size": 15}},
        height=ALTURA_GRAFICO, legend={"title": "Quartil (ponto ∝ nascidos vivos)", "orientation": "h", "y": -0.22},
        margin={"l": 10, "r": 10, "t": 50, "b": 10},
        xaxis={"title": f"{metrica.rotulo} (%)", "gridcolor": COR_GRADE},
        yaxis={"title": "por 1.000 nascidos vivos", "gridcolor": COR_GRADE, "rangemode": "tozero"},
    )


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


# --- Leitura (comum a H1, H2 e H3) -----------------------------------------------------------------------------


def _bloco_leitura(ctx: Contexto, hipotese: str, criterio: data.Criterio, regra: str, detalhe_html: str) -> None:
    """Cartão 5: parte descritiva do critério avaliada, nota, pontos de leitura, limitação e "Análise seguinte"."""
    with _cartao(f"{hipotese}_leitura", f"5 · {TITULOS_BLOCOS[4]}"):
        classe, rotulo = ESTADOS_CRITERIO[criterio.estado]
        if criterio.estado == data.INDISPONIVEL:
            rotulo = f"{rotulo} ({criterio.motivo})"
            detalhe_html = "Amplie os filtros para incluir os quartis ou grupos comparados."
        escopo = (f"Vale para a seleção atual ({len(ctx.selecao)} de {len(ctx.gold.municipios)} municípios)."
                  if ctx.filtrado else f"Avaliado sobre os {len(ctx.gold.municipios)} municípios do Pará (sem filtro).")
        corpo = (f"{('Regra: ' + _md_html(regra) + '<br>') if regra else ''}{detalhe_html}<br>"
                 f'<span class="small">{_esc(escopo)}</span>')
        _alerta(classe, f"Parte descritiva do critério de {DOC_CRITERIO}: {rotulo}", corpo)
        _paragrafos([_texto(ctx, "criterio", "nota")], "small text-muted")
        pontos = _textos(ctx, "hipoteses", hipotese, "leitura")
        if pontos:
            _html('<div class="secao-kicker">Pontos de leitura — Pará inteiro, sem filtro</div>')
            _lista(pontos)
        limitacao = _texto(ctx, "hipoteses", hipotese, "limitacao")
        if limitacao:
            _alerta("alert-light", "Limitação específica", _md_html(limitacao))
        _analise_seguinte(hipotese, ctx.analises)


def _analise_seguinte(hipotese: str, analises: dict[str, str]) -> None:
    """Texto "Análise seguinte" da hipótese, extraído de `lauda/08_resultados_gold.md` (não executada aqui)."""
    texto = analises.get(hipotese)
    if texto:
        st.info(f"**Análise seguinte ({hipotese})** — não executada aqui (o projeto termina na Gold): {texto}",
                icon=":material/arrow_forward:")
    else:
        st.warning(f"Texto \"Análise seguinte ({hipotese})\" não encontrado em lauda/08_resultados_gold.md.")


# --- Seção H3 (prestador de água) ------------------------------------------------------------------------------


def _secao_prestador(ctx: Contexto, secao: SecaoDashboard) -> None:
    """Seção de H3 em cinco cartões, com o mapa dos grupos de prestador e duas figuras de barras separadas."""
    config = ctx.config
    mult = config.gold.multiplicador_taxa
    tabela = data.taxas_por_grupo(ctx.selecao, ctx.gold.grupos, mult)
    ids = data.ids_criterio_prestador(config)
    _cabecalho_secao(ctx, secao, "hipótese em profundidade")
    _bloco_hipotese(ctx, "H3")
    with _cartao("H3_medimos", f"2 · {TITULOS_BLOCOS[1]}"):
        _medida_prestador(ctx, ids)
    with _cartao("H3_onde", f"3 · {TITULOS_BLOCOS[2]}"):
        _paragrafos([_texto(ctx, "hipoteses", "H3", "onde")], "text-muted")
        _plotly(_mapa(ctx), "mapa_H3_grupos", _config_mapa(config))
    criterio = data.criterio_prestador(tabela, ids, mult)
    with _cartao("H3_dados", f"4 · {TITULOS_BLOCOS[3]}", sub=_sub_selecao(ctx)):
        _dados_prestador(ctx, tabela, ids, criterio)
    _bloco_leitura(ctx, "H3", criterio, _texto(ctx, "criterio", "prestador"), _detalhe_prestador(criterio))


def _medida_prestador(ctx: Contexto, ids: tuple[int, ...]) -> None:
    """Cartão 2 de H3: fonte e coluna da natureza jurídica (config), regra de cada grupo e n no Pará."""
    config = ctx.config
    medida = data.como_medimos(config, "H3")
    contagem = data.municipios_por_grupo(ctx.gold.municipios)
    regras = {REGRA_MAIS_DE_UM: "mais de um prestador no município",
              REGRA_SEM_INFORMACAO: "município ausente do SINISA"}
    linhas = []
    for grupo in medida["grupos"]:
        regra = (f"natureza jurídica: {', '.join(grupo['naturezas'])}" if grupo["naturezas"]
                 else regras.get(grupo["regra"], grupo["regra"]))
        papel = "hipótese" if grupo["id"] == ids[0] else ("comparação" if grupo["id"] in ids else "transparência")
        linhas.append({"Grupo": grupo["descricao"], "Regra (gold.grupos_prestador)": regra,
                       "Municípios (Pará)": contagem.get(grupo["id"], 0), "Papel no critério": papel})
    _paragrafos([_texto(ctx, "hipoteses", "H3", "como_medimos")])
    _html(f'<div class="small text-muted">Fonte <code>{_esc(medida["fonte"])}</code>, coluna '
          f'<code>{_esc(medida["coluna_natureza"])}</code> (vários prestadores separados por '
          f'<code>{_esc(medida["separador"])}</code>). Acesso: mediana do % sem rede (Censo 2022) por grupo; '
          f'mortalidade: Σ óbitos pós-neonatais ÷ Σ nascidos vivos × '
          f'{data.fmt_int(config.gold.multiplicador_taxa)} por grupo.</div>')
    st.dataframe(pd.DataFrame(linhas), hide_index=True, width="stretch")


def _dados_prestador(ctx: Contexto, tabela: pd.DataFrame, ids: tuple[int, ...], criterio: data.Criterio) -> None:
    """Cartão 4 de H3: KPIs (grupo da hipótese × maior dos outros), duas barras separadas, dispersão e tabela."""
    cores = ctx.config.dashboard.cores
    alvo = tabela[tabela["id_tipo_prestador"] == ids[0]].iloc[0]
    valores = criterio.valores
    c1, c2, c3, c4 = st.columns(4)
    c1.metric(f"Taxa pós-neonatal — {alvo['descricao']}", data.fmt_num(alvo["tx_pos_neonatal"]), border=True,
              help="Taxa agregada do grupo (por 1.000 nascidos vivos).")
    c2.metric("Maior taxa entre os outros", data.fmt_num(valores.get("maior_taxa")), border=True,
              help=f"Maior taxa agregada entre os grupos de comparação ({valores.get('maior_taxa_grupo', '—')}).")
    c3.metric(f"Mediana % sem rede — {alvo['descricao']}", data.fmt_num(alvo["mediana_pct_sem_rede_agua"]),
              border=True, help="Mediana do % de domicílios sem rede geral de água no grupo.")
    c4.metric("Maior mediana entre os outros", data.fmt_num(valores.get("maior_mediana")), border=True,
              help=f"Maior mediana entre os grupos de comparação ({valores.get('maior_mediana_grupo', '—')}).")
    rotulos = [f"{_quebrar(d)}<br><b>n = {n}</b>" for d, n in zip(tabela["descricao"], tabela["municipios"],
                                                                  strict=True)]
    opacidade = [1.0 if int(i) in ids else 0.45 for i in tabela["id_tipo_prestador"]]
    esquerda, direita = st.columns(2, gap="large")
    with esquerda:
        _plotly(_barras_grupo(tabela, rotulos, opacidade, cores.desfecho, "tx_pos_neonatal",
                              "Taxa agregada pós-neonatal por grupo", "por 1.000 nascidos vivos"), "grupos_taxa")
    with direita:
        _plotly(_barras_grupo(tabela, rotulos, opacidade, cores.agua, "mediana_pct_sem_rede_agua",
                              "Mediana do % de domicílios sem rede geral de água", "% dos domicílios"), "grupos_agua")
    st.caption("O critério de H3 compara só os grupos em cor cheia; \"Mais de um prestador\" e \"Sem informação no "
               "SINISA 2023\" aparecem esmaecidos, por transparência. Taxa e percentual ficam em figuras separadas "
               "(unidades diferentes, sem eixo duplo).")
    _plotly(_dispersao_grupos(ctx), "dispersao_H3")
    st.markdown("**Números por grupo de prestador**")
    exibida = tabela.loc[:, ~tabela.columns.isin(["id_tipo_prestador", "mediana_pct_sem_rede_agua_exata"])].rename(
        columns={"descricao": "Grupo", "municipios": "Municípios (n)", "nascidos_vivos": "Nascidos vivos",
                 "obitos_pos_neonatal": "Óbitos pós-neonatais", "tx_pos_neonatal": "Taxa pós-neonatal",
                 "mediana_pct_sem_rede_agua": "Mediana % sem rede de água"})
    st.dataframe(
        exibida.style.format(data.fmt_int, subset=["Municípios (n)", "Nascidos vivos", "Óbitos pós-neonatais"])
        .format(data.fmt_num, subset=["Taxa pós-neonatal", "Mediana % sem rede de água"]),
        hide_index=True, width="stretch",
    )


def _detalhe_prestador(criterio: data.Criterio) -> str:
    """Números do critério de H3 (mediana e taxa de cada grupo comparado), em HTML escapado."""
    grupos = criterio.valores.get("grupos", {})
    partes = [f"{_esc(g['descricao'])}: mediana <b>{data.fmt_num(g['mediana'])}</b> % · taxa "
              f"<b>{data.fmt_num(g['taxa'])}</b>" for g in grupos.values()]
    return "<br>".join(partes)


def _quebrar(texto: str, largura: int = 16) -> str:
    """Quebra um rótulo em linhas de até `largura` caracteres (`<br>` do Plotly), sem cortar palavras."""
    linhas: list[str] = []
    for palavra in texto.split():
        if linhas and len(linhas[-1]) + 1 + len(palavra) <= largura:
            linhas[-1] = f"{linhas[-1]} {palavra}"
        else:
            linhas.append(palavra)
    return "<br>".join(linhas)


def _barras_grupo(tabela: pd.DataFrame, rotulos: list[str], opacidade: list[float], cor: str, coluna: str,
                  titulo: str, eixo: str) -> go.Figure:
    """Barras por grupo de prestador numa cor só (uma medida por figura), com o n de cada grupo no rótulo."""
    fig = go.Figure(go.Bar(
        x=rotulos, y=tabela[coluna], marker={"color": cor, "opacity": opacidade},
        text=tabela[coluna].map(data.fmt_num), textposition="outside", cliponaxis=False,
        hovertemplate="<b>%{x}</b><br>%{text}<extra></extra>",
    ))
    return _layout_base(
        fig, title={"text": titulo, "font": {"size": 15}}, height=ALTURA_GRAFICO,
        margin={"l": 10, "r": 10, "t": 50, "b": 10}, showlegend=False,
        yaxis={"title": eixo, "gridcolor": COR_GRADE, "rangemode": "tozero"},
        xaxis={"tickfont": {"size": 11}, "tickangle": 0},
    )


def _dispersao_grupos(ctx: Contexto) -> go.Figure:
    """Dispersão % sem rede × taxa pós-neonatal (só pontos), cor = grupo de prestador, ponto ∝ nascidos vivos."""
    selecao = ctx.selecao
    fig = go.Figure()
    maximo = float(selecao["nascidos_vivos"].max()) if len(selecao) else 1.0
    for grupo, cor in _cores_grupos(ctx).items():
        parte = selecao[selecao["id_tipo_prestador"] == grupo]
        if parte.empty:
            continue
        fig.add_trace(go.Scatter(
            x=parte["pct_dom_sem_rede_agua"], y=parte["tx_mort_pos_neonatal"], mode="markers",
            name=str(parte["grupo_prestador"].iloc[0]),
            marker={"size": _tamanhos(parte["nascidos_vivos"], maximo), "color": cor, "opacity": 0.8,
                    "line": {"color": "#FFFFFF", "width": 0.6}},
            customdata=pd.DataFrame({"nome": parte["nome_municipio"], "nv": parte["nascidos_vivos"].map(data.fmt_int),
                                     "x": parte["pct_dom_sem_rede_agua"].map(data.fmt_num),
                                     "y": parte["tx_mort_pos_neonatal"].map(data.fmt_num)}),
            hovertemplate="<b>%{customdata[0]}</b><br>Sem rede geral de água: %{customdata[2]}%<br>"
                          "Taxa pós-neonatal: %{customdata[3]} por 1.000 NV<br>Nascidos vivos: %{customdata[1]}"
                          "<extra>%{fullData.name}</extra>",
        ))
    return _layout_base(
        fig, title={"text": "Municípios: % sem rede de água × taxa pós-neonatal, por prestador "
                            "(ponto ∝ nascidos vivos)", "font": {"size": 15}},
        height=ALTURA_GRAFICO + 60, legend={"orientation": "h", "y": -0.3},
        margin={"l": 10, "r": 10, "t": 50, "b": 20},
        xaxis={"title": "Domicílios sem rede geral de água (%)", "gridcolor": COR_GRADE},
        yaxis={"title": "por 1.000 nascidos vivos", "gridcolor": COR_GRADE, "rangemode": "tozero"},
    )


# --- Seção: Municípios (ficha e tabela) e rodapé ---------------------------------------------------------------


def _secao_municipios(ctx: Contexto, secao: SecaoDashboard) -> None:
    """Municípios: ficha de um município (ignora os filtros) e tabela da seleção com busca e download CSV."""
    _cabecalho_secao(ctx, secao, "ficha e tabela de municípios")
    with _cartao("municipios_ficha", "Ficha do município", sub="todos os municípios; ignora os filtros"):
        _ficha(ctx)
    with _cartao("municipios_tabela", "Tabela de municípios", sub=_sub_selecao(ctx)):
        _tabela(ctx.selecao)


def _ficha(ctx: Contexto) -> None:
    """Ficha de um município: exposições e quartis, grupo de prestador, contagens, taxas e localização."""
    config, municipios = ctx.config, ctx.gold.municipios
    painel = config.dashboard
    para = data.kpis(municipios, config.gold.multiplicador_taxa)
    nomes = municipios.sort_values("nome_municipio")
    opcoes = list(nomes["cod_municipio"])
    rotulo = dict(zip(nomes["cod_municipio"], nomes["nome_municipio"], strict=True))
    cod = st.selectbox("Município", options=opcoes, index=opcoes.index(data.municipio_padrao(municipios)),
                       format_func=rotulo.get, key="ficha_municipio",
                       help="Todos os 144 municípios (a ficha ignora os filtros).")
    f = data.ficha(municipios, cod)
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
        _plotly(_mapa(ctx, painel.metrica(DESFECHO), destaque=cod, altura=ALTURA_MAPA_FICHA), "mapa_ficha",
                _config_mapa(config))


def _delta_para(valor: float | None, referencia: float | None) -> str | None:
    """Texto pt-BR com sinal da diferença município − Pará (`data.diferenca_para`), ou `None` sem valor.

    Usa o hífen-menos ASCII: é por ele que o `st.metric` decide a seta e a cor do delta.
    """
    diferenca = data.diferenca_para(valor, referencia)
    if diferenca is None:
        return None
    return f"{_sinal(diferenca).replace('−', '-')} vs Pará"


def _tabela(selecao: pd.DataFrame) -> None:
    """Tabela dos municípios selecionados, com busca pelo nome e download em CSV (sem a geometria)."""
    busca = st.text_input("Buscar município", key="busca_tabela", placeholder="Digite parte do nome",
                          help="Sem diferenciar maiúsculas nem acentos. Os filtros do topo também valem.")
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


def _rodape(config: Config) -> None:
    """Fontes resumidas e a impressão digital da Gold (atual × referência versionada)."""
    hashes = data.hashes(config)
    atual, referencia = hashes["atual"], hashes["referencia"]
    if atual and referencia:
        situacao = "idêntica à referência" if atual == referencia else "diferente da referência"
    else:
        situacao = "comparação indisponível"
    orgaos = sorted({f["orgao"] for f in data.fontes(config)})
    st.divider()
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
