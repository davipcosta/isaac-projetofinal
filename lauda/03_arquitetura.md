# 03 — Arquitetura

**Objetivo do documento:** mostrar o caminho dos dados, das fontes oficiais até o notebook da Gold, e a
responsabilidade de cada camada e de cada componente do pipeline.

## Fluxo de dados

```mermaid
flowchart LR
    subgraph Fontes["Fontes oficiais"]
        F1["IBGE — API de Localidades<br/>municípios do PA"]
        F2["IBGE — SIDRA 6803 / 6805<br/>Censo 2022: água e esgoto"]
        F3["IBGE — SIDRA 2654 / 2612<br/>Registro Civil 2021–2023: óbitos e nascidos vivos"]
        F4["Ministério das Cidades — SINISA 2023<br/>zip com indicadores de água"]
    end

    B["Bronze<br/>data/bronze/&lt;fonte&gt;/<br/>arquivos brutos + manifest.json"]
    S["Silver<br/>DuckDB — schema silver<br/>tabelas limpas em 3FN"]
    G["Gold<br/>DuckDB — schema gold<br/>tabelas analíticas por município"]
    N["notebooks/03_gold.ipynb<br/>leitura da Gold por hipótese"]

    F1 --> B
    F2 --> B
    F3 --> B
    F4 --> B
    B --> S
    S --> G
    G --> N
```

O banco é um único arquivo DuckDB (`data/warehouse.duckdb`, caminho em `config.yaml`) com os schemas `silver` e `gold`.

## Camadas

| Camada | Responsabilidade | Onde fica | Reexecução |
|---|---|---|---|
| **Bronze** | Guardar cada arquivo **byte a byte** como veio da fonte, com manifesto (URL, data/hora de coleta em UTC, sha256, tamanho, formato). | `data/bronze/` (versionado no git, exceto `*.part`) | Não duplica: arquivo já coletado é pulado; `--refresh` força a recoleta. |
| **Silver** | Limpar, tipar e modelar em 3FN: toda tabela com PRIMARY KEY, todo relacionamento com FOREIGN KEY declarada, índices nas FKs, código IBGE `VARCHAR(7)`, percentuais/taxas `DECIMAL`, contagens `INTEGER`. | DuckDB, schema `silver` | Reconstrução completa e determinística a cada execução. |
| **Gold** | Só as tabelas usadas no notebook e mapeadas a uma hipótese em `08_resultados_gold.md`, no grão município. | DuckDB, schema `gold` | Reconstrução completa e determinística a cada execução. |
| **Notebook** | Ler a Gold e mostrar, por hipótese, o que ela permite ver e qual análise viria em seguida. | `notebooks/03_gold.ipynb` | Executado a partir da Gold (`make notebooks`, depois de `01_bronze` e `02_silver`). |

## Orquestração

- Comando único: `make run` (= `python -m src.pipeline`), que executa as camadas sempre na ordem canônica
  Bronze → Silver → Gold. `--camadas` escolhe um subconjunto (mantida a ordem canônica); `--refresh` é repassado às
  camadas em `RunOptions` (usado pela Bronze); `--config` aponta outro arquivo de configuração.
- Cada camada é um pacote `src/<camada>/` com o ponto de entrada `run(config, options)`; as changes seguintes
  acrescentam etapas dentro das camadas sem mexer no orquestrador.
- Configuração única em `config.yaml`, carregada e validada por `src/config.py` antes de qualquer camada (chave
  obrigatória ausente → erro que nomeia a chave e código de saída ≠ 0).
- Uma exceção em qualquer camada interrompe as seguintes, é registrada no log com o nome da camada e o processo termina
  com código ≠ 0.
- Logging (`src/utils/logging_setup.py`) no console e em `data/logs/pipeline.log`, no formato
  `data/hora | nível | módulo | mensagem`, com linha de início e de fim (com tempo decorrido) de cada camada.
- `make all` = `make run` + `make notebooks` (os três notebooks de camada, em ordem).

## Reprodução (change `testes-e-auditoria-final`)

```mermaid
flowchart LR
    R["lauda/reproducao.json<br/>(versionado)"]
    B["data/bronze/<br/>(versionada)"]
    C{"sha256 da Bronze<br/>= referência?"}
    X["apaga banco, relatórios<br/>e impressão digital"]
    P["python -m src.pipeline<br/>--camadas silver gold"]
    H{"hash global<br/>= referência?"}
    B --> C
    R --> C
    C -- não --> F1["código ≠ 0: a fonte mudou<br/>(nada é apagado)"]
    C -- sim --> X --> P --> H
    R --> H
    H -- sim --> OK["código 0"]
    H -- não --> F2["código ≠ 0: lista as<br/>tabelas divergentes"]
```

- Ao fim de cada execução bem-sucedida da Gold, `src/gold/fingerprint.py` grava a impressão digital do conteúdo do
  esquema `gold` em `paths.reports/reproducao.impressao_digital` (`data/reports/gold_fingerprint.json`).
- A referência `reproducao.referencia` (`lauda/reproducao.json`) é versionada: hash global, hashes por tabela e sha256
  de cada um dos 10 arquivos da Bronze. Um clone do repositório traz a Bronze e a referência, então qualquer pessoa
  confere a Gold sem depender de `data/reports/` (não versionado).
- `make reproduce` (`python -m src.gold.fingerprint --reproduzir`) segue o fluxo acima. Se a reconstrução falhar, termina
  com código ≠ 0 sem declarar hash idêntico. `data/bronze/`, `data/benchmarks/` e `data/logs/` são preservados (o log
  só ganha linhas). `make clean` continua apagando banco, logs, benchmarks e relatórios, nunca a Bronze.

## Componentes por camada

### Bronze (change `ingestao-bronze`)

| Componente | Responsabilidade |
|---|---|
| `src/bronze/__init__.py` | `run(config, options)`: planeja, coleta e termina com erro listando os arquivos que falharam. |
| `src/bronze/plan.py` | `plan_downloads(config)`: expande `sources` (e cada `{ano}`) em `DownloadTask` imutáveis, ordenadas por (fonte, arquivo). |
| `src/bronze/collect.py` | Coleta paralela (`ThreadPoolExecutor`), limpeza de `.part` residuais, pulo de arquivos íntegros, gravação atômica, montagem do manifesto na thread principal, log por arquivo e resumo. O pacote `src.bronze` não reexporta a função `collect` (o nome `src.bronze.collect` é o submódulo). |
| `src/bronze/checks.py` | Checagens estruturais `sidra_json`, `json` e `zip` (membro esperado em NFC), sem alterar bytes nem extrair o zip. |
| `src/bronze/manifest.py` | Leitura tolerante (entrada malformada ou chave repetida é descartada e o arquivo é recoletado) e gravação atômica e ordenada de `data/bronze/manifest.json`. |
| `src/bronze/preview.py` | Volume e prévia de cada arquivo bruto, só para exibição no notebook. |
| `src/bronze/benchmark.py` | `python -m src.bronze.benchmark`: mede 1 worker × N workers e grava `data/benchmarks/bronze_download.json`. |
| `src/utils/http.py` | GET com retry/backoff exponencial (`Retry-After` no 429), uma sessão `requests` por thread. |
| `src/utils/files.py` | sha256 de bytes/arquivo e escrita atômica (`.part` + `os.replace`). |
| `src/utils/notebooks.py` | `make notebooks`: executa `notebooks.camadas` com `nbclient` (kernel do próprio Python do `.venv`, cwd na raiz) e salva com as saídas; para no primeiro erro. |
| `notebooks/01_bronze.ipynb` | Vitrine da Bronze: fontes × hipóteses, execução da camada, manifesto, volume/prévia de cada arquivo, benchmark. |

### Silver (change `limpeza-silver`)

| Componente | Responsabilidade |
|---|---|
| `src/silver/__init__.py` | `run(config, options)`: confere a Bronze, lê e limpa em memória, recria e carrega o esquema `silver` e valida numa única transação; grava o relatório e faz `ROLLBACK` se uma validação bloqueante falhar. |
| `src/silver/bronze_input.py` | Confere cada arquivo do plano da Bronze (existência + sha256 do manifesto) antes de qualquer leitura. |
| `src/silver/readers/` | Leitores: `sidra.py` (JSON do SIDRA: cabeçalho, símbolos, tipos), `localidades.py` (municípios), `sinisa.py` (membro do zip em memória + aba da planilha com `openpyxl` somente leitura). |
| `src/silver/codes.py` | Código do município → texto de 7 dígitos; normalização de textos (NFC, espaços). |
| `src/silver/transform.py` | Regras por fonte: folhas do Censo, componentes dos óbitos, nascidos, prestadores múltiplos, chave natural do prestador, indicador do SINISA. |
| `src/silver/build.py` | Monta, a partir da Bronze, todas as linhas da Silver e as referências de validação (sem tocar no banco). |
| `src/silver/schema.sql` | DDL das 12 tabelas (PK, FK, NOT NULL, CHECK, índices nas FKs). |
| `src/silver/load.py` | Executa o DDL e insere as tabelas em ordem de dependência; ids substitutos por `ROW_NUMBER()` sobre a chave natural. |
| `src/silver/quality.py` | Validações declaradas (11 bloqueantes, 4 alertas) e relatório `data/reports/silver_qualidade.json`. |
| `src/utils/db.py` | Comandos e consultas ao DuckDB que sempre consomem o resultado (exigência do DuckDB 2.x); usado pela Silver, pela Gold e pelos notebooks. |
| `src/utils/quality.py` | Primitivas comuns das validações da Silver e da Gold: `CheckResult`, severidades (`bloqueante`, `alerta`), status (`ok`, `falhou`), `blocking_failures` e gravação atômica do relatório. |
| `notebooks/02_silver.ipynb` | Vitrine da Silver: DER, execução da camada, catálogo de chaves, contagem e amostra de cada tabela, relatório de qualidade e evidência de cada hipótese operacional (decisões 15–33). |

### Gold (change `agregacao-gold`)

| Componente | Responsabilidade |
|---|---|
| `src/gold/__init__.py` | `run(config, options)`: confere a Silver e as regras de entrada, recria e carrega o esquema `gold` e valida numa única transação; grava o relatório e faz `ROLLBACK` se uma validação falhar. |
| `src/gold/schema.sql` | DDL das 3 tabelas (PK, FK, NOT NULL, CHECK, índices nas FKs) e `COMMENT ON` de toda tabela e coluna (fonte única do dicionário da Gold). |
| `src/gold/load.py` | Conferência da Silver (tabelas, componentes, domicílios > 0, natureza mapeada) e `INSERT … SELECT` das dimensões e do fato: percentuais, quartis (`NTILE`), soma do triênio, taxas e grupo de prestador. |
| `src/gold/quality.py` | 8 validações bloqueantes (linhas, conservação de totais, domínios, quartis, taxas, FK órfã, sigla exigida, soma dos grupos) e o conteúdo do relatório `data/reports/gold_qualidade.json`. |
| `src/gold/fingerprint.py` | Impressão digital da Gold (sha256 por tabela e global sobre uma serialização canônica), gravada em `data/reports/gold_fingerprint.json` ao fim da camada; linha de comando `--gravar-referencia` (grava `lauda/reproducao.json`) e `--reproduzir` (`make reproduce`). |
| `notebooks/03_gold.ipynb` | Vitrine da Gold: tabelas, dicionário (lido de `duckdb_columns()`), mapa hipótese → colunas, figuras e tabelas descritivas por hipótese (com o contraste neonatal precoce e o n por grupo), análise seguinte e limitações. Só lê o esquema `gold` (somente leitura) e o relatório da camada. |
