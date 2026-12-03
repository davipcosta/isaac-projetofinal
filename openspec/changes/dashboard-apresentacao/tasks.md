# Tasks

## 1. Configuração e conteúdo

- [ ] 1.1 Acrescentar a `config.yaml` → `dashboard`: `secoes` (ids `intro`, `dados`, `H1`, `H2`, `H3`, `municipios`, na ordem; `municipios` sem apresentador; com `rotulo` e `apresentador` — intro e dados: Rafael da Cruz Diniz; H1: Ramon Silva de Souza; H2: Thiago Gomes Beltrão Pamplona; H3: Davi Pimentel Costa), `conteudo: src/dashboard/conteudo.yaml`, `cores` (`desfecho: "#D63384"`, `contraste: "#6C757D"`) e a escala rosa em lista para `tx_mort_pos_neonatal` (design D8). Verificar: `load_config` carrega o config do projeto sem erro (`make test` → `tests/test_dashboard_config.py`).
- [ ] 1.2 Estender `src/config.py`: `DashboardConfig` com `secoes`, `conteudo` (caminho), `cores`; `MetricaDashboard.escala` aceitando nome ou lista de cores `#RRGGBB` (≥ 2); `ConfigError` nomeando a chave para seção ausente/repetida/fora de ordem, apresentador vazio, cor inválida e arquivo de conteúdo ausente. Verificar: testes novos em `tests/test_dashboard_config.py` (cenário "Configuração inválida das seções").
- [ ] 1.3 Criar `src/dashboard/conteudo.yaml` com os textos das seções (contexto da Introdução; por hipótese: mecanismo, sustentaria/refutaria, pontos de leitura do Pará inteiro, limitação específica; por fonte: campo do código IBGE, uso no projeto, municípios cobertos; regras de ligação), resumindo `lauda/01`, `lauda/02`, `lauda/05` e `lauda/08`, sem números que o app calcula (D4); validado por `load_config` (chaves obrigatórias, strings não vazias). Verificar: teste de carga do conteúdo e teste que confere os números fixos citados contra a Gold sintética/real.

## 2. Funções de dados (`src/dashboard/data.py`)

- [ ] 2.1 `arquivos_bronze(config)`: lê `manifest.json` só para leitura, valida campos, devolve `DataFrame` ordenado; manifesto ausente/inválido → vazio + log de aviso. Verificar: `tests/test_dashboard_data.py` (11 arquivos, 7 fontes, soma 23.219.849 bytes no manifesto real; ausente e JSON inválido; sha256/mtime do manifesto inalterados).
- [ ] 2.2 `diagrama_ligacao(config)`: DOT (string) fontes → tabelas da Silver → tabelas da Gold com arestas rotuladas por `cod_municipio`. Verificar: teste do DOT (todas as fontes do config, as 3 tabelas da Gold, rótulo da chave).
- [ ] 2.3 `criterio_quartis(tabela)` e `criterio_prestador(tabela, ids)`: `atendido`/`nao_atendido`/`indisponivel` e os números usados (D6). Verificar: testes com a Gold real (H1 −0,48, H2 −1,10, H3 COSANPA 59,01/2,91 → `nao_atendido`), casos sintéticos atendidos e quartil/grupo vazio → `indisponivel`.
- [ ] 2.4 Funções de apoio para "Como medimos" (categorias e tabela SIDRA de cada exposição lidas do config) e escala de cores (nome ou lista, recorte só em nomeadas). Verificar: testes unitários (H1 cita 6803/72144; H2 cita 6805 e as 5 categorias precárias; matiz 300°–350° e primeira cor com luminosidade ≥ 80% na escala do desfecho).

## 3. Tela (`src/dashboard/app.py`) e estilo

- [ ] 3.1 CSS inspirado no Bootstrap 5 (D2), navbar com título e subtítulo, pílulas nas abas, cartões, badges e alertas; esconder cabeçalho/rodapé padrão e barra lateral; `.streamlit/config.toml` com as cores do Bootstrap. Verificar: teste "Estilo local" (sem `<link>`, `@import`, `<script>`, URL http em CSS; tema com `#0d6efd`, `#f8f9fa`, `#212529`) e screenshot Playwright da página.
- [ ] 3.2 Barra de filtros no topo (D3), sem `st.sidebar`. Verificar: teste "Filtros fora da barra lateral" e os testes de filtro existentes adaptados.
- [ ] 3.3 Seções na ordem do config, com cabeçalho e apresentador; Introdução (contexto, pergunta, cartões das hipóteses, KPIs, mapa panorama + ranking, aviso, limitações gerais). Verificar: testes "Ordem e rótulos das seções", "Apresentador no cabeçalho" e "Conteúdo da introdução".
- [ ] 3.4 Seção Dados e ligações (D5): cartão por fonte com a tabela de arquivos, KPIs de total, diagrama `st.graphviz_chart`, regras de ligação; aviso quando o manifesto falta. Verificar: testes "Arquivos da Bronze listados", "Ligação pelas chaves" e "Manifesto ausente ou inválido".
- [ ] 3.5 Seções H1, H2, H3 em cinco cartões (D6), com os dois mapas (H1/H2) e o mapa categórico (H3), sem `add_hline`, e o critério avaliado. Verificar: testes "Blocos de cada hipótese", "Como medimos com as categorias da fonte", "Critério descritivo…", "Critério de H3", "Critério com filtros", "Contraste neonatal precoce em H1 e H2".
- [ ] 3.6 Seção Municípios (ficha + tabela + CSV) e rodapé. Verificar: testes de ficha, download e busca adaptados.
- [ ] 3.7 Paleta rosa do desfecho (D8) em mapa, barras, dispersão e destaque da ficha. Verificar: testes "Escala rosa do mapa" e "Mesma cor nas barras".

## 4. Testes de regressão e documentação

- [ ] 4.1 Atualizar `tests/test_dashboard_app.py`, `tests/test_dashboard_data.py`, `tests/test_dashboard_config.py` e `tests/dashboard_support.py` para a nova estrutura, mantendo as verificações de números (KPIs, quartis, grupos), somente leitura, sem rede e sem inferência; acrescentar "Figuras renderizadas sem linhas" e "Código sem linhas". Verificar: `make test` e `make test-all` verdes.
- [ ] 4.2 Documentar: `lauda/08_resultados_gold.md` (tabela "Dashboard" por seção), `lauda/05_transformacoes.md` e `lauda/03_arquitetura.md` (seção Dashboard: seções, manifesto lido, conteúdo.yaml), `lauda/09_registro_decisoes.md` (decisões D1–D8 com hipótese operacional e evidência), `README.md` e `RETOMAR.md`. Verificar: `grep` das seções novas nos arquivos e `make test` (testes de arquivos do projeto).
- [ ] 4.3 Conferência final: `make reproduce` continua "Reprodução idêntica"; `make dashboard` sobe em `localhost` e um screenshot Playwright de cada seção (sem erros no console) é salvo no scratchpad. Verificar: saída dos comandos.

## Workflow follow-up

- Revisão da spec pelo `reviewer` antes da implementação → `lauda/auditoria/REVISAO_SPEC_dashboard-apresentacao.md`.
- Por decisão do usuário, **sem** auditoria final: arquivar a change depois que `tester` e `make test-all` estiverem
  verdes, registrando no `RETOMAR.md` que a auditoria foi dispensada.
