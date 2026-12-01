# Spec Delta

## RENAMED Requirements

- FROM: `### Requirement: Dados fora do versionamento`
- TO: `### Requirement: Dados gerados em data/ com a Bronze versionada`

## MODIFIED Requirements

### Requirement: Dados gerados em data/ com a Bronze versionada
Os dados gerados (brutos, banco, logs e benchmarks) SHALL ficar no diretório `data/`; o banco, os logs e os benchmarks SHALL estar ignorados pelo `.gitignore`; a Bronze (`data/bronze/`: arquivos brutos e `manifest.json`) SHALL ser versionada, exceto os arquivos temporários `*.part`, para preservar no repositório os bytes exatos coletados (as fontes podem revisar as séries e mudar o conteúdo publicado).

#### Scenario: data/ ignorado
- **WHEN** o `.gitignore` é inspecionado
- **THEN** ele ignora o conteúdo de `data/` (`data/*`), reinclui `data/bronze/` e ignora `data/bronze/**/*.part`

#### Scenario: Bronze versionada sem arquivos temporários
- **WHEN** o git avalia `data/bronze/manifest.json`, um arquivo bruto em `data/bronze/<fonte>/`, um `<arquivo>.part` em `data/bronze/<fonte>/`, `data/warehouse.duckdb`, `data/logs/pipeline.log` e `data/benchmarks/bronze_download.json`
- **THEN** só o manifesto e o arquivo bruto não são ignorados; o `.part`, o banco, o log e o benchmark são ignorados
