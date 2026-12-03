# Comandos do projeto. LOGS_DIR, BENCH_DIR e REPORTS_DIR espelham config.yaml
# (paths.logs, paths.benchmarks, paths.reports); um teste confere os três.
#
# Banco: PostgreSQL (seção `database` do config.yaml). As variáveis PGHOST, PGPORT, PGDATABASE, PGUSER e PGPASSWORD
# do arquivo .env (copie de .env.example; nunca versionado) são lidas aqui e exportadas para os comandos abaixo, e
# valem sobre a seção database. Sem .env, valem as do ambiente; para trocar uma só numa execução: make run PGPORT=5433.
-include .env
# Exporta só as definidas e não vazias (uma PG* vazia no ambiente faria o libpq usar o socket local e o usuário do SO).
PG_VARS := PGHOST PGPORT PGDATABASE PGUSER PGPASSWORD
$(foreach v,$(PG_VARS),$(if $(value $(v)),$(eval export $(v)),$(eval unexport $(v))))

VENV       := .venv
PYTHON     := $(VENV)/bin/python
STREAMLIT  := $(VENV)/bin/streamlit
LOGS_DIR   := data/logs
BENCH_DIR  := data/benchmarks
REPORTS_DIR := data/reports

.PHONY: setup db run notebooks all reproduce dashboard test test-all clean

## Cria o ambiente virtual com Python 3.12 e instala as dependências fixadas
setup:
	uv venv --python 3.12 --allow-existing $(VENV)
	uv pip sync --python $(PYTHON) requirements.txt

## Confere a conexão com o PostgreSQL e cria o banco do projeto (database.dbname) se ele ainda não existir.
## Opcional: a camada silver também cria o banco na primeira execução.
db:
	$(PYTHON) -m src.utils.db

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
## lauda/reproducao.json), apaga os esquemas silver e gold do banco e os relatórios (preserva data/bronze/, data/benchmarks/ e data/logs/),
## reconstrói Silver e Gold e compara a impressão digital da Gold com a referência. Código 0 só se o hash for idêntico.
reproduce:
	$(PYTHON) -m src.gold.fingerprint --reproduzir

## Dashboard Streamlit sobre a Gold (src/dashboard/app.py): só leitura do esquema gold do PostgreSQL, só em
## localhost e sem telemetria (.streamlit/config.toml). Requer `make run` antes. Ctrl+C encerra.
dashboard:
	$(STREAMLIT) run src/dashboard/app.py

## Testes unitários (sem os marcados como integration). Os testes que usam banco criam e apagam bancos temporários
## (saneamento_teste_*) no servidor do .env; o usuário precisa da permissão CREATEDB.
test:
	$(PYTHON) -m pytest -m "not integration"

## Todos os testes, inclusive os de integração
test-all:
	$(PYTHON) -m pytest

## Apaga os esquemas silver e gold do banco (mantém o banco) e remove os logs, os benchmarks e os relatórios.
## Nunca remove data/bronze/.
clean:
	$(PYTHON) -m src.utils.db --limpar
	rm -rf $(LOGS_DIR) $(BENCH_DIR) $(REPORTS_DIR)
