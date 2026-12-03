# Spec Delta

## ADDED Requirements

### Requirement: Geometria municipal validada
A Silver SHALL gravar em `silver.municipio_geometria` exatamente uma geometria por município de `silver.municipio`, lida da malha municipal da Bronze só com a biblioteca padrão, reserializada de forma canônica, do tipo `Polygon` ou `MultiPolygon` e com todas as coordenadas finitas dentro da caixa do Pará configurada, sem ler arquivo acima do teto `silver.geometria.max_bytes`; qualquer violação SHALL falhar a camada com relatório e rollback.

#### Scenario: Uma geometria por município
- **WHEN** a Silver é construída sobre a Bronze versionada
- **THEN** `silver.municipio_geometria` tem 144 linhas, com os mesmos códigos de `silver.municipio`

#### Scenario: Município sem geometria ou código a mais
- **WHEN** a malha não tem a feature de um município de `silver.municipio`, ou tem um código fora dele, ou repete um código
- **THEN** a camada falha nomeando os códigos, grava o relatório de qualidade e mantém o esquema anterior

#### Scenario: Geometria inválida
- **WHEN** uma feature tem tipo diferente de `Polygon`/`MultiPolygon`, uma coordenada fora da caixa do Pará ou um valor `NaN`/`Infinity`
- **THEN** a camada falha nomeando o município

#### Scenario: Malha acima do teto
- **WHEN** o arquivo da malha passa do teto configurado em `silver.geometria.max_bytes`
- **THEN** a camada falha nomeando o arquivo, sem decodificar o JSON

#### Scenario: Serialização canônica
- **WHEN** a Silver é construída duas vezes sobre a mesma Bronze
- **THEN** `geometria_geojson` é idêntica byte a byte nas duas execuções e é um JSON válido cujo `type` é `Polygon` ou `MultiPolygon`

## MODIFIED Requirements

### Requirement: Integridade declarada no banco
Toda tabela da Silver SHALL ter PRIMARY KEY, todo relacionamento SHALL ter FOREIGN KEY declarada no DDL e toda coluna de FK SHALL ter índice.

#### Scenario: Catálogo de restrições
- **WHEN** o catálogo do DuckDB (`duckdb_constraints()` e `duckdb_indexes()`) é consultado para o esquema `silver`
- **THEN** existem 13 tabelas, com 13 PKs e 13 FKs: as 12 da tabela "Esquema silver" do design da change `limpeza-silver` e `municipio_geometria` como no design da change `dashboard-streamlit`, e cada coluna de FK tem um índice explícito

#### Scenario: FK órfã rejeitada
- **WHEN** se tenta inserir em `silver.obito_infantil` uma linha com o código `1599999` (válido no CHECK, mas inexistente em `silver.municipio`)
- **THEN** o banco rejeita a inserção

#### Scenario: PK duplicada rejeitada
- **WHEN** se tenta inserir em `silver.nascido_vivo` uma segunda linha com o mesmo município e ano
- **THEN** o banco rejeita a inserção
