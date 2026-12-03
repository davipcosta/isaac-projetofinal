# Proposal

## Why

O enunciado aceita "Notebook ou App ou Streamlit ou Dashboard" com dados da camada Gold para apresentar os resultados.
O notebook `03_gold` cumpre o mínimo, mas é estático e linear. A equipe quer um dashboard interativo em Streamlit para
explorar a Gold por hipótese e por município, com um mapa coroplético do Pará, que é a forma mais direta de mostrar
onde o saneamento falta e onde a mortalidade pós-neonatal registrada é maior.

O mapa exige a geometria dos 144 municípios, que nenhuma fonte atual traz. A malha municipal do IBGE (API de malhas,
mesmo órgão das demais fontes do IBGE) entra como nova fonte e percorre o pipeline como as outras.

## What Changes

- **Nova fonte na Bronze:** `ibge_malha_municipal`, a malha municipal do Pará em GeoJSON (API de malhas v3 do IBGE,
  qualidade intermediária, ~0,75 MB), declarada em `config.yaml` e coletada com o manifesto como as demais. A Bronze
  passa a ter 11 arquivos. Novo formato `geojson` com checagem estrutural na chegada.
- **Silver:** nova tabela `silver.municipio_geometria` (1 linha por município, geometria GeoJSON validada), com PK e FK
  para `silver.municipio`. A Silver passa a ter 13 tabelas, 13 PKs e 13 FKs.
- **Gold:** nova coluna `geometria_geojson` em `gold.dim_municipio`, usada pelo mapa do notebook `03_gold` e do
  dashboard. O star schema continua com 3 tabelas; a impressão digital e `lauda/reproducao.json` são regenerados.
- **Dashboard Streamlit** (`src/dashboard/`, `make dashboard`): lê só o esquema `gold`, em modo somente leitura, e
  apresenta KPIs do Pará, filtros, mapa coroplético com métrica selecionável, uma aba por hipótese (H1–H3) com taxas
  agregadas e o contraste neonatal precoce, dispersão exposição × taxa, ranking, ficha do município, tabela
  filtrável com download e as limitações. É descritivo: nenhum teste estatístico, modelo ou linha de tendência.
- **Notebook `03_gold`:** ganha o mapa coroplético (a nova coluna precisa ser usada no notebook, pela regra "Nada sem uso").
- Documentação: `lauda/02` (nova fonte), `03` (componente dashboard), `04` (dicionário), `05`, `08` (mapa e dashboard),
  `09` (hipóteses operacionais), `07` (testes), `lauda/README.md`, `README.md` e a tabela de fontes do `CLAUDE.md`.

## Capabilities

### New Capabilities
- `dashboard`: aplicação Streamlit de leitura da Gold para explorar os resultados por hipótese e por município.

### Modified Capabilities
- `ingestao-bronze`: o conjunto completo de fontes passa de 10 para 11 arquivos.
- `modelo-silver`: o catálogo passa a ter 13 tabelas, com a geometria municipal.
- `camada-gold`: `dim_municipio` ganha a coluna de geometria; o notebook ganha o mapa.
- `reprodutibilidade`: o clone novo pula 11 arquivos; o catálogo da Silver tem 13 PKs e 13 FKs.

## Impact

- Dependências novas com versão fixa: `streamlit` e `plotly` (o mapa usa o GeoJSON direto, sem `geopandas`).
- `config.yaml`: nova fonte em `sources`, regras da geometria na seção `silver` e nova seção `dashboard`.
- `Makefile`: alvo `dashboard`.
- A Gold muda de conteúdo (nova coluna): `lauda/reproducao.json` é regenerado e o hash de referência muda.
- Nenhuma mudança nas exposições, contagens, taxas, quartis ou grupos da Gold, nem nas hipóteses.
