# 06 — Paralelismo

**Objetivo do documento:** mostrar onde o pipeline usa paralelismo, por que daquele jeito, como garante resultado
correto (ordem determinística, sem duplicação, erro isolado por tarefa) e quanto ganha, com tempos medidos.

## Onde há paralelismo

Na **coleta da Bronze** (`src/bronze/collect.py`): os 11 arquivos (API de Localidades, malha municipal da API de
Malhas, SIDRA 6803 e 6805, SIDRA 2654 e 2612 para 2021, 2022 e 2023, e o zip do SINISA) são independentes entre si, então cada um vira uma tarefa submetida a um
`concurrent.futures.ThreadPoolExecutor`. O resto do pipeline (Silver e Gold no PostgreSQL) é sequencial: os volumes são
pequenos e cabem numa única transação por camada (medição e decisão da Silver em "Silver: sem
paralelismo", abaixo).

## Escolha do modelo (threads × processos)

O trabalho é **espera de rede** (I/O): enquanto uma thread espera a resposta do IBGE ou do gov.br, ela não usa CPU e o
GIL fica livre para as outras. Threads bastam e são baratas; processos (`ProcessPoolExecutor`) só ajudariam em trabalho
de CPU e trariam o custo de serializar os bytes baixados entre processos. `asyncio`/`aiohttp` também resolveria, mas
acrescentaria uma dependência e reescreveria o cliente HTTP sem ganho para 11 arquivos.

Cada thread usa a **sua própria** `requests.Session` (`SessionPool` em `src/utils/http.py`, com `threading.local`),
porque o `requests` não garante que uma sessão seja segura entre threads. Todas as sessões são fechadas ao fim.

## Workers, retry e backoff

Tudo vem de `config.yaml` (`http.*`):

| Parâmetro | Valor | Efeito |
|---|---|---|
| `max_workers` | 6 | Threads de download. 11 arquivos → duas "ondas"; mais workers não ajudariam (ver Amdahl, abaixo) e só aumentariam a carga simultânea sobre a API do IBGE. |
| `timeout` | 60 s | Timeout de conexão e de leitura de cada requisição. |
| `max_retries` | 3 | No máximo 1 + 3 = 4 tentativas por arquivo. |
| `backoff_base` / `backoff_max` | 1 s / 30 s | Espera antes da tentativa *n* + 1: `min(30, 1 × 2^(n−1))` → 1 s, 2 s, 4 s. Num HTTP 429 com `Retry-After`, espera o valor pedido (limitado a 30 s). |
| `user_agent` | genérico | Identifica o cliente sem dados pessoais. |

Repetem: erro de conexão, timeout, transferência interrompida, HTTP 429, HTTP 5xx e resposta 200 reprovada na checagem
estrutural (por exemplo, uma página HTML de erro no lugar do JSON). Não repetem: outros 4xx (404, 403…), que não se
resolvem tentando de novo. Só se usa `GET` (o gov.br responde 403 a `HEAD`). Cada nova tentativa gera uma linha de log
com o motivo e a espera.

## Garantias de ordem e de não duplicação

- **Plano determinístico:** `plan_downloads` gera as tarefas ordenadas por (fonte, arquivo); o mesmo `config.yaml` gera
  sempre o mesmo plano.
- **Threads só devolvem resultados:** cada thread baixa, confere e grava **apenas o seu arquivo** (caminhos distintos) e
  devolve um `TaskResult`. Os resultados são coletados com `as_completed` e **reordenados pela ordem do plano**.
- **Manifesto escrito por uma só thread:** só a thread principal monta o `manifest.json`, ao fim, ordenado por (fonte,
  arquivo) e gravado de forma atômica; não há duas threads escrevendo o mesmo arquivo. Uma chave repetida faz a
  gravação falhar; na leitura, uma chave repetida (manifesto ambíguo) descarta as entradas daquele arquivo, que é
  recoletado.
- **Paralelo = sequencial:** o teste `test_ingestao_bronze__paralelo_igual_ao_sequencial` roda a coleta com 1 e com 6
  workers sobre as mesmas respostas simuladas e confere os mesmos arquivos (sha256) e o mesmo manifesto, na mesma ordem,
  sem duplicatas.
- **Erro isolado por tarefa:** uma exceção numa tarefa vira um resultado "falhou" daquela tarefa; as outras continuam, são
  gravadas e entram no manifesto. A camada termina com erro que nomeia **todos** os arquivos que falharam.
- **Reexecução não duplica:** arquivo íntegro (sha256 confere com o manifesto) é pulado sem requisição; a gravação
  atômica (`.part` + `os.replace`) nunca deixa arquivo pela metade, e os `.part` residuais de uma execução anterior
  interrompida são apagados pela thread principal no início da coleta, antes de qualquer download.

## Ganho medido

Comando: `.venv/bin/python -m src.bronze.benchmark`. Ele baixa o plano completo (hoje 11 arquivos, 23.219.849 bytes; 10
arquivos e 22.464.291 bytes nas medições abaixo, feitas antes da malha municipal) num
diretório temporário descartável — a Bronze do pipeline não é tocada —, com 1 worker e com 6 workers, 3 repetições
cada, alternando sequencial e paralelo a cada repetição para que a variação da rede no tempo afete os dois igualmente.
Resultado em `data/benchmarks/bronze_download.json`.

**Medição 1:** 2026-12-01, de 17:33:27 a 17:36:17 UTC, rede doméstica. O JSON fica em `data/benchmarks/`, que não é
versionado (é apagado por `make clean`); os números abaixo foram copiados dele e conferidos pelo reviewer na auditoria
da change (`auditoria/AUDITORIA_ingestao-bronze.md`).

| Configuração | Execução 1 | Execução 2 | Execução 3 | **Mediana** |
|---|---|---|---|---|
| Sequencial (1 worker) | 47,261 s | 36,536 s | 25,148 s | **36,536 s** |
| Paralelo (6 workers) | 17,465 s | 26,380 s | 17,085 s | **17,465 s** |

Razão das medianas (`speedup` no JSON): 2,09 — **não** é o ganho das threads (ver "Leitura", item 2).

Tempo de cada arquivo (mediana das 3 execuções de cada modo, em segundos):

| Arquivo | Bytes | Sequencial | Paralelo |
|---|---|---|---|
| `censo2022_agua/censo2022_agua.json` | 1.025.022 | 0,763 | 0,595 |
| `censo2022_esgoto/censo2022_esgoto.json` | 505.138 | 0,388 | 0,633 |
| `ibge_municipios/ibge_municipios.json` | 59.973 | 0,362 | 0,331 |
| `rc_nascidos/rc_nascidos_2021.json` | 66.942 | 1,095 | 1,359 |
| `rc_nascidos/rc_nascidos_2022.json` | 66.938 | 1,490 | 1,402 |
| `rc_nascidos/rc_nascidos_2023.json` | 66.938 | 1,043 | 0,929 |
| `rc_obitos/rc_obitos_2021.json` | 272.992 | 0,960 | 1,184 |
| `rc_obitos/rc_obitos_2022.json` | 272.991 | 0,779 | 0,897 |
| `rc_obitos/rc_obitos_2023.json` | 272.992 | 1,339 | 1,216 |
| `sinisa2023/SINISA_Resultados_Ref2023.zip` | 19.854.365 | 28,238 | 16,528 |

Os 9 arquivos do IBGE têm medianas de 0,3 a 1,5 s cada (o SIDRA demora mais pela consulta do que pelo tamanho: os 67 KB de
nascidos vivos levam mais que os 1.025 KB do Censo); o zip do SINISA (88% dos bytes) levou de 13,0 a 39,4 s nas 6 execuções.

### Teto pela Lei de Amdahl

O zip é um único fluxo HTTP: nenhum número de workers o divide, e a coleta paralela nunca termina antes dele. Sendo
*Z* o tempo do zip e *S* a soma dos tempos dos outros 9 arquivos numa execução sequencial, o melhor caso paralelo é
`T_par ≈ Z` e o teto do speedup é `(Z + S) / Z`.

| Grandeza (do JSON, chave `amdahl`) | Valor |
|---|---|
| *Z* — mediana do zip nas 6 execuções (`slowest_file_median_s`) | 21,001 s |
| *S* — mediana da soma dos outros 9 arquivos nas execuções sequenciais (`other_files_sequential_median_s`) | 8,295 s |
| Fração serial `Z / (Z + S)` (`serial_fraction`) | 0,717 |
| **Teto do speedup** `(Z + S) / Z` (`theoretical_max_speedup`) | **1,39** |
| Tempo paralelo ÷ tempo do zip na mesma execução, mediana (`parallel_time_over_slowest_file`) | **1,06** |

### Ganho medido, separado da variação do zip

O zip é baixado pelo mesmo `GET` nos dois modos, mas o seu tempo variou muito entre execuções (de 13,0 a 39,4 s). Para
medir o ganho das threads sem essa variação, comparamos o tempo **fora do zip** em cada execução, `T − Z` (tempo total
menos o tempo do zip naquela execução), calculado do mesmo JSON (`runs_s` e o tempo do zip em cada execução):

| Configuração | `T − Z` por execução (s) | **Mediana de `T − Z`** |
|---|---|---|
| Sequencial (1 worker) | ≈ 7,9 / 8,30 / ≈ 12,2 | **8,30 s** |
| Paralelo (6 workers) | 0,94 / ≈ 0,9 / ≈ 1,4 | **0,94 s** |

Com o zip fixo na sua mediana *Z* = 21,0 s (tabela acima), o **ganho medido do paralelismo** é
`(Z + 8,30) / (Z + 0,94) = 29,30 / 21,94 =` **1,34×**. Os ~8,3 s que os 9 arquivos do IBGE somam em sequência caem para
menos de 1 s além do zip quando baixados em paralelo.

### Segunda medição (confirmação, outra rede)

O reviewer repetiu o benchmark na re-auditoria da change `ingestao-bronze` (2026-12-01, de 19:18:17 a 19:21:52 UTC,
sessão em nuvem, mesmo comando com `paths.*` apontando para um diretório descartável; JSON transcrito abaixo).

| Configuração | Execução 1 | Execução 2 | Execução 3 | **Mediana** |
|---|---|---|---|---|
| Sequencial (1 worker) | 41,404 s | 31,695 s | 55,849 s | **41,404 s** |
| Paralelo (6 workers) | 34,253 s | 25,491 s | 26,176 s | **26,176 s** |
| Zip na execução sequencial | 23,426 s | 23,756 s | 23,192 s | 23,426 s |
| Zip na execução paralela | 32,668 s | 23,173 s | 24,434 s | 24,434 s |
| `T − Z` sequencial | 17,98 s | 7,94 s | 32,66 s | **17,98 s** |
| `T − Z` paralelo | 1,59 s | 2,32 s | 1,74 s | **1,74 s** |

Bloco `amdahl`: *Z* (mediana do zip nas 6 execuções) = 23,591 s; *S* (mediana da soma dos outros 9 arquivos nas
sequenciais) = 17,972 s; fração serial 0,568; **teto 1,76**; tempo paralelo ÷ tempo do zip = 1,07. Razão das medianas
(`speedup`) = 1,58. Ganho medido com o zip fixo na mediana: `(23,59 + 17,98) / (23,59 + 1,74) = 41,57 / 25,33 =`
**1,64×**. Desta vez o zip foi estável (23,2–32,7 s) e os arquivos do IBGE foram mais lentos e variáveis (o SIDRA 6803
levou de 0,7 a 20,2 s), por isso o tempo fora do zip pesou mais e o teto subiu.

| Medição | Rede | Ganho medido (`T − Z`, zip fixo) | Teto de Amdahl | Ganho ÷ teto | Razão bruta das medianas |
|---|---|---|---|---|---|
| 1 (17:33 UTC) | doméstica | 1,34× | 1,39 | 96% | 2,09 |
| 2 (19:18 UTC) | nuvem | 1,64× | 1,76 | 93% | 1,58 |

**Leitura:**

0. **O ganho do paralelismo é 1,3–1,6×, conforme a rede, e fica sempre acima de 90% do teto de Amdahl da mesma
   medição.** O número exato depende de quanto o tempo dos 9 arquivos do IBGE pesa frente ao zip naquela rede; a
   conclusão (as threads escondem quase todo o tempo do IBGE atrás do zip) é a mesma nas duas medições. Os itens 1–3
   detalham a medição 1.
1. **O ganho das threads é 1,34×, perto do teto de 1,39×.** Nas execuções paralelas o tempo total ficou, na mediana, só 6% acima do
   tempo do próprio zip naquela execução (mediana 1,06): os ~8,3 s dos outros 9 arquivos ficam quase inteiramente
   escondidos atrás do download do zip. Com 72% do tempo preso num único fluxo, nenhum paralelismo passa de 1,39×
   (teto teórico com *Z* constante); o medido, 1,34×, é o número a usar como "ganho do paralelismo" nesta coleta.
2. **A razão das medianas (2,09) passa do teto, e isso não é mérito das threads.** O zip demorou mais nas execuções
   sequenciais (39,4 / 28,2 / 13,0 s) do que nas paralelas (16,5 / 25,5 / 15,7 s), embora seja exatamente o mesmo `GET`
   nos dois modos. A razão das medianas mistura, portanto, o ganho real com a variação do servidor do gov.br, cuja causa
   não identificamos. Por isso 2,09 fica registrado como **medição bruta**, não como ganho.
3. **Mais workers não ajudariam.** Com 6 workers os 9 arquivos pequenos terminam muito antes do zip; o único jeito de
   ganhar mais seria baixar o zip mais rápido (o que não depende do pipeline) ou não precisar dele. Na reexecução normal
   (`make run` com a Bronze já coletada) nada é baixado: o pulo por sha256 leva ~0,06 s para os 10 arquivos (0,024 s para os 11 em 2026-12-03, no log).

**Malha municipal (change `dashboard-streamlit`).** O 11.º arquivo é pequeno (755.558 bytes, do mesmo servidor do
IBGE): baixado sozinho em 2026-12-03 (os outros 10 pulados pelo sha256), a coleta levou 1,6 s. Ele cabe na primeira
"onda" dos 6 workers e termina muito antes do zip do SINISA, que continua definindo o tempo total; por isso o
benchmark não foi refeito e as medições acima, com 10 arquivos, continuam valendo como estimativa do ganho.

## Silver: sem paralelismo

A Silver não usa threads nem processos (decisão 30 em `09_registro_decisoes.md`). Medição em `make run` sobre a
Bronze de 2026-12-01 (log `data/logs/pipeline.log` e `duracao_s` do relatório `data/reports/silver_qualidade.json`):

| Etapa | Tempo |
|---|---|
| Conferência do sha256 dos 10 arquivos + leitura e limpeza das fontes em memória | ~0,4 s (quase todo na planilha do SINISA, ~3 MB descompactados) |
| DDL + carga das 12 tabelas (5.503 linhas) + 15 validações, numa transação | ~0,2 s |
| **Camada inteira** | **~0,6 s** (0,9 s com a importação dos módulos, no log do orquestrador) |

Com a malha municipal (change `dashboard-streamlit`, 2026-12-03): 11 arquivos conferidos e lidos (a leitura e
validação da malha em `json` leva centésimos de segundo), 13 tabelas (5.647 linhas) e 16 validações; `duracao_s` do
relatório: 0,43 s de leitura e transformação e **0,68 s** no total. A conclusão não muda. No PostgreSQL (change
`migracao-postgresql`, 2026-12-03, servidor local) os tempos ficam iguais: 0,48 s de leitura e **0,68 s** no total.

Paralelizar não compensa: as leituras do SIDRA levam centésimos de segundo e a planilha é um único arquivo (dividi-la
entre processos exigiria abri-la em cada um ou serializar as linhas, o que custa mais do que os ~0,3 s da leitura). A
transformação é vetorizada (pandas e SQL no banco, numa única transação, que conexões paralelas não poderiam dividir). `ProcessPoolExecutor`
foi avaliado e descartado por esse motivo.

## Gold: sem paralelismo

A Gold também é sequencial (decisão 45 em `09_registro_decisoes.md`): são 3 tabelas e 293 linhas geradas por
`INSERT … SELECT` sobre a Silver, mais 8 validações, numa transação. Medição em `make run` (relatório
`data/reports/gold_qualidade.json`, `duracao_s`): **~0,1 s** a camada inteira. Não há trabalho que valha dividir (medido no
DuckDB e, depois da change `migracao-postgresql`, no PostgreSQL: 0,05 s de carga e validação, 0,10 s com a impressão digital). A impressão digital da Gold (change `testes-e-auditoria-final`),
calculada depois do `COMMIT` sobre as 293 linhas, acrescenta ~0,03–0,05 s (fim da camada gold no log do orquestrador:
0,14–0,18 s).
