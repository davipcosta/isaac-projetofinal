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
    DatabaseConfig,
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

COR_CONTORNO_FORA: str = "#5C6370"
"""Contorno dos municípios fora do filtro no mapa (cinza do tema escuro)."""

COR_TEXTO: str = "#C9D1D9"
"""Cor do texto das figuras (texto claro do tema escuro)."""

COR_GRADE: str = "#262B35"
"""Cor das linhas de grade dos eixos (borda dos cartões do tema escuro)."""

COR_FUNDO_CARTAO: str = "#171A21"
"""Fundo dos cartões: contorno dos municípios nos mapas e dos pontos, e fundo do tooltip."""

PONTOS_ESCALA: int = 11
"""Pontos amostrados de uma escala nomeada do Plotly ao recortá-la a partir de `dashboard.escala_inicio`."""

SEPARADORES: str = ",."
"""Separadores do Plotly: vírgula decimal e ponto de milhar (pt-BR)."""

ALTURA_MAPA: int = 600
ALTURA_MAPA_PAR: int = 470
ALTURA_GRAFICO: int = 420
ALTURA_MAPA_FICHA: int = 380
ALTURA_DONUT: int = 330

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

@dataclass(frozen=True)
class Contexto:
    """O que toda seção usa: configuração, Gold, seleção dos filtros, textos e marcadores.

    Attributes:
        config: Configuração.
        gold: Gold lida (Pará inteiro).
        selecao: Municípios selecionados pelos filtros.
        assinatura: OIDs das tabelas da Gold (`data.assinatura_gold`; chave dos caches).
        conteudo: Textos de `dashboard.conteudo` (`None` se ausentes ou inválidos).
        marcadores: Valores dos marcadores `{nome}` dos textos (Pará inteiro).
        analises: Texto "Análise seguinte" de cada hipótese (`lauda/08`).
    """

    config: Config
    gold: data.GoldData
    selecao: pd.DataFrame
    assinatura: tuple[int, ...]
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
def _carregar(_db: DatabaseConfig, rotulo: str, assinatura: tuple[int, ...]) -> data.GoldData:
    """Lê a Gold (em cache por banco e assinatura; um novo `make run` recria as tabelas e muda a assinatura)."""
    return data.load_gold(_db)


def _gold_ou_parar(config: Config) -> tuple[data.GoldData, tuple[int, ...]]:
    """Lê a Gold ou mostra uma mensagem orientando `make run` e interrompe a página (sem stack trace)."""
    try:
        assinatura = data.assinatura_gold(config.database)
        return _carregar(config.database, config.database.label, assinatura), assinatura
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
def _colecao(_gold: data.GoldData, assinatura: tuple[int, ...], coluna: str,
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


def _cabecalho_secao(ctx: Contexto, secao: SecaoDashboard, descricao: str, *, sub: str = "",
                     extra: str = "") -> None:
    """Cabeçalho da seção: posição, rótulo em destaque, subtítulo curto, badges extras e o apresentador (se houver)."""
    secoes = ctx.config.dashboard.secoes
    posicao = next(i for i, s in enumerate(secoes, start=1) if s.id == secao.id)
    quem = (_badge(f"Apresenta: {secao.apresentador}", "text-bg-dark", pill=True) if secao.apresentador
            else _badge("Consulta livre", "text-bg-light", pill=True))
    sub_html = f'<div class="secao-sub">{_md_html(sub)}</div>' if sub else ""
    _html(f'<div class="secao-header"><div class="secao-textos"><div class="secao-kicker">Seção {posicao} de '
          f'{len(secoes)} · {_esc(descricao)}</div><div class="secao-titulo">{_esc(secao.rotulo)}</div>{sub_html}'
          f'</div><div class="ms-auto secao-badges">{extra}{quem}</div></div>')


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
    """Fonte, separadores pt-BR, fundo transparente e grade discreta (tema escuro) em qualquer figura."""
    fig.update_layout(separators=SEPARADORES, font={"family": estilo.FONTE, "color": COR_TEXTO},
                      plot_bgcolor="rgba(0,0,0,0)", paper_bgcolor="rgba(0,0,0,0)",
                      hoverlabel={"bgcolor": COR_FUNDO_CARTAO, "font_size": 13, "bordercolor": "#3A404B",
                                  "font": {"color": "#FFFFFF"}}, **layout)
    return fig


def _plotly(fig: go.Figure, chave: str, config: dict[str, Any] | None = None) -> None:
    """Exibe uma figura do Plotly ocupando a largura do contêiner, sem o logo do Plotly."""
    st.plotly_chart(fig, width="stretch", key=chave, config=config or {"displaylogo": False})


# --- Barra de filtros e KPIs -----------------------------------------------------------------------------------


def _barra_filtros(config: Config, gold: data.GoldData) -> pd.DataFrame:
    """Barra do topo: título do painel, contador da seleção e o botão "Filtros" (grupo de prestador e mínimo de NV)."""
    painel = config.dashboard
    grupos = dict(zip(gold.grupos["id_tipo_prestador"].astype(int), gold.grupos["descricao"], strict=True))
    contagem = data.municipios_por_grupo(gold.municipios)
    anos = data.desfecho(config)["anos"]
    with st.container(key="topo"):
        titulo, contador, botao = st.columns([3.4, 1.25, 0.85], gap="medium", vertical_alignment="center")
        with botao, st.popover("Filtros", icon=":material/tune:", width="stretch"):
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
            st.caption("Valem para mapas, gráficos, critérios e tabela. Os KPIs da Introdução são sempre do Pará "
                       "inteiro; a ficha do município ignora os filtros.")
        selecao = data.filtrar(gold.municipios, escolhidos, nv_minimo)
        with titulo:
            _html(f'<div class="topo-titulo">Painel <span>· Pará · {min(anos)}–{max(anos)}</span></div>')
        contador.metric("Municípios selecionados", f"{len(selecao)} de {len(gold.municipios)}",
                        icon=":material/filter_alt:")
    return selecao


def _kpis_para(ctx: Contexto) -> None:
    """KPIs do Pará (triênio): totais estaduais e diferenças para o quartil de pior acesso à água."""
    config, municipios = ctx.config, ctx.gold.municipios
    mult = config.gold.multiplicador_taxa
    para = data.kpis(municipios, mult)
    quartis = data.taxas_por_quartil(municipios, "quartil_sem_rede_agua", "pct_dom_sem_rede_agua", mult,
                                     config.gold.n_quantis)
    pior = quartis.iloc[-1]
    sinisa = data.cobertura_fontes(ctx.gold, config).get("sinisa2023")
    def parcela(coluna: str) -> str:
        total = float(quartis[coluna].sum())
        return f"{data.fmt_num(100 * float(pior[coluna]) / total, 1) if total else '—'}% no Q4 água"

    cartoes = [
        ("Municípios", data.fmt_int(para["municipios"]),
         "Municípios do Pará na Gold. O destaque informa quantos têm cobertura no SINISA 2023.",
         ":material/location_city:", f"{sinisa} no SINISA" if sinisa is not None else None, "blue"),
        ("Nascidos vivos", data.fmt_int(para["nascidos_vivos"]),
         "Nascidos vivos registrados de mães residentes, somados de 2021 a 2023 (Registro Civil, SIDRA 2612).",
         ":material/child_care:", parcela("nascidos_vivos"), "violet"),
        ("Óbitos pós-neonatais", data.fmt_int(para["obitos_pos_neonatal"]),
         "Óbitos registrados de 28 a 364 dias de idade, somados de 2021 a 2023 (Registro Civil, SIDRA 2654).",
         ":material/heart_broken:", parcela("obitos_pos_neonatal"), "orange"),
        ("Taxa pós-neonatal", data.fmt_num(para["tx_pos_neonatal"]),
         "Σ óbitos pós-neonatais ÷ Σ nascidos vivos × 1.000. A variação compara o quartil com menos rede de água "
         "(Q4) com o Pará.", ":material/monitoring:",
         _variacao(pior["tx_pos_neonatal"], para["tx_pos_neonatal"], "no Q4 água"), "inverse"),
        ("Taxa neonatal precoce", data.fmt_num(para["tx_neonatal_precoce"]),
         "Σ óbitos de 0 a 6 dias ÷ Σ nascidos vivos × 1.000. É o contraste de H1 e H2.", ":material/timer:",
         _variacao(pior["tx_neonatal_precoce"], para["tx_neonatal_precoce"], "no Q4 água"), "inverse"),
    ]
    with st.container(key="kpis_intro"):
        for coluna, (rotulo, valor, ajuda, icone, delta, cor) in zip(st.columns(5, gap="small"), cartoes,
                                                                      strict=True):
            coluna.metric(rotulo, valor, delta=delta, delta_color=cor, help=ajuda, icon=icone, border=True,
                          delta_arrow="auto" if cor in ("normal", "inverse") else "off")
    if ctx.filtrado:
        sel = data.kpis(ctx.selecao, mult)
        st.caption(
            f"**Seleção atual:** {data.fmt_int(sel['municipios'])} municípios · {data.fmt_int(sel['nascidos_vivos'])} "
            f"nascidos vivos · {data.fmt_int(sel['obitos_pos_neonatal'])} óbitos pós-neonatais · taxa pós-neonatal "
            f"{data.fmt_num(sel['tx_pos_neonatal'])} · neonatal precoce {data.fmt_num(sel['tx_neonatal_precoce'])}"
        )


# --- Seção: Introdução -----------------------------------------------------------------------------------------


def _secao_intro(ctx: Contexto, secao: SecaoDashboard) -> None:
    """Introdução: KPIs, mapa e ranking em destaque, prestadores, hipóteses, pergunta, contexto, recorte e limitações."""
    painel = ctx.config.dashboard
    _cabecalho_secao(ctx, secao, "contexto, pergunta e panorama", sub=_texto(ctx, "introducao", "lead"))
    _kpis_para(ctx)
    mapa, ranking = st.columns([1.85, 1], gap="medium")
    with mapa, _cartao("intro_panorama", "Panorama do Pará", sub="triênio 2021–2023"):
        metrica = _mapa_panorama(ctx)
    with ranking, _cartao("intro_ranking", "Ranking", sub=metrica.rotulo):
        _ranking(ctx, metrica)
    prestador, hipoteses, pergunta = st.columns([1, 1.3, 1.1], gap="medium")
    with prestador, _cartao("intro_prestador", "Prestador de água", sub="municípios · SINISA 2023"):
        _plotly(_figura_donut_grupos(ctx, ctx.selecao), "donut_prestador")
        st.caption("Cada fatia representa a participação dos municípios da seleção em um grupo de prestador. Passe o "
                   "mouse para ver a quantidade e a proporção.")
    with hipoteses, _cartao("intro_hipoteses", "Hipóteses"):
        _cartoes_hipoteses(ctx)
    with pergunta, _cartao("intro_pergunta", "Pergunta central"):
        _paragrafos([painel.pergunta], "lead")
    contexto, recorte, limitacoes = st.columns(3, gap="medium")
    with contexto, _cartao("intro_contexto", "Por que o componente pós-neonatal"):
        _lista(_textos(ctx, "introducao", "contexto"))
    with recorte, _cartao("intro_recorte", "Recorte"):
        _lista(_textos(ctx, "introducao", "recorte"))
    with limitacoes, _cartao("intro_limitacoes", "Limitações gerais"):
        _lista(list(painel.limitacoes))
    st.warning(painel.aviso, icon=":material/info:")


def _cartoes_hipoteses(ctx: Contexto) -> None:
    """As três hipóteses numa lista compacta: badge, rótulo da seção, enunciado (`dashboard.hipoteses`) e apresentador."""
    painel = ctx.config.dashboard
    linhas = []
    for hipotese in painel.hipoteses:
        secao = painel.secao(hipotese)
        quem = f"Apresenta: {secao.apresentador}" if secao.apresentador else "Sem apresentador"
        linhas.append(f'<div class="hip-linha">{_badge(hipotese, "text-bg-primary")}<div><div class="hip-titulo">'
                      f'{_esc(secao.rotulo)}</div><div class="hip-texto">{_esc(painel.hipoteses[hipotese])}</div>'
                      f'<div class="hip-quem">{_esc(quem)}</div></div></div>')
    _html(f'<div class="hip-lista">{"".join(linhas)}</div>')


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
            marker={"line": {"color": COR_FUNDO_CARTAO, "width": 0.5}}, customdata=_hover(foco, metrica),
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
            marker={"line": {"color": COR_FUNDO_CARTAO, "width": 0.5}}, customdata=_hover(parte, metrica),
            hovertemplate=_template_hover(None), name=f"{descricao} ({len(parte)})",
        ))
    return _layout_mapa(fig, ALTURA_MAPA, legend={"title": {"text": "Prestador de água (n na seleção)"},
                                                  "x": 0.0, "y": 0.0, "xanchor": "left", "yanchor": "bottom",
                                                  "bgcolor": "rgba(23,26,33,0.9)", "bordercolor": "#262B35",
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
        fig, height=ALTURA_MAPA - 10, margin={"l": 0, "r": 45, "t": 10, "b": 40}, bargap=0.35,
        yaxis={"autorange": "reversed", "tickfont": {"size": 12}},
        xaxis={"title": metrica.unidade, "showgrid": True, "gridcolor": COR_GRADE, "zeroline": False},
    )


# --- Seção: Dados e ligações -----------------------------------------------------------------------------------


def _secao_dados(ctx: Contexto, secao: SecaoDashboard) -> None:
    """Dados e ligações: números da Bronze, diagrama, chave comum, regras e uma ficha por fonte."""
    config = ctx.config
    _cabecalho_secao(ctx, secao, "fontes, arquivos brutos e como se ligam",
                     sub="Bronze → Silver → Gold, tudo ligado por `cod_municipio`.")
    arquivos, avisos = data.arquivos_bronze(config)
    total = int(arquivos["size_bytes"].sum())
    with st.container(key="kpis_dados"):
        c1, c2, c3, c4 = st.columns(4, gap="small")
        c1.metric("Fontes", data.fmt_int(len(config.sources)), border=True, icon=":material/hub:",
                  help="Fontes declaradas no config.yaml.")
        c2.metric("Arquivos brutos", data.fmt_int(len(arquivos)), border=True, icon=":material/description:",
                  help="Arquivos listados no manifesto da Bronze (um por fonte, ou um por ano no Registro Civil).")
        c3.metric("Tamanho total (bytes)", data.fmt_int(total), border=True, icon=":material/hard_drive:",
                  delta=data.fmt_bytes(total), delta_color="off", delta_arrow="off",
                  help=f"Soma de size_bytes no manifesto da Bronze: {data.fmt_bytes(total)}.")
        c4.metric("Chave comum", "cod_municipio", border=True, icon=":material/key:",
                  help=f"Código IBGE do município ({len(str(ctx.gold.municipios['cod_municipio'].iloc[0]))} dígitos).")
    if arquivos.empty:
        st.warning("O manifesto da Bronze não pôde ser lido: a lista de arquivos brutos não está disponível. As "
                   "demais seções não dependem dele.", icon=":material/folder_off:")
    for aviso in avisos:
        st.warning(aviso, icon=":material/warning:")
    campos = _campos_codigo(ctx)
    with _cartao("dados_diagrama", "Do arquivo bruto à Gold", sub="Bronze → Silver → Gold"):
        ligacoes = (ctx.conteudo or {}).get("dados", {}).get("ligacoes", {})
        st.graphviz_chart(data.diagrama_ligacao(config, ligacoes, campos), width="stretch")
        st.caption("Verde: junção por cod_municipio · tracejado: domínio por chave estrangeira · pontilhado: domínio "
                   "gravado da fonte.")
    chave, regras = st.columns([1.45, 1], gap="medium")
    with chave:
        _cartao_chave(ctx, arquivos, campos)
    with regras, _cartao("dados_regras", "Regras de ligação"):
        _lista(_textos(ctx, "dados", "regras_ligacao"))
    _html('<div class="secao-kicker grade-titulo">Fontes e arquivos brutos da Bronze</div>')
    fontes = list(config.sources)
    for par in range(0, len(fontes), 3):
        colunas = st.columns(3, gap="medium")
        for coluna, fonte in zip(colunas, fontes[par:par + 3], strict=False):
            with coluna:
                _cartao_fonte(ctx, fonte, arquivos[arquivos["source_id"] == fonte.id], campos.get(fonte.id))


def _campos_codigo(ctx: Contexto) -> dict[str, str | None]:
    """Campo do código IBGE de cada fonte: do config; na falta dele, o `campo_codigo` de `conteudo.yaml`."""
    campos = data.campos_codigo(ctx.config)
    fontes = (ctx.conteudo or {}).get("dados", {}).get("fontes", {})
    return {f: c or (fontes.get(f) or {}).get("campo_codigo") for f, c in campos.items()}


def _cartao_chave(ctx: Contexto, arquivos: pd.DataFrame, campos: dict[str, str | None]) -> None:
    """Cartão da chave comum: tabela fonte → campo do código, municípios cobertos e arquivos."""
    cobertura = data.cobertura_fontes(ctx.gold, ctx.config)
    total = len(ctx.gold.municipios)
    tabela = pd.DataFrame([{
        "Fonte": f.id, "Órgão": f.agency.split(" — ")[0], "Campo do código IBGE": campos.get(f.id) or "—",
        "Municípios cobertos": f"{cobertura[f.id]} de {total}",
        "Arquivos": int((arquivos["source_id"] == f.id).sum()),
    } for f in ctx.config.sources])
    with _cartao("dados_chave", "Chave comum: cod_municipio", badges=[_badge("VARCHAR(7)", "text-bg-light")]):
        _paragrafos([_texto(ctx, "dados", "chave")], "small text-muted")
        st.dataframe(tabela, hide_index=True, width="stretch")


def _cartao_fonte(ctx: Contexto, fonte: Any, arquivos: pd.DataFrame, campo: str | None) -> None:
    """Cartão de uma fonte: uso no projeto (conteúdo), campo do código, cobertura, página e arquivos (recolhidos)."""
    cobertura = data.cobertura_fontes(ctx.gold, ctx.config)[fonte.id]
    badges = [_badge(fonte.format, "text-bg-primary")]
    with _cartao(f"fonte_{fonte.id}", fonte.id, sub=fonte.agency.split(" — ")[0], badges=badges):
        _paragrafos([_texto(ctx, "dados", "fontes", fonte.id, "uso")], "small")
        st.markdown(f"Código IBGE em `{campo or '—'}` · **{cobertura} de {len(ctx.gold.municipios)}** municípios · "
                    f"[página da fonte]({fonte.page})")
        if arquivos.empty:
            st.info("Não há arquivo desta fonte no manifesto da Bronze.", icon=":material/folder_off:")
            return
        exibida = pd.DataFrame({
            "Arquivo": arquivos["filename"], "Tamanho (bytes)": arquivos["size_bytes"].map(data.fmt_int),
            "Coleta (UTC)": arquivos["collected_at_utc"], "sha256": arquivos["sha256"].map(data.sha_abreviado),
            "URL": arquivos["url"], "Formato": arquivos["format"],
        })
        with st.expander(f"{len(arquivos)} arquivo{'s' if len(arquivos) != 1 else ''} na Bronze",
                         icon=":material/folder:"):
            st.dataframe(exibida, hide_index=True, width="stretch",
                         column_config={"Tamanho (bytes)": st.column_config.Column(width="small"),
                                        "sha256": st.column_config.Column(width="small"),
                                        "URL": st.column_config.LinkColumn("URL", width="medium")})


# --- Seções H1 e H2 (quartis) ----------------------------------------------------------------------------------


def _secao_quartis(ctx: Contexto, secao: SecaoDashboard) -> None:
    """Seção de H1 ou H2: KPIs, os dois mapas, barras por quartil, dispersão, leitura e como medimos."""
    hipotese = secao.id
    quartil, exposicao = COLUNAS_QUARTIS[hipotese]
    config, painel = ctx.config, ctx.config.dashboard
    mult = config.gold.multiplicador_taxa
    tabela = data.taxas_por_quartil(ctx.selecao, quartil, exposicao, mult, config.gold.n_quantis)
    criterio = data.criterio_quartis(tabela, mult)
    metrica = painel.metrica(exposicao)
    _cabecalho_secao(ctx, secao, "hipótese em profundidade", sub=painel.hipoteses[hipotese],
                     extra=_pilula_criterio(criterio))
    _kpis_quartis(ctx, hipotese, tabela)
    for coluna, m in zip(st.columns(2, gap="medium"), (metrica, painel.metrica(DESFECHO)), strict=True):
        with coluna, _cartao(f"{hipotese}_mapa_{m.coluna}", m.rotulo, sub=m.unidade):
            _plotly(_mapa(ctx, m, altura=ALTURA_MAPA_PAR), f"mapa_{hipotese}_{m.coluna}", _config_mapa(config))
            st.caption(f"Cada área é um município; a cor representa {m.rotulo.lower()} ({m.unidade}). Cinza = fora "
                       "dos filtros. Passe o mouse para consultar os valores.")
    barras, pontos = st.columns(2, gap="medium")
    with barras, _cartao(f"{hipotese}_quartis", "Taxas por quartil", sub=_sub_selecao(ctx)):
        para = data.kpis(ctx.gold.municipios, mult)
        _plotly(_figura_quartis(ctx, tabela, metrica, para["tx_pos_neonatal"]), f"quartis_{hipotese}")
        st.caption("Rosa = mortalidade pós-neonatal; cinza = neonatal precoce (contraste). Q1 tem menor valor da "
                   "exposição; Q4, maior. As taxas são óbitos ÷ nascidos vivos × 1.000.")
    with pontos, _cartao(f"{hipotese}_dispersao", "Municípios", sub="ponto ∝ nascidos vivos"):
        eixo_y = st.radio("Taxa no eixo vertical", options=list(TAXAS), format_func=TAXAS.get, horizontal=True,
                          key=f"eixo_{hipotese}", label_visibility="collapsed")
        _plotly(_figura_dispersao_quartis(ctx, exposicao, quartil, eixo_y, metrica), f"dispersao_{hipotese}")
        st.caption("Cada ponto = um município; eixo X = exposição; eixo Y = taxa selecionada; cor = quartil da "
                   "exposição; pontos maiores = mais nascidos vivos. Passe o mouse para ver os detalhes.")
    leitura, medida = st.columns([1.35, 1], gap="medium")
    detalhe = (f"Q4 − Q1 pós-neonatal: <b>{_sinal(criterio.valores.get('dif_pos'))}</b> · Q4 − Q1 neonatal precoce: "
               f"<b>{_sinal(criterio.valores.get('dif_precoce'))}</b> (por {data.fmt_int(mult)} nascidos vivos).")
    with leitura:
        _bloco_leitura(ctx, hipotese, criterio, _texto(ctx, "criterio", "quartis"), detalhe)
    with medida, _cartao(f"{hipotese}_medimos", "Como medimos"):
        _medida_censo(ctx, hipotese, quartil)
    with st.expander("Números por quartil", icon=":material/table_chart:"):
        st.caption("Contagens, taxas e faixa da exposição em cada quartil; os quartis são os definidos na Gold.")
        st.dataframe(_estilo_quartis(tabela), hide_index=True, width="stretch")


def _sub_selecao(ctx: Contexto) -> str:
    """Subtítulo dos cartões de dados: Pará inteiro ou a seleção atual."""
    if ctx.filtrado:
        return f"seleção atual: {len(ctx.selecao)} de {len(ctx.gold.municipios)} municípios"
    return f"Pará inteiro: {len(ctx.gold.municipios)} municípios"


def _medida_censo(ctx: Contexto, hipotese: str, quartil: str) -> None:
    """Como medimos (H1/H2): tabela e categorias do SIDRA (do config), desfecho, contraste, quartis e taxa agregada."""
    config = ctx.config
    medida = data.como_medimos(config, hipotese)
    saida = data.desfecho(config)
    anos = saida["anos"]
    mult = data.fmt_int(config.gold.multiplicador_taxa)
    n_quartil = data.municipios_por_quartil(ctx.gold.municipios, quartil, config.gold.n_quantis)
    categorias = "".join(f"<li>{_badge(str(c), 'text-bg-light')} {_esc(d)}</li>" for c, d in medida["categorias"])
    regra = ("% sem rede = 1 − (categoria abaixo ÷ Total)" if hipotese == "H1"
             else "% precário = (soma das categorias abaixo) ÷ Total")
    pos, pre = saida["pos"], saida["precoce"]
    _html(f'<div class="bs-card"><div class="card-header">Exposição {_badge("Censo 2022", "text-bg-primary")}</div>'
          f'<div class="card-body small">Tabela SIDRA <b>{medida["tabela_sidra"]}</b> (fonte '
          f'<code>{_esc(medida["fonte"])}</code>), Total = categoria <b>{medida["total"]}</b>.<br>'
          f'{_esc(regra)}:<ul>{categorias}</ul></div></div>')
    _html(f'<div class="bs-card"><div class="card-header">Desfecho e contraste '
          f'{_badge("Registro Civil", "text-bg-pink")}</div><div class="card-body small">'
          f'<b>Desfecho:</b> óbitos da SIDRA <b>{saida["tabela_obitos"]}</b>, faixa '
          f'{_badge(str(pos["codigo"]), "text-bg-light")} '
          f'{_esc(pos["descricao"])}, ÷ nascidos vivos da SIDRA <b>{saida["tabela_nascidos"]}</b> × {mult}.<br>'
          f'<b>Contraste:</b> faixa {_badge(str(pre["codigo"]), "text-bg-light")} {_esc(pre["descricao"])}, mesmo '
          f'denominador.<br><b>Período:</b> soma de {min(anos)} a {max(anos)}.<br><b>Quartis da Gold:</b> '
          f'{config.gold.n_quantis} grupos com {", ".join(str(n) for n in n_quartil)} municípios (Pará inteiro).'
          f'<br><b>Taxa agregada:</b> Σ óbitos ÷ Σ nascidos vivos × {mult}.</div></div>')


def _rotulo_quartil(linha: Any) -> str:
    """Rótulo do eixo x: quartil e faixa de percentual dos municípios selecionados."""
    if linha.exposicao_min is None or pd.isna(linha.exposicao_min):
        return f"<b>Q{linha.quartil}</b><br>sem municípios"
    return (f"<b>Q{linha.quartil}</b><br>{data.fmt_num(linha.exposicao_min, 1)}–"
            f"{data.fmt_num(linha.exposicao_max, 1)}%<br>n = {linha.municipios}")


def _figura_quartis(ctx: Contexto, tabela: pd.DataFrame, metrica: MetricaDashboard,
                    taxa_para: float | None) -> go.Figure:
    """Barras das taxas agregadas por quartil: pós-neonatal (rosa) e neonatal precoce (cinza) lado a lado.

    Sem linha de referência: a taxa do Pará vai para o título da legenda (e para um KPI acima).
    """
    cores = ctx.config.dashboard.cores
    x = [_rotulo_quartil(linha) for linha in tabela.itertuples(index=False)]
    fig = go.Figure()
    for coluna, nome, cor in (("tx_pos_neonatal", TAXAS["tx_mort_pos_neonatal"], cores.desfecho),
                              ("tx_neonatal_precoce", TAXAS["tx_mort_neonatal_precoce"], cores.contraste)):
        fig.add_trace(go.Bar(
            x=x, y=tabela[coluna], name=nome, marker={"color": cor, "cornerradius": 6},
            text=tabela[coluna].map(data.fmt_num), textposition="outside", cliponaxis=False,
            customdata=tabela[["municipios", "nascidos_vivos"]].map(data.fmt_int),
            hovertemplate=f"<b>{nome}</b><br>%{{text}} por 1.000 NV<br>%{{customdata[0]}} municípios · "
                          "%{customdata[1]} nascidos vivos<extra></extra>",
        ))
    return _layout_base(
        fig, barmode="group", bargap=0.3, bargroupgap=0.08, height=ALTURA_GRAFICO,
        legend={"orientation": "h", "y": -0.28, "x": 0,
                "title": {"text": f"Pará, pós-neonatal: <b>{data.fmt_num(taxa_para)}</b> por 1.000 NV",
                          "side": "top"}},
        margin={"l": 10, "r": 10, "t": 20, "b": 10},
        yaxis={"title": "por 1.000 nascidos vivos", "gridcolor": COR_GRADE, "rangemode": "tozero"},
        xaxis={"title": f"Quartil de {metrica.rotulo.lower()} (1 = melhor · 4 = pior)", "tickfont": {"size": 12}},
    )


def _tamanhos(nascidos: pd.Series, maximo: float) -> pd.Series:
    """Diâmetro dos pontos proporcional à raiz dos nascidos vivos (área ∝ nascidos vivos).

    Args:
        nascidos: Nascidos vivos dos municípios desenhados.
        maximo: Maior número de nascidos vivos da seleção (mesma escala para todas as séries do gráfico).
    """
    return 6 + 34 * (nascidos / max(maximo, 1.0)) ** 0.5


def _cores_quartis(ctx: Contexto, metrica: MetricaDashboard, n_quantis: int) -> list[str]:
    """Uma cor por quartil, amostrada da escala da exposição a partir de `escala_inicio` (visível no fundo escuro)."""
    inicio = ctx.config.dashboard.escala_inicio
    pontos = [inicio + (1 - inicio) * i / max(n_quantis - 1, 1) for i in range(n_quantis)]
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
                    "color": cores[(int(q) - 1) % len(cores)], "opacity": 0.85,
                    "line": {"color": COR_FUNDO_CARTAO, "width": 0.6}},
            customdata=pd.DataFrame({"nome": parte["nome_municipio"], "nv": parte["nascidos_vivos"].map(data.fmt_int),
                                     "x": parte[exposicao].map(data.fmt_num),
                                     "y": parte[eixo_y].map(data.fmt_num)}),
            hovertemplate="<b>%{customdata[0]}</b><br>" + metrica.rotulo + ": %{customdata[2]}%<br>"
                          + TAXAS[eixo_y] + ": %{customdata[3]} por 1.000 NV<br>Nascidos vivos: %{customdata[1]}"
                          "<extra>%{fullData.name}</extra>",
        ))
    return _layout_base(
        fig, height=ALTURA_GRAFICO, legend={"title": "Quartil", "orientation": "h", "y": -0.22},
        margin={"l": 10, "r": 10, "t": 10, "b": 10},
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
    """Cartão "Leitura": parte descritiva do critério avaliada e a "Análise seguinte" (a leitura em si é falada)."""
    with _cartao(f"{hipotese}_leitura", "Leitura", badges=[_pilula_criterio(criterio)]):
        classe, rotulo = ESTADOS_CRITERIO[criterio.estado]
        if criterio.estado == data.INDISPONIVEL:
            rotulo = f"{rotulo} ({criterio.motivo})"
            detalhe_html = "Amplie os filtros para incluir os quartis ou grupos comparados."
        escopo = (f"Vale para a seleção atual ({len(ctx.selecao)} de {len(ctx.gold.municipios)} municípios)."
                  if ctx.filtrado else f"Avaliado sobre os {len(ctx.gold.municipios)} municípios do Pará (sem filtro).")
        corpo = (f"{('Regra: ' + _md_html(regra) + '<br>') if regra else ''}{detalhe_html}<br>"
                 f'<span class="small">{_esc(escopo)}</span>')
        _alerta(classe, f"Parte descritiva do critério de {DOC_CRITERIO}: {rotulo}", corpo)
        _analise_seguinte(hipotese, ctx.analises)


def _analise_seguinte(hipotese: str, analises: dict[str, str]) -> None:
    """Texto "Análise seguinte" da hipótese, extraído de `lauda/08_resultados_gold.md` (não executada aqui)."""
    texto = analises.get(hipotese)
    if texto:
        with st.expander(f"Análise seguinte ({hipotese}) — não executada aqui", icon=":material/arrow_forward:"):
            st.info(f"**Análise seguinte ({hipotese})** — não executada aqui (o projeto termina na Gold): {texto}")
    else:
        st.warning(f"Texto \"Análise seguinte ({hipotese})\" não encontrado em lauda/08_resultados_gold.md.")


# --- Seção H3 (prestador de água) ------------------------------------------------------------------------------


def _secao_prestador(ctx: Contexto, secao: SecaoDashboard) -> None:
    """Seção de H3: KPIs, mapa dos grupos com a rosca de nascidos vivos, barras por grupo, dispersão e leitura."""
    config = ctx.config
    mult = config.gold.multiplicador_taxa
    tabela = data.taxas_por_grupo(ctx.selecao, ctx.gold.grupos, mult)
    ids = data.ids_criterio_prestador(config)
    criterio = data.criterio_prestador(tabela, ids, mult)
    cores = config.dashboard.cores
    _cabecalho_secao(ctx, secao, "hipótese em profundidade", sub=config.dashboard.hipoteses["H3"],
                     extra=_pilula_criterio(criterio))
    _kpis_prestador(tabela, ids, criterio)
    mapa, rosca = st.columns([1.8, 1], gap="medium")
    with mapa, _cartao("H3_mapa", "Prestador de água por município", sub=_sub_selecao(ctx)):
        _plotly(_mapa(ctx), "mapa_H3_grupos", _config_mapa(config))
        st.caption("Cada cor identifica o grupo de prestador; a legenda informa o número de municípios. Cinza = fora "
                   "dos filtros. Passe o mouse para ver os dados do município.")
    with rosca, _cartao("H3_rosca", "Nascidos vivos por prestador", sub="triênio 2021–2023"):
        _plotly(_figura_donut_grupos(ctx, ctx.selecao, "nascidos_vivos", "nascidos vivos"), "donut_H3")
        st.caption("Cada fatia mostra a participação dos nascidos vivos de um grupo; o total está no centro.")
    rotulos = [f"{_quebrar(d)}<br><b>n = {n}</b>" for d, n in zip(tabela["descricao"], tabela["municipios"],
                                                                  strict=True)]
    opacidade = [1.0 if int(i) in ids else 0.35 for i in tabela["id_tipo_prestador"]]
    taxa, agua = st.columns(2, gap="medium")
    with taxa, _cartao("H3_taxa", "Taxa pós-neonatal por grupo", sub="por 1.000 nascidos vivos"):
        _plotly(_barras_grupo(tabela, rotulos, opacidade, cores.desfecho, "tx_pos_neonatal", "por 1.000 NV"),
                "grupos_taxa")
        st.caption("Cada barra é um grupo; n no rótulo = municípios. A taxa usa a soma dos óbitos dividida pela soma "
                   "dos nascidos vivos.")
    with agua, _cartao("H3_agua", "Mediana do % sem rede de água", sub="% dos domicílios"):
        _plotly(_barras_grupo(tabela, rotulos, opacidade, cores.agua, "mediana_pct_sem_rede_agua", "% dos domicílios"),
                "grupos_agua")
        st.caption("Cada barra é um grupo; n no rótulo = municípios. A mediana resume o percentual municipal sem rede.")
    st.caption("Cores fortes = COSANPA, serviço municipal e empresa privada, comparados no critério; cores esmaecidas "
               "= grupos mostrados apenas por transparência.")
    with _cartao("H3_dispersao", "Municípios: % sem rede × taxa pós-neonatal", sub="ponto ∝ nascidos vivos"):
        _plotly(_dispersao_grupos(ctx), "dispersao_H3")
        st.caption("Cada ponto = município; eixo X = % sem rede; eixo Y = taxa pós-neonatal; cor = grupo de prestador; "
                   "pontos maiores = mais nascidos vivos. Passe o mouse para ver os detalhes.")
    leitura, medida = st.columns([1.35, 1], gap="medium")
    with leitura:
        _bloco_leitura(ctx, "H3", criterio, _texto(ctx, "criterio", "prestador"), _detalhe_prestador(criterio))
    with medida, _cartao("H3_medimos", "Como medimos"):
        _medida_prestador(ctx, ids)
    exibida = tabela.loc[:, ~tabela.columns.isin(["id_tipo_prestador", "mediana_pct_sem_rede_agua_exata"])].rename(
        columns={"descricao": "Grupo", "municipios": "Municípios (n)", "nascidos_vivos": "Nascidos vivos",
                 "obitos_pos_neonatal": "Óbitos pós-neonatais", "tx_pos_neonatal": "Taxa pós-neonatal",
                 "mediana_pct_sem_rede_agua": "Mediana % sem rede de água"})
    with st.expander("Números por grupo de prestador", icon=":material/table_chart:"):
        st.dataframe(
            exibida.style.format(data.fmt_int, subset=["Municípios (n)", "Nascidos vivos", "Óbitos pós-neonatais"])
            .format(data.fmt_num, subset=["Taxa pós-neonatal", "Mediana % sem rede de água"]),
            hide_index=True, width="stretch",
        )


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
    _html(f'<div class="small text-muted">Fonte <code>{_esc(medida["fonte"])}</code>, coluna '
          f'<code>{_esc(medida["coluna_natureza"])}</code> (vários prestadores separados por '
          f'<code>{_esc(medida["separador"])}</code>). Acesso: mediana do % sem rede (Censo 2022) por grupo; '
          f'mortalidade: Σ óbitos pós-neonatais ÷ Σ nascidos vivos × '
          f'{data.fmt_int(config.gold.multiplicador_taxa)} por grupo.</div>')
    st.dataframe(pd.DataFrame(linhas), hide_index=True, width="stretch")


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
                  eixo: str) -> go.Figure:
    """Barras por grupo de prestador numa cor só (uma medida por figura), com o n de cada grupo no rótulo."""
    fig = go.Figure(go.Bar(
        x=rotulos, y=tabela[coluna], marker={"color": cor, "opacity": opacidade, "cornerradius": 6},
        text=tabela[coluna].map(data.fmt_num), textposition="outside", cliponaxis=False,
        hovertemplate="<b>%{x}</b><br>%{text}<extra></extra>",
    ))
    return _layout_base(
        fig, height=ALTURA_GRAFICO, bargap=0.35, margin={"l": 10, "r": 10, "t": 20, "b": 10}, showlegend=False,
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
            marker={"size": _tamanhos(parte["nascidos_vivos"], maximo), "color": cor, "opacity": 0.85,
                    "line": {"color": COR_FUNDO_CARTAO, "width": 0.6}},
            customdata=pd.DataFrame({"nome": parte["nome_municipio"], "nv": parte["nascidos_vivos"].map(data.fmt_int),
                                     "x": parte["pct_dom_sem_rede_agua"].map(data.fmt_num),
                                     "y": parte["tx_mort_pos_neonatal"].map(data.fmt_num)}),
            hovertemplate="<b>%{customdata[0]}</b><br>Sem rede geral de água: %{customdata[2]}%<br>"
                          "Taxa pós-neonatal: %{customdata[3]} por 1.000 NV<br>Nascidos vivos: %{customdata[1]}"
                          "<extra>%{fullData.name}</extra>",
        ))
    return _layout_base(
        fig, height=ALTURA_GRAFICO + 40, legend={"orientation": "h", "y": -0.3},
        margin={"l": 10, "r": 10, "t": 10, "b": 10},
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
        st.caption("O município selecionado fica destacado; os demais aparecem em cinza. Passe o mouse para consultar "
                   "as taxas e exposições.")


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
        f"Fontes: {'; '.join(orgaos)}. Dados lidos só do esquema gold do banco {config.database.dbname} "
        "(somente leitura). Leitura descritiva: nenhum teste estatístico ou modelo."
    )
    st.caption(
        f"Impressão digital da Gold — atual: `{atual or 'indisponível'}` · referência "
        f"({config.reproducao.referencia.name}): `{referencia or 'indisponível'}` · {situacao}."
    )


# --- Novas peças do layout ---------------------------------------------------------------------------------


def _variacao(valor: float | None, referencia: float | None, sufixo: str) -> str | None:
    """Variação percentual pt-BR com sinal ASCII (o `st.metric` decide seta e cor por ele), ou `None`."""
    if valor is None or referencia in (None, 0) or pd.isna(valor) or pd.isna(referencia):
        return None
    pct = (float(valor) - float(referencia)) / float(referencia) * 100
    sinal = "+" if pct > 0 else ("-" if pct < 0 else "")
    return f"{sinal}{data.fmt_num(abs(pct), 1)}% {sufixo}"


def _mapa_panorama(ctx: Contexto) -> MetricaDashboard:
    """Mapa panorama com a métrica escolhida no seletor (a mesma do ranking); devolve a métrica escolhida."""
    painel = ctx.config.dashboard
    metricas = {m.coluna: m for m in painel.metricas}
    coluna = st.radio("Métrica do mapa e do ranking", options=list(metricas), horizontal=True,
                      format_func=lambda c: metricas[c].rotulo, key="metrica_mapa", label_visibility="collapsed")
    if ctx.selecao.empty:
        st.info("Nenhum município atende aos filtros. Amplie a seleção no botão Filtros.")
    _plotly(_mapa(ctx, metricas[coluna]), "mapa", _config_mapa(ctx.config))
    st.caption("Cada área é um município; a cor representa a métrica selecionada. Passe o mouse para ver os valores; "
               "cinza = fora dos filtros.")
    return metricas[coluna]


def _ranking(ctx: Contexto, metrica: MetricaDashboard) -> None:
    """Ranking dos municípios pela métrica do mapa (maiores ou menores valores)."""
    ordem = st.radio("Ranking", options=["Maiores valores", "Menores valores"], horizontal=True,
                     key="ordem_ranking", label_visibility="collapsed")
    top = data.ranking(ctx.selecao, metrica.coluna, ctx.config.dashboard.ranking_n,
                       crescente=ordem == "Menores valores")
    faixa = data.faixa_metrica(ctx.selecao, metrica.coluna)
    _plotly(_figura_ranking(ctx, top, metrica, ordem, faixa), "ranking")
    st.caption(f"Mostra os {len(top)} municípios com {ordem.lower()} para a mesma métrica do mapa. Passe o mouse "
               "para ver o valor e os nascidos vivos.")


def _figura_donut_grupos(ctx: Contexto, frame: pd.DataFrame, coluna: str | None = None,
                         centro: str = "municípios") -> go.Figure:
    """Rosca por grupo de prestador (cores de `dashboard.cores.grupos`): nº de municípios ou soma de `coluna`."""
    nomes = dict(zip(ctx.gold.grupos["id_tipo_prestador"].astype(int), ctx.gold.grupos["descricao"], strict=True))
    valores = {g: (int((frame["id_tipo_prestador"] == g).sum()) if coluna is None
                   else int(frame.loc[frame["id_tipo_prestador"] == g, coluna].sum()))
               for g in _cores_grupos(ctx)}
    ids = [g for g, v in valores.items() if v > 0]
    cores = _cores_grupos(ctx)
    fig = go.Figure(go.Pie(
        labels=[nomes[g] for g in ids], values=[valores[g] for g in ids], hole=0.7, sort=False,
        direction="clockwise", textinfo="none",
        marker={"colors": [cores[g] for g in ids], "line": {"color": COR_FUNDO_CARTAO, "width": 3}},
        hovertemplate="<b>%{label}</b><br>%{value:,.0f} " + centro + " (%{percent})<extra></extra>",
    ))
    total = data.fmt_int(sum(valores.values()))
    return _layout_base(
        fig, height=ALTURA_DONUT, margin={"l": 10, "r": 10, "t": 10, "b": 10}, showlegend=True,
        legend={"orientation": "h", "x": 0.5, "xanchor": "center", "y": -0.02, "yanchor": "top",
                "font": {"size": 11}},
        annotations=[{"text": f"<b>{total}</b><br><span style='font-size:12px'>{centro}</span>", "showarrow": False,
                      "x": 0.5, "y": 0.5, "font": {"size": 24, "color": "#FFFFFF"}}],
    )


def _pilula_criterio(criterio: data.Criterio) -> str:
    """Badge do estado da parte descritiva do critério, para o cabeçalho da seção."""
    classe, rotulo = {data.ATENDIDO: ("text-bg-success", "critério atendido"),
                      data.NAO_ATENDIDO: ("text-bg-secondary", "critério não atendido"),
                      data.INDISPONIVEL: ("text-bg-warning", "critério indisponível")}[criterio.estado]
    return _badge(rotulo, classe, pill=True) + " "


def _kpis_quartis(ctx: Contexto, hipotese: str, tabela: pd.DataFrame) -> None:
    """KPIs de H1/H2: Q4 − Q1 nas duas taxas, taxa de referência do Pará e municípios na seleção."""
    mult = ctx.config.gold.multiplicador_taxa
    para = data.kpis(ctx.gold.municipios, mult)
    dif_pos = data.diferenca_extremos(tabela, "obitos_pos_neonatal", mult)
    dif_pre = data.diferenca_extremos(tabela, "obitos_neonatal_precoce", mult)
    q1, q4 = tabela.iloc[0], tabela.iloc[-1]
    with st.container(key=f"kpis_{hipotese}"):
        c1, c2, c3, c4 = st.columns(4, gap="small")
        c1.metric("Q4 − Q1, taxa pós-neonatal", _sinal(dif_pos), border=True, icon=":material/trending_up:",
                  delta=_variacao(q4["tx_pos_neonatal"], q1["tx_pos_neonatal"], "Q4 vs Q1"), delta_color="inverse",
                  help="Taxa agregada do Q4 menos a do Q1, por 1.000 nascidos vivos. Positivo = sentido esperado "
                       "pela hipótese.")
        c2.metric("Q4 − Q1, taxa neonatal precoce", _sinal(dif_pre), border=True, icon=":material/timer:",
                  delta=_variacao(q4["tx_neonatal_precoce"], q1["tx_neonatal_precoce"], "Q4 vs Q1"),
                  delta_color="inverse",
                  help="Mesma diferença para o contraste. A hipótese espera gradiente maior na pós-neonatal.")
        c3.metric("Taxa pós-neonatal do Pará", data.fmt_num(para["tx_pos_neonatal"]), border=True,
                  icon=":material/monitoring:",
                  help="Referência estadual: Σ óbitos pós-neonatais ÷ Σ nascidos vivos × 1.000 nos 144 municípios.")
        c4.metric("Municípios na seleção", data.fmt_int(int(tabela["municipios"].sum())), border=True,
                  icon=":material/location_city:",
                  help="Quartis da Gold (36 municípios cada no Pará inteiro); filtros não os recalculam.")


def _kpis_prestador(tabela: pd.DataFrame, ids: tuple[int, ...], criterio: data.Criterio) -> None:
    """KPIs de H3: taxa e mediana do grupo da hipótese contra o maior valor entre os outros."""
    alvo = tabela[tabela["id_tipo_prestador"] == ids[0]].iloc[0]
    valores = criterio.valores
    with st.container(key="kpis_H3"):
        c1, c2, c3, c4 = st.columns(4, gap="small")
        c1.metric(f"Taxa pós-neonatal — {alvo['descricao']}", data.fmt_num(alvo["tx_pos_neonatal"]), border=True,
                  icon=":material/monitoring:",
                  delta=_variacao(alvo["tx_pos_neonatal"], valores.get("maior_taxa"), "vs outros"),
                  delta_color="inverse",
                  help="Taxa agregada do grupo (por 1.000 nascidos vivos), comparada com a maior taxa dos outros grupos.")
        c2.metric("Maior taxa entre os outros", data.fmt_num(valores.get("maior_taxa")), border=True,
                  icon=":material/leaderboard:",
                  help=f"Maior taxa agregada entre os grupos de comparação ({valores.get('maior_taxa_grupo', '—')}).")
        c3.metric(f"Mediana % sem rede — {alvo['descricao']}", data.fmt_num(alvo["mediana_pct_sem_rede_agua"]),
                  border=True, icon=":material/water_drop:",
                  delta=_variacao(alvo["mediana_pct_sem_rede_agua"], valores.get("maior_mediana"),
                                  "vs outros"),
                  delta_color="inverse", help="Mediana do percentual de domicílios sem rede geral de água no grupo.")
        c4.metric("Maior mediana entre os outros", data.fmt_num(valores.get("maior_mediana")), border=True,
                  icon=":material/water_damage:",
                  help=f"Maior mediana entre os grupos de comparação ({valores.get('maior_mediana_grupo', '—')}).")



if __name__ == "__main__":
    main(os.environ.get(CONFIG_ENV_VAR) or None)
