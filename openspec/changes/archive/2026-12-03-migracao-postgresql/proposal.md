# Proposal

## Why

O projeto guardava Silver e Gold num arquivo DuckDB (`data/warehouse.duckdb`). Nos computadores da faculdade, onde o
projeto vai ser executado e apresentado, o banco instalado é o **PostgreSQL**. A migração tem de ser real (DDL,
transações, restrições, consultas, notebooks, dashboard e testes), sem perder funcionalidade nem mudar nenhum número da
Gold, e sem deixar credenciais no código.

## What Changes

- **Dependências:** sai `duckdb==2.0.1`; entra `psycopg[binary]==3.3.9` (driver PostgreSQL com libpq embutida, sem
  compilar nada na máquina).
- **Configuração centralizada:** seção `database` no `config.yaml` (host, porta, banco, usuário, `connect_timeout`,
  banco de manutenção), sobreposta por `PGHOST`/`PGPORT`/`PGDATABASE`/`PGUSER`; senha só por `PGPASSWORD` (`.env`
  local, fora do git, lido pelo `Makefile`) ou `~/.pgpass`. `.env.example` versionado; `paths.warehouse` removido.
- **Preparação do banco:** `make db` (`python -m src.utils.db`) cria o banco (UTF8, ordenação `C`); a camada silver
  também cria se faltar. `make clean` apaga os esquemas `silver` e `gold` (o banco fica).
- **SQL e catálogo:** parâmetros `%s`/`%(nome)s`; `CHECK` de `cod_municipio` com `~`; `GROUP BY ALL`/`ORDER BY ALL`,
  `list_contains`, `MEDIAN`, `duckdb_*()` trocados pelos equivalentes do PostgreSQL; cálculos da Gold em NUMERIC exato;
  `COLLATE "C"` nas ordenações que geram ids. DDL e carga de cada camada numa única transação (DDL transacional).
- **Impressão digital:** tipos lidos do catálogo e traduzidos para os nomes canônicos de antes; o hash global da Gold
  continua `f9bc7e65…b014f`; `lauda/reproducao.json` registra `postgresql_versao` fora do hash.
- **Dashboard e notebooks:** sessões somente leitura (`default_transaction_read_only`, `lock_timeout`); cache do
  dashboard pela assinatura (OIDs) das tabelas da Gold.
- **Testes:** um banco temporário por teste (`saneamento_teste_*`), criado e apagado automaticamente; sem servidor, a
  sessão para com mensagem clara. Testes de integração usam o banco do projeto.
- **Documentação:** README, `lauda/` (03, 04, 05, 06, 07, 08, 09 decisões 75–81, README), CLAUDE.md, RETOMAR.md, agentes
  e specs principais sem referências ao DuckDB como banco atual (registros históricos e auditorias ficam como estão).

## Capabilities

### New Capabilities
- `banco-de-dados`: conexão, credenciais e preparação do banco PostgreSQL.

### Modified Capabilities
- `camada-gold`, `modelo-silver`, `reprodutibilidade`, `dashboard`, `execucao-pipeline`: só a menção ao catálogo e ao
  arquivo do DuckDB nos cenários (ajuste textual aplicado direto nas specs principais; requisitos e números iguais).

## Impact

- Código: `src/config.py`, `src/utils/db.py`, `src/silver/*`, `src/gold/*`, `src/dashboard/*`, notebooks 02 e 03,
  `Makefile`, `config.yaml`, `pyproject.toml`, `requirements.txt`, `.gitignore`, `.env.example`.
- Processo: decisão do usuário de implementar direto, sem revisão de spec nem auditoria (decisão 81).
