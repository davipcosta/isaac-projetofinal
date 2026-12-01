# Proposal

## Why

O enunciado exige um pipeline que "alguém de fora consiga reexecutar do zero e chegar à mesma gold". Antes de coletar
qualquer dado, precisamos de uma base reprodutível: ambiente com versões fixas, configuração centralizada, um comando
único que orquestra as camadas, logging e a pasta `lauda/` onde a pesquisa é documentada. Sem isso, cada change seguinte
reinventaria caminhos, parâmetros e formas de rodar.

## What Changes

- Estrutura de diretórios `src/{bronze,silver,gold,utils}`, `tests/`, `notebooks/`, `data/` (ignorado), `lauda/`.
- `pyproject.toml` + `requirements.txt` com versões fixas (`==`) e Python 3.12 gerenciado por `uv`.
- `config.yaml` único com fontes, anos, caminhos, paralelismo e retries; carregador tipado que valida chaves obrigatórias.
- Comando único `python -m src.pipeline` (e `make run`) que executa Bronze → Silver → Gold em ordem, com opção de rodar
  só algumas camadas e código de saída ≠ 0 em falha. Nesta change cada camada é um ponto de entrada ainda sem etapas.
- Logging padronizado (console + arquivo em `data/logs/`).
- `Makefile` com `setup`, `run`, `test`, `clean`.
- Esqueleto da pasta `lauda/` (README e documentos 02–09) a ser preenchido pelas changes seguintes; `01_objetivo_e_recorte.md` já existe.

## Capabilities

### New Capabilities
- `execucao-pipeline`: como o pipeline é configurado, executado de ponta a ponta por um comando único e como registra o que fez.

### Modified Capabilities
<!-- nenhuma: projeto novo -->

## Impact

- Novos arquivos na raiz: `pyproject.toml`, `requirements.txt`, `config.yaml`, `Makefile`, `.gitignore`, `.python-version`.
- Novo pacote `src/` e diretório `tests/`.
- Dependências: duckdb, pandas, openpyxl, requests, pyyaml, matplotlib, nbformat/nbclient/ipykernel (notebook da Gold), pytest, pytest-cov.
- Nenhum dado é baixado nesta change.
