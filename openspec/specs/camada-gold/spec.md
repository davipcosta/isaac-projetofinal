# camada-gold Specification

## Purpose

Entregar, no grão município, apenas as tabelas e colunas necessárias para examinar as hipóteses H1–H3 sobre saneamento
e mortalidade pós-neonatal no Pará, com integridade declarada e apresentação num notebook reexecutável.

## Requirements

### Requirement: Star schema mínimo
O esquema `gold` SHALL conter exatamente três tabelas: `dim_municipio`, `dim_tipo_prestador_agua` e `fato_saneamento_mortalidade`, com exatamente as colunas, tipos, chaves e restrições da tabela "Esquema gold" do design da change `agregacao-gold` acrescidas da coluna `dim_municipio.geometria_geojson` (`VARCHAR NOT NULL`, design da change `dashboard-streamlit`), e com índice explícito em cada FK do fato.

#### Scenario: Tabelas da Gold
- **WHEN** o catálogo do PostgreSQL é consultado para o esquema `gold`
- **THEN** existem exatamente as três tabelas e as colunas listadas nos designs (16 colunas no total), cada tabela com PK, e o fato tem FKs para as duas dimensões, com índice explícito em `cod_municipio` e em `id_tipo_prestador`

#### Scenario: Reconstrução idempotente
- **WHEN** a camada gold é executada duas vezes sobre a mesma Silver
- **THEN** as três tabelas têm o mesmo conteúdo nas duas execuções

### Requirement: Grão e cobertura do fato
`fato_saneamento_mortalidade` SHALL ter exatamente uma linha por município do Pará (144 linhas), identificada por `cod_municipio`.

#### Scenario: Uma linha por município
- **WHEN** a Gold é construída
- **THEN** o fato tem 144 linhas e nenhum `cod_municipio` repetido ou ausente em relação a `dim_municipio`

### Requirement: Exposições de saneamento
O fato SHALL conter `pct_dom_sem_rede_agua` (100 × domicílios das formas sem a marcação "rede geral como forma principal" ÷ total de domicílios) e `pct_dom_esgoto_precario` (100 × domicílios dos tipos precários ÷ total), como DECIMAL(5,2) entre 0 e 100, calculados das categorias-folha da Silver.

#### Scenario: Percentual de água
- **WHEN** um município tem 1.000 domicílios, dos quais 700 na categoria de rede geral como forma principal
- **THEN** `pct_dom_sem_rede_agua` é 30.00

#### Scenario: Percentual de esgoto
- **WHEN** um município tem 1.000 domicílios, dos quais 250 em fossa rudimentar, 50 em vala e 10 sem banheiro
- **THEN** `pct_dom_esgoto_precario` é 31.00

### Requirement: Quartis das exposições
O fato SHALL conter `quartil_sem_rede_agua` e `quartil_esgoto_precario` (1 = menor percentual, 4 = maior), atribuídos aos 144 municípios em ordem crescente do percentual, com desempate pelo código do município.

#### Scenario: Quartis balanceados e determinísticos
- **WHEN** a Gold é construída
- **THEN** cada quartil tem 36 municípios, todo município do quartil 4 tem percentual maior ou igual ao de qualquer município do quartil 3, e duas execuções atribuem os mesmos quartis

### Requirement: Contagens e taxas do triênio
O fato SHALL conter `nascidos_vivos`, `obitos_neonatal_precoce` e `obitos_pos_neonatal` somados em 2021–2023, e as taxas `tx_mort_neonatal_precoce` e `tx_mort_pos_neonatal` = óbitos ÷ nascidos vivos × 1.000, como DECIMAL(7,2), NULL quando não houver nascidos vivos.

#### Scenario: Taxa pós-neonatal
- **WHEN** um município soma 6 óbitos pós-neonatais e 2.400 nascidos vivos no triênio
- **THEN** `tx_mort_pos_neonatal` é 2.50

#### Scenario: Arredondamento de taxa não exata
- **WHEN** um município soma 1 óbito pós-neonatal e 3 nascidos vivos no triênio
- **THEN** `tx_mort_pos_neonatal` é 333.33

#### Scenario: Sem nascidos vivos
- **WHEN** um município tem 0 nascidos vivos no triênio
- **THEN** as duas taxas são NULL e as contagens são mantidas

#### Scenario: Conservação de totais
- **WHEN** a Gold é construída
- **THEN** a soma de `obitos_pos_neonatal`, `obitos_neonatal_precoce` e `nascidos_vivos` no fato é igual à soma das respectivas faixas/anos na Silver

### Requirement: Grupo de prestador de água
Cada município SHALL ter exatamente um grupo em `dim_tipo_prestador_agua`: "Companhia estadual (COSANPA)" (único prestador, sociedade de economia mista), "Serviço municipal" (único prestador, município ou autarquia), "Empresa privada" (único prestador, empresa privada), "Mais de um prestador" ou "Sem informação no SINISA 2023".

#### Scenario: Município sem SINISA
- **WHEN** um município não tem prestador de água na Silver
- **THEN** seu grupo é "Sem informação no SINISA 2023"

#### Scenario: Município com dois prestadores
- **WHEN** um município tem dois prestadores de água na Silver
- **THEN** seu grupo é "Mais de um prestador"

#### Scenario: Sociedade de economia mista que não é a COSANPA
- **WHEN** um prestador com natureza "Sociedade de economia mista" tem sigla diferente de `COSANPA`
- **THEN** a camada gold falha com erro que nomeia o prestador

#### Scenario: Contagem por grupo
- **WHEN** a Gold é construída sobre a Silver real
- **THEN** o relatório traz o número de municípios por grupo, a soma é 144, "Sem informação no SINISA 2023" tem 28 e "Mais de um prestador" tem 1

#### Scenario: Natureza jurídica não mapeada
- **WHEN** um prestador único tem natureza jurídica fora do mapeamento configurado
- **THEN** a camada gold falha com erro que nomeia o município e a natureza

### Requirement: Nada sem uso
Toda coluna das tabelas da Gold SHALL ser usada num gráfico ou tabela de resultado do notebook `notebooks/03_gold.ipynb` e SHALL constar em `lauda/08_resultados_gold.md` num mapa coluna → hipótese → gráfico/tabela do notebook.

#### Scenario: Colunas rastreáveis
- **WHEN** as colunas do esquema `gold` são listadas no catálogo
- **THEN** cada coluna tem uma linha no mapa coluna → hipótese → gráfico/tabela de `lauda/08_resultados_gold.md`, e o gráfico/tabela citado existe no notebook e usa a coluna

#### Scenario: Dicionário com fonte única
- **WHEN** as descrições das colunas da Gold são lidas do catálogo do PostgreSQL (`col_description`)
- **THEN** toda coluna tem comentário não vazio, igual à descrição do dicionário da Gold em `lauda/04_modelagem_dados.md`

### Requirement: Validações e relatório da Gold
Ao final, a camada gold SHALL validar contagem de linhas, conservação de totais, domínios dos percentuais e quartis, ausência de FK órfã, que toda sociedade de economia mista é a COSANPA e que a soma de municípios por grupo de prestador é 144, gravar `data/reports/gold_qualidade.json` e falhar se alguma validação falhar.

#### Scenario: Relatório da Gold
- **WHEN** a camada gold termina
- **THEN** o relatório lista cada validação com status e detalhe numérico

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
