# 03 — Arquitetura

**Objetivo do documento:** mostrar o caminho dos dados, das fontes oficiais até o notebook e o dashboard da Gold, e a
responsabilidade de cada camada e de cada componente do pipeline.

## Fluxo de dados

```mermaid
flowchart LR
    subgraph Fontes["Fontes oficiais"]
        F1["IBGE — API de Localidades<br/>municípios do PA"]
        F5["IBGE — API de Malhas v3<br/>malha municipal do PA (só mapas)"]
        F2["IBGE — SIDRA 6803 / 6805<br/>Censo 2022: água e esgoto"]
        F3["IBGE — SIDRA 2654 / 2612<br/>Registro Civil 2021–2023: óbitos e nascidos vivos"]
        F4["Ministério das Cidades — SINISA 2023<br/>zip com indicadores de água"]
    end

    B["Bronze<br/>data/bronze/&lt;fonte&gt;/<br/>arquivos brutos + manifest.json"]
    S["Silver<br/>PostgreSQL — schema silver<br/>tabelas limpas em 3FN"]
    G["Gold<br/>PostgreSQL — schema gold<br/>tabelas analíticas por município"]
    N["notebooks/03_gold.ipynb<br/>leitura da Gold por hipótese"]
    D["Dashboard Streamlit<br/>src/dashboard/ — make dashboard<br/>somente leitura da Gold"]

    F1 --> B
    F5 --> B
    F2 --> B
    F3 --> B
    F4 --> B
    B --> S
    S --> G
    G --> N
    G --> D
```

O banco é um banco PostgreSQL (`saneamento_para` por padrão) com os schemas `silver` e `gold`. A conexão vem da seção
`database` do `config.yaml`, sobreposta pelas variáveis `PGHOST`, `PGPORT`, `PGDATABASE` e `PGUSER`; a senha só por
`PGPASSWORD` (arquivo `.env`, fora do git, lido pelo `Makefile`) ou `~/.pgpass` (decisão 76). `make db` cria o banco, e
a camada silver também o cria se faltar. Até a change `migracao-postgresql` era um arquivo DuckDB
(`data/warehouse.duckdb`; decisão 75).

## Camadas

| Camada | Responsabilidade | Onde fica | Reexecução |
|---|---|---|---|
| **Bronze** | Guardar cada arquivo **byte a byte** como veio da fonte, com manifesto (URL, data/hora de coleta em UTC, sha256, tamanho, formato). | `data/bronze/` (versionado no git, exceto `*.part`) | Não duplica: arquivo já coletado é pulado; `--refresh` força a recoleta. |
| **Silver** | Limpar, tipar e modelar em 3FN: toda tabela com PRIMARY KEY, todo relacionamento com FOREIGN KEY declarada, índices nas FKs, código IBGE `VARCHAR(7)`, percentuais/taxas `DECIMAL`, contagens `INTEGER`. | PostgreSQL, schema `silver` | Reconstrução completa e determinística a cada execução. |
| **Gold** | Só as tabelas usadas no notebook e mapeadas a uma hipótese em `08_resultados_gold.md`, no grão município. | PostgreSQL, schema `gold` | Reconstrução completa e determinística a cada execução. |
| **Notebook** | Ler a Gold e mostrar, por hipótese, o que ela permite ver e qual análise viria em seguida. | `notebooks/03_gold.ipynb` | Executado a partir da Gold (`make notebooks`, depois de `01_bronze` e `02_silver`). |
| **Dashboard** | Apresentar a Gold de forma interativa para a apresentação oral (seções Introdução, Dados e ligações, H1, H2, H3 e Municípios, com apresentador), só descritivo, com a mesma conta do notebook. | `src/dashboard/` | `make dashboard`, depois de `make run`; lê o esquema `gold` em modo somente leitura e nunca escreve. |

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
  de cada um dos 11 arquivos da Bronze. Um clone do repositório traz a Bronze e a referência, então qualquer pessoa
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
| `src/bronze/checks.py` | Checagens estruturais `sidra_json`, `json`, `geojson` (`FeatureCollection` com `features` não vazia) e `zip` (membro esperado em NFC), sem alterar bytes nem extrair o zip. |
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
| `src/silver/readers/` | Leitores: `sidra.py` (JSON do SIDRA: cabeçalho, símbolos, tipos), `localidades.py` (municípios), `malha.py` (GeoJSON da malha só com `json`: teto de bytes antes de ler, `NaN`/`Infinity` rejeitados, tipo e coordenadas validados, geometria em JSON canônico), `sinisa.py` (membro do zip em memória + aba da planilha com `openpyxl` somente leitura). |
| `src/silver/codes.py` | Código do município → texto de 7 dígitos; normalização de textos (NFC, espaços). |
| `src/silver/transform.py` | Regras por fonte: folhas do Censo, componentes dos óbitos, nascidos, prestadores múltiplos, chave natural do prestador, indicador do SINISA. |
| `src/silver/build.py` | Monta, a partir da Bronze, todas as linhas da Silver e as referências de validação (sem tocar no banco). |
| `src/silver/schema.sql` | DDL das 13 tabelas (PK, FK, NOT NULL, CHECK, índices nas FKs), inclusive `municipio_geometria` (1:1 com `municipio`). |
| `src/silver/load.py` | Executa o DDL e insere as tabelas em ordem de dependência; ids substitutos por `ROW_NUMBER()` sobre a chave natural. |
| `src/silver/quality.py` | Validações declaradas (12 bloqueantes, 4 alertas; a 12.ª, `geometria_uma_por_municipio`, confere uma geometria por município) e relatório `data/reports/silver_qualidade.json`. |
| `src/utils/db.py` | Conexão ao PostgreSQL (psycopg 3) a partir de `config.database` (somente leitura com `default_transaction_read_only` e `lock_timeout`), criação do banco (`make db`), remoção dos esquemas (`make clean`), consultas que sempre consomem o resultado, `fetch_frame` (DataFrame) e tabelas temporárias a partir de DataFrames (`COPY`); usado pela Silver, pela Gold, pelo dashboard e pelos notebooks. |
| `src/utils/quality.py` | Primitivas comuns das validações da Silver e da Gold: `CheckResult`, severidades (`bloqueante`, `alerta`), status (`ok`, `falhou`), `blocking_failures` e gravação atômica do relatório. |
| `notebooks/02_silver.ipynb` | Vitrine da Silver: DER, execução da camada, catálogo de chaves, contagem e amostra de cada tabela, relatório de qualidade e evidência de cada hipótese operacional (decisões 15–33 e, da malha, 54–58). |

### Gold (change `agregacao-gold`)

| Componente | Responsabilidade |
|---|---|
| `src/gold/__init__.py` | `run(config, options)`: confere a Silver e as regras de entrada, recria e carrega o esquema `gold` e valida numa única transação; grava o relatório e faz `ROLLBACK` se uma validação falhar. |
| `src/gold/schema.sql` | DDL das 3 tabelas (PK, FK, NOT NULL, CHECK, índices nas FKs) e `COMMENT ON` de toda tabela e coluna (fonte única do dicionário da Gold). |
| `src/gold/load.py` | Conferência da Silver (tabelas, componentes, domicílios > 0, natureza mapeada) e `INSERT … SELECT` das dimensões e do fato: percentuais, quartis (`NTILE`), soma do triênio, taxas e grupo de prestador. |
| `src/gold/quality.py` | 8 validações bloqueantes (linhas, conservação de totais, domínios, quartis, taxas, FK órfã, sigla exigida, soma dos grupos) e o conteúdo do relatório `data/reports/gold_qualidade.json`. |
| `src/gold/fingerprint.py` | Impressão digital da Gold (sha256 por tabela e global sobre uma serialização canônica), gravada em `data/reports/gold_fingerprint.json` ao fim da camada; linha de comando `--gravar-referencia` (grava `lauda/reproducao.json`) e `--reproduzir` (`make reproduce`). |
| `notebooks/03_gold.ipynb` | Vitrine da Gold: tabelas, dicionário (lido de `pg_attribute`/`col_description`), mapa hipótese → colunas, figuras e tabelas descritivas por hipótese (com o contraste neonatal precoce e o n por grupo), mapa coroplético (figura 6, H1/H2), análise seguinte e limitações. Só lê o esquema `gold` (somente leitura) e o relatório da camada. |

### Dashboard (changes `dashboard-streamlit` e `dashboard-apresentacao`)

| Componente | Responsabilidade |
|---|---|
| `src/dashboard/data.py` | Funções puras sobre a Gold: `load_gold` (conexão `read_only=True`, lê as 3 tabelas para DataFrames e fecha), KPIs, taxas agregadas por quartil e por grupo (Σ óbitos ÷ Σ NV × 1.000, arredondadas no fim), filtros que não recalculam quartis nem grupos, ranking com desempate por código, ficha, FeatureCollection do mapa (e `orientacao_d3` para o Plotly), extração da "Análise seguinte" de `08_resultados_gold.md`, hashes da impressão digital e formatação pt-BR. Desde `dashboard-apresentacao`: `escala_cores` (escala nomeada ou lista de cores), `criterio_quartis` e `criterio_prestador` (critério descritivo com taxas exatas, estados `atendido`/`nao_atendido`/`indisponivel`), `como_medimos`, `desfecho`, `campos_codigo` e `cobertura_fontes` (lidos do config e da Gold), `arquivos_bronze` (leitor próprio do manifesto), `diagrama_ligacao` (DOT fonte → Silver → Gold), `carregar_conteudo` (validação de `conteudo.yaml`) e `marcadores` (números dos textos, calculados da Gold sem filtro). |
| `src/dashboard/app.py` | A tela (Streamlit + Plotly), sem cálculo próprio: barra de navegação, barra de filtros no topo, seções em `st.tabs` na ordem de `dashboard.secoes` com cabeçalho e apresentador; Introdução (contexto, pergunta, hipóteses, KPIs, mapa panorama + ranking, limitações), Dados e ligações (fontes, arquivos da Bronze, chave, diagrama), H1/H2/H3 em cinco cartões (hipótese, como medimos, onde, o que os dados mostram, leitura com o critério), Municípios (ficha, tabela com CSV) e rodapé com os hashes. Mapas em `st.cache_data`. `main(config_path)` aceita outro `config.yaml` (testes). |
| `src/dashboard/estilo.py` | CSS do próprio projeto inspirado no Bootstrap 5 (navbar escura, pílulas sobre `st.tabs`, cartões, badges, alertas, `lead`), sem `<link>`, `@import`, `<script>` nem endereço externo; esconde cabeçalho, rodapé e barra lateral padrão do Streamlit. |
| `src/dashboard/conteudo.yaml` | Textos longos em pt-BR (contexto, recorte, hipóteses em cinco blocos, critério, fontes, regras de ligação) e o mapeamento `ligacoes` fonte → Silver → Gold; números só como marcadores `{nome}` de um conjunto fechado. Só o dashboard lê este arquivo; `load_config` apenas resolve o caminho. |
| `src/dashboard/static/world_110m.json` | Topologia-base vazia que o Plotly busca para a projeção `geo`, servida pelo próprio Streamlit (`server.enableStaticServing`), para o navegador não ir à CDN do Plotly (decisão 62). |
| `.streamlit/config.toml` | Sem telemetria, só `localhost`, headless, arquivos estáticos do app e tema claro com as cores do Bootstrap (`#0d6efd`, `#f8f9fa`, `#212529`). |
| `config.yaml` (`dashboard`) | Textos curtos (título, pergunta, aviso, hipóteses, limitações), `secoes` (id, rótulo e apresentador), caminho de `conteudo`, `cores` (desfecho rosa `#D63384`, contraste, água, fora do filtro `#D3D3D3`, grupos de prestador sem rosa), métricas do mapa e suas escalas (nome ou lista de cores; sem tons de cinza; recorte `escala_inicio` só nas nomeadas), filtro de NV, tamanho do ranking, endereço da topologia local e caminho de `08_resultados_gold.md`. |

Arquivos lidos pelo dashboard (lista fechada; todos só para leitura, nenhum gravado):

| Arquivo | Para quê |
|---|---|
| Banco PostgreSQL (esquema `gold`; não é arquivo) | Todos os números, mapas e tabelas (sessão `read_only=True`). |
| `config.yaml` | Parâmetros, seções, cores, fontes e regras da Silver usadas em "Como medimos". |
| `src/dashboard/conteudo.yaml` | Textos longos e mapeamento das ligações (`yaml.safe_load`). |
| `data/bronze/manifest.json` (`paths.bronze`) | Lista dos arquivos brutos na seção Dados e ligações (`json.loads`). |
| `lauda/08_resultados_gold.md` | Parágrafos "Análise seguinte (Hn)". |
| `lauda/reproducao.json` e `data/reports/gold_fingerprint.json` | Hash global de referência e atual, no rodapé. |

```mermaid
flowchart LR
    W["PostgreSQL<br/>schema gold"] -- "read_only, fecha após ler" --> L["data.load_gold"]
    L --> C["st.cache_data<br/>(chave: OIDs das tabelas da Gold)"]
    C --> A["app.py<br/>Introdução · Dados e ligações · H1 · H2 · H3 · Municípios"]
    Y["config.yaml<br/>dashboard.secoes · cores"] --> A
    K["src/dashboard/conteudo.yaml"] -- "carregar_conteudo + marcadores" --> A
    M["data/bronze/manifest.json"] -- "arquivos_bronze" --> A
    R["lauda/08_resultados_gold.md"] -- "Análise seguinte (Hn)" --> A
    H["lauda/reproducao.json<br/>data/reports/gold_fingerprint.json"] -- "hashes" --> A
    E["estilo.py (CSS local)"] --> A
    T["src/dashboard/static/<br/>world_110m.json"] -- "app/static/" --> P["Plotly e Graphviz no navegador"]
    A --> P
```
