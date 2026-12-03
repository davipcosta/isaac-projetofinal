# Proposal

## Why

O dashboard da change `dashboard-streamlit` funciona, mas foi montado como painel exploratório (barra lateral de
filtros, mapa + ranking no topo e abas curtas por hipótese), com o visual padrão do Streamlit. Ele vai ser usado na
**apresentação final** da equipe, em que cada integrante apresenta uma parte: Rafael abre com a introdução e explica os datasets (os JSON da
Bronze) e como eles foram ligados; Ramon, Thiago e Davi explicam, cada um, uma hipótese **em profundidade**. Para isso a
tela precisa ser organizada em seções que sigam esse roteiro. O professor (Isaac) também já criticou gráficos de linha
e afins, e o vermelho do mapa da taxa pós-neonatal pesa demais na leitura.

## What Changes

- **Seções da apresentação** no lugar do painel atual: Introdução · Dados e ligações · H1 — Água · H2 — Esgoto ·
  H3 — Prestador de água · Municípios. Cada seção de apresentação mostra quem a apresenta (Introdução e Dados: Rafael;
  H1: Ramon; H2: Thiago; H3: Davi), configurável no `config.yaml`.
- **Introdução** nova: contexto (por que o componente pós-neonatal), a pergunta, as três hipóteses em cartões, os KPIs
  do Pará, o mapa panorama com métrica selecionável e o ranking, e o aviso de taxas registradas.
- **Dados e ligações** (nova): um cartão por fonte com os arquivos brutos da Bronze (nome, formato, tamanho, data de
  coleta, sha256 abreviado, URL — lidos de `data/bronze/manifest.json`), o campo de cada arquivo que traz o código IBGE,
  o que foi usado de cada um, um diagrama Bronze → Silver → Gold e as regras de ligação (chave `cod_municipio`, soma do
  triênio, categorias do Censo, grupos do SINISA).
- **Seções de hipótese aprofundadas** (H1, H2, H3), cada uma com: a hipótese e o mecanismo esperado; como foi medida
  (fonte, categorias, quartis/grupos, taxa agregada); onde (mapa da exposição ao lado do mapa da taxa pós-neonatal;
  em H3, mapa dos grupos de prestador); o que os dados mostram (Q4 − Q1, barras por quartil/grupo, dispersão, tabela);
  a leitura (critério descritivo de `lauda/01` avaliado sobre os números exibidos, pontos de `lauda/08`, limitações da
  hipótese) e a "Análise seguinte".
- **Municípios**: ficha do município e tabela com busca e download CSV (conteúdo de hoje, movido para a sua seção).
- **Layout inspirado no Bootstrap 5** (navbar, nav-pills, cartões com cabeçalho, badges, alerts, tipografia e paleta
  do Bootstrap), em CSS próprio, sem carregar arquivos de fora; **sem barra lateral**: os filtros vão para uma barra de
  filtros no topo.
- **Sem gráficos de linha e afins**: nenhum traço com linhas, nenhuma linha de referência/tendência, nenhuma pizza,
  rosca, velocímetro ou eixo duplo. A linha tracejada "Pará" das barras por quartil sai (o valor do Pará passa a ser
  um KPI/legenda em texto).
- **Mapa da taxa pós-neonatal em rosa-claro** (escala sequencial de rosa no lugar de `OrRd`) e a cor do desfecho nos
  demais gráficos em rosa, para manter uma cor só por medida.
- **BREAKING (interface)**: some a barra lateral e as abas antigas ("Ficha do município", "Tabela de municípios",
  "Limitações e fontes"); os testes de tela do dashboard são atualizados.
- Fluxo desta change, por decisão do usuário: proposta → revisão da spec pelo `reviewer`
  (`lauda/auditoria/REVISAO_SPEC_dashboard-apresentacao.md`) → `coder` → `tester`; **sem** a auditoria final
  (`AUDITORIA_dashboard-apresentacao.md` não é gerada).

## Capabilities

### New Capabilities
<!-- nenhuma: tudo é comportamento do dashboard já existente -->

### Modified Capabilities
- `dashboard`: o conteúdo passa a ser organizado em seções de apresentação (Introdução, Dados e ligações, uma seção
  aprofundada por hipótese, Municípios) com apresentador; nova seção de proveniência e ligação dos dados (lê o
  manifesto da Bronze, só leitura); filtros numa barra no topo em vez da barra lateral; proibição explícita de
  gráficos de linha e afins; paleta rosa-claro do desfecho; layout inspirado no Bootstrap sem recursos externos.

## Impact

- Código: `src/dashboard/app.py` (reorganizado em seções), `src/dashboard/data.py` (leitura do manifesto da Bronze,
  critério descritivo por hipótese, contagens para os cartões), `src/config.py` (novos campos de `dashboard`: seções e
  apresentadores, arquivo de textos, escala de cores como lista), `config.yaml`, novo `src/dashboard/conteudo.yaml`
  (textos longos das seções), `.streamlit/config.toml` (tema com as cores do Bootstrap).
- Testes: `tests/test_dashboard_app.py`, `tests/test_dashboard_data.py`, `tests/test_dashboard_config.py`,
  `tests/dashboard_support.py`.
- Documentação: `lauda/08_resultados_gold.md` (seção Dashboard), `lauda/05_transformacoes.md` (seção Dashboard),
  `lauda/03_arquitetura.md`, `lauda/09_registro_decisoes.md` (novas decisões), `README.md`/`RETOMAR.md`.
- Sem impacto na Bronze, Silver, Gold, notebooks nem na impressão digital (`make reproduce` continua idêntico).
- Nenhuma dependência nova (Streamlit 1.68 e Plotly 7.2 já fixados; o diagrama usa `st.graphviz_chart`, que renderiza
  no navegador sem rede).
