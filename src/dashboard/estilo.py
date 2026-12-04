"""Estilo do dashboard inspirado no Bootstrap 5.3, em CSS do próprio projeto (design D2 da change
`dashboard-apresentacao`).

Recria só as peças usadas — barra de navegação escura, pílulas de navegação, cartões com cabeçalho, badges, alertas,
`lead` e a tipografia/paleta do Bootstrap — e dá o mesmo visual a componentes nativos do Streamlit (`st.tabs` como
pílulas, `st.metric` como cartão de KPI, contêineres com chave `card_*` como cartões). Nada é carregado de fora: sem
`<link>`, `@import`, `<script>` nem endereço externo; o CSS completo do Bootstrap não é usado porque reescreve regras
globais (`body`, `h1`–`h6`, `table`) e quebraria os componentes do Streamlit. Os seletores usam `data-testid` e as
classes `st-key-*` que o Streamlit gera para contêineres com `key`; numa versão futura que os mude, o visual volta ao
padrão sem perda de conteúdo.
"""

from __future__ import annotations

FONTE: str = 'system-ui, -apple-system, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif'
"""Pilha de fontes do sistema do Bootstrap 5 (nenhuma fonte é baixada)."""

PREFIXO_CARTAO: str = "card_"
"""Prefixo das chaves dos contêineres desenhados como cartão (classe `st-key-card_*` gerada pelo Streamlit)."""

CSS: str = """
<style>
:root {
  --bs-primary: #0d6efd; --bs-secondary: #6c757d; --bs-success: #198754; --bs-warning: #ffc107;
  --bs-danger: #dc3545; --bs-pink: #d63384; --bs-light: #f8f9fa; --bs-dark: #212529; --bs-border: #dee2e6;
  --bs-radius: .375rem; --bs-font: %(fonte)s;
}
html, body, [data-testid="stAppViewContainer"], [data-testid="stMarkdownContainer"], .stMarkdown, button, input {
  font-family: var(--bs-font);
}
[data-testid="stAppViewContainer"] { background: #f4f6f9; }

/* Sem o cabeçalho, o rodapé e a barra lateral padrão do Streamlit */
header[data-testid="stHeader"], #MainMenu, footer, [data-testid="stToolbar"], [data-testid="stDecoration"],
[data-testid="stSidebar"], [data-testid="stSidebarCollapsedControl"], [data-testid="stExpandSidebarButton"] {
  display: none !important;
}
.block-container, [data-testid="stMainBlockContainer"] { padding-top: 0 !important; padding-bottom: 2rem; max-width: 1400px; }

/* .navbar .navbar-dark .bg-dark */
.bs-navbar {
  background: linear-gradient(90deg, #1b1f24 0%%, #2b2f36 60%%, #3a2431 100%%); color: #fff;
  margin: -1rem -100vw 1.25rem; padding: 1.1rem 100vw 1rem;
  display: flex; flex-wrap: wrap; align-items: baseline; gap: .35rem 1.25rem; border-bottom: 3px solid var(--bs-pink);
}
.bs-navbar .navbar-brand { font-size: 1.35rem; font-weight: 600; color: #fff; letter-spacing: -.01em; }
.bs-navbar .navbar-text { color: rgba(255, 255, 255, .7); font-size: .9rem; }

/* .card */
div[class*="st-key-card_"] {
  background: #fff; border: 1px solid #e6e9ee; border-radius: .75rem;
  box-shadow: 0 1px 2px rgba(16, 24, 40, .04), 0 4px 12px rgba(16, 24, 40, .05); padding: 0 1.1rem 1.1rem; gap: .75rem;
}
.card-header {
  margin: 0 -1.1rem .1rem; padding: .75rem 1.1rem; background: #fff; border-bottom: 1px solid #eef0f3;
  border-radius: .75rem .75rem 0 0; font-weight: 600; color: var(--bs-dark); font-size: 1.02rem;
  display: flex; align-items: center; gap: .5rem; flex-wrap: wrap;
}
.card-header .card-sub { font-weight: 400; color: var(--bs-secondary); font-size: .875rem; }
.ms-auto { margin-left: auto; }
.bs-card { background: #fff; border: 1px solid #e6e9ee; border-radius: .75rem; height: 100%%;
           box-shadow: 0 1px 2px rgba(16, 24, 40, .04), 0 4px 12px rgba(16, 24, 40, .05); }
.bs-card.hipotese { border-top: 4px solid var(--bs-primary); }
.bs-card .card-header { margin: 0; }
.bs-card .card-body { padding: .9rem 1.1rem; line-height: 1.5; }
.bs-card.hipotese .card-body { min-height: 6.5rem; box-sizing: border-box; }
.bs-card .card-footer { padding: .55rem 1.1rem; border-top: 1px solid #eef0f3; background: #fafbfc;
                        color: var(--bs-secondary); font-size: .875rem; border-radius: 0 0 .75rem .75rem; }

/* Cabeçalho de seção */
.secao-header { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem 1rem; margin: .4rem 0 .2rem;
                padding-bottom: .6rem; border-bottom: 1px solid var(--bs-border); }
.secao-header .secao-titulo { font-size: 1.75rem; font-weight: 500; color: var(--bs-dark); margin: 0; line-height: 1.2; }
.secao-header .secao-kicker { font-size: .8rem; text-transform: uppercase; letter-spacing: .06em; color: var(--bs-secondary); }
.lead { font-size: 1.15rem; font-weight: 400; line-height: 1.5; color: #343a40; margin: .2rem 0 .4rem; }
.st-key-card_intro_pergunta .lead { font-size: 1rem; }
.text-muted { color: var(--bs-secondary) !important; }
.small { font-size: .875rem; }

/* .badge */
.badge { display: inline-block; padding: .35em .65em; font-size: .75em; font-weight: 700; line-height: 1; color: #fff;
         text-align: center; white-space: nowrap; vertical-align: baseline; border-radius: var(--bs-radius); }
.badge.rounded-pill { border-radius: 50rem; }
.text-bg-primary { background: var(--bs-primary); color: #fff; }
.text-bg-secondary { background: var(--bs-secondary); color: #fff; }
.text-bg-success { background: var(--bs-success); color: #fff; }
.text-bg-dark { background: var(--bs-dark); color: #fff; }
.text-bg-light { background: var(--bs-light); color: var(--bs-dark); border: 1px solid var(--bs-border); }
.text-bg-pink { background: var(--bs-pink); color: #fff; }
.text-bg-warning { background: var(--bs-warning); color: var(--bs-dark); }

/* .alert */
.alert { position: relative; padding: .85rem 1rem; border: 1px solid transparent; border-radius: var(--bs-radius);
         line-height: 1.5; margin: 0; }
.alert-success { color: #0a3622; background: #d1e7dd; border-color: #a3cfbb; }
.alert-secondary { color: #2b2f32; background: #e2e3e5; border-color: #c4c8cb; }
.alert-warning { color: #664d03; background: #fff3cd; border-color: #ffe69c; }
.alert-info { color: #055160; background: #cff4fc; border-color: #9eeaf9; }
.alert-light { color: #495057; background: #fcfcfd; border-color: #e9ecef; }
.alert .alert-heading { font-weight: 600; margin-bottom: .25rem; display: block; }

/* Alertas nativos do Streamlit com a paleta do Bootstrap */
[data-testid="stAlertContainer"] { border-radius: var(--bs-radius); border: 1px solid transparent; }
[data-testid="stAlertContentWarning"] { color: #664d03; }
[data-testid="stAlertContentInfo"] { color: #055160; }

/* .nav .nav-pills sobre st.tabs (abas react-aria do Streamlit: data-testid="stTab", aria-selected) */
[data-testid="stTabs"] [role="tablist"] {
  gap: .4rem; flex-wrap: wrap; background: #fff; padding: .45rem; border: 1px solid var(--bs-border);
  border-radius: var(--bs-radius); box-shadow: 0 .125rem .25rem rgba(0, 0, 0, .075); border-bottom: 1px solid var(--bs-border);
}
[data-testid="stTabs"] .react-aria-SelectionIndicator, [data-testid="stTabs"] [data-baseweb="tab-highlight"],
[data-testid="stTabs"] [data-baseweb="tab-border"] { display: none !important; }
[data-testid="stTab"] {
  border-radius: var(--bs-radius) !important; padding: .5rem 1rem !important; height: auto; background: transparent;
  margin: 0 !important; border: none !important; cursor: pointer;
}
[data-testid="stTab"] p { font-size: 1rem !important; font-weight: 500; color: var(--bs-primary); margin: 0; }
[data-testid="stTab"]:hover { background: #e7f1ff; }
[data-testid="stTab"][aria-selected="true"] { background: var(--bs-primary) !important; }
[data-testid="stTab"][aria-selected="true"] p { color: #fff !important; }
[data-testid="stTabs"] [role="tabpanel"] { padding-top: .75rem; }

/* st.metric como cartão de KPI */
[data-testid="stMetric"] { background: #fff; border-radius: .75rem; border-left: 4px solid var(--bs-pink) !important;
                           box-shadow: 0 1px 2px rgba(16, 24, 40, .04), 0 4px 12px rgba(16, 24, 40, .05);
                           padding: .8rem 1rem !important; }
[data-testid="stMetricLabel"] p { color: var(--bs-secondary); font-size: .85rem; font-weight: 600;
                                  white-space: normal; overflow: visible; text-overflow: clip; line-height: 1.25; }
[data-testid="stMetricLabel"], [data-testid="stMetricLabel"] div { white-space: normal !important; overflow: visible !important; }
[data-testid="stMetricValue"] { color: var(--bs-dark); font-weight: 700; letter-spacing: -.01em; font-size: 1.85rem !important; }
[data-testid="stMetricValue"] div, [data-testid="stMetricValue"] p { overflow: visible !important;
                                                                       text-overflow: clip !important; font-size: inherit !important; }
.st-key-card_filtros [data-testid="stMetricValue"] { font-size: 1.45rem !important; }
[data-testid="stColumn"] > div > [data-testid="stVerticalBlock"] > div:has(> [data-testid="stMetric"]) { height: 100%%; }
[data-testid="stMetric"] { height: 100%%; box-sizing: border-box; }
.bs-card.hipotese { margin-bottom: .6rem; }

/* Listas e rodapé */
.lista-leitura { padding-left: 1.1rem; margin: 0; }
.lista-leitura li { margin-bottom: .3rem; line-height: 1.45; }
.lista-leitura li::marker { color: var(--bs-pink); }
.rodape { color: var(--bs-secondary); font-size: .85rem; border-top: 1px solid var(--bs-border); padding-top: .75rem;
          margin-top: 1rem; }
.rodape code { font-size: .8rem; }
</style>
""" % {"fonte": FONTE}
"""Bloco `<style>` injetado uma vez no topo da página (`st.markdown(..., unsafe_allow_html=True)`)."""
