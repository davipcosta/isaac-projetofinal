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

### Banco de dados (PostgreSQL)

Silver e Gold ficam num banco PostgreSQL (versão 12 ou mais nova; testado com a 16), nos schemas `silver` e `gold`.
A conexão vem da seção `database` do `config.yaml` (padrão: `localhost:5432`, banco `saneamento_para`, usuário
`postgres`), e as variáveis `PGHOST`, `PGPORT`, `PGDATABASE` e `PGUSER` a sobrepõem. A **senha nunca fica no código nem
no `config.yaml`**: vem de `PGPASSWORD` (num `.env` local, fora do git) ou do `~/.pgpass`.

```bash
cp .env.example .env   # e preencha PGPASSWORD (e o resto, se o servidor não for o padrão)
make db                # cria o banco saneamento_para se ainda não existir e mostra a versão do servidor
```

O `Makefile` lê o `.env` e exporta as variáveis para todos os alvos. `make run` também cria o banco se faltar; o usuário
precisa da permissão `CREATEDB` (o `postgres` tem). Os testes (`make test`) criam e apagam um banco temporário por teste
(`saneamento_teste_*`) no mesmo servidor; sem servidor acessível, eles param com a mensagem "PostgreSQL indisponível".

## Passo a passo (do clone à Gold reproduzida)

```bash
git clone <url-do-repositório> isaac-projetofinal
cd isaac-projetofinal
make setup        # cria .venv/ com Python 3.12 e as versões exatas de requirements.txt
cp .env.example .env   # senha do PostgreSQL em PGPASSWORD (ver "Banco de dados")
make db           # cria o banco no PostgreSQL
make all          # pipeline Bronze → Silver → Gold e os 3 notebooks de camada, com as saídas
make reproduce    # reconstrói Silver e Gold do zero e compara com a referência versionada
make dashboard    # dashboard Streamlit da Gold em http://localhost:8501 (Ctrl+C encerra)
```

1. **O clone já traz a Bronze.** `data/bronze/` (11 arquivos brutos, byte a byte, e `manifest.json`) é versionado.
   `make all` confere o sha256 de cada arquivo contra o manifesto, **pula os 11** e não faz nenhuma requisição às fontes.
   Silver e Gold são reconstruídas do zero no banco PostgreSQL (schemas `silver` e `gold`), e os notebooks `01_bronze`, `02_silver` e
   `03_gold` são executados e salvos com as saídas.
2. **`make reproduce` prova que a Gold é a mesma.** Ele confere o sha256 de cada arquivo da Bronze contra
   `lauda/reproducao.json` (referência versionada), apaga o banco, os relatórios e a impressão digital anterior
   (preserva `data/bronze/`, `data/benchmarks/` e `data/logs/`), reconstrói Silver e Gold e compara a impressão digital
   da Gold (sha256 do conteúdo de cada tabela e global) com a referência. Termina com código 0 e a mensagem
   "Reprodução idêntica: hash global … igual ao de referência". O hash global de referência é
   `f9bc7e65fc595423d4c2767e1c237dfa950178927363c258c8009a476d3b014f` (até a change `dashboard-streamlit`, que acrescentou a geometria à Gold,
   era `1d8dd5be…622237`; decisão 64 em `09_registro_decisoes.md`).
3. **Recoleta é opcional e explícita.** `.venv/bin/python -m src.pipeline --refresh` baixa de novo os ~22 MiB do IBGE e
   do gov.br. Se uma fonte tiver sido revisada, os bytes mudam, o `git status` mostra o diff em `data/bronze/` e o
   `make reproduce` termina com código ≠ 0 dizendo **"A fonte mudou"** e nomeando os arquivos, **sem apagar nada e sem
   comparar a Gold**: a diferença viria da fonte, não do código. Para voltar à Bronze da pesquisa,
   `git checkout -- data/bronze`.
4. **Como ler as outras falhas do `reproduce`.** "Reconstrução de Silver e Gold falhou" → veja o erro da camada no log
   (`data/logs/pipeline.log`); nenhum hash é declarado. "Reprodução divergente" com a Bronze íntegra → o código ou as
   dependências mudaram o conteúdo da Gold; o log lista as tabelas cujo hash difere (versões fixadas em
   `requirements.txt`; a versão do PostgreSQL da referência está em `lauda/reproducao.json`, fora do hash).

## Como rodar

| Comando | O que faz |
|---|---|
| `make all` | `make run` e, em seguida, `make notebooks`. |
| `make reproduce` | Reprodução do zero sobre a Bronze versionada, comparada com `lauda/reproducao.json` (ver "Passo a passo"). |
| `make run` | Executa o pipeline completo, Bronze → Silver → Gold (equivale a `.venv/bin/python -m src.pipeline`). |
| `make dashboard` | Abre o dashboard Streamlit (`src/dashboard/app.py`) em `http://localhost:8501`, só em `localhost` e sem telemetria (`.streamlit/config.toml`). Lê a Gold de `make run` em modo somente leitura; sem a Gold, orienta rodar `make run`. Ctrl+C encerra. |
| `.venv/bin/python -m src.pipeline --camadas silver gold` | Executa só as camadas pedidas, sempre na ordem canônica. |
| `.venv/bin/python -m src.pipeline --refresh` | Força a recoleta dos arquivos brutos na Bronze. |
| `.venv/bin/python -m src.pipeline --config outro.yaml` | Usa outro arquivo de configuração. |
| `make notebooks` | Executa os notebooks de camada (`notebooks.camadas` do `config.yaml`: `notebooks/01_bronze.ipynb`, `notebooks/02_silver.ipynb` e `notebooks/03_gold.ipynb`, nesta ordem; o da Gold lê o banco gerado por `make run`) e os salva com as saídas. |
| `.venv/bin/python -m src.bronze.benchmark` | Mede a coleta da Bronze com 1 worker × N workers (rede real, ~60 requisições, ~135 MB) e grava `data/benchmarks/bronze_download.json`. |
| `make test` | Testes unitários (exclui os marcados como `integration`). |
| `make test-all` | Todos os testes, inclusive os de integração. |
| `make db` | Cria o banco do `config.yaml`/`.env` no PostgreSQL se ainda não existir (`.venv/bin/python -m src.utils.db`). |
| `make clean` | Apaga os schemas `silver` e `gold` do banco (`python -m src.utils.db --limpar`; o banco fica), `data/logs/`, `data/benchmarks/` e `data/reports/`; **nunca** apaga `data/bronze/`. |
| `.venv/bin/python -m src.gold.fingerprint --gravar-referencia` | Regrava `lauda/reproducao.json` a partir do banco atual (só depois de uma Gold auditada). |

O processo termina com código 0 em sucesso e diferente de zero em configuração inválida, camada inexistente ou falha
de qualquer camada (as camadas seguintes não rodam). O log vai para o console e para `data/logs/pipeline.log`.

Todos os parâmetros (caminhos, HTTP, paralelismo, fontes, notebooks, regras da Silver e da Gold, impressão digital e
referência de reprodução) ficam em `config.yaml`, na raiz; nada é fixo no código. A Bronze coletada em 2026-12-01 (19:04 UTC; 10 arquivos, 22.464.291
bytes) e a malha municipal coletada em 2026-12-03 (755.558 bytes) — 11 arquivos, 23.219.849 bytes ≈ 22,1 MiB — já vêm
no repositório, com o manifesto: num clone novo, `make run` só confere o sha256 e não baixa
nada. Sem ela (ou com `--refresh`), a Bronze baixa os ~22 MiB do IBGE e do gov.br.

## Estrutura do projeto

```
config.yaml           configuração única do pipeline
Makefile              setup, db, run, notebooks, all, reproduce, test, test-all, dashboard, clean
.env.example          variáveis PG* de conexão (copie para .env, fora do git, e preencha PGPASSWORD)
pyproject.toml        dependências diretas e configuração do pytest
requirements.txt      dependências com versão exata (gerado por uv pip compile)
src/
  pipeline.py         orquestrador (python -m src.pipeline)
  config.py           carregamento e validação do config.yaml
  bronze/             coleta dos arquivos brutos + manifesto
  silver/             limpeza e modelagem em 3FN (PostgreSQL, schema silver)
  gold/               tabelas analíticas (PostgreSQL, schema gold)
  dashboard/          dashboard Streamlit da Gold (data.py: leitura e cálculos; app.py: a tela; static/: topologia-base local do Plotly)
  utils/              logging, HTTP com retry, escrita atômica, conexão PostgreSQL (db.py), primitivas de validação, executor de notebooks
tests/                testes (pytest)
.streamlit/           config.toml do dashboard (sem telemetria, só localhost)
notebooks/            notebooks de camada: 01_bronze.ipynb, 02_silver.ipynb, 03_gold.ipynb
data/                 dados gerados
  bronze/             arquivos brutos, byte a byte, e manifest.json — versionados no git (exceto *.part)
  logs/               pipeline.log — fora do versionamento
  benchmarks/         bronze_download.json (benchmark da coleta) — fora do versionamento
  reports/            silver_qualidade.json e gold_qualidade.json (validações) e gold_fingerprint.json (impressão
                      digital da Gold) — fora do versionamento
lauda/                documentação da pesquisa (este diretório) e reproducao.json (referência de reprodução da Gold)
openspec/             especificações e changes (OpenSpec)
```

## Mapa dos documentos

| Documento | Conteúdo |
|---|---|
| [`01_objetivo_e_recorte.md`](01_objetivo_e_recorte.md) | Tema, pergunta, recorte, variáveis, hipóteses H1–H3 e limitação central. |
| [`02_datasets.md`](02_datasets.md) | Fontes de dados: órgão, link, data de acesso, licença, período, granularidade, volume e limitações. |
| [`03_arquitetura.md`](03_arquitetura.md) | Fluxo Bronze → Silver → Gold → notebook (`notebooks/03_gold.ipynb`) e dashboard (`src/dashboard/`), e responsabilidade de cada camada. |
| [`04_modelagem_dados.md`](04_modelagem_dados.md) | Modelo da Silver (3FN) e da Gold: tabelas, chaves, restrições e índices. |
| [`05_transformacoes.md`](05_transformacoes.md) | O que cada camada faz (e não faz) com os dados. |
| [`06_paralelismo.md`](06_paralelismo.md) | Onde há paralelismo, como foi feito e o ganho medido. |
| [`07_testes.md`](07_testes.md) | Estratégia de testes, o que cada grupo de testes garante e os resultados consolidados. |
| [`08_resultados_gold.md`](08_resultados_gold.md) | Tabelas da Gold mapeadas às hipóteses e a análise que viria em seguida. |
| [`09_registro_decisoes.md`](09_registro_decisoes.md) | Registro de decisões: hipótese de cada ação de limpeza/junção/agregação e o que verificamos. |
| [`10_roteiro_apresentacao.md`](10_roteiro_apresentacao.md) | Roteiro da apresentação: falas de cada apresentador, seção por seção do dashboard, e respostas para perguntas prováveis. |
| [`reproducao.json`](reproducao.json) | Referência de reprodução: hash global e por tabela da Gold e sha256 dos 11 arquivos da Bronze. |
| [`auditoria/`](auditoria/) | Pareceres do reviewer por change (`AUDITORIA_<change>.md`) e auditoria final do projeto. |
