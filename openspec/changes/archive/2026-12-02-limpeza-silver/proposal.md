# Proposal

## Why

Os arquivos da Bronze não servem para análise do jeito que chegam. O SIDRA mistura totais, subtotais e categorias-folha
na mesma resposta e usa símbolos no lugar de números (`-` = zero). O SINISA traz cabeçalho em várias linhas, indicadores
como texto ("Não Calc.- …") e vários prestadores na mesma célula, separados por `;`. Cada fonte nomeia os municípios do
seu jeito. A Silver torna esses dados confiáveis, tipados, normalizados (3FN), com o código IBGE harmonizado como chave
comum e com integridade referencial imposta pelo banco. Assim a Gold só precisa agregar.

## What Changes

- Esquema `silver` no DuckDB, recriado do zero a cada execução (idempotente), com DDL explícito: PK em toda tabela, FK
  declarada em todo relacionamento, `NOT NULL`/`CHECK` e índices nas FKs.
- Entidades e fatos normalizados:
  - `municipio` (referência, 144 municípios do PA);
  - `forma_abastecimento_agua` + `censo_domicilio_agua` (Censo 2022, só categorias-folha);
  - `tipo_esgotamento` + `censo_domicilio_esgoto` (Censo 2022, só categorias-folha);
  - `faixa_idade_obito` + `obito_infantil` (Registro Civil, 2021–2023, componentes neonatal precoce, neonatal tardio e pós-neonatal);
  - `nascido_vivo` (Registro Civil, 2021–2023);
  - `natureza_juridica` + `prestador_agua` + `municipio_prestador_agua` (SINISA 2023, prestadores múltiplos separados);
  - `sinisa_atendimento_agua` (um indicador de cobertura do SINISA, usado só para validar a medida do Censo entre fontes).
- Regras de limpeza explícitas e configuráveis: símbolos do SIDRA, textos "Não Calc." do SINISA, códigos IBGE com 7 dígitos, filtro UF = PA.
- Validações de qualidade ao final da camada (bloqueantes e de alerta) gravadas num relatório.
- Notebook `notebooks/02_silver.ipynb` (vitrine da camada: tabelas, amostras, qualidade e evidência das decisões).
- Documentação: `lauda/04_modelagem_dados.md` (DER mermaid e dicionário da Silver), seção Silver de `lauda/05_transformacoes.md` e as hipóteses operacionais da Silver em `lauda/09_registro_decisoes.md`, com o resultado verificado de cada uma.

## Capabilities

### New Capabilities
- `modelo-silver`: modelo relacional normalizado e validado dos dados limpos das três fontes, ligado pelo código IBGE do município.

### Modified Capabilities
<!-- nenhuma -->

## Impact

- Novos módulos em `src/silver/` (DDL, leitores por fonte, carga, validações).
- `config.yaml` ganha a seção `silver` (categorias-folha, classificação "precário"/"rede principal", faixas etárias, mapeamento de símbolos, filtro de UF) e o caminho comum de relatórios `paths.reports` (`data/reports`, também limpo por `make clean`).
- Lê apenas `data/bronze/` (sem rede). Escreve `data/warehouse.duckdb` (schema `silver`) e `data/reports/silver_qualidade.json`.
