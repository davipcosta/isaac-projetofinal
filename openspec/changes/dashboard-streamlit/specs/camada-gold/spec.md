# Spec Delta

## MODIFIED Requirements

### Requirement: Star schema mínimo
O esquema `gold` SHALL conter exatamente três tabelas: `dim_municipio`, `dim_tipo_prestador_agua` e `fato_saneamento_mortalidade`, com exatamente as colunas, tipos, chaves e restrições da tabela "Esquema gold" do design da change `agregacao-gold` acrescidas da coluna `dim_municipio.geometria_geojson` (`VARCHAR NOT NULL`, design da change `dashboard-streamlit`), e com índice explícito em cada FK do fato.

#### Scenario: Tabelas da Gold
- **WHEN** o catálogo do DuckDB é consultado para o esquema `gold`
- **THEN** existem exatamente as três tabelas e as colunas listadas nos designs (16 colunas no total), cada tabela com PK, e o fato tem FKs para as duas dimensões, com índice explícito em `cod_municipio` e em `id_tipo_prestador`

#### Scenario: Reconstrução idempotente
- **WHEN** a camada gold é executada duas vezes sobre a mesma Silver
- **THEN** as três tabelas têm o mesmo conteúdo nas duas execuções

### Requirement: Notebook reexecutável
`make notebooks` SHALL executar `notebooks/03_gold.ipynb` do início ao fim lendo apenas o esquema `gold`, e o notebook SHALL apresentar as tabelas, o dicionário de dados, o mapa hipótese → tabela/colunas, ao menos um gráfico descritivo por hipótese (com o contraste neonatal precoce em H1/H2 e o n de cada grupo em H3), um mapa coroplético dos municípios a partir de `dim_municipio.geometria_geojson` e, para cada hipótese, a análise estatística que viria em seguida, sem executá-la.

#### Scenario: Execução sem erro
- **WHEN** o usuário roda `make notebooks` depois de `make run`
- **THEN** o notebook executa sem erro e é salvo com as saídas (tabelas e gráficos)

#### Scenario: Somente Gold
- **WHEN** o código do notebook é inspecionado
- **THEN** ele consulta apenas tabelas do esquema `gold` e não faz requisições de rede

#### Scenario: Mapa no notebook
- **WHEN** o notebook é executado
- **THEN** ele desenha um mapa coroplético dos 144 municípios usando `geometria_geojson`, e a coluna consta no mapa coluna → hipótese de `lauda/08_resultados_gold.md`
