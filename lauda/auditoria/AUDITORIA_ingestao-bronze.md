# Auditoria — change `ingestao-bronze`

- **Data:** 2026-12-01 (14:40–14:55, horário local; 17:40–17:55 UTC)
- **Auditor:** reviewer (Modo 2 — auditoria completa)
- **Escopo:** `openspec/changes/ingestao-bronze/` (proposal, design, tasks, spec `ingestao-bronze`, inclusive o
  Requirement "Notebook da camada Bronze" acrescentado depois); `config.yaml` (seções `http`, `benchmark`, `notebooks`,
  `sources`, `paths.benchmarks`); `Makefile`; `src/config.py`; `src/bronze/{__init__,plan,checks,collect,manifest,benchmark,preview}.py`;
  `src/utils/{http,files,notebooks}.py`; `notebooks/01_bronze.ipynb`; `tests/` (suíte do coder + ampliação do tester,
  em andamento durante a auditoria); `lauda/02, 03, 05, 06, 07, 09, README`; Bronze real em `data/bronze/` (só leitura),
  `data/benchmarks/bronze_download.json`, `data/logs/pipeline.log`.
- **Fora do escopo:** Silver/Gold (sem tabelas nesta change; `data/warehouse.duckdb` não existe). Itens de modelagem
  (3FN, PK/FK, índices, star schema) e "Gold sem uso" não se aplicam.

## Veredito final

**❌ BLOQUEADO** — o código, os dados e quase toda a documentação estão corretos e bem feitos, mas:
(1) `make test` termina com código 2 (2 falhas reais: um `.part` deixado por uma execução interrompida nunca é limpo
quando o arquivo é pulado ou falha) e (2) `lauda/07_testes.md` não cobre a Bronze. As duas correções são pequenas.
Há ainda 8 ressalvas (⚠️), todas com ação concreta.

## Comandos rodados (saída resumida)

| Comando | Resultado |
|---|---|
| `openspec validate ingestao-bronze --strict` | `Change 'ingestao-bronze' is valid` (exit 0) |
| `openspec status --change ingestao-bronze` | 4/4 artefatos completos |
| `grep -c '\- \[x\]' tasks.md` / `'\- \[ \]'` | **0 / 12** (nenhuma task marcada) |
| `grep -rn 'print(' src/`; `grep -rnE 'https?://' src/`; `grep -rnE '"data/' src/` | vazios |
| `grep -rnE 'eval\(\|exec\(\|pickle\|subprocess\|shell=True\|extractall\|\.extract\(' src/` | vazio (nada baixado é executado ou extraído) |
| AST: funções sem docstring/type hints | só `__init__` de 4 classes (classes documentadas); `_summarize` 57 linhas, `fetch_with_retry` 46 |
| `make run` (Bronze já coletada) | exit 0; 10 × `[pulado] … (sha256 confere com o manifesto)`; `Resumo da coleta Bronze: 0 baixados, 10 pulados, 0 falhos (10 arquivos em 0.056 s; 10 no manifesto)`; sha256 de todos os arquivos de `data/bronze/` (inclusive o manifesto) iguais antes e depois |
| Script próprio (`python -I`) sobre `data/bronze/` | 10 entradas, chaves únicas, ordenadas por (fonte, arquivo); sha256 e tamanho de todos conferem; nenhum arquivo fora do manifesto; nenhum `.part` |
| Volumes/valores reais (script próprio) | ver seção "Dados" |
| Metadados IBGE `/api/v3/agregados/{2654,2612}/metadados` | títulos "… e lugar de residência do falecido/da mãe"; local de ocorrência/nascimento são classificações (c257/c237) → nível `n6` = residência (confirma decisões 1 e 2) |
| Download independente do SINISA esgoto (`SINISA_ESGOTO_Planilhas_2023_v2.zip`, 10.223.000 bytes, sha256 `2ae2b09d…b1e6`, em diretório isolado) → `Esgoto - Base Municipal/SINISA_ESGOTO_Indicadores_Base Municipal_2023_V2.xlsx`, aba `Atendimento`, `header=7`, `UF == 'PA'` | **22 linhas / 22 municípios** (Brasil: 2.756 linhas) — confirma o número do orquestrador |
| `make notebooks` | exit 0 em ~1 s; `01_bronze.ipynb` salvo com saídas (6 células de código, sem erro, sem caminho absoluto); Bronze intacta; ruído no log: `IPKernelApp WARNING … TCP without encryption`, `Executing notebook with kernel: ` (nome vazio), `Could not destroy zmq context` |
| `python -m src.utils.notebooks --config <tmp>` com `bad.ipynb` (raise) + `next.ipynb` | exit 1; `Notebooks não executados: next.ipynb`; `Notebook …/bad.ipynb falhou: CellExecutionError: \x1b[31mValueError\x1b[39m: falha proposital` (códigos ANSI na mensagem); `bad.ipynb` não regravado (sha256 igual) |
| Servidor HTTP local real (`ThreadingHTTPServer`) + `requests` real + `collect` (script próprio) | 503→200 baixa com 2 tentativas, espera 1,0 s; 429 com `Retry-After: 2` espera 2,0 s; 2ª execução: 0 requisições e manifesto byte a byte igual; `refresh` com 500 permanente: 4 tentativas (esperas 1, 2, 4), versões e entradas antigas preservadas, nenhum `.part`; arquivo corrompido é rebaixado; HTML com 200: 4 tentativas, não gravado; 404: 1 tentativa |
| Transferência truncada (`Content-Length: 100000`, 25 bytes enviados) | `ChunkedEncodingError` repetido até esgotar; nada gravado além do manifesto |
| `python -c "import src.bronze.collect as m; print(m)"` | **`<function collect …>`**, não o módulo (o `__init__` do pacote sobrescreve o atributo do submódulo) |
| `grep -n Benchmark data/logs/pipeline.log` | 3 sessões de benchmark: linhas 105 (speedup 1.48, teto 1.30), 178 (3.5, teto 2.37), 251 (2.09, teto 1.39) |
| `grep -c '\[baixado\]' data/logs/pipeline.log`; não-"1 tentativa(s)"; "tentativa … falhou" | 190; 0; 0 (confirma a decisão 9) |
| Recalculo do benchmark a partir do JSON | `(21,001 + 8,295) / 21,001 = 1,395 → 1,39`; `21,001 / 29,296 = 0,717`; ver item "Paralelismo — análise de Amdahl" |
| Mutação própria (24 mutantes, cópia privada, sem os 2 testes vermelhos) | 20 mortos, 1 equivalente (`is_zipfile` removido: `ZipFile` já levanta `BadZipFile`), **3 sobreviventes** (ver item "Testes") |
| `make test` (final, 14:55) | **exit 2: 2 failed, 306 passed, 20 deselected** — `test_part_residual_de_execucao_anterior_nao_permanece[pulado]` e `[falhou]` |
| `pytest -m integration -k "not instalacao_do_zero"` | 19 passed; Bronze real intacta (sha256 conferido antes/depois) |
| `pytest --cov=src -m "not integration"` | 94% total; `benchmark.py` 72% (CLI `main`, `load_result`), `notebooks.py` 77% (`main`, ramo de notebooks pulados) |

## Dados (Bronze real, coletada em 2026-12-01T17:25Z)

| Arquivo | Linhas × colunas | Verificação |
|---|---|---|
| `ibge_municipios.json` | 144 × 4 (22 achatadas) | 144 ids únicos, todos com 7 dígitos começando em `15`, de 1500107 a 1508407 |
| `censo2022_agua.json` | 2.592 × 13 | 144 municípios × 18 categorias (72129 … 72160); v381 = "Domicílios particulares permanentes ocupados", unidade "Unidades"; 414 `-`, nenhum `..`/`...`/`X`. PA: 2.444.319 domicílios; 72144 = 1.195.348 (48,9% com rede como forma principal) — ordem de grandeza plausível para o PA |
| `censo2022_esgoto.json` | 1.440 × 13 | 144 × 10 categorias (inclui o subtotal 46290); 15 `-`. Total 2.444.319 (igual ao da água, como esperado); precário (72113+92858+72114+72115+92861) = 1.292.566 (52,9%) |
| `rc_obitos_{2021,2022,2023}.json` | 576 × 21 cada | 144 × 4 idades; demais classificações = Total; <7d + 7–27d + 28–364d = <1 ano em todos os anos (1.006 / 982 / 1.028); pós-neonatal 354 / 362 / 371 (triênio 1.087); municípios com zero: 51 / 54 / 46; no triênio 17 com zero e 85 com < 5 |
| `rc_nascidos_{2021,2022,2023}.json` | 144 × 21 cada | nenhum `-`; 126.664 / 122.205 / 122.148 (triênio 371.017); 2022 bate com o CLAUDE.md (982 óbitos < 1 ano, 122.205 NV) |
| `SINISA_Resultados_Ref2023.zip` | 13 entradas, 9 planilhas (todas do módulo água) | membro esperado presente (marca UTF-8, já em NFC, 3.162.607 bytes); aba `Atendimento` (`header=7`): 5.243 linhas = 5.242 municípios + linha de unidades; **PA: 116 linhas, 116 códigos distintos** |

Taxa pós-neonatal registrada do triênio no PA: 1.087 / 371.017 = 2,93 por mil; mortalidade infantil registrada 2022:
982 / 122.205 = 8,0 por mil. Ambas coerentes com o sub-registro conhecido no Norte (limitação documentada).

## Itens

| Item | Status | Evidência | Motivo / ação exigida |
|---|---|---|---|
| **Spec — Gravação atômica / `.part` residual** | ❌ | `make test`: `test_part_residual_de_execucao_anterior_nao_permanece[pulado]` e `[falhou]` falham. Um `<arquivo>.part` deixado por uma execução morta durante a escrita (SIGKILL, queda de energia) só some se o mesmo arquivo for baixado de novo; se ele for **pulado** ou **falhar**, o `.part` fica para sempre em `data/bronze/`. | O cenário exige "nenhum arquivo `.part` residual permanece no diretório" e a Bronze deve sair de qualquer execução limpa. O caminho final nunca fica corrompido (isso está correto), mas o diretório fica sujo. **Ação (coder):** no início de `collect` (thread principal, antes do plano de pulos), remover `*.part` sob `bronze_dir` com uma linha de log `WARNING` por arquivo removido. Depois, `make test` deve passar com código 0. |
| **Testes — `make test` verde** | ❌ | exit 2 (2 failed, 306 passed). | Consequência do item acima. Volta a ✅ quando `make test` e `pytest -m integration -k "not instalacao_do_zero"` passarem. |
| **Documentação — `lauda/07_testes.md`** | ❌ | Arquivo de 14:17, só cobre `setup-projeto` (nenhuma linha sobre a Bronze, nenhum cenário de `ingestao-bronze` mapeado a teste). | **Ação (tester):** mapear cada um dos 24 cenários da spec aos testes (`test_bronze_*`, `test_http_files_checks`, `test_notebooks`, `test_bronze_real`), descrever os testes de integração com a Bronze real em cópia, e registrar a mutação (incluindo os sobreviventes abaixo, depois de cobertos). |
| Spec — Fontes declaradas em configuração (2 cenários) | ✅ | Plano real = 10 tarefas ordenadas; anos no nome do arquivo; nenhuma URL em `src/`; `REQUIRED_SOURCE_IDS` valida as 6 fontes (pedido da auditoria anterior atendido). | — |
| Spec — Bytes preservados e proveniência (2 cenários) | ✅ (exceto `.part` residual, acima) | sha256/tamanho em disco = manifesto nos 10 arquivos reais; `atomic_write_bytes` confere o hash do `.part` antes do `os.replace`; erro de escrita remove o `.part` (servidor local + testes). | — |
| Spec — Checagem estrutural (4 cenários) | ✅ | HTML/200 rejeitado e repetido; SIDRA só com cabeçalho rejeitado; membro do config confere com o zip real (NFC); erro nomeia fonte, arquivo e membro. | — |
| Spec — Coleta paralela determinística | ✅ | `as_completed` + reordenação pelo plano; manifesto ordenado; mutante "relatório na ordem de conclusão" morto. | — |
| Spec — Retry com backoff e falha isolada (4 cenários + 429) | ✅ | Servidor local real: 503→200, 500×4 com esperas 1/2/4 s, 404 sem repetição, `Retry-After` respeitado e limitado a `backoff_max`; falha de um arquivo não impede os outros. | — |
| Spec — Log por arquivo e resumo | ✅ | `make run`: uma linha por arquivo (desfecho, bytes, duração) e `Resumo … 0 baixados, 10 pulados, 0 falhos`. | — |
| Spec — Manifesto consistente (2 cenários) | ✅ | Só a thread principal grava (`write_manifest` ao fim, atômico); recoleta falha preserva arquivo e entrada (servidor local). | — |
| Spec — Reexecução idempotente (3 cenários) | ✅ | `make run`: 0 requisições, 0,056 s; arquivo corrompido rebaixado; `--refresh` recoleta tudo. | — |
| Spec — Ganho do paralelismo medido (2 cenários) | ✅ | `bronze_download.json` com tempos de cada execução, medianas de 3, tempo por arquivo, workers, speedup, análise de Amdahl; diretório temporário (`TemporaryDirectory`), Bronze não tocada; `make test` não roda o benchmark (fixture que bloqueia a rede em testes não-`integration`). | — |
| Spec — Notebook da camada Bronze (3 cenários) | ✅ | `make notebooks` exit 0, nada rebaixado, salvo com saídas (manifesto, volume, prévias, benchmark); células só importam `src` (sem `requests`/`ThreadPoolExecutor`/`hashlib`); notebook com erro → exit 1 nomeando-o, seguintes não executados. Fontes ligadas a H1–H3 conforme `01_objetivo_e_recorte.md`. | — |
| Spec — nada a mais / nada a menos | ✅ | Cada requisito tem implementação e teste; extras avaliados nos desvios abaixo. `preview.py` é exigido pelo requisito do notebook. | — |
| Desvio: pulo exige também mesma URL e formato | ✅ (aceito) | `test_url_alterada_no_config_forca_nova_coleta`. | É mais estrito que "sha256 confere", e correto: um arquivo de outra URL não é o arquivo que o config pede. Não é "a mais". Registrar no design (item ⚠️ abaixo). |
| Desvio: `ChunkedEncodingError` repetido | ✅ (aceito) | Transferência truncada real (servidor local) gera `ChunkedEncodingError`; sem o desvio ela seria tratada como erro permanente. | Necessário para o próprio requisito ("erro de conexão" / "falha no meio da transferência"). Registrar no design. |
| Desvio: `max_workers = 6` | ✅ | Já previsto no design ("padrão de 6 workers para 10 arquivos"). | Não é desvio. |
| Desvio: conftest com 6 fontes falsas + Bronze sintética | ✅ | Host `fontes.invalid` (RFC 2606) e fixture que falha qualquer acesso à rede fora de `integration`. | Infraestrutura de teste adequada; impede que o pipeline real dos testes do `setup-projeto` toque a rede. |
| Desvio: variável 381 = "domicílios" no config | ✅ | `D2N` dos arquivos reais = "Domicílios particulares permanentes ocupados". | Correção de um texto errado; decisão 10 registrada. |
| Desvio: executor com `KernelSpecManager(kernel_dirs=[])` | ✅ (aceito) | `test_kernel_usa_o_interpretador_atual`; `make notebooks` roda com o Python do `.venv` sem kernelspec global. | Atende ao design ("kernel do `.venv`") de forma reprodutível e sem registrar nada na máquina. |
| **Paralelismo — análise de Amdahl** | ⚠️ | Conta conferida: teto `(Z+S)/Z = 29,296/21,001 = 1,39`; fração serial 0,717. A explicação do coder está **correta**: o zip demorou 39,4/28,2/13,0 s nas execuções sequenciais e 16,5/25,5/15,7 s nas paralelas; a razão das medianas (2,09) mistura essa variação do gov.br com o ganho das threads. Estimativa robusta, calculada do mesmo JSON: tempo fora do zip = mediana(T−Z) 8,30 s no sequencial e 0,94 s no paralelo → `(21,0+8,30)/(21,0+0,94) = 1,34×`. As medições preliminares (1,48 e 3,50) **têm** evidência em `data/logs/pipeline.log` (linhas 105 e 178), não só no scratchpad, mas esse log não é versionado, é apagado por `make clean` e veio de versões anteriores do script. | **Ação (coder):** em `lauda/06_paralelismo.md` e na decisão 8 de `09`: (a) **remover** os speedups 1,48 e 3,50 (ou, se a equipe quiser mantê-los, citar arquivo, linhas e horários e dizer que vieram de versões preliminares do script e não são reproduzíveis); (b) apresentar 1,34× (mediana de T−Z: 8,30 s → 0,94 s) como o ganho **medido** e independente da variação do zip, deixando 1,39 como teto teórico com Z constante; hoje o texto chama de "ganho" o próprio teto. |
| **Documentação — SINISA esgoto (22 municípios)** | ⚠️ | `02_datasets.md` diz "segundo verificação da equipe registrada em `01_objetivo_e_recorte.md`", e o `01` só afirma o número. Reconferido aqui: 22 linhas/22 municípios (comandos acima). | **Ação (coder):** citar a evidência em `02` (e numa decisão nova em `09`): URL `…/resultados-sinisa/SINISA_ESGOTO_Planilhas_2023_v2.zip`, membro `Esgoto - Base Municipal/SINISA_ESGOTO_Indicadores_Base Municipal_2023_V2.xlsx`, aba `Atendimento`, cabeçalho na linha 8, filtro `UF = PA` → 22 municípios (Brasil: 2.756 linhas), verificado em 2026-12-01. |
| **Specs — design.md e tasks.md desatualizados** | ⚠️ | `tasks.md`: 0/12 marcadas. `design.md` decisão 7 fala só de sha256 (o código exige também URL e formato e mantém entradas fora do plano se o arquivo continuar íntegro); decisão 3 não cita `ChunkedEncodingError`; decisão 8 não descreve a alternância sequencial/paralelo nem os campos `amdahl.*`; decisão 9 não cita o `KernelSpecManager(kernel_dirs=[])`; design diz benchmark "~120 MB" e o README "~135 MB" (o real é 6 × 22,46 MB ≈ 135 MB). | **Ação (coder, via `openspec-update-change`):** registrar esses pontos no `design.md` e marcar `[x]` nas tasks concluídas (o archive confere). |
| **Código — submódulo `collect` sombreado** | ⚠️ | `import src.bronze.collect as m` devolve a **função** `collect`, porque `src/bronze/__init__.py` faz `from src.bronze.collect import collect`. Testes do tester já quebraram por isso (`'function' object has no attribute 'write_manifest'`). | Armadilha real para quem for usar/estender o módulo (e para `monkeypatch.setattr("src.bronze.collect.X", …)`). **Ação (coder):** no `__init__`, não importar o nome `collect` para o namespace do pacote (ex.: `from src.bronze import collect as collect_module` e chamar `collect_module.collect(...)`, ou renomear a função para `collect_files`). |
| Código — dependência direta não declarada | ⚠️ | `src/utils/notebooks.py` importa `jupyter_client`, que só entra como transitiva (`jupyter-client==8.10.0` no `requirements.txt`). | **Ação (coder):** acrescentar `jupyter-client` às dependências de `pyproject.toml` e recompilar `requirements.txt` (deve sair idêntico). |
| Código — ruído e caminhos absolutos em logs | ⚠️ | Erro de notebook com códigos ANSI (`\x1b[31mValueError\x1b[39m`); avisos `IPKernelApp … TCP without encryption`, `Could not destroy zmq context` e `Executing notebook with kernel: ` vazio em todo `make notebooks`; a linha final do benchmark loga o caminho absoluto do JSON (a camada usa `_display_path` para evitar isso). | Baixa prioridade. **Ação (coder):** remover sequências ANSI em `_first_line`; silenciar os loggers `traitlets`/kernel abaixo de `WARNING` (ou `transport="ipc"`); logar o caminho do benchmark relativo à raiz. |
| **Testes — lacunas encontradas por mutação** | ⚠️ | Sobreviveram: (1) manter entrada antiga **fora do plano** sem conferir se o arquivo ainda existe/confere; (2) remover a condição "mesmo formato" do pulo; (3) manifesto com chave repetida passando a valer a última em vez da primeira. Cobertura: `benchmark.py` 72% (`main`: config inválida, `--workers 0`, falha → exit 1 sem gravar; `load_result`), `notebooks.py` 77% (`main` com config inválida). | **Ação (tester):** um teste para cada sobrevivente e para os ramos de CLI citados. O restante da suíte é forte: 20/20 mutantes não equivalentes mortos e 37/37 na mutação do próprio tester. |
| Testes — qualidade geral | ✅ | Cenários da spec com nomes rastreáveis (`test_ingestao_bronze__…`); sessão simulada com latências que embaralham a ordem de chegada; integração com a Bronze real **em cópia**; nenhum teste unitário toca a rede (fixture autouse). | — |
| Código — legibilidade, erros, logging, segurança | ✅ | Funções pequenas, dataclasses congeladas, docstrings e type hints; erro por tarefa isolado (`_result_of`); só GET; `User-Agent` genérico; JSON lido com `json.loads`, zip só por metadados (`infolist`), nada extraído ou executado; logs da camada sem caminho absoluto. | — |
| Documentação — `02`, `03`, `05`, `09`, README | ✅ (com as ⚠️ acima) | Todos os números conferidos contra os arquivos: bytes (59.973 … 19.854.365; total 22.464.291; 88% do zip), linhas × colunas, `-` (414/15/186/210/196), totais do PA, zeros por ano (51/54/46; 17; 85), 116 do SINISA, 5.251 linhas da aba, membro 3.162.607 bytes, datas de coleta, 190 downloads sem retry, 0,056 s do pulo. | — |
| Consistência do nome do notebook da Gold | ⚠️ | `CLAUDE.md` e o diagrama de `03_arquitetura.md` dizem `notebooks/gold.ipynb`; o design desta change (decisão 9) diz que as próximas changes acrescentam `02_silver` e `03_gold` a `notebooks.camadas`. | **Ação (orquestrador):** decidir o nome (`03_gold.ipynb` ou `gold.ipynb`) e alinhar `CLAUDE.md`, `03_arquitetura.md` e o README antes da change `agregacao-gold`. |
| Modelagem / Gold | — (N/A) | Nenhuma tabela criada nesta change; `data/warehouse.duckdb` não existe. | — |

## Observações (sem ação)

- A Bronze real foi coletada às 17:25Z por uma versão anterior do código (o log mostra o resumo antigo, com o caminho do
  manifesto). Os bytes e o manifesto continuam válidos para o código atual (`make run` pulou os 10).
- Não há limite de tamanho de resposta (o zip de ~20 MB é lido em memória). Para 10 arquivos de fontes oficiais isso é
  aceitável; registrar se a lista de fontes crescer.
- O tester e o reviewer usaram o mesmo scratchpad em paralelo, e houve colisão de nomes (`mut/`, `mutate.py`). Nas
  próximas changes, cada agente deve usar um subdiretório próprio.

## Para voltar a ✅

1. Coder: limpar `.part` residuais no início de `collect` → `make test` com código 0.
2. Tester: `lauda/07_testes.md` com a Bronze; testes para os 3 sobreviventes da mutação e os ramos de CLI.
3. Coder: ⚠️ de `06`/`09` (speedups preliminares; 1,34× medido), `02` (evidência do SINISA esgoto), `design.md`/`tasks.md`,
   submódulo sombreado, `jupyter-client` no `pyproject`, ruído de log.
4. Orquestrador: nome do notebook da Gold.

Os itens 1 e 2 bloqueiam o archive. Os do item 3 devem ser resolvidos na mesma rodada, porque são pequenos; se algum
ficar para depois, registrar o motivo na re-auditoria.
