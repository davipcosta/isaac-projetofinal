# Spec Delta

## MODIFIED Requirements

### Requirement: Execução completa com notebooks
O alvo `make all` SHALL executar o pipeline e, em seguida, os notebooks de camada `01_bronze`, `02_silver` e `03_gold`, em ordem.

#### Scenario: make all a partir do estado limpo
- **WHEN** o usuário roda `make clean` e depois `make all`, com a Bronze presente
- **THEN** o pipeline e os três notebooks executam sem erro e o comando termina com código 0

#### Scenario: Clone novo reproduz a referência
- **WHEN** o repositório é clonado num diretório temporário e lá se rodam `make setup`, `make all` e `make reproduce`
- **THEN** a Bronze é pulada (11 pulados, 0 requisições às fontes) e o hash global é igual ao de `lauda/reproducao.json`

### Requirement: Integridade e idempotência do pipeline completo
Após `make run`, nenhuma FK declarada (lida de `duckdb_constraints()`) SHALL ter valor órfão e nenhuma PK SHALL ter duplicata, e uma segunda execução de silver e gold num warehouse temporário SHALL produzir as mesmas contagens por tabela e o mesmo hash global.

#### Scenario: Integridade genérica
- **WHEN** todas as FKs e PKs dos esquemas `silver` e `gold` são verificadas a partir do catálogo
- **THEN** não há órfãos nem duplicatas, e o catálogo lista 13 PKs e 13 FKs na Silver e as PKs e FKs da Gold fixadas na spec `camada-gold` (nenhum dos esquemas passa com zero restrições)

#### Scenario: Segunda execução de silver e gold
- **WHEN** silver e gold são executadas duas vezes seguidas com `paths.warehouse`, `paths.reports` e `paths.logs` em diretório temporário, sobre a mesma Bronze
- **THEN** as contagens de todas as tabelas e o hash global da Gold são iguais nas duas execuções, e `git status --porcelain data/bronze` continua vazio
