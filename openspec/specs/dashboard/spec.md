# dashboard Specification

## Purpose

Apresentar os resultados da Gold num dashboard Streamlit interativo, descritivo e reexecutável, por hipótese e por
município, com mapa coroplético do Pará.

## Requirements

### Requirement: Dashboard reexecutável sobre a Gold
O comando `make dashboard` SHALL iniciar a aplicação Streamlit `src/dashboard/app.py`, que SHALL ler o banco de `paths.warehouse` do `config.yaml` em modo somente leitura e consultar apenas tabelas do esquema `gold`, sem requisições de rede e sem escrita. O caminho do `config.yaml` SHALL poder ser trocado (`app.main(config_path)`).

#### Scenario: Renderização sem erro
- **WHEN** o app é executado com `streamlit.testing.v1.AppTest.from_function` sobre uma Gold sintética (e, marcado `integration`, sobre a Gold real)
- **THEN** ele renderiza sem exceção e mostra os KPIs, o mapa, as abas H1, H2 e H3 e a tabela de municípios

#### Scenario: Somente Gold
- **WHEN** o código de `src/dashboard/` é inspecionado
- **THEN** toda consulta SQL referencia apenas tabelas `gold.*`, a conexão é aberta com `read_only=True` e fechada depois da leitura, não há bibliotecas de rede nem comandos de escrita, o mapa não usa `choropleth_map`/`mapbox`, e `.streamlit/config.toml` desliga a telemetria e escuta só em `localhost`

#### Scenario: Banco ausente
- **WHEN** o app é executado com `paths.warehouse` apontando para um arquivo inexistente ou sem esquema `gold`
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
O dashboard SHALL apresentar KPIs do Pará, filtros de grupo de prestador e de mínimo de nascidos vivos, mapa coroplético com métrica selecionável (taxa pós-neonatal, taxa neonatal precoce, % sem rede de água, % esgoto precário), uma aba por hipótese com taxas agregadas por quartil ou grupo e dispersão exposição × taxa, ranking, ficha do município e tabela com download CSV.

#### Scenario: Mapa com os 144 municípios
- **WHEN** o mapa é montado sem filtros
- **THEN** a FeatureCollection tem 144 features, uma por `cod_municipio` da Gold, cada uma com a métrica selecionada

#### Scenario: Contraste neonatal precoce em H1 e H2
- **WHEN** as abas H1 e H2 são exibidas
- **THEN** as barras por quartil mostram a taxa pós-neonatal e a neonatal precoce lado a lado

#### Scenario: Ficha do município
- **WHEN** o usuário seleciona um município
- **THEN** a ficha mostra o nome, as duas exposições e seus quartis, o grupo de prestador, nascidos vivos, óbitos e as duas taxas, iguais às da Gold

#### Scenario: Download da tabela
- **WHEN** o usuário baixa a tabela filtrada
- **THEN** o CSV tem uma linha por município selecionado e as colunas da tabela exibida, sem a coluna de geometria

### Requirement: Leitura descritiva
O dashboard SHALL NOT executar testes estatísticos, ajustar modelos, calcular correlações, recalcular quartis ou grupos nem desenhar linhas de tendência, e SHALL exibir o aviso de que as taxas são registradas (sub-registro do Registro Civil) e, em cada aba de hipótese, a análise que viria em seguida, conforme `lauda/08_resultados_gold.md`.

#### Scenario: Sem inferência
- **WHEN** o código de `src/dashboard/` é inspecionado
- **THEN** não há chamadas a bibliotecas de testes estatísticos ou modelos (ex.: `scipy.stats`, `statsmodels`, `sklearn`), nem `.corr(`, `np.corrcoef`, `numpy.polyfit`, `qcut`/`NTILE`, nem a opção `trendline` do Plotly

#### Scenario: Aviso e análise seguinte
- **WHEN** o app é renderizado
- **THEN** aparece o aviso sobre taxas registradas e sub-registro, e cada aba H1, H2 e H3 mostra o texto "Análise seguinte" extraído de `lauda/08_resultados_gold.md`, não vazio
