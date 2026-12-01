# Auditoria — change `setup-projeto`

- **Data:** 2026-12-01
- **Auditor:** reviewer (Modo 2 — auditoria completa)
- **Escopo:** `openspec/changes/setup-projeto/` (proposal, design, tasks, spec `execucao-pipeline`); raiz
  (`.python-version`, `.gitignore`, `pyproject.toml`, `requirements.txt`, `Makefile`, `config.yaml`); `src/`
  (`config.py`, `pipeline.py`, `utils/logging_setup.py`, `utils/run_options.py`, `{bronze,silver,gold}/__init__.py`);
  `tests/` (suíte do coder + ampliação em andamento do tester); `lauda/README.md`, `lauda/02`–`09`,
  `lauda/auditoria/.gitkeep`. Não há dados nesta change: a seção "Dados" verifica só que nada é baixado/gerado indevidamente.

## Veredito final

**❌ BLOQUEADO** — dois defeitos reais na validação do `config.yaml` (`.nan`/`.inf` aceitos em `http.timeout` e
`http.backoff_base`; arquivo fora de UTF-8 estoura `UnicodeDecodeError` com traceback em vez de `ConfigError`). Ambos
reproduzidos pela linha de comando e expostos por testes do tester, e por causa deles `make test` termina com código ≠ 0.
Assim o cenário "Instalação do zero" da spec (`make setup` + `make test` com código 0) não é cumprido. A correção é
pequena e fica em `src/config.py`. Fora isso, a change está bem feita e tem quatro ressalvas (⚠️) acionáveis.

## Comandos rodados (saída resumida)

| Comando | Resultado |
|---|---|
| `openspec validate setup-projeto --strict` | `Change 'setup-projeto' is valid` (exit 0) |
| `openspec status --change setup-projeto` | 4/4 artefatos completos |
| `grep -rn 'print(' src/` | vazio |
| `grep -rnE 'https?://\|"data/' src/` | vazio |
| `grep -rnE "import (requests\|urllib\|socket\|subprocess)" src/` | vazio (nenhum acesso à rede nesta change) |
| `find src tests -name __init__.py` | `src`, `src/{bronze,silver,gold,utils}`, `tests` |
| `grep -vE '^\s*(#\|$)' requirements.txt \| grep -v '=='` / `grep -E '^pytest==' requirements.txt` | vazio / `pytest==9.2.0` |
| `uv pip compile pyproject.toml --extra dev --python-version 3.12 -o <scratch>` + `diff` | **idêntico** ao `requirements.txt` versionado (pinagem reproduzível) |
| `make setup` (2×, no repositório) | exit 0 nas duas; `Checked 60 packages` → idempotente; `.venv/bin/python --version` = 3.12.16 |
| cópia limpa (sem `.venv`/`data`) → `make setup` | exit 0, cria `.venv` 3.12.16 e instala 60 pacotes |
| cópia limpa → `make test` | **exit 2: 5 failed, 107 passed** (as mesmas 5 falhas abaixo) |
| sem `uv`: `python3.12 -m venv .venv && .venv/bin/pip install -r requirements.txt` | exit 0; `import duckdb, pandas, pytest` ok (duckdb 2.0.1) |
| `make run` | exit 0; log com início/fim de bronze → silver → gold, `Pipeline concluído em 0.001 s` |
| `python -m src.pipeline --camadas xyz` | exit 2; `usage: ...` + `invalid choice: 'xyz' (choose from bronze, silver, gold)` |
| `python -m src.pipeline --camadas gold silver` | exit 0; executa `['silver', 'gold']` (ordem canônica) |
| `python -m src.pipeline --camadas` (vazio) | exit 2; `expected at least one argument` |
| `python -m src.pipeline --refresh --camadas bronze bronze` | exit 0; `camadas=['bronze'], refresh=True` (sem repetição) |
| `--config` sem `paths.warehouse` | exit 1; `Chave obrigatória ausente no config: 'paths.warehouse'`; nenhuma camada, nenhum arquivo criado |
| `--config` inexistente / YAML quebrado / `max_workers: 0` | exit 1 com `ConfigError` legível nos três casos |
| `--config` com `timeout: .nan` / `backoff_base: .inf` | **aceito**: `HttpConfig(timeout=nan, ...)` / `backoff_base=inf` ❌ |
| `--config` salvo em Latin-1 | **traceback `UnicodeDecodeError`** (exit 1, mas sem a mensagem "Configuração inválida") ❌ |
| `--config` em outro diretório | caminhos resolvidos contra o diretório do config (log criado em `<dir>/data/logs/pipeline.log`) |
| falha simulada em `src.silver.run` (monkeypatch via `python -`) | `rc=1`, gold não chamada; log: `ERROR \| src.pipeline \| Camada silver: falhou após 0.000 s` + traceback + `camadas não executadas: gold` |
| `make clean` (repo) e de novo | exit 0 nas duas; `data/` fica vazio (só havia `data/logs/`) |
| `make clean` na cópia com `data/bronze/x/arq.json`, `warehouse.duckdb(.wal)`, `benchmarks/b.json` | remove banco, WAL, logs e benchmarks; **`data/bronze/x/arq.json` preservado** |
| `pytest --cov=src` (suíte de então) | cobertura 99% (só `sys.exit(main())` fora) |
| mutação (9 mutantes em cópia: ordem não canônica, erro não interrompe, exit 0 em falha, refresh ignorado, sem log de fim, sem FileHandler, formato sem módulo, logger `__main__`, config inválida → 0) | **9/9 mutantes mortos** pela suíte |
| `make test` (final, 14:13) | **exit 2: 5 failed, 135 passed, 1 deselected** |
| `make test-all` | exit 2: 6 failed (as 5 + `test_execucao_pipeline__instalacao_do_zero`, que falha por causa das 5) |

## Itens

| Item | Status | Evidência | Motivo / ação exigida |
|---|---|---|---|
| **Código — validação de números não finitos** | ❌ | `timeout: .nan` → `HttpConfig(timeout=nan)`; `backoff_base: .inf` → aceito. `_positive_float` usa `value <= 0`, falso para NaN. Testes `test_numero_nao_finito_e_recusado[*]` (4) falham. | O coder declarou "validação de tipos/intervalos", e ela deixa passar NaN/inf, que viram timeout/espera infinitos ou inválidos na Bronze. **Ação (coder):** em `_positive_float`, recusar com `ConfigError` nomeando a chave quando `not math.isfinite(value)`. |
| **Código — config fora de UTF-8 / erro de I/O** | ❌ | Config em Latin-1 → traceback `UnicodeDecodeError` saindo de `_read_yaml`. `test_arquivo_fora_de_utf8_vira_config_error` falha. | O pipeline promete "Configuração inválida; nenhuma camada foi executada" com mensagem legível, e aqui sai traceback. **Ação (coder):** em `_read_yaml`, converter `UnicodeDecodeError` (e `OSError`, como permissão negada) em `ConfigError` com o caminho do arquivo. |
| Spec — "Instalação do zero" (`make setup` + `make test` → 0) | ❌ | Cópia limpa: `make setup` ok, `make test` exit 2 (5 failed). | Consequência direta dos dois itens acima. Volta a ✅ quando eles forem corrigidos e `make test`/`make test-all` passarem. |
| Código — legibilidade, docstrings, type hints | ✅ | Todas as funções com type hints e docstring; funções curtas; dataclasses congeladas. | — |
| Código — logging (nunca `print`) | ✅ | `grep print(` vazio; formato `data/hora \| nível \| módulo \| mensagem`; handlers marcados, reconfigurar não duplica. | — |
| Código — tratamento de erros no orquestrador | ✅ | Exceção de camada (inclusive de import) é capturada em `run_layers`, logada com traceback e com as camadas puladas; exit 1. | — |
| Código — segurança (credenciais, caminhos, YAML) | ✅ | `yaml.safe_load`; nenhuma URL ou caminho de dados em `src/`; nenhum import de rede. `DEFAULT_CONFIG` é derivado de `__file__` (só o *bootstrap* do config), o que é aceitável. | — |
| Desvio: seção `logging` (level, filename) no `config.yaml` | ⚠️ | `config.yaml` tem `logging:`; tasks 2.1 e design não a listam. | **Aceitável quanto ao mérito**: sem ela, `pipeline.log` ficaria fixo no código, contra o "nada hardcoded" do CLAUDE.md. **Ação (coder, via `openspec-update-change`):** registrar no `design.md` (decisões 3 e 5) a seção `logging.{level,filename}` e a validação de tipos/intervalos, para que o que for arquivado descreva o que existe. |
| Desvio: validação de tipos/intervalos | ✅ (com o ❌ acima) | `_int`/`_positive_float`/nível/filename com testes. | É robustez, não funcionalidade a mais. Só precisa ficar correta (NaN/inf) e documentada (item acima). |
| Desvio: `sources` opcional → tupla vazia | ✅ | `test_sources_ausente_ou_vazia`. | Compatível com o design ("pode estar vazia"). *Nota para `ingestao-bronze`:* a partir dali, validar que os ids de fonte exigidos existem (fonte ausente não pode virar "nada a baixar" silencioso). |
| Desvio: `RunOptions` em `src/utils/run_options.py` | ✅ | Importado pelas três camadas e pelo orquestrador sem import circular. | O design é ambíguo sobre o local; a escolha é a correta. |
| Desvio: argparse sai com código 2 | ✅ | `--camadas xyz` → exit 2 + `usage:`. | A spec exige "≠ 0"; está documentado na docstring de `main` e coberto por teste. |
| Desvio: logger via `__spec__.name` | ✅ | Log mostra `src.pipeline` (não `__main__`); mutante `__name__` morto por teste. | Justificado: atende ao requisito "módulo" do formato de log. |
| Desvio: caminhos do `make clean` em variáveis do Makefile | ⚠️ | `WAREHOUSE := data/warehouse.duckdb`, `LOGS_DIR := data/logs` duplicam `config.yaml`; `BENCH_DIR := data/benchmarks` **não existe** no `config.yaml`, embora o comentário diga "espelham config.yaml (paths.*)"; `test_makefile_clean_remove_banco_logs_e_benchmarks` fixa as strings literais (inclusive os espaços) e não compara com o config. | Não fere o "nada hardcoded **no código**" (`src/` está limpo, e a task 1.3 pede esses caminhos), mas se `paths.*` mudar o `make clean` diverge sem aviso. **Ação:** (a) coder: corrigir o comentário (benchmarks ainda não está no config) **ou** derivar os caminhos do config; (b) tester: trocar o teste literal por um que compare `WAREHOUSE`/`LOGS_DIR` do Makefile com `load_config(...).paths` relativos à raiz; (c) `ingestao-bronze`: criar `paths.benchmarks` no config e incluí-lo na mesma verificação. |
| Spec — Configuração centralizada e validada (2 cenários) | ✅ | Objeto tipado + caminhos resolvidos (CLI e testes); chave ausente → exit 1 nomeando `'paths.warehouse'`, sem camada e sem arquivo de log. | — |
| Spec — Comando único (completa / parcial / inválida) | ✅ | `make run`, `--camadas gold silver` → `['silver','gold']`, `--camadas xyz` → exit 2 + uso. | — |
| Spec — Falha interrompe o pipeline | ✅ | Falha simulada na silver: gold não roda, log com "Camada silver: falhou", exit 1. | — |
| Spec — Logging padronizado / Log em arquivo | ✅ | `data/logs/pipeline.log` com início e fim (`fim em X.XXX s`) de cada camada executada. | — |
| Spec — Versões fixas | ✅ | Todas as linhas com `==`; recompilação idêntica. | — |
| Spec — `data/` no `.gitignore` | ✅ | Entrada `data/` exata, sem `!data`. | — |
| Spec — nada a mais / nada a menos | ✅ | Os 10 cenários têm implementação; os extras estão avaliados acima. | — |
| Tasks 1.1–4.1 (verificações explícitas) | ✅ | Todas as verificações das tasks foram reexecutadas aqui (greps, `make setup`, `ls lauda/0*.md` = 9 + `.gitkeep`, comandos do README). | — |
| `tasks.md` com checkboxes | ⚠️ | `grep -c '\- \[x\]'` = 0: todas as tasks continuam `[ ]`. | **Ação (coder):** marcar `[x]` nas tasks concluídas depois da correção (o archive confere isso). |
| Dados — nada baixado/gerado indevidamente | ✅ | Antes da auditoria `data/` só tinha `logs/pipeline.log`; nenhum `bronze/`, banco ou benchmark; `make test` não cria nada em `data/` (testes usam `tmp_path`); config inválida não cria diretório de log. | — |
| Modelagem / Gold | n/a | Sem tabelas nesta change. | — |
| Testes — cobrem o que importa e podem falhar | ✅ | 141 testes coletados; cada cenário da spec tem teste em processo e em subprocesso (injeção de falha por `sitecustomize` só no teste, sem gancho em `src/`); 9/9 mutantes mortos; cobertura de 99%. | Suíte de boa qualidade. As 5 falhas atuais são **legítimas**: apontam defeitos reais (itens ❌), não são testes incompletos. |
| Testes — integração "instalação do zero" | ✅ (falha esperada) | `test_execucao_pipeline__instalacao_do_zero` (marker `integration`) copia o repo, roda `make setup` e `make test`; hoje falha só por causa dos ❌. | — |
| Testes — teste literal do Makefile | ⚠️ | ver o item "caminhos do `make clean`". | Ação do tester descrita lá. |
| Docs — `lauda/README.md` | ✅ | Visão, pergunta, instalação com e sem `uv` (as duas testadas), tabela de comandos (todos executados como escritos), estrutura, mapa 01–09 + `auditoria/`. | — |
| Docs — `03_arquitetura.md` | ✅ | Mermaid Bronze → Silver → Gold → notebook; a descrição da orquestração bate com o código (ordem canônica, `RunOptions`, exit ≠ 0, formato do log). | — |
| Docs — esqueletos 02, 04, 05, 06, 08 | ✅ | Título, objetivo e seções "a preencher na change X", sem conteúdo inventado; 06 cita `data/benchmarks/bronze_download.json`, coerente com `ingestao-bronze`. | — |
| Docs — `09_registro_decisoes.md` | ✅ | Cabeçalho exato do enunciado (8 colunas). Não há ação de limpeza, junção ou agregação nesta change. | — |
| Docs — `07_testes.md` | ⚠️ a reverificar | Ainda é o esqueleto de 14:06; o tester está escrevendo em paralelo. | **Ação (tester):** preencher estratégia e o mapa "cenário da spec → teste" desta change; o reviewer confere na re-auditoria. |

## O que precisa acontecer para liberar o archive

1. **Coder** (`src/config.py`): recusar valores não finitos em `_positive_float`; em `_read_yaml`, converter
   `UnicodeDecodeError`/`OSError` em `ConfigError`. Em seguida, `make test` e `make test-all` devem terminar com 0.
2. **Coder**: corrigir o comentário do Makefile (ou derivar os caminhos do config); registrar no `design.md` a seção
   `logging` e a validação de tipos/intervalos; marcar `[x]` nas tasks.
3. **Tester**: trocar o teste literal do Makefile por uma comparação com `config.yaml`; concluir `lauda/07_testes.md`.
4. **Reviewer**: re-auditoria (seção "Re-auditoria 1" neste arquivo).

---

## Re-auditoria 1

- **Data:** 2026-12-01
- **Escopo:** correções do coder em `src/config.py` e no `Makefile`; `design.md` e `tasks.md` atualizados; teste novo
  do tester (`test_makefile_caminhos_espelham_config_yaml`); `lauda/07_testes.md` revisado.

### Veredito da re-auditoria

**✅ APROVADO.** Os três ❌ e as quatro ⚠️ da primeira rodada estão resolvidos, e nada regrediu. O archive está liberado
depois que as tasks forem marcadas `[x]`, o que o coordenador vai fazer.

### Comandos rodados (saída resumida)

| Comando | Resultado |
|---|---|
| `openspec validate setup-projeto --strict` | `Change 'setup-projeto' is valid` |
| `openspec validate ingestao-bronze --strict` | válida; a task 1.1 agora inclui `paths.benchmarks` (o Makefile passa a usar o mesmo caminho) e a validação dos 6 ids de fonte |
| `--config` com `timeout: .nan` / `backoff_base: .inf` | exit 1: `A chave 'http.timeout' deve ser um número finito > 0, recebido: nan` / idem `'http.backoff_base' ... inf` |
| `--config` salvo em Latin-1 | exit 1, **sem traceback**: `Configuração inválida; nenhuma camada foi executada: Configuração inválida: <arquivo> não está codificado em UTF-8 (...)` |
| `--config` sem permissão de leitura (`chmod 000`) | exit 1: `... não foi possível ler <arquivo> ([Errno 13] Permission denied ...)` |
| `--config` sem `paths.warehouse` / `max_workers: 0` / YAML quebrado | exit 1, mesmas mensagens da 1ª rodada (sem regressão) |
| `make test` | **exit 0: 142 passed, 1 deselected** |
| `.venv/bin/python -m pytest -m integration` | **1 passed** (`test_execucao_pipeline__instalacao_do_zero`: `make setup` em cópia limpa → 3.12, `make test` → 0) |
| `make test-all` | **exit 0: 143 passed** |
| `pytest --cov=src -m "not integration"` | 99% (236 instruções, 1 não coberta: `sys.exit(main())`); `src/config.py` 100% |
| `make run` | exit 0; log com início e fim das 3 camadas e `Pipeline concluído` |
| mutação em cópia: `math.isfinite` → `True` | 4 testes falham ✔ |
| mutação em cópia: ramo `except UnicodeDecodeError` desativado | 1 teste falha ✔ |
| mutação em cópia: `WAREHOUSE` do Makefile ≠ config / `paths.warehouse` do config ≠ Makefile | `test_makefile_caminhos_espelham_config_yaml` falha nos dois sentidos ✔ |
| `make clean` (final) | `data/` vazio; nenhum dado baixado |

### Itens

| Item | Status | Evidência | Motivo / ação exigida |
|---|---|---|---|
| Números não finitos em `http.*` | ✅ | `_positive_float` exige `math.isfinite(value)` e `> 0`; CLI recusa `.nan`/`.inf` nomeando a chave; 4 testes passam; mutante morto. | — |
| Config fora de UTF-8 / erro de I/O | ✅ | `_read_yaml` converte `UnicodeDecodeError` e `OSError` em `ConfigError`; CLI sem traceback (Latin-1 e `chmod 000`); mutante morto. | — |
| Spec — "Instalação do zero" | ✅ | Teste de integração passa: cópia limpa → `make setup` → Python 3.12 → `make test` exit 0. | — |
| Prefixo "Configuração inválida" repetido na mensagem (nota do coder) | ✅ (aceitável) | `... nenhuma camada foi executada: Configuração inválida: <arquivo> não está codificado em UTF-8 ...` | É só cosmético: a mensagem continua clara e nomeia o arquivo e a causa, e só aparece nos ramos UTF-8/I/O. Não bloqueia nem é ressalva. *Sugestão opcional* para quando `config.py` for mexido de novo (na `ingestao-bronze`): tirar o prefixo das duas mensagens de `ConfigError`, porque o orquestrador já o põe. |
| Comentário e caminhos do Makefile | ✅ | O comentário agora diz que `WAREHOUSE`/`LOGS_DIR` espelham `paths.warehouse`/`paths.logs` e que `BENCH_DIR` vira `paths.benchmarks` na `ingestao-bronze` (registrado na task 1.1 dela). O teste novo compara com `load_config()` e falha se qualquer um dos dois lados mudar. | Pendência transferida e registrada: incluir `BENCH_DIR` ↔ `paths.benchmarks` na mesma verificação durante a `ingestao-bronze`. |
| Desvios registrados no design/tasks | ✅ | `design.md`, decisão 3: seção `logging.{level,filename}`, validação de tipos e intervalos (finitos, > 0), YAML/UTF-8/arquivo ilegível → `ConfigError`. Task 2.1 atualizada no mesmo sentido. `validate --strict` passa. | — |
| `tasks.md` com checkboxes | ✅ (pendência do coordenador) | Ainda `[ ]`; o coordenador vai marcar antes do archive. | Marcar `[x]` em 1.1–4.1 antes de `openspec archive setup-projeto`. |
| `lauda/07_testes.md` | ✅ | Estratégia, mapa "cenário da spec → testes" (inclui `test_makefile_caminhos_espelham_config_yaml`) e resultado pós-correção. Os números citados (142 passed / 1 deselected; integração 1 passed; 99%, 236 instruções; `config.py` 100%) **batem** com o que rodei. O histórico das 5 falhas foi mantido e marcado como corrigido. | — |
| Demais itens da 1ª rodada (código, spec, dados, docs) | ✅ | Sem regressão: `grep print(`/URL/`"data/` em `src/` vazios, `make run` ok, `make clean` preserva `data/bronze/`. | — |

### Notas para as próximas changes (não bloqueiam esta)

- `ingestao-bronze`: declarar `paths.benchmarks` e cobri-lo no teste Makefile ↔ config; tornar obrigatórios os 6 ids de
  fonte (hoje `sources` ausente vira tupla vazia, o que é aceitável só enquanto não há Bronze).
