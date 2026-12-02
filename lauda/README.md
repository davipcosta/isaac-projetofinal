# Saneamento e mortalidade pós-neonatal no Pará

Projeto final de Ciência de Dados — pesquisa orientada a dados paraenses.
**Equipe:** Davi Pimentel Costa · Rafael da Cruz Diniz · Ramon Silva de Souza · Thiago Gomes Beltrão Pamplona
**Tema designado:** 3 — Saúde e saneamento

## Visão geral

Pipeline de dados reprodutível (Bronze → Silver → Gold) que reúne fontes oficiais do IBGE (Censo 2022 e Estatísticas
do Registro Civil) e do Ministério das Cidades (SINISA 2023) para os 144 municípios do Pará. O projeto vai da pergunta
até a camada **Gold**: a Gold entrega as tabelas prontas para a análise de cada hipótese e documenta qual análise viria
em seguida; testes estatísticos e modelos ficam fora do escopo.

## Pergunta

> Nos 144 municípios do Pará, municípios com menor acesso domiciliar à rede geral de água e maior proporção de
> esgotamento sanitário precário (Censo 2022) apresentam maior taxa de mortalidade pós-neonatal (óbitos de 28 a 364
> dias por 1.000 nascidos vivos, triênio 2021–2023)?

Recorte, variáveis e hipóteses H1–H3: [`01_objetivo_e_recorte.md`](01_objetivo_e_recorte.md) (fonte da verdade).

## Como instalar

Requisitos: `make` e Python 3.12. Todas as dependências têm versão exata em `requirements.txt`.

### Com `uv` (recomendado)

Instale o `uv` (<https://docs.astral.sh/uv/getting-started/installation/>), por exemplo:

```bash
curl -LsSf https://astral.sh/uv/install.sh | sh
```

Na raiz do projeto:

```bash
make setup
```

O alvo cria `.venv/` com Python 3.12 (o `uv` baixa o 3.12 se ele não estiver instalado) e instala exatamente as versões
de `requirements.txt` (`uv pip sync`).

### Sem `uv`

Com um Python 3.12 já instalado:

```bash
python3.12 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Como rodar

| Comando | O que faz |
|---|---|
| `make run` | Executa o pipeline completo, Bronze → Silver → Gold (equivale a `.venv/bin/python -m src.pipeline`). |
| `.venv/bin/python -m src.pipeline --camadas silver gold` | Executa só as camadas pedidas, sempre na ordem canônica. |
| `.venv/bin/python -m src.pipeline --refresh` | Força a recoleta dos arquivos brutos na Bronze. |
| `.venv/bin/python -m src.pipeline --config outro.yaml` | Usa outro arquivo de configuração. |
| `make notebooks` | Executa os notebooks de camada (`notebooks.camadas` do `config.yaml`: `notebooks/01_bronze.ipynb`, `notebooks/02_silver.ipynb` e `notebooks/03_gold.ipynb`, nesta ordem; o da Gold lê o banco gerado por `make run`) e os salva com as saídas. |
| `.venv/bin/python -m src.bronze.benchmark` | Mede a coleta da Bronze com 1 worker × N workers (rede real, ~60 requisições, ~135 MB) e grava `data/benchmarks/bronze_download.json`. |
| `make test` | Testes unitários (exclui os marcados como `integration`). |
| `make test-all` | Todos os testes, inclusive os de integração. |
| `make clean` | Remove o banco DuckDB, `data/logs/`, `data/benchmarks/` e `data/reports/`; **nunca** apaga `data/bronze/`. |

O processo termina com código 0 em sucesso e diferente de zero em configuração inválida, camada inexistente ou falha
de qualquer camada (as camadas seguintes não rodam). O log vai para o console e para `data/logs/pipeline.log`.

Todos os parâmetros (caminhos, HTTP, paralelismo, fontes, notebooks, regras da Silver e da Gold) ficam em
`config.yaml`, na raiz; nada é fixo no código. A Bronze coletada em 2026-12-01 (19:04 UTC; 10 arquivos, 22.464.291
bytes ≈ 21,4 MiB) já vem no repositório, com o manifesto: num clone novo, `make run` só confere o sha256 e não baixa
nada. Sem ela (ou com `--refresh`), a Bronze baixa os ~21 MiB do IBGE e do gov.br.

## Estrutura do projeto

```
config.yaml           configuração única do pipeline
Makefile              setup, run, notebooks, test, test-all, clean
pyproject.toml        dependências diretas e configuração do pytest
requirements.txt      dependências com versão exata (gerado por uv pip compile)
src/
  pipeline.py         orquestrador (python -m src.pipeline)
  config.py           carregamento e validação do config.yaml
  bronze/             coleta dos arquivos brutos + manifesto
  silver/             limpeza e modelagem em 3FN (DuckDB, schema silver)
  gold/               tabelas analíticas (DuckDB, schema gold)
  utils/              logging, HTTP com retry, escrita atômica, executor de notebooks
tests/                testes (pytest)
notebooks/            notebooks de camada: 01_bronze.ipynb, 02_silver.ipynb, 03_gold.ipynb
data/                 dados gerados
  bronze/             arquivos brutos, byte a byte, e manifest.json — versionados no git (exceto *.part)
  logs/               pipeline.log — fora do versionamento
  benchmarks/         bronze_download.json (benchmark da coleta) — fora do versionamento
  reports/            silver_qualidade.json e gold_qualidade.json (validações da Silver e da Gold) — fora do versionamento
  warehouse.duckdb    banco com os schemas silver e gold — fora do versionamento
lauda/                documentação da pesquisa (este diretório)
openspec/             especificações e changes (OpenSpec)
```

## Mapa dos documentos

| Documento | Conteúdo |
|---|---|
| [`01_objetivo_e_recorte.md`](01_objetivo_e_recorte.md) | Tema, pergunta, recorte, variáveis, hipóteses H1–H3 e limitação central. |
| [`02_datasets.md`](02_datasets.md) | Fontes de dados: órgão, link, data de acesso, licença, período, granularidade, volume e limitações. |
| [`03_arquitetura.md`](03_arquitetura.md) | Fluxo Bronze → Silver → Gold → notebook (`notebooks/03_gold.ipynb`) e responsabilidade de cada camada. |
| [`04_modelagem_dados.md`](04_modelagem_dados.md) | Modelo da Silver (3FN) e da Gold: tabelas, chaves, restrições e índices. |
| [`05_transformacoes.md`](05_transformacoes.md) | O que cada camada faz (e não faz) com os dados. |
| [`06_paralelismo.md`](06_paralelismo.md) | Onde há paralelismo, como foi feito e o ganho medido. |
| [`07_testes.md`](07_testes.md) | Estratégia de testes e o que cada grupo de testes garante. |
| [`08_resultados_gold.md`](08_resultados_gold.md) | Tabelas da Gold mapeadas às hipóteses e a análise que viria em seguida. |
| [`09_registro_decisoes.md`](09_registro_decisoes.md) | Registro de decisões: hipótese de cada ação de limpeza/junção/agregação e o que verificamos. |
| [`auditoria/`](auditoria/) | Pareceres do reviewer por change (`AUDITORIA_<change>.md`). |
