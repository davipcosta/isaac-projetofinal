# dashboard Specification

## Purpose

Apresentar os resultados da Gold num dashboard Streamlit interativo, descritivo e reexecutável, por hipótese e por
município, com mapa coroplético do Pará.

## Requirements

### Requirement: Dashboard reexecutável sobre a Gold
O comando `make dashboard` SHALL iniciar a aplicação Streamlit `src/dashboard/app.py`, que SHALL ler o banco PostgreSQL da seção `database` do `config.yaml` (sobreposta pelas variáveis `PG*`) numa sessão somente leitura e consultar apenas tabelas do esquema `gold`, sem requisições de rede e sem escrita. O caminho do `config.yaml` SHALL poder ser trocado (`app.main(config_path)`).

#### Scenario: Renderização sem erro
- **WHEN** o app é executado com `streamlit.testing.v1.AppTest.from_function` sobre uma Gold sintética (e, marcado `integration`, sobre a Gold real)
- **THEN** ele renderiza sem exceção e mostra as seções Introdução, Dados e ligações, H1, H2, H3 e Municípios, com os KPIs, o mapa panorama, as três seções de hipótese e a tabela de municípios

#### Scenario: Somente Gold
- **WHEN** o código de `src/dashboard/` é inspecionado
- **THEN** toda consulta SQL referencia apenas tabelas `gold.*`, a conexão é aberta com `read_only=True` e fechada depois da leitura, não há bibliotecas de rede nem comandos de escrita, nenhum módulo de `src.bronze` é importado, o mapa não usa `choropleth_map`/`mapbox`, e `.streamlit/config.toml` desliga a telemetria e escuta só em `localhost`

#### Scenario: Banco ausente
- **WHEN** o app é executado com a conexão apontando para um banco inexistente, sem esquema `gold` completo, inacessível ou com a Gold bloqueada por um `make run` em andamento
- **THEN** ele mostra uma mensagem que orienta rodar `make run` e não exibe stack trace

### Requirement: Números iguais aos da Gold
As taxas agregadas do dashboard SHALL ser calculadas como Σóbitos/Σnascidos vivos × 1.000, arredondadas só no fim, e SHALL coincidir com as do notebook `03_gold` e de `lauda/08_resultados_gold.md`.

#### Scenario: KPIs do Pará
- **WHEN** os KPIs são calculados sem filtros sobre a Gold da Bronze versionada
- **THEN** mostram 371.017 nascidos vivos, 1.087 óbitos pós-neonatais, taxa pós-neonatal 2,93 e taxa neonatal precoce 3,97, iguais a `resumo_uf` de `gold_qualidade.json`

#### Scenario: Taxas por quartil e por grupo
- **WHEN** as taxas agregadas por quartil de cada exposição e por grupo de prestador são calculadas sem filtros
- **THEN** coincidem com as tabelas de H1, H2 e H3 de `lauda/08_resultados_gold.md` (ex.: água Q1 3,03 e Q4 2,56; esgoto Q1 3,34 e Q4 2,24; COSANPA 2,91)

#### Scenario: Filtro não altera a Gold
- **WHEN** o usuário aplica o filtro de grupo de prestador ou de mínimo de nascidos vivos
- **THEN** os gráficos e a tabela passam a considerar só os municípios selecionados, e o conteúdo e a impressão digital da Gold não mudam

### Requirement: Conteúdo por hipótese e por município
O dashboard SHALL apresentar KPIs do Pará, filtros de grupo de prestador e de mínimo de nascidos vivos numa barra no topo da página (sem barra lateral), mapa coroplético com métrica selecionável (taxa pós-neonatal, taxa neonatal precoce, % sem rede de água, % esgoto precário), uma seção por hipótese com taxas agregadas por quartil ou grupo e dispersão exposição × taxa, ranking, ficha do município e tabela com download CSV.

#### Scenario: Mapa com os 144 municípios
- **WHEN** o mapa é montado sem filtros
- **THEN** a FeatureCollection tem 144 features, uma por `cod_municipio` da Gold, cada uma com a métrica selecionada

#### Scenario: Contraste neonatal precoce em H1 e H2
- **WHEN** as seções H1 e H2 são exibidas
- **THEN** as barras por quartil mostram a taxa pós-neonatal e a neonatal precoce lado a lado

#### Scenario: Ficha do município
- **WHEN** o usuário seleciona um município na seção Municípios
- **THEN** a ficha mostra o nome, as duas exposições e seus quartis, o grupo de prestador, nascidos vivos, óbitos e as duas taxas, iguais às da Gold

#### Scenario: Download da tabela
- **WHEN** o usuário baixa a tabela filtrada
- **THEN** o CSV tem uma linha por município selecionado e as colunas da tabela exibida, sem a coluna de geometria

#### Scenario: Filtros fora da barra lateral
- **WHEN** o app é renderizado
- **THEN** a barra lateral não tem nenhum elemento, e os filtros de grupo de prestador e de mínimo de nascidos vivos aparecem uma única vez, antes das seções, e valem para todas elas

### Requirement: Leitura descritiva
O dashboard SHALL NOT executar testes estatísticos, ajustar modelos, calcular correlações, recalcular quartis ou grupos nem desenhar linhas de tendência, e SHALL exibir o aviso de que as taxas são registradas (sub-registro do Registro Civil) e, em cada seção de hipótese, a análise que viria em seguida, conforme `lauda/08_resultados_gold.md`.

#### Scenario: Sem inferência
- **WHEN** o código de `src/dashboard/` é inspecionado
- **THEN** não há chamadas a bibliotecas de testes estatísticos ou modelos (ex.: `scipy.stats`, `statsmodels`, `sklearn`), nem `.corr(`, `np.corrcoef`, `numpy.polyfit`, `qcut`/`NTILE`, nem a opção `trendline` do Plotly

#### Scenario: Aviso e análise seguinte
- **WHEN** o app é renderizado
- **THEN** aparece o aviso sobre taxas registradas e sub-registro, e cada seção H1, H2 e H3 mostra o texto "Análise seguinte" extraído de `lauda/08_resultados_gold.md`, não vazio

### Requirement: Arquivos lidos fora da Gold
Fora do banco, o app SHALL ler, só para leitura, apenas: o `config.yaml`, o arquivo de `dashboard.conteudo`, `paths.bronze/manifest.json`, `dashboard.resultados_gold`, `reproducao.referencia` e a impressão digital da Gold.

#### Scenario: Lista fechada de arquivos
- **WHEN** o código de `src/dashboard/` é inspecionado e o app é renderizado
- **THEN** só esses arquivos são abertos, todos em modo leitura, e o sha256 e o horário de modificação de cada um não mudam

### Requirement: Seções da apresentação
O dashboard SHALL organizar o conteúdo em seções navegáveis, nesta ordem: Introdução, Dados e ligações, H1 — Água, H2 — Esgoto, H3 — Prestador de água e Municípios. Os rótulos das seções e o apresentador de cada uma SHALL vir do `config.yaml`; seção com apresentador configurado SHALL mostrar o nome dele no cabeçalho.

#### Scenario: Ordem e rótulos das seções
- **WHEN** o app é renderizado com o `config.yaml` do projeto
- **THEN** a navegação mostra exatamente as seis seções na ordem Introdução, Dados e ligações, H1, H2, H3, Municípios, com os rótulos do `config.yaml`

#### Scenario: Apresentador no cabeçalho
- **WHEN** o app é renderizado com o `config.yaml` do projeto
- **THEN** os cabeçalhos da Introdução e de Dados e ligações mostram "Rafael da Cruz Diniz", o de H1 "Ramon Silva de Souza", o de H2 "Thiago Gomes Beltrão Pamplona" e o de H3 "Davi Pimentel Costa"

#### Scenario: Configuração inválida das seções
- **WHEN** o `config.yaml` omite uma das seis seções, repete uma, põe as seções fora da ordem, ou dá a uma seção um apresentador vazio
- **THEN** `load_config` levanta `ConfigError` nomeando a chave

#### Scenario: Pipeline independente dos textos do dashboard
- **WHEN** `dashboard.conteudo` aponta para um arquivo inexistente
- **THEN** `load_config` não falha (só resolve o caminho) e `make run`/`make reproduce` não leem esse arquivo

#### Scenario: Conteúdo ausente ou inválido
- **WHEN** o arquivo de `dashboard.conteudo` não existe, não é YAML válido, ou falta uma chave obrigatória/texto vazio
- **THEN** o app mostra um aviso nomeando o arquivo e a chave, as seções renderizam sem os textos longos (números, gráficos e tabelas continuam) e não há stack trace

### Requirement: Introdução
A seção Introdução SHALL mostrar o contexto do tema (por que o componente pós-neonatal), a pergunta central, as três hipóteses em cartões (enunciado e apresentador), os KPIs do Pará, o mapa panorama com métrica selecionável e o ranking pela mesma métrica, e o aviso de taxas registradas.

#### Scenario: Conteúdo da introdução
- **WHEN** a Introdução é renderizada sobre a Gold da Bronze versionada
- **THEN** ela mostra a pergunta do `config.yaml`, os enunciados de H1, H2 e H3, os KPIs 371.017 nascidos vivos, 1.087 óbitos pós-neonatais, 2,93 e 3,97, o mapa com 144 municípios e o aviso de sub-registro

### Requirement: Seção de dados e ligações
A seção Dados e ligações SHALL mostrar, para cada fonte do `config.yaml`, os arquivos brutos da Bronze com nome, formato, tamanho, data/hora de coleta (UTC), sha256 abreviado e URL, lidos de `data/bronze/manifest.json` sem escrita, o campo que traz o código IBGE (lido do `config.yaml`) e o uso no projeto; textos vindos do manifesto SHALL ser exibidos escapados, nunca como HTML; e SHALL mostrar como as fontes se ligam (diagrama Bronze → Silver → Gold e regras de ligação).

#### Scenario: Arquivos da Bronze listados
- **WHEN** a seção é renderizada com o manifesto versionado
- **THEN** ela lista os 11 arquivos do manifesto, agrupados nas 7 fontes, e o tamanho total exibido é a soma de `size_bytes` do manifesto (23.219.849 bytes)

#### Scenario: Ligação pelas chaves
- **WHEN** a seção é renderizada
- **THEN** ela mostra a chave comum `cod_municipio` (código IBGE de 7 dígitos), o campo de origem do código em cada fonte (`id`, `properties.codarea`, `D1C`, `Codigo do IBGE`) e um diagrama que liga cada fonte às tabelas da Silver e estas às tabelas da Gold

#### Scenario: Manifesto ausente ou inválido
- **WHEN** `data/bronze/manifest.json` não existe ou não é um JSON válido
- **THEN** a seção mostra um aviso dizendo que o manifesto não pôde ser lido, as demais seções renderizam normalmente e nada é gravado

#### Scenario: Entrada malformada no manifesto
- **WHEN** uma entrada do manifesto não tem um dos campos `source_id`, `filename`, `format`, `size_bytes`, `collected_at_utc`, `sha256`, `url`, ou tem `size_bytes` não inteiro, ou uma fonte do `config.yaml` não tem arquivo no manifesto
- **THEN** a entrada é omitida com um aviso que cita a posição dela no manifesto (e o `filename`, quando houver), e o cartão da fonte sem arquivo diz que não há arquivo no manifesto, sem exceção

#### Scenario: Diagrama fiel ao esquema
- **WHEN** o diagrama de ligação é montado
- **THEN** toda tabela da Silver e da Gold que ele cita existe como `CREATE TABLE` em `src/silver/schema.sql` ou `src/gold/schema.sql`, toda fonte do `config.yaml` aparece, e cobertura do SINISA (116 municípios) e "Sem informação" (28) são calculados da Gold, não digitados

#### Scenario: Somente leitura do manifesto
- **WHEN** o app é renderizado
- **THEN** o sha256 e o horário de modificação de `data/bronze/manifest.json` e dos arquivos da Bronze não mudam

### Requirement: Seção de hipótese aprofundada
Cada seção H1, H2 e H3 SHALL apresentar, em blocos nesta ordem: a hipótese e o mecanismo esperado; como foi medida (fonte, categorias usadas, quartis ou grupos, taxa agregada); onde (mapa da exposição ao lado do mapa da taxa pós-neonatal; em H3, mapa dos grupos de prestador); o que os dados mostram (diferença ou comparação, gráfico de barras, dispersão e tabela); e a leitura com a análise seguinte.

#### Scenario: Blocos de cada hipótese
- **WHEN** as seções H1, H2 e H3 são renderizadas
- **THEN** cada uma mostra os cinco blocos na ordem, com textos não vazios, dois mapas em H1 e H2 (exposição e taxa pós-neonatal) e o mapa dos grupos de prestador em H3

#### Scenario: Como medimos com as categorias da fonte
- **WHEN** as seções H1 e H2 são renderizadas
- **THEN** H1 cita a tabela SIDRA 6803 e a categoria 72144, e H2 cita a tabela SIDRA 6805 e as categorias precárias 72113, 92858, 72114, 72115 e 92861, como no `config.yaml`

#### Scenario: Critério descritivo avaliado sobre os números exibidos
- **WHEN** H1 e H2 são renderizadas sem filtros sobre a Gold da Bronze versionada
- **THEN** cada uma mostra a parte descritiva do critério de `lauda/01_objetivo_e_recorte.md` (Q4 − Q1 da taxa pós-neonatal positivo e maior que o da neonatal precoce) como "não atendida", com Q4 − Q1 pós-neonatal de −0,48 e neonatal precoce de +0,68 em H1, e −1,10 e −0,80 em H2, calculados das contagens sem arredondar no meio; o texto diz que a parte inferencial (Spearman) fica na Análise seguinte e não usa as palavras "confirmada", "refutada" nem "significativo"

#### Scenario: Critério de H3
- **WHEN** H3 é renderizada sem filtros sobre a Gold da Bronze versionada
- **THEN** ela mostra a parte descritiva do critério de H3 (mediana do % sem rede **e** taxa agregada pós-neonatal da COSANPA estritamente acima do maior valor entre serviço municipal e empresa privada, comparando valores não arredondados; empate = não atendida) como "não atendida", com COSANPA 59,01 e 2,91, serviço municipal 38,02 e 2,99, empresa privada 59,62 e 3,13, sem as palavras "confirmada", "refutada" nem "significativo"

#### Scenario: Critério com filtros
- **WHEN** o usuário filtra a seleção
- **THEN** o critério exibido é reavaliado sobre os números da seleção e o texto indica que vale para a seleção atual; se um quartil ou grupo necessário ficar vazio, o critério aparece como "indisponível na seleção" sem erro

#### Scenario: Textos sem números da Gold digitados
- **WHEN** o arquivo de `dashboard.conteudo` é inspecionado
- **THEN** ele não contém números decimais nem contagens da Gold; valores que o texto cita entram por marcadores `{nome}` de um conjunto fechado preenchido pelo app a partir da Gold, e todo marcador usado existe nesse conjunto

### Requirement: Sem gráficos de linha e afins
Nenhuma figura Plotly do dashboard SHALL ter traço com linhas (gráfico de linha, área ou linhas ligando pontos), linha de referência ou de tendência, pizza cheia, velocímetro/indicador ou eixo vertical duplo. Os tipos permitidos são mapa coroplético, barras, dispersão de pontos, rosca (`pie` com `hole` ≥ 0,5) e tabelas. Fora do Plotly, os KPIs (`st.metric`) PODEM ter uma minissérie (linha ou barras) ao fundo, mostrando a distribuição entre municípios, quartis ou grupos (decisão 82).

#### Scenario: Figuras renderizadas sem linhas
- **WHEN** todas as figuras Plotly do app renderizado são inspecionadas
- **THEN** nenhum traço é do tipo `indicator`, `funnelarea`, `sunburst` ou `treemap`, todo `pie` tem `hole` ≥ 0,5, todo traço `scatter` tem `mode` exatamente `markers` e nenhum `fill`, o layout não tem `shapes` nem `yaxis2`, e cada traço é `choropleth`, `bar`, `scatter` ou `pie`

#### Scenario: Código sem linhas
- **WHEN** o código de `src/dashboard/` é inspecionado
- **THEN** não há `px.line`, `px.area`, `px.pie`, `go.Indicator`, `add_hline`, `add_vline`, `add_shape` nem `st.line_chart`/`st.area_chart`

### Requirement: Layout de painel escuro
O dashboard SHALL usar um layout de painel administrativo escuro — menu lateral fixo com as seções, barra do topo com o contador da seleção e o botão de filtros, KPIs com ícone, variação e minissérie, conteúdo em grade de cartões arredondados com cabeçalho, badges e alertas — em CSS do próprio projeto, sem carregar folhas de estilo, fontes ou scripts de fora (decisão 82).

#### Scenario: Estilo local
- **WHEN** o código de `src/dashboard/` e o HTML injetado pelo app são inspecionados
- **THEN** não há `<link>`, `@import`, `<script>` nem URL `http(s)://` em CSS, e o tema de `.streamlit/config.toml` é escuro (`base = "dark"`, primária `#0d6efd`, fundo `#0e1014`, texto `#e6e8eb`)

#### Scenario: Barra de navegação
- **WHEN** o app é renderizado
- **THEN** o topo mostra a barra com o título do `config.yaml` e o subtítulo das fontes, antes da barra de filtros e das seções

### Requirement: Cor do desfecho em rosa
O mapa da taxa pós-neonatal SHALL usar uma escala sequencial de rosa que vai do rosa-escuro ao rosa-claro (no tema escuro o valor alto brilha), sem tons de vermelho ou laranja, e a taxa pós-neonatal SHALL ter a mesma cor rosa nos gráficos de barras e no destaque da ficha; nas dispersões a cor dos pontos identifica o quartil ou o grupo de prestador.

#### Scenario: Escala rosa do mapa
- **WHEN** o mapa da taxa pós-neonatal é montado
- **THEN** todas as cores da escala têm matiz HSL entre 300° e 350° (rosa/magenta), a luminosidade HSL cresce ao longo da escala, a primeira tem luminosidade HSL de no máximo 35% e saturação HSL de pelo menos 50%, o cinza dos municípios fora do filtro tem saturação HSL de no máximo 10% e luminosidade pelo menos 5 pontos abaixo da primeira cor rosa, e as barras do ranking têm contorno na cor do desfecho

#### Scenario: Mesma cor nas barras
- **WHEN** as barras por quartil de H1 e H2 e as barras por grupo de H3 são montadas
- **THEN** as barras da taxa pós-neonatal usam a cor rosa configurada, distinta do cinza dos municípios fora do filtro e da cor do contraste neonatal precoce, e as cores dos grupos de prestador (mapa de H3) vêm do `config.yaml` e nenhuma tem matiz HSL entre 300° e 360° (pelo menos 30° de distância do rosa do desfecho, 330°)
