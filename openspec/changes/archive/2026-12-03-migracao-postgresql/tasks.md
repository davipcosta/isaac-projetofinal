# Tasks

## 1. Dependências e configuração

- [x] 1.1 Trocar `duckdb` por `psycopg[binary]` em `pyproject.toml` e regenerar `requirements.txt` (`uv pip compile`); `make setup` instala.
- [x] 1.2 Seção `database` no `config.yaml`, `DatabaseConfig` e precedência das variáveis `PG*` em `src/config.py`; recusar `password`; remover `paths.warehouse`.
- [x] 1.3 `.env.example`, `.env` no `.gitignore`, `Makefile` com `-include .env`, `export` das `PG*`, alvo `db` e `clean` por `--limpar`.

## 2. Código

- [x] 2.1 `src/utils/db.py` sobre psycopg 3: `connect` (somente leitura com `lock_timeout`), `ensure_database`, `drop_project_schemas`, consultas, `fetch_frame`, tabelas temporárias por `COPY`, CLI.
- [x] 2.2 Silver: DDL (`CHECK ~`), carga, validações e `COLLATE "C"` nos ids; banco criado se faltar.
- [x] 2.3 Gold: DDL, carga em NUMERIC, validações (`percentile_cont`), relatório com o rótulo do banco.
- [x] 2.4 Impressão digital: catálogo do PostgreSQL, tipos canônicos, `postgresql_versao`, `reset_outputs` apagando os esquemas.
- [x] 2.5 Dashboard (`load_gold`, `assinatura_gold`) e notebooks 02/03 (catálogo e dicionário do PostgreSQL).

## 3. Testes e verificação

- [x] 3.1 `tests/db_support.py` e fixture de banco temporário por teste; mensagem "PostgreSQL indisponível".
- [x] 3.2 Adaptar todos os testes unitários e de integração (placeholders, catálogo, mensagens de erro, cópias de banco por `TEMPLATE`).
- [x] 3.3 Equivalência com o DuckDB (16 tabelas linha a linha), `make reproduce` idêntico, `make test` e `make test-all` verdes.

## 4. Documentação

- [x] 4.1 README, `lauda/` (03–08, README), decisões 75–81 em `lauda/09`, CLAUDE.md, RETOMAR.md, agentes, specs principais.
- [x] 4.2 Regravar `lauda/reproducao.json` (hash inalterado; `postgresql_versao`).
