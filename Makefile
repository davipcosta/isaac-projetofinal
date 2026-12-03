# Comandos do projeto. WAREHOUSE, LOGS_DIR, BENCH_DIR e REPORTS_DIR espelham config.yaml
# (paths.warehouse, paths.logs, paths.benchmarks, paths.reports); um teste confere os quatro.
VENV       := .venv
PYTHON     := $(VENV)/bin/python
STREAMLIT  := $(VENV)/bin/streamlit
WAREHOUSE  := data/warehouse.duckdb
LOGS_DIR   := data/logs
BENCH_DIR  := data/benchmarks
REPORTS_DIR := data/reports

.PHONY: setup run notebooks all reproduce dashboard test test-all clean

## Cria o ambiente virtual com Python 3.12 e instala as dependências fixadas
setup:
	uv venv --python 3.12 --allow-existing $(VENV)
	uv pip sync --python $(PYTHON) requirements.txt

## Executa o pipeline completo (Bronze -> Silver -> Gold)
run:
	$(PYTHON) -m src.pipeline

## Executa os notebooks de camada (notebooks.camadas do config.yaml) e os salva com as saídas.
## O kernel é o próprio Python do .venv (nenhum kernelspec global é usado nem registrado).
notebooks:
	$(PYTHON) -m src.utils.notebooks

## Pipeline completo e, em seguida, os notebooks de camada (= make run + make notebooks, nesta ordem)
all:
	$(MAKE) run
	$(MAKE) notebooks

## Reprodução do zero: confere a Bronze contra a referência versionada (reproducao.referencia do config.yaml,
## lauda/reproducao.json), apaga o banco e os relatórios (preserva data/bronze/, data/benchmarks/ e data/logs/),
## reconstrói Silver e Gold e compara a impressão digital da Gold com a referência. Código 0 só se o hash for idêntico.
reproduce:
	$(PYTHON) -m src.gold.fingerprint --reproduzir

## Dashboard Streamlit sobre a Gold (src/dashboard/app.py): só leitura do esquema gold de paths.warehouse, só em
## localhost e sem telemetria (.streamlit/config.toml). Requer `make run` antes. Ctrl+C encerra.
dashboard:
	$(STREAMLIT) run src/dashboard/app.py

## Testes unitários (sem os marcados como integration)
test:
	$(PYTHON) -m pytest -m "not integration"

## Todos os testes, inclusive os de integração
test-all:
	$(PYTHON) -m pytest

## Remove o banco DuckDB, os logs, os benchmarks e os relatórios. Nunca remove data/bronze/.
clean:
	rm -f $(WAREHOUSE) $(WAREHOUSE).wal
	rm -rf $(LOGS_DIR) $(BENCH_DIR) $(REPORTS_DIR)
