# Tasks

## 1. Ambiente e estrutura

- [x] 1.1 Criar `.python-version` (3.12), `.gitignore` (inclui `data/`, `.venv/`, `__pycache__/`, `.pytest_cache/`, `.ipynb_checkpoints/`) e os diretórios `src/{bronze,silver,gold,utils}`, `tests/`, `notebooks/` com `__init__.py` onde for pacote; verificar com `find src tests -name __init__.py`.
- [x] 1.2 Criar `pyproject.toml` (dependências diretas: duckdb, pandas, openpyxl, requests, pyyaml, matplotlib, nbformat, nbclient, ipykernel; dev: pytest, pytest-cov) registrar o marker `integration` em `[tool.pytest.ini_options]` e gerar `requirements.txt` com `uv pip compile pyproject.toml --extra dev --python-version 3.12 -o requirements.txt` (inclui pytest/pytest-cov; todas as linhas com `==`); verificar com `grep -vE '^\s*(#|$)' requirements.txt | grep -v '=='` vazio e `grep -E '^pytest==' requirements.txt` não vazio.
- [x] 1.3 Criar `Makefile` com `setup` (`uv venv --python 3.12 .venv` + `uv pip sync requirements.txt`), `run`, `test` (pytest `-m "not integration"`), `test-all` (todos), `clean` (remove o banco DuckDB, `data/logs/` e `data/benchmarks/`; nunca `data/bronze/`); verificar que `make setup` termina com sucesso, `.venv/bin/python --version` mostra 3.12 e `make test` termina com código 0.

## 2. Configuração e logging

- [x] 2.1 Criar `config.yaml` (projeto, caminhos `data/`, `data/bronze`, `data/logs`, `data/warehouse.duckdb`, logging: level, filename; http: timeout, max_workers, max_retries, backoff_base; `sources: {}`) e `src/config.py` com dataclasses congeladas, resolução de caminhos, validação de tipos/intervalos (números finitos) e `ConfigError` para chave ausente, valor inválido, YAML malformado ou arquivo fora de UTF-8; verificar com testes de configuração válida e de chave ausente.
- [x] 2.2 Criar `src/utils/logging_setup.py` (console + arquivo, formato com data/hora, nível, módulo); verificar com teste que o arquivo de log recebe as linhas esperadas.

## 3. Orquestração

- [x] 3.1 Criar `src/bronze/__init__.py`, `src/silver/__init__.py`, `src/gold/__init__.py` com `run(config, options) -> None` (`options` = dataclass `RunOptions(refresh: bool)`) que apenas registram no log que a camada ainda não tem etapas; verificar importando os três módulos.
- [x] 3.2 Criar `src/pipeline.py` (`python -m src.pipeline [--camadas ...] [--config ...] [--refresh]`), com ordem canônica, tempo por camada no log, interrupção em erro e código de saída ≠ 0; `--refresh` é repassado às camadas em `RunOptions` (só a Bronze o usará, na change `ingestao-bronze`); verificar com testes dos cenários "Execução completa", "Execução parcial", "Camada inválida", "Erro na camada silver", "Chave obrigatória ausente" (via pipeline: saída ≠ 0 antes de qualquer camada) e "Log em arquivo" (início e fim de cada camada, com tempo), rodando `make run`, e conferindo que `grep -rn 'print(' src/` e `grep -rnE 'https?://|"data/' src/` voltam vazios.

## 4. Documentação

- [x] 4.1 Criar `lauda/README.md` (visão geral, pergunta, como instalar com/sem `uv`, como rodar, estrutura do projeto, mapa dos documentos) `lauda/auditoria/.gitkeep`, e os esqueletos `lauda/02_datasets.md`, `lauda/03_arquitetura.md`, `lauda/04_modelagem_dados.md`, `lauda/05_transformacoes.md`, `lauda/06_paralelismo.md`, `lauda/07_testes.md`, `lauda/08_resultados_gold.md` e `lauda/09_registro_decisoes.md` com título, objetivo do documento e seções a preencher pelas changes seguintes (sem conteúdo inventado); `09_registro_decisoes.md` já com a tabela no formato do enunciado (Nº, Camada, Ação considerada, Hipótese da ação, Como verificamos, Resultado, Decisão tomada, Alternativa descartada); `03_arquitetura.md` já com o diagrama mermaid do fluxo Bronze → Silver → Gold → notebook; o mapa de documentos do README inclui `01`–`09` e `auditoria/`; verificar com `ls lauda/0*.md lauda/auditoria/.gitkeep` (9 documentos + .gitkeep) e que os comandos do README rodam como escritos.

## Workflow follow-up

- Tester escreve/roda a suíte da change; reviewer audita e grava `lauda/auditoria/AUDITORIA_setup-projeto.md`.
- Archive (`openspec archive setup-projeto`) somente após ✅ do reviewer.
