# Comandos do projeto. WAREHOUSE, LOGS_DIR e BENCH_DIR espelham config.yaml
# (paths.warehouse, paths.logs, paths.benchmarks); um teste confere que continuam iguais.
VENV       := .venv
PYTHON     := $(VENV)/bin/python
WAREHOUSE  := data/warehouse.duckdb
LOGS_DIR   := data/logs
BENCH_DIR  := data/benchmarks

.PHONY: setup run notebooks test test-all clean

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

## Testes unitários (sem os marcados como integration)
test:
	$(PYTHON) -m pytest -m "not integration"

## Todos os testes, inclusive os de integração
test-all:
	$(PYTHON) -m pytest

## Remove o banco DuckDB, os logs e os benchmarks. Nunca remove data/bronze/.
clean:
	rm -f $(WAREHOUSE) $(WAREHOUSE).wal
	rm -rf $(LOGS_DIR) $(BENCH_DIR)
