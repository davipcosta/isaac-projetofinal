"""Estilo escuro do dashboard, em CSS do próprio projeto (tema de painel administrativo).

Barra lateral fixa à esquerda (a marca e a lista de abas do `st.tabs`, que vira o menu de navegação), cartões escuros
de cantos arredondados, KPIs com ícone, variação e minissérie e o mesmo visual nos componentes nativos do Streamlit (`st.metric`,
contêineres com chave `card_*`, `kpis_*` e `topo`). Os ícones do menu vêm da fonte Material Symbols que o próprio
Streamlit já traz (ligaduras em `content`); nada é carregado de fora: sem `<link>`, `@import`, `<script>` nem endereço externo. Os
seletores usam `data-testid` e as classes `st-key-*` que o Streamlit gera para contêineres com `key`; numa versão
futura que os mude, o visual volta ao padrão sem perda de conteúdo. Abaixo de 1000 px de largura o menu volta a ser
uma faixa de abas no topo.
"""

from __future__ import annotations

FONTE: str = 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
"""Pilha de fontes do sistema (nenhuma fonte é baixada)."""

PREFIXO_CARTAO: str = "card_"
"""Prefixo das chaves dos contêineres desenhados como cartão (classe `st-key-card_*` gerada pelo Streamlit)."""

ICONES_SECOES: tuple[str, ...] = ("space_dashboard", "database", "water_drop", "waves", "apartment", "location_on")
"""Ícone (Material Symbols) de cada item do menu, na ordem de `dashboard.secoes`."""

_MENU: str = "\n".join(
    f'[data-testid="stTab"]:nth-child({i}) p::before {{ content: "{icone}"; }}'
    for i, icone in enumerate(ICONES_SECOES, start=1)
)
CSS: str = """
<style>
:root {
  --bs-primary: #0d6efd; --bs-secondary: #6c757d; --bs-success: #198754; --bs-warning: #ffc107;
  --bs-danger: #dc3545; --bs-pink: #d63384; --bs-light: #f8f9fa; --bs-dark: #212529;
  --fundo: #0e1014; --lateral: #12151a; --cartao: #171a21; --cartao-2: #1d212a; --borda: #262b35;
  --texto: #e6e8eb; --texto-2: #9aa3b2; --azul: #3d8bfd; --rosa: #e0559b; --raio: 14px; --menu: 250px;
  --fonte: %(fonte)s;
}
html, body, [data-testid="stAppViewContainer"], [data-testid="stMarkdownContainer"], .stMarkdown, button, input {
  font-family: var(--fonte);
}
[data-testid="stAppViewContainer"], [data-testid="stMain"] { background: var(--fundo); color: var(--texto); }

/* Sem o cabeçalho, o rodapé e a barra lateral padrão do Streamlit */
header[data-testid="stHeader"], #MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"],
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"], [data-testid="stExpandSidebarButton"] {
  display: none !important;
}
.block-container, [data-testid="stMainBlockContainer"] {
  padding: 1.4rem 2rem 2rem calc(var(--menu) + 2rem) !important; max-width: none !important;
}

/* Marca no topo da barra lateral */
.bs-navbar {
  position: fixed; top: 0; left: 0; width: var(--menu); z-index: 1001; box-sizing: border-box;
  padding: 1.3rem 1.2rem 1rem; display: flex; flex-direction: column; gap: .45rem;
  background: var(--lateral); border-right: 1px solid var(--borda);
}
.bs-navbar .navbar-brand { font-size: 1.02rem; font-weight: 700; color: #fff; line-height: 1.25;
                           display: flex; gap: .55rem; align-items: flex-start; }
.bs-navbar .navbar-brand::before {
  content: "water_drop"; font-family: "Material Symbols Rounded"; font-weight: 400; font-size: 1.35rem;
  color: #fff; background: linear-gradient(135deg, var(--azul), var(--rosa)); border-radius: 9px;
  min-width: 2rem; height: 2rem; display: grid; place-items: center;
}
.bs-navbar .navbar-text { color: var(--texto-2); font-size: .72rem; line-height: 1.35; }

/* Menu lateral: a lista de abas do st.tabs (react-aria: data-testid="stTab", aria-selected) */
[data-testid="stTabs"] [role="tablist"] {
  position: fixed; top: 0; left: 0; bottom: 0; width: var(--menu); z-index: 1000; box-sizing: border-box;
  flex-direction: column; flex-wrap: nowrap; align-items: stretch; gap: .25rem; overflow-y: auto;
  padding: 10.5rem .8rem 1rem; background: var(--lateral); border: none; border-right: 1px solid var(--borda);
}
[data-testid="stTabs"] [role="tablist"]::before {
  content: "Navegação"; color: var(--texto-2); font-size: .68rem; text-transform: uppercase; letter-spacing: .09em;
  padding: 0 .7rem .35rem; font-weight: 600;
}
[data-testid="stTabs"] .react-aria-SelectionIndicator, [data-testid="stTabs"] [data-baseweb="tab-highlight"],
[data-testid="stTabs"] [data-baseweb="tab-border"] { display: none !important; }
[data-testid="stTab"] {
  border-radius: 10px !important; padding: .6rem .75rem !important; height: auto; background: transparent;
  margin: 0 !important; border: none !important; cursor: pointer; justify-content: flex-start; width: 100%%;
}
[data-testid="stTab"] p { font-size: .93rem !important; font-weight: 500; color: var(--texto-2); margin: 0;
                          display: flex; align-items: center; gap: .7rem; }
[data-testid="stTab"] p::before { font-family: "Material Symbols Rounded"; font-size: 1.3rem; font-weight: 400; }
%(menu)s
[data-testid="stTab"]:hover { background: var(--cartao-2); }
[data-testid="stTab"]:hover p { color: var(--texto); }
[data-testid="stTab"][aria-selected="true"] { background: linear-gradient(90deg, #3d8bfd33, #3d8bfd0d) !important;
                                              box-shadow: inset 3px 0 0 var(--azul); }
[data-testid="stTab"][aria-selected="true"] p { color: #fff !important; }
[data-testid="stTab"][aria-selected="true"] p::before { color: var(--azul); }
[data-testid="stTabs"] [role="tabpanel"] { padding-top: .25rem; }

/* Cartões (.card) */
div[class*="st-key-card_"] {
  background: var(--cartao); border: 1px solid var(--borda); border-radius: var(--raio);
  box-shadow: 0 8px 24px rgba(0, 0, 0, .25); padding: 0 1.2rem 1.15rem; gap: .75rem;
}
.card-header {
  margin: 0 -1.2rem .1rem; padding: .85rem 1.2rem; border-bottom: 1px solid var(--borda);
  border-radius: var(--raio) var(--raio) 0 0; font-weight: 600; color: var(--texto); font-size: 1rem;
  display: flex; align-items: center; gap: .55rem; flex-wrap: wrap;
}
.card-header .card-sub { font-weight: 400; color: var(--texto-2); font-size: .85rem; }
.ms-auto { margin-left: auto; }
.bs-card { background: var(--cartao); border: 1px solid var(--borda); border-radius: var(--raio); height: 100%%; }
.bs-card .card-header { margin: 0; }
.bs-card .card-body { padding: .9rem 1.2rem; line-height: 1.5; color: var(--texto); }
.bs-card .card-body code { color: #ff8fc6; }
.bs-card.hipotese { margin-bottom: .6rem; position: relative; overflow: hidden; }
.bs-card.hipotese::after { content: ""; position: absolute; top: 0; left: 0; right: 0; height: 3px;
                           background: linear-gradient(90deg, var(--azul), var(--rosa)); }
.bs-card.hipotese .card-body { min-height: 5.5rem; box-sizing: border-box; color: #cfd5de; }
.bs-card .card-footer { padding: .6rem 1.2rem; border-top: 1px solid var(--borda); color: var(--texto-2);
                        font-size: .82rem; }

/* Barra de filtros no topo */
.st-key-card_filtros { background: linear-gradient(180deg, #1a1e26, var(--cartao)) !important; }

/* Cabeçalho de seção */
.secao-header { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem 1rem; margin: .5rem 0 .1rem; }
.secao-header .secao-titulo { font-size: 1.8rem; font-weight: 700; color: #fff; margin: 0; line-height: 1.2;
                              letter-spacing: -.01em; }
.secao-header .secao-kicker, .secao-kicker { font-size: .74rem; text-transform: uppercase; letter-spacing: .08em;
                                             color: var(--texto-2); }
.lead { font-size: 1.08rem; font-weight: 400; line-height: 1.55; color: #cfd5de; margin: .1rem 0 .3rem; }
.st-key-card_intro_pergunta .lead { font-size: .98rem; }
.text-muted { color: var(--texto-2) !important; }
.small { font-size: .85rem; }

/* .badge */
.badge { display: inline-block; padding: .38em .7em; font-size: .74em; font-weight: 600; line-height: 1;
         text-align: center; white-space: nowrap; vertical-align: baseline; border-radius: 6px; color: #fff; }
.badge.rounded-pill { border-radius: 50rem; }
.text-bg-primary { background: #3d8bfd29; color: #8bb9fe; }
.text-bg-secondary { background: #6c757d40; color: #c3c9d1; }
.text-bg-success { background: #19875433; color: #75d8a8; }
.text-bg-dark { background: var(--cartao-2); color: var(--texto); border: 1px solid var(--borda); }
.text-bg-light { background: #ffffff12; color: #dfe3e9; border: 1px solid var(--borda); }
.text-bg-pink { background: #d6338433; color: #f39cc8; }
.text-bg-warning { background: #ffc10733; color: #ffda6a; }

/* .alert */
.alert { position: relative; padding: .85rem 1rem; border: 1px solid transparent; border-radius: 10px;
         line-height: 1.5; margin: 0; }
.alert-success { color: #a6e9c8; background: #19875422; border-color: #19875466; }
.alert-secondary { color: #cfd5de; background: #6c757d26; border-color: #6c757d66; }
.alert-warning { color: #ffe08a; background: #ffc1071f; border-color: #ffc10755; }
.alert-info { color: #9eeaf9; background: #0dcaf01f; border-color: #0dcaf055; }
.alert-light { color: #cfd5de; background: #ffffff08; border-color: var(--borda); }
.alert .alert-heading { font-weight: 600; margin-bottom: .25rem; display: block; color: #fff; }
.alert b { color: #fff; }
[data-testid="stAlertContainer"] { border-radius: 10px; }
[data-testid="stExpander"] details { background: var(--cartao-2); border: 1px solid var(--borda); border-radius: 10px; }

/* st.metric como cartão de KPI */
[data-testid="stMetric"] { background: var(--cartao); border: 1px solid var(--borda) !important; border-radius: var(--raio);
                           padding: .9rem 1.1rem !important; position: relative; height: 100%%; box-sizing: border-box; }
[data-testid="stMetricLabel"] p { color: var(--texto-2); font-size: .82rem; font-weight: 600; white-space: normal;
                                  overflow: visible; text-overflow: clip; line-height: 1.25; word-break: normal !important;
                                  overflow-wrap: normal !important; hyphens: none; }
[data-testid="stMetricLabel"], [data-testid="stMetricLabel"] div { white-space: normal !important; overflow: visible !important; }
[data-testid="stMetricValue"] { color: #fff; font-weight: 700; letter-spacing: -.01em; font-size: 1.75rem !important; }
[data-testid="stMetricValue"] div, [data-testid="stMetricValue"] p { overflow: visible !important;
                                                                       text-overflow: clip !important; font-size: inherit !important; }
.st-key-card_filtros [data-testid="stMetricValue"] { font-size: 1.4rem !important; }
.st-key-card_filtros [data-testid="stMetric"] { background: var(--cartao-2); }
[data-testid="stColumn"] > div > [data-testid="stVerticalBlock"] > div:has(> [data-testid="stMetric"]) { height: 100%%; }

[data-testid="stColumn"] > div > [data-testid="stVerticalBlock"] > div[class*="st-key-card_"] { height: 100%%; }

/* Barra do topo: título do painel, contador da seleção e botão de filtros */
.st-key-topo { padding: .2rem 0 .9rem; border-bottom: 1px solid var(--borda); margin-bottom: .4rem; }
.topo-titulo { font-size: 1.05rem; font-weight: 700; color: #fff; }
.topo-titulo span { color: var(--texto-2); font-weight: 500; }
.st-key-topo [data-testid="stMetric"] { padding: .45rem .9rem !important; min-height: 0; background: var(--cartao); }
.st-key-topo [data-testid="stMetricValue"] { font-size: 1.15rem !important; }
.st-key-topo [data-testid="stMetricLabel"] p { font-size: .72rem; }
[data-testid="stPopover"] button { background: var(--azul) !important; border: none !important; color: #fff !important;
                                   border-radius: 10px !important; font-weight: 600; min-height: 2.7rem; }
[data-testid="stPopoverBody"] { background: var(--cartao) !important; border: 1px solid var(--borda) !important;
                                border-radius: var(--raio) !important; min-width: 26rem; }

/* Subtítulo da seção e lista de hipóteses */
.secao-sub { color: var(--texto-2); font-size: .98rem; margin-top: .35rem; max-width: 62rem; line-height: 1.5; }
.secao-badges { display: flex; gap: .4rem; flex-wrap: wrap; align-items: center; }
.hip-lista { display: flex; flex-direction: column; gap: .85rem; }
.hip-linha { display: flex; gap: .75rem; align-items: flex-start; }
.hip-linha .badge { margin-top: .15rem; min-width: 1.9rem; }
.hip-titulo { color: #fff; font-weight: 600; font-size: .92rem; }
.hip-texto { color: #cfd5de; font-size: .86rem; line-height: 1.45; margin-top: .1rem; }
.hip-quem { color: var(--texto-2); font-size: .75rem; margin-top: .2rem; }
.grade-titulo { margin: .9rem 0 -.2rem; }
.bs-card + .bs-card, div:has(> .bs-card) { margin-bottom: .2rem; }

/* Minissérie e variação dos KPIs */
[data-testid="stMetric"] [data-testid="stMetricDelta"] { font-weight: 600; font-size: .8rem; }
[data-testid="stMetric"] [data-testid="stMetricLabel"] [data-testid="stIconMaterial"] { color: var(--azul); }
.st-key-kpis_intro [data-testid="stColumn"]:nth-child(2) [data-testid="stIconMaterial"] { color: #20c997; }
.st-key-kpis_intro [data-testid="stColumn"]:nth-child(3) [data-testid="stIconMaterial"] { color: var(--rosa); }
.st-key-kpis_intro [data-testid="stColumn"]:nth-child(4) [data-testid="stIconMaterial"] { color: #fd7e14; }
.st-key-kpis_intro [data-testid="stColumn"]:nth-child(5) [data-testid="stIconMaterial"] { color: #a370f7; }
[data-testid="stExpander"] summary { font-weight: 600; }

/* Listas e rodapé */
.lista-leitura { padding-left: 1.1rem; margin: 0; color: #cfd5de; }
.lista-leitura li { margin-bottom: .35rem; line-height: 1.45; }
.lista-leitura li::marker { color: var(--rosa); }
.lista-leitura b { color: #fff; }
.rodape { color: var(--texto-2); font-size: .8rem; border-top: 1px solid var(--borda); padding-top: .75rem;
          margin-top: 1rem; }
.rodape code { font-size: .78rem; }

/* Telas estreitas: o menu volta a ser uma faixa de abas no topo */
@media (max-width: 1000px) {
  .block-container, [data-testid="stMainBlockContainer"] { padding: 1rem !important; }
  .bs-navbar { position: static; width: auto; border: 1px solid var(--borda); border-radius: var(--raio); }
  [data-testid="stTabs"] [role="tablist"] {
    position: static; width: auto; flex-direction: row; flex-wrap: wrap; padding: .4rem;
    border: 1px solid var(--borda); border-radius: var(--raio);
  }
  [data-testid="stTabs"] [role="tablist"]::before { display: none; }
  [data-testid="stTab"] { width: auto; }
}
</style>
""" % {"fonte": FONTE, "menu": _MENU}
"""Bloco `<style>` injetado uma vez no topo da página (`st.markdown(..., unsafe_allow_html=True)`)."""
