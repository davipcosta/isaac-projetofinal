# banco-de-dados Specification

## Purpose

Guardar Silver e Gold num banco PostgreSQL configurável sem credenciais no código, preparado por um comando
(`make db`) e testado com bancos temporários, mantendo a Gold idêntica à da referência auditada.

## Requirements

### Requirement: Banco PostgreSQL configurado sem credenciais no código
Silver e Gold SHALL ficar num banco PostgreSQL, nos esquemas `silver` e `gold`. A conexão SHALL vir da seção `database` do `config.yaml` (`host`, `port`, `dbname`, `user`, `connect_timeout`, `maintenance_dbname`), com precedência das variáveis `PGHOST`, `PGPORT`, `PGDATABASE` e `PGUSER` quando não vazias. A senha SHALL vir só de `PGPASSWORD` ou do `~/.pgpass`; nenhum arquivo versionado SHALL conter senha.

#### Scenario: Variáveis de ambiente sobrepõem o config
- **WHEN** `PGHOST`, `PGPORT`, `PGDATABASE` ou `PGUSER` estão definidas e não vazias
- **THEN** `load_config` usa esses valores no lugar dos da seção `database`; variáveis vazias são ignoradas

#### Scenario: Senha recusada no config
- **WHEN** a seção `database` tem a chave `password`
- **THEN** `load_config` levanta `ConfigError` orientando usar `PGPASSWORD` ou `~/.pgpass`

#### Scenario: Credenciais fora do git
- **WHEN** o repositório é inspecionado
- **THEN** `.env` é ignorado pelo git, `.env.example` traz `PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER` e `PGPASSWORD` vazio, e nem `config.yaml` nem `src/` contêm senha

### Requirement: Preparação do banco
`make db` SHALL criar o banco configurado se ele não existir (UTF8, ordenação `C`, a partir de `template0`) e informar a versão do servidor; a camada silver SHALL criar o banco se faltar; `make clean` SHALL apagar só os esquemas `silver` e `gold`. O `Makefile` SHALL ler um `.env` opcional e exportar as variáveis `PG*` para todos os alvos.

#### Scenario: Banco criado uma vez
- **WHEN** `make db` é executado duas vezes
- **THEN** o banco existe depois da primeira e a segunda termina sem erro, sem recriá-lo

#### Scenario: Servidor inacessível
- **WHEN** o servidor não aceita a conexão (desligado, porta ou senha erradas)
- **THEN** o comando termina com código ≠ 0 e uma mensagem que nomeia o servidor e o banco (`postgresql://usuário@host:porta/banco`), sem senha

### Requirement: Mesma Gold no PostgreSQL
A migração SHALL preservar tabelas, colunas, PKs, FKs, CHECKs, índices e valores da Silver e da Gold; a impressão digital SHALL usar os nomes canônicos de tipo (`VARCHAR`, `DECIMAL(p,s)`, `INTEGER`, `SMALLINT`), de modo que o hash global seja o da referência auditada.

#### Scenario: Reprodução idêntica após a migração
- **WHEN** `make reproduce` é executado sobre a Bronze versionada
- **THEN** ele termina com "Reprodução idêntica" e hash global `f9bc7e65fc595423d4c2767e1c237dfa950178927363c258c8009a476d3b014f`

### Requirement: Testes com banco temporário
Cada teste SHALL usar um banco temporário próprio no servidor configurado, criado sob demanda e apagado ao fim; sem servidor acessível, a sessão de testes SHALL parar com a mensagem "PostgreSQL indisponível" e a orientação do `.env`.

#### Scenario: Isolamento entre testes
- **WHEN** a suíte termina
- **THEN** não resta nenhum banco `saneamento_teste_*` do processo e o banco do projeto não foi alterado pelos testes unitários
