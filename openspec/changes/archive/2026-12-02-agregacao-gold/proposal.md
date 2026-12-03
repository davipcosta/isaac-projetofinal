# Proposal

## Why

O enunciado termina na Gold: tabelas analíticas que integram as fontes, com dicionário de dados e a indicação de qual
tabela atende a cada hipótese, documentadas num notebook com apresentação dos resultados. A Silver está normalizada
para garantir integridade, e não para análise. A Gold entrega, no grão município, exatamente as variáveis de H1–H3,
e nada além delas.

## What Changes

- Esquema `gold` no DuckDB (star schema mínimo), recriado a cada execução a partir da Silver:
  - `dim_municipio`: os 144 municípios (código e nome), usada para rotular os resultados;
  - `dim_tipo_prestador_agua`: os 5 grupos de prestador de água usados em H3;
  - `fato_saneamento_mortalidade`: 1 linha por município, com as exposições do Censo (% sem rede geral como forma
    principal, % esgoto precário e seus quartis), as contagens do triênio 2021–2023 (nascidos vivos, óbitos neonatais
    precoces e pós-neonatais), as taxas por 1.000 nascidos vivos e o grupo de prestador.
- Validações da Gold (contagens, conservação de totais em relação à Silver, domínios).
- Notebook `notebooks/03_gold.ipynb`, executável por `make notebooks`. Ele apresenta as tabelas, o dicionário, o mapa
  hipótese → tabela/colunas, gráficos descritivos por hipótese e a análise que viria em seguida para cada uma, sem
  executar testes estatísticos (fora do escopo do enunciado).
- `lauda/08_resultados_gold.md` (para cada tabela: pergunta que responde, onde é usada, colunas), dicionário da Gold em
  `lauda/04_modelagem_dados.md`, seção Gold de `lauda/05_transformacoes.md` e hipóteses operacionais da Gold em
  `lauda/09_registro_decisoes.md`.

## Capabilities

### New Capabilities
- `camada-gold`: tabelas analíticas no grão município que respondem às hipóteses H1–H3 e a sua apresentação no notebook.

### Modified Capabilities
<!-- nenhuma -->

## Impact

- Novos módulos em `src/gold/` (DDL, carga, validações) e `notebooks/03_gold.ipynb`.
- `config.yaml` ganha a seção `gold` (regras de agrupamento de prestador, multiplicador das taxas, número de quantis).
- `notebooks/03_gold.ipynb` entra na lista de notebooks de camada executada por `make notebooks` (criado na `ingestao-bronze`).
- Lê só o esquema `silver`; escreve o esquema `gold` e `data/reports/gold_qualidade.json`.
