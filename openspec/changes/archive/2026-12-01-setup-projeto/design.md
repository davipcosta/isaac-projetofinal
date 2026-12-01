# Design

## Context

Projeto novo (só existem `lauda/`, `CLAUDE.md`, `.claude/agents/` e `openspec/`). Máquina de desenvolvimento com Python
3.14 do sistema e `uv` disponível; várias bibliotecas de dados ainda não publicam wheels estáveis para 3.14. Ver
`proposal.md` para a motivação.

## Goals / Non-Goals

**Goals:**
- Esqueleto em que as changes seguintes só acrescentam etapas, sem mexer na orquestração.
- Reexecução do zero em outra máquina com `make setup && make run`.

**Non-Goals:**
- Baixar, limpar ou modelar dados (changes `ingestao-bronze`, `limpeza-silver`, `agregacao-gold`).
- CI, container ou agendamento.

## Decisions

1. **Python 3.12 via `uv`** (`.python-version` = 3.12; `uv venv --python 3.12 .venv`). *Alternativa:* Python 3.14 do sistema, descartada por risco de wheels ausentes (duckdb, pandas). `uv` baixa o 3.12 sozinho se faltar.
2. **Dependências fixas em `requirements.txt`** geradas com `uv pip compile pyproject.toml --extra dev --python-version 3.12 -o requirements.txt` (pinagem transitiva com `==`), instaladas com `uv pip sync`. `pyproject.toml` lista as dependências diretas. *Alternativa:* poetry, descartada para manter uma única ferramenta.
3. **`config.yaml` + `src/config.py`** com `dataclasses` congeladas (`Config`, `PathsConfig`, `HttpConfig`, `SourceConfig`) e validação explícita de chaves obrigatórias (erro `ConfigError` com o nome da chave). Caminhos relativos resolvidos contra a raiz do projeto (diretório do `config.yaml`). Nesta change, a seção `sources` pode estar vazia; as changes seguintes acrescentam suas fontes. *Alternativa:* `.env`, descartado: a configuração é estruturada (listas de anos, categorias) e não há segredos.
   A config tem também a seção `logging` (`level`, `filename`), para que nível e nome do arquivo de log não fiquem no
   código, e o carregador valida tipos e intervalos: inteiros não booleanos, números finitos e > 0, nível de log válido.
   YAML malformado, arquivo ilegível ou fora de UTF-8 também resultam em `ConfigError`.
4. **Orquestrador `src/pipeline.py`**: `argparse` com `--camadas {bronze,silver,gold}` (padrão: todas) e `--config`; cada camada expõe `run(config, options) -> None`, com `options = RunOptions(refresh: bool)` vindo da flag `--refresh` (definida já aqui para que as changes seguintes não mexam no orquestrador) em `src/<camada>/__init__.py`; a ordem canônica é imposta pelo orquestrador. Tempo de cada camada medido com `time.perf_counter` e logado. Exceção → log `exception` + `sys.exit(1)`.
5. **Logging** configurado uma vez em `src/utils/logging_setup.py` (formato `%(asctime)s | %(levelname)s | %(name)s | %(message)s`, handler de console e `FileHandler` em `data/logs/pipeline.log`). Módulos usam `logging.getLogger(__name__)`.
6. **Banco**: DuckDB em `data/warehouse.duckdb` (apenas o caminho é configurado aqui). Escolhido por aplicar PRIMARY KEY/FOREIGN KEY de verdade, rodar sem servidor e ser reprodutível em um arquivo. *Alternativas:* SQLite (FK desligada por padrão, tipagem fraca), PostgreSQL (exige servidor e credenciais).
7. **Makefile** com `setup`, `run`, `test` (pytest sem testes de integração), `test-all`, `clean` (remove o banco DuckDB, `data/logs/` e `data/benchmarks/`; nunca o Bronze). Marker `integration` registrado no `pyproject.toml`; `make test` exclui esses testes, `make test-all` inclui.

## Risks / Trade-offs

- [`uv` ausente na máquina do avaliador] → README documenta a instalação do `uv` e a alternativa `python3.12 -m venv .venv && pip install -r requirements.txt`.
- [Pinagem transitiva desatualiza com o tempo] → é o objetivo (reprodutibilidade); atualização é uma change explícita.
