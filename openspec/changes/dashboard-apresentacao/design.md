# Design

## Context

O dashboard atual (`src/dashboard/app.py`, ~730 linhas; `src/dashboard/data.py`, ~580) foi construído na change
`dashboard-streamlit`: barra lateral com dois filtros, KPIs, mapa + ranking, seis abas (`st.tabs`) — H1, H2, H3, Ficha,
Tabela, Limitações — e rodapé com o hash da Gold. Todo cálculo está em `data.py` (funções puras, testadas em
`tests/test_dashboard_data.py`); a tela só monta componentes. Textos fixos curtos (pergunta, aviso, hipóteses,
limitações) e parâmetros ficam em `config.yaml` → `dashboard`, validados em `src/config.py` (`DashboardConfig`). Os
testes de tela usam `AppTest.from_function` sobre uma Gold sintética (`tests/dashboard_support.py`). Restrições que
continuam valendo: só leitura do esquema `gold`, sem rede, sem escrita, sem inferência, números iguais aos de
`lauda/08`. Motivação e escopo: ver `proposal.md`; requisitos: `specs/dashboard/spec.md`.

## Goals / Non-Goals

**Goals:**
- Tela que siga o roteiro da apresentação (seções com apresentador) e aprofunde cada hipótese.
- Visual de "site Bootstrap" (navbar, pílulas, cartões), não o visual padrão do Streamlit.
- Reaproveitar ao máximo as funções de `data.py` e as figuras que já existem (mapa, barras, dispersão).

**Non-Goals:**
- Mudar Bronze, Silver, Gold, notebooks ou a impressão digital.
- Páginas múltiplas (`st.navigation`/`pages/`) ou servidor web próprio.
- Qualquer estatística inferencial, correlação ou linha de tendência (continua proibido).

## Decisions

### D1. Navegação por `st.tabs` estilizado como `nav-pills`, não `st.navigation`
As seis seções são `st.tabs` com CSS que as desenha como as pílulas do Bootstrap (`.nav-pills`: fundo transparente,
ativa em `#0d6efd` com texto branco, raio `.375rem`). **Por quê:** `AppTest` renderiza todas as abas numa execução, então
os testes de tela continuam simples; `st.navigation(position="top")` criaria páginas separadas, com estado de filtro a
sincronizar entre páginas e suporte incompleto no `AppTest.from_function`. **Alternativa rejeitada:**
`st.segmented_control` + renderização condicional (só uma seção por vez; obrigaria os testes a trocar de seção para cada
verificação).

### D2. Bootstrap emulado em CSS próprio, sem `bootstrap.min.css`
Um bloco `<style>` (constante em `app.py` ou arquivo `src/dashboard/static/estilo.css` lido e injetado) recria as peças
usadas — `.navbar` escura (`#212529`), `.card` (borda `#dee2e6`, raio `.375rem`, `.card-header` `#f8f9fa`), `.badge`
(`rounded-pill`), `.alert-info/-warning/-success/-secondary`, `.lead`, tipografia `system-ui, -apple-system, "Segoe UI",
Roboto, "Helvetica Neue", Arial` — com os tokens do Bootstrap 5.3 (`#0d6efd`, `#6c757d`, `#198754`, `#ffc107`,
`#dc3545`, `#d63384`, `#f8f9fa`, `#dee2e6`, `#212529`). Componentes nativos do Streamlit ganham o mesmo visual por CSS
(`st.container(border=True)` como cartão, `st.metric` como cartão de KPI, `st.tabs` como pílulas), e o cabeçalho de
cada cartão/seção é HTML simples (`st.markdown(..., unsafe_allow_html=True)`) só com texto escapado
(`html.escape`) vindo do config. Esconder o cabeçalho/rodapé padrão do Streamlit (`header`, `#MainMenu`, `footer`) e a
barra lateral. **Por quê:** o CSS completo do Bootstrap reescreve regras globais (`body`, `h1`–`h6`, `.row`, `table`) e
quebraria os componentes do Streamlit; carregá-lo de CDN violaria "sem rede". **Alternativa rejeitada:** vendorizar o
`bootstrap.min.css` em `static/` e injetar com `<link>` (≈230 KB, conflitos globais, e `<link>` é proibido pela spec).
`.streamlit/config.toml` passa a usar as cores do Bootstrap no `[theme]` (`primaryColor = "#0d6efd"`,
`secondaryBackgroundColor = "#f8f9fa"`, `textColor = "#212529"`).

### D3. Filtros numa barra no topo
Sem `st.sidebar`. Logo abaixo da navbar, um cartão "Filtros" com três colunas: grupos de prestador (`st.multiselect`,
mesmas chaves `filtro_grupos`), mínimo de nascidos vivos (`st.slider`, `filtro_nv`) e o contador "Municípios
selecionados" + a legenda de que os KPIs da Introdução são sempre do Pará. Os filtros valem para mapas, gráficos,
critério e tabela de todas as seções; a Ficha continua ignorando-os. **Alternativa rejeitada:** um filtro por seção
(estado duplicado e leitura confusa na apresentação).

### D4. Textos longos em `src/dashboard/conteudo.yaml`
Contexto da Introdução, mecanismo de cada hipótese, "como medimos", pontos de leitura e as descrições de cada fonte na
seção de dados ficam num YAML próprio, apontado por `dashboard.conteudo` no `config.yaml` e validado por `load_config`
(chaves obrigatórias, strings não vazias). `config.yaml` ganha só parâmetros curtos: `dashboard.secoes` (lista ordenada
de `{id, rotulo, apresentador?}` com ids fixos `intro`, `dados`, `H1`, `H2`, `H3`, `municipios`), `dashboard.cores`
(desfecho rosa, contraste) e a escala rosa. Os textos **não** repetem números que o app calcula: números exibidos vêm
de `data.py` (KPIs, Q4 − Q1, medianas, critério); o texto só usa números fixos da Gold sem filtro quando a frase diz
"no Pará inteiro" (ex.: Belém no Q2 de água). Os códigos de categoria citados em "Como medimos" (6803/72144;
6805/72113, 92858, 72114, 72115, 92861) são lidos do `config.yaml` (`sources`/`silver.censo_*`), não digitados no YAML.
**Por quê:** CLAUDE.md centraliza configuração no `config.yaml`, mas parágrafos de apresentação incham o arquivo de
configuração; separá-los mantém o config legível e os textos editáveis pela equipe sem mexer em código.
**Alternativa rejeitada:** markdown em `lauda/` com parsing por título (frágil; o `lauda/08` já é lido só para a
"Análise seguinte").

### D5. Seção Dados e ligações a partir do manifesto e do config
Nova função `data.arquivos_bronze(config)` lê `paths.bronze/manifest.json` (só leitura, `json.loads`), valida os campos
(`source_id`, `filename`, `format`, `size_bytes`, `collected_at_utc`, `sha256`, `url`) e devolve um `DataFrame` ordenado
por fonte e arquivo; erro de leitura ou JSON inválido vira lista vazia + aviso na tela (sem exceção). Cada fonte vira um
cartão (órgão, descrição e página de `config.sources`; campo do código IBGE, uso no projeto e municípios cobertos de
`conteudo.yaml`; tabela dos arquivos). O total de bytes e de arquivos aparece em KPIs. O diagrama de ligação é um DOT
montado em `data.py` (função pura, testável) e exibido com `st.graphviz_chart`: fontes → tabelas da Silver → tabelas da
Gold, com a aresta rotulada pela chave `cod_municipio`. Abaixo, um cartão "Regras de ligação" (soma 2021+2022+2023,
`"-"` = 0, categorias-folha do Censo, precário = 5 categorias, grupos do SINISA por natureza jurídica, 28 sem
informação) com texto de `conteudo.yaml`. **Por quê `st.graphviz_chart`:** o Streamlit já embute o renderizador no
front-end (sem rede, sem dependência nova). **Alternativa rejeitada:** imagem estática do diagrama (desatualiza
silenciosamente) ou consultar o esquema `silver` para contagens (quebra "somente Gold").

### D6. Seção de hipótese em cinco cartões
Uma função `_secao_hipotese` com cinco blocos, cada um um cartão:
1. **A hipótese** — enunciado (`config.dashboard.hipoteses`), mecanismo esperado e o que a sustentaria/refutaria
   (`conteudo.yaml`, resumindo `lauda/01`).
2. **Como medimos** — exposição (tabela SIDRA e categorias lidas do config; em H3, os grupos de
   `gold.dim_tipo_prestador_agua` e a regra da natureza jurídica), desfecho e contraste, quartis de 36 municípios / grupos,
   fórmula da taxa agregada.
3. **Onde** — H1/H2: dois mapas lado a lado, exposição (escala da métrica: `Blues`/`Purples`) e taxa pós-neonatal (rosa);
   H3: mapa categórico dos grupos de prestador (um traço `choropleth` por grupo, cor fixa, legenda com o n).
4. **O que os dados mostram** — KPIs (H1/H2: Q4 − Q1 pós-neonatal, Q4 − Q1 neonatal precoce, taxa do Pará como número;
   H3: taxa e mediana da COSANPA × melhor dos outros dois), barras (H1/H2: quartis, pós-neonatal × precoce; H3: duas
   barras por grupo — taxa pós-neonatal em rosa e mediana do % sem rede em azul), dispersão exposição × taxa (ponto ∝
   nascidos vivos) e a tabela por quartil/grupo aberta (não mais em expander).
5. **Leitura** — critério descritivo avaliado (`alert-success` "atendido" / `alert-secondary` "não atendido" /
   `alert-warning` "indisponível na seleção"), pontos de leitura de `conteudo.yaml` (Pará inteiro), limitação específica
   e "Análise seguinte" de `lauda/08`.

O critério é calculado em `data.py`: `criterio_quartis(tabela)` → `atendido` se Q4 − Q1 pós-neonatal > 0 **e** maior
que Q4 − Q1 neonatal precoce; `criterio_prestador(tabela)` → `atendido` se a mediana do % sem rede **e** a taxa
agregada da COSANPA forem maiores que as do serviço municipal e da empresa privada; `indisponivel` se faltar quartil 1
ou 4, ou um dos três grupos, ou houver taxa `None`. São comparações descritivas entre números já exibidos (mesmo
critério de `lauda/01`, sem Spearman, que é inferência/correlação e fica na "Análise seguinte"). Os ids dos três
grupos comparados em H3 vêm do config (`gold.grupos_prestador`), não de texto fixo.

### D7. Proibição de linhas aplicada nas figuras
Remover `add_hline` de `_figura_quartis` (o valor do Pará vai para um KPI e para a legenda do eixo). Nenhuma figura nova
usa `mode` com `lines`, `fill`, `shapes`, `yaxis2`, pizza ou indicador. O teste inspeciona o JSON de todas as figuras
renderizadas no `AppTest` (lista de tipos permitidos) e o código-fonte (lista de chamadas proibidas). **Por quê:** é a
regra do professor e já era quase verdade; uma checagem automática impede regressão.

### D8. Paleta: rosa para o desfecho
`MetricaDashboard.escala` passa a aceitar o nome de uma escala do Plotly **ou** uma lista de cores hex (`#RRGGBB`,
mínimo 2), validada no `load_config`. A taxa pós-neonatal usa a escala rosa do Bootstrap
`["#FCE4EF", "#F7D6E6", "#EFADCE", "#E685B5", "#DE5C9D", "#D63384"]` (pink-50 aproximado → pink-500). O recorte
`escala_inicio` deixa de se aplicar às escalas em lista (elas já começam visíveis; aplicar o recorte apagaria o
rosa-claro pedido) e continua valendo para as escalas nomeadas. `COR_POS` vira a cor do desfecho configurada
(`dashboard.cores.desfecho = "#D63384"`), usada nas barras, na dispersão e no destaque da ficha; o contraste neonatal
precoce passa a `#6C757D` (secondary do Bootstrap), distinto do cinza-claro `#E5E8EB` dos municípios fora do filtro.

### D9. Ranking e Ficha
O ranking fica na Introdução, ao lado do mapa panorama (mesma métrica). Ficha e tabela vão para a seção Municípios sem
mudança de comportamento. As "Limitações" gerais vão para um cartão no fim da Introdução; as fontes vão para a seção
Dados e ligações; o rodapé (fontes resumidas + hash atual × referência) continua no fim da página.

## Risks / Trade-offs

- [CSS sobre classes internas do Streamlit (`data-testid`, `stTabs`) pode quebrar numa atualização] → seletores só por
  `data-testid` estáveis e versão do Streamlit fixada em `requirements.txt`; o visual degrada para o padrão, sem perda de
  conteúdo.
- [Textos de leitura com números fixos podem divergir da Gold se a Bronze mudar] → só números calculados vão para KPIs
  e critério; o texto fixo é marcado "Pará inteiro" e um teste confere que os números citados em `conteudo.yaml`
  existem na Gold (ex.: Belém no quartil 2 de água).
- [`st.graphviz_chart` renderiza no navegador; o `AppTest` só vê o DOT] → teste do DOT em `data.py` (nós e arestas) e
  verificação visual com Playwright na entrega.
- [Página mais longa por seção] → cartões com cabeçalho e as pílulas no topo; cada seção cabe numa apresentação de ~5
  minutos.
- [Mudança de interface quebra testes de tela existentes] → o `tester` atualiza `tests/test_dashboard_app.py` mantendo
  todas as verificações de números, somente-leitura e sem-inferência.

## Migration Plan

Sem migração de dados. `make dashboard` continua o mesmo comando. Reverter = `git revert` dos commits da change.
`make reproduce` deve continuar "Reprodução idêntica" (a change não toca a Gold).
