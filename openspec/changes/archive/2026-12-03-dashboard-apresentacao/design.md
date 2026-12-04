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
seção de dados ficam num YAML próprio, apontado por `dashboard.conteudo` no `config.yaml`. **`load_config` só resolve o caminho** (não abre o arquivo): o
pipeline (`make run`, `make reproduce`) e as fixtures dos testes de Bronze/Silver/Gold não passam a depender dele
(revisão B1). O dashboard lê e valida o YAML (`data.carregar_conteudo`: `yaml.safe_load`, chaves obrigatórias, strings
não vazias, marcadores conhecidos) e, se faltar ou estiver inválido, mostra um aviso nomeando arquivo e chave e segue
sem os textos longos. `config.yaml` ganha só parâmetros curtos: `dashboard.secoes` (lista ordenada
de `{id, rotulo, apresentador?}` com ids fixos `intro`, `dados`, `H1`, `H2`, `H3`, `municipios`), `dashboard.cores`
(desfecho rosa, contraste) e a escala rosa. Os textos **não** têm números da Gold digitados: números exibidos vêm de
`data.py` (KPIs, Q4 − Q1, medianas, critério). Quando um ponto de leitura precisa citar um valor do Pará inteiro (ex.:
"sem Belém a taxa do Q2 cai para 3,02"), o texto usa um marcador `{nome}` de um conjunto fechado
(`data.marcadores(gold, config)` → dict, calculado sobre a Gold sem filtro: taxa de um quartil sem o maior município,
cobertura do SINISA, n de cada grupo etc.) preenchido com `str.format_map`; antes, `string.Formatter().parse` valida que todo campo é um nome simples do
conjunto fechado (sem `.atributo`, `[índice]`, conversão nem especificador de formato; RR5) — caso contrário, conteúdo
inválido. Um teste rejeita **todo** número no texto do YAML fora de uma lista explícita de permitidos (anos 2020–2033,
`14.026` da Lei, `99` e `90` das metas do Marco Legal, códigos SIDRA/categorias vindos do config não são digitados;
RR4, revisão R6). Os códigos de categoria citados em "Como medimos" (6803/72144;
6805/72113, 92858, 72114, 72115, 92861) e os campos do código IBGE de cada fonte (`id`, `properties.codarea`, `D1C`,
`Codigo do IBGE`) são lidos do `config.yaml` (`sources`/`silver.*`), não digitados no YAML (R4).
**Por quê:** CLAUDE.md centraliza configuração no `config.yaml`, mas parágrafos de apresentação incham o arquivo de
configuração; separá-los mantém o config legível e os textos editáveis pela equipe sem mexer em código.
**Alternativa rejeitada:** markdown em `lauda/` com parsing por título (frágil; o `lauda/08` já é lido só para a
"Análise seguinte").

### D5. Seção Dados e ligações a partir do manifesto e do config
Nova função `data.arquivos_bronze(config)` — leitor **próprio** do dashboard, sem importar `src.bronze` (que traria o
coletor e bibliotecas de rede; R10) — lê `paths.bronze/manifest.json` (só leitura, `json.loads`), valida os campos
(`source_id`, `filename`, `format`, `size_bytes` inteiro, `collected_at_utc`, `sha256`, `url`) e devolve um `DataFrame`
ordenado por fonte e arquivo, mais a lista de avisos (entrada malformada omitida e nomeada; fonte sem arquivo). Erro de
leitura ou JSON inválido vira tabela vazia + aviso na tela (sem exceção). URL, nome e sha256 vão para a tela só via
`st.dataframe`/`st.column_config.LinkColumn` ou `html.escape`, nunca como HTML cru. Cada fonte vira um
cartão (órgão, descrição e página de `config.sources`; campo do código IBGE lido do `config.yaml`; municípios cobertos calculados da Gold; só o "uso no
projeto" vem de `conteudo.yaml`; tabela dos arquivos). O total de bytes e de arquivos aparece em KPIs. O diagrama de ligação é um DOT
montado em `data.py` (função pura, testável) e exibido com `st.graphviz_chart`: fontes → tabelas da Silver → tabelas da
Gold, com a aresta rotulada pela chave `cod_municipio`. O mapeamento fonte → tabelas da Silver → tabelas da Gold é um
dado declarado em `conteudo.yaml` (`ligacoes`), e um teste confere cada tabela citada contra os `CREATE TABLE` de
`src/silver/schema.sql` e `src/gold/schema.sql` e cada fonte contra `config.sources` (R5). A cobertura do SINISA (116)
e o n "Sem informação" (28) vêm da Gold (contagem por grupo), não do texto. Abaixo, um cartão "Regras de ligação" (soma 2021+2022+2023,
`"-"` = 0, categorias-folha do Censo, precário = 5 categorias, grupos do SINISA por natureza jurídica, n "sem
informação" por marcador calculado da Gold) com texto de `conteudo.yaml`. **Por quê `st.graphviz_chart`:** o Streamlit já embute o renderizador no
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
   H3: mapa categórico dos grupos de prestador (um traço `choropleth` por grupo, cor de `dashboard.cores.grupos` no
   config — sem tons de rosa, para não confundir com o desfecho; R8 — e legenda com o n).
4. **O que os dados mostram** — KPIs (H1/H2: Q4 − Q1 pós-neonatal, Q4 − Q1 neonatal precoce, taxa do Pará como número;
   H3: taxa e mediana da COSANPA × o maior valor entre serviço municipal e empresa privada), barras (H1/H2: quartis, pós-neonatal × precoce; H3: duas
   figuras de barras **separadas** — taxa pós-neonatal por grupo em rosa e mediana do % sem rede por grupo na cor da
   água `dashboard.cores.agua` — porque eixo duplo é proibido; R8), dispersão exposição × taxa (ponto ∝
   nascidos vivos) e a tabela por quartil/grupo aberta (não mais em expander).
5. **Leitura** — parte descritiva do critério de `lauda/01` avaliada (`alert-success` "atendida" / `alert-secondary`
   "não atendida" / `alert-warning` "indisponível na seleção"), com a frase fixa de que a parte inferencial (Spearman,
   testes) fica na Análise seguinte e de que, com sub-registro, resultado nulo ou invertido é inconclusivo; nunca as
   palavras "confirmada", "refutada" ou "significativo" (R1), pontos de leitura de `conteudo.yaml` (Pará inteiro), limitação específica
   e "Análise seguinte" de `lauda/08`.

O critério é calculado em `data.py`: `criterio_quartis(tabela)` → `atendido` se Q4 − Q1 pós-neonatal > 0 **e** maior
que Q4 − Q1 neonatal precoce; `criterio_prestador(tabela)` → `atendido` se a mediana do % sem rede **e** a taxa
agregada da COSANPA forem estritamente maiores que o **maior** valor entre serviço municipal e empresa privada (R2);
as comparações usam valores não arredondados (taxa de Σ óbitos/Σ NV; mediana em DOUBLE; Q4 − Q1 das contagens, decisão
47 — com taxas arredondadas H1 daria −0,47 em vez de −0,48) e empate conta como não atendido; `indisponivel` se faltar quartil 1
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
`["#F7D6E6", "#EFADCE", "#E685B5", "#DE5C9D", "#D63384"]` (pink-100 → pink-500; começa em rosa-claro, L ≈ 90%,
S ≈ 67%). Para não confundir o rosa-claro com "fora do filtro" (R7), o cinza dos municípios fora do filtro passa a
`#D3D3D3` (cinza neutro, S = 0%, L ≈ 82,7%; o gray-400 `#CED4DA` do Bootstrap foi descartado por ter S = 14%, revisão B2) e as barras do ranking ganham contorno de 1 px na cor do desfecho. O recorte
`escala_inicio` deixa de se aplicar às escalas em lista (elas já começam visíveis; aplicar o recorte apagaria o
rosa-claro pedido) e continua valendo para as escalas nomeadas. `COR_POS` vira a cor do desfecho configurada
(`dashboard.cores.desfecho = "#D63384"`; também `cores.agua = "#0D6EFD"`, `cores.fora = "#D3D3D3"` e `cores.grupos`,
uma cor sem rosa por grupo), usada nas barras, na dispersão e no destaque da ficha; o contraste neonatal
precoce passa a `#6C757D` (secondary do Bootstrap), distinto do cinza `cores.fora` dos municípios fora do filtro.

### D9. Ranking e Ficha
O ranking fica na Introdução, ao lado do mapa panorama (mesma métrica). Ficha e tabela vão para a seção Municípios sem
mudança de comportamento. As "Limitações" gerais vão para um cartão no fim da Introdução; as fontes vão para a seção
Dados e ligações; o rodapé (fontes resumidas + hash atual × referência) continua no fim da página.

## Risks / Trade-offs

- [CSS sobre classes internas do Streamlit (`data-testid`, `stTabs`) pode quebrar numa atualização] → seletores só por
  `data-testid` estáveis e versão do Streamlit fixada em `requirements.txt`; o visual degrada para o padrão, sem perda de
  conteúdo.
- [Textos de leitura com números fixos podem divergir da Gold se a Bronze mudar] → só números calculados vão para KPIs
  e critério; valores citados nos textos entram por marcadores `{nome}` calculados da Gold sem filtro (marcados "Pará
  inteiro"), e um teste rejeita números digitados no `conteudo.yaml` (D4).
- [`st.graphviz_chart` renderiza no navegador; o `AppTest` só vê o DOT] → teste do DOT em `data.py` (nós e arestas) e
  verificação visual com Playwright na entrega.
- [Sete mapas por execução (~673 KB de geometria cada, ≈ 4,7 MB a cada mudança de filtro)] → `st.cache_data` nas
  FeatureCollections por (métrica, conjunto de códigos) e nas figuras; a task 4.3 mede o tempo de um rerun após trocar o
  filtro (R11).
- [Plotly usa `lines+markers` em `scatter` sem `mode` com até 20 pontos] → toda dispersão declara `mode="markers"`, e
  o teste exige `mode == "markers"` (R9).
- [Página mais longa por seção] → cartões com cabeçalho e as pílulas no topo; cada seção cabe numa apresentação de ~5
  minutos.
- [Mudança de interface quebra testes de tela existentes] → o `tester` atualiza `tests/test_dashboard_app.py` mantendo
  todas as verificações de números, somente-leitura e sem-inferência.

## Migration Plan

Sem migração de dados. `make dashboard` continua o mesmo comando. Reverter = `git revert` dos commits da change.
`make reproduce` deve continuar "Reprodução idêntica" (a change não toca a Gold).
