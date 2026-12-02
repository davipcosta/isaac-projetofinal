# Auditoria final do projeto (e da change `testes-e-auditoria-final`)

- **Data:** 2026-12-02, 12:28–12:50 UTC (sessão em nuvem).
- **Revisor:** reviewer (poder de veto).
- **Escopo:** o projeto inteiro no commit `7c0c8ed`, sem mudanças pendentes: código (`src/`), dados (Bronze versionada,
  esquemas `silver` e `gold` reconstruídos nesta auditoria), modelagem, aderência às 4 specs principais e ao delta desta
  change, testes do tester, `lauda/` inteira, `CLAUDE.md` e `RETOMAR.md` (só leitura), e as ressalvas abertas das 4
  changes arquivadas. Este arquivo é também a auditoria da change `testes-e-auditoria-final` (design, decisão 7) e
  substitui um `AUDITORIA_testes-e-auditoria-final.md`.
- **Regras aplicadas:** `CLAUDE.md` na versão de `b9d9e9a`: símbolos `..`/`...`/`X` interrompem a Silver; archive com
  veredito ✅ ou ⚠️ sem ❌ na última seção; `make all` e `make reproduce`.
- **Scratchpad próprio:**
  `/tmp/claude-0/-home-user-isaac-projetofinal/ab544403-851f-5ca2-b7e0-2be356e84c69/scratchpad/reviewer-final/`.
  Os scripts e as saídas citados abaixo estão nesse diretório. A Bronze em `data/bronze/` só foi lida.

## Veredito final

**⚠️ Aprovado com ressalvas, sem nenhum ❌.** O pipeline reconstrói do zero a mesma Gold: o hash global
`1d8dd5be102496bda19ec7d659de6bc18ff7b5cd3f11d30adb31179764622237` é igual ao de `lauda/reproducao.json`, tanto no
`make all` quanto no `make reproduce`. Os totais se conservam da Bronze à Gold: no meu recálculo independente, 0
divergências em 1.440 valores e 0 nos quartis. A Silver está em 3FN, com 12 PKs, 12 FKs e índice em cada FK; a Gold
é um star schema com 3 PKs e 2 FKs, sem coluna sem uso. A suíte está verde (`make test-all`: 1017 passed, 0 falhas,
2 pulos justificados; `tests/integration`: 29 passed, 0 skipped) e a cobertura é de 99 %. A `lauda/` bate com o banco
e com os relatórios. As ressalvas abaixo (W1–W3) são mecânicas ou de documentação; nenhuma exige nova rodada. A
change pode ser arquivada depois de W1.

## Comandos rodados (saída resumida)

| # | Comando | Resultado |
|---|---|---|
| 1 | `openspec list` | só `testes-e-auditoria-final` ativa (3/7 tasks antes desta auditoria) |
| 2 | `openspec validate --all --strict` | `Totals: 5 passed, 0 failed` (4 specs principais + a change) |
| 3 | `openspec archive testes-e-auditoria-final --yes` numa **cópia** de `openspec/` no scratchpad | `reprodutibilidade: create`, `+ 9 added`; depois do archive simulado, `validate --all --strict` dá 5/5 |
| 4 | `python -m src.bronze.benchmark --config <cópia no scratchpad>` (rede real, ~135 MB, 12:29:55–12:32:47 UTC) | sequencial 33,143 / 31,911 / 30,272 s; paralelo 25,030 / 25,572 / 25,546 s; razão das medianas 1,25; teto de Amdahl 1,33; ganho com o zip fixo 1,26× (detalhes em "Terceira medição do benchmark") |
| 5 | `make clean` | apaga banco, `data/logs`, `data/benchmarks` e `data/reports`; `data/` fica só com `bronze/` |
| 6 | `make all` (6,5 s) | código 0; `Resumo da coleta Bronze: 0 baixados, 10 pulados, 0 falhos`; Silver: 12 tabelas, 5.503 linhas; Gold: 3 tabelas, 293 linhas; impressão digital com hash global `1d8dd5be…622237`; os 3 notebooks terminam em ordem |
| 7 | `git diff notebooks/` depois do `make all` | só timestamps e durações (imagens iguais); notebooks restaurados com `git checkout -- notebooks/` |
| 8 | `make reproduce` | código 0. `Bronze confere com a referência (10 arquivos)`; `Removido:` banco, `silver_qualidade.json`, `gold_qualidade.json`, `gold_fingerprint.json`; `Reprodução idêntica: hash global 1d8dd5be…622237 igual ao de referência`. O log passa de 121 para 182 linhas, e o log antigo é prefixo do novo |
| 9 | Reprodução adversarial com `--config` numa cópia (Bronze, referência e warehouse no scratchpad) | (a) 1 byte alterado em `rc_obitos_2022.json` → código 1, `A fonte mudou … rc_obitos/rc_obitos_2022.json (sha256 e6819e45…, referência 9b6a8e89…)`, sem banco criado; (b) Bronze restaurada → código 0, idêntica; (c) referência adulterada → código 1, `Reprodução divergente … tabelas divergentes: dim_municipio (…)`; (d) `sigla_exigida: NAOEXISTE` → gold falha, código 1, `Reconstrução de Silver e Gold falhou (código 1); impressão digital não comparada`, sem "idêntica" |
| 10 | Catálogo (`duckdb_tables`, `duckdb_constraints`, `duckdb_indexes`, `duckdb_columns`) | Silver: 12 tabelas, 12 PK, 12 FK, 13 índices (um em cada uma das 12 FKs + `ux_prestador_chave`); Gold: 3 tabelas, 3 PK, 2 FK, 2 índices (um por FK); tipos da Gold só DECIMAL/INTEGER/SMALLINT/VARCHAR |
| 11 | `recalc.py` (script próprio, `python -I`, só `json` + `fractions` + `duckdb` em leitura) | 144 municípios, **1.440 valores, 0 divergências** (nome, 2 exposições, NV, 2 contagens, 2 taxas); quartis de água e esgoto: 0 divergências; NV/pós/precoce = 371.017 / 1.087 / 1.472; todos os números de `lauda/08` (quartis, Q4 − Q1 exato, Belém, grupos de H3, panorama, top 5) conferem |
| 12 | Leitura de `data/reports/*.json` | `silver_qualidade`: 11 bloqueantes ok, 2 alertas "falhou" (28 municípios sem SINISA; nomes entre fontes), ambos documentados; `gold_qualidade`: 8 bloqueantes ok, medianas 54,63 / 76,735 / 3,26 / 2,595 (D3 resolvida); `gold_fingerprint` = referência |
| 13 | `make test` | **935 passed, 2 skipped, 82 deselected** (102 s), código 0 |
| 14 | `make test-all` | **1017 passed, 2 skipped** (236 s), código 0 |
| 15 | `pytest tests/integration -rs` | **29 passed**, nenhum `SKIPPED` (19 s, inclusive o clone novo) |
| 16 | `pytest --cov=src --cov-report=term-missing` (suíte completa) | **99 %** (2.562 instruções, 24 não cobertas); `fingerprint.py` 99 % (só a linha 551, `sys.exit(main())`); `utils/quality.py` 100 % |
| 17 | `pytest -rs` nos 2 pulos | `test_bronze_edge_cases.py:1001` e `test_config.py:401`: "root lê arquivos sem permissão", justificados em `lauda/07` |
| 18 | Mutante próprio numa cópia do repositório (`git archive`): troca dos componentes `neonatal_precoce` ↔ `pos_neonatal` no `config.yaml` | o pipeline aceita e grava a Gold com outro hash (`0481181c…`); **7 testes de `tests/integration` falham** (conservação, por município, taxas). O oráculo independente do config pega a troca |
| 19 | `sha256sum` da Bronze antes e depois de tudo; `git status --porcelain` / `git status --porcelain data/bronze` | Bronze intacta (11/11 iguais); árvore de trabalho limpa no fim (só este relatório e o `tasks.md`) |
| 20 | Varredura estática de `src/` (AST e grep) | sem `print(`, sem URL, sem `"data/` fixo, sem `eval`/`exec`/`pickle`/`shell=True`/`yaml.load(`; todas as funções com anotação de retorno; uma função > 60 linhas (`gold/load._fato_sql`, quase toda SQL) |

## Requisitos desta change (`reprodutibilidade`)

| Requisito / cenário | Status | Evidência | Motivo / ação |
|---|---|---|---|
| **Impressão digital da Gold** (sha256 por tabela e global, serialização canônica, gravada em `paths.reports`) | ✅ | `src/gold/fingerprint.py` segue a decisão 1 do design à risca: catálogo, ordem alfabética, `json.dumps([[nome, tipo], …])`, linhas por PK, `str(Decimal)`, `null`; versão do DuckDB, data e sha256 do manifesto em `fora_do_hash`. Arquivo gravado no `make all` (cmd 6) | — |
| └ Mesmo conteúdo / Ordem de inserção / Conteúdo diferente / NULL ≠ texto / Tabela ou coluna a mais | ✅ | Testes do tester (tabela em `lauda/07`) e oráculos próprios da serialização; o hash foi o mesmo em `make all`, `make reproduce` e na cópia adversarial (cmds 6, 8, 9b); o mutante (cmd 18) muda o hash | — |
| **Falha ruidosa** (sem PK, tipo não suportado) | ✅ | `primary_key`/`table_columns` levantam `FingerprintError` nomeando `gold.<tabela>` / `gold.<tabela>.<coluna>`; 13 casos de teste | — |
| **Referência versionada** — Referência coerente com a execução | ✅ | `lauda/reproducao.json`: hash global = o de `data/reports/gold_fingerprint.json` (cmd 12); os 10 `bronze_sha256` = manifesto = disco (conferido à parte) | — |
| **Reprodução do zero** — Reprodução idêntica | ✅ | cmd 8 | — |
| └ Reprodução divergente | ✅ | cmd 9c: lista `dim_municipio` e termina com código 1 | — |
| └ Bronze diferente da referência | ✅ | cmd 9a: nomeia o arquivo, diz "possível revisão do IBGE…", não apaga nada e não compara a Gold | — |
| └ Falha da Gold durante a reprodução | ✅ | cmd 9d | — |
| └ Bronze, benchmarks e logs preservados | ✅ | cmd 8 (o log antigo é prefixo do novo) e cmd 19; benchmarks: teste `test_reprodutibilidade__bronze_benchmarks_e_logs_preservados` (no momento do cmd 8, `data/benchmarks/` não existia por causa do `make clean`) | — |
| **Execução completa** — make all a partir do estado limpo | ✅ | cmds 5–6 | — |
| └ Clone novo reproduz a referência | ✅ | `test_reprodutibilidade__clone_novo_reproduz_a_referencia` passou no cmd 15 (clone `--no-local`, proxy fechado, 10 pulados, hash = referência) | — |
| **Conservação de totais** — Óbitos e nascidos (1.087 / 1.472 / 371.017) | ✅ | cmd 11 e `test_conservacao.py` | — |
| └ Contagens e taxas por município | ✅ | cmd 11 (0 divergências; taxas iguais ao arredondamento exato) | — |
| └ Domicílios conservados | ✅ | teste `test_reprodutibilidade__domicilios_conservados` e validações `agua_folhas_somam_total`/`esgoto_folhas_somam_total` = ok | — |
| └ Exposições recalculadas da fonte | ✅ | cmd 11 (fórmulas da spec, 288 valores, 0 divergências); o oráculo não importa `src` (teste estático pela AST) e tem os códigos como constantes; o cmd 18 prova que é independente do config | — |
| └ Contagens por camada | ✅ | cmd 10: 144 / 1.296 / 432 / 56 / 117 / 116 na Silver e 144 / 5 / 144 na Gold | — |
| **Integridade e idempotência** — Integridade genérica | ✅ | cmd 10: 12 PK + 12 FK na Silver e 3 PK + 2 FK na Gold; teste sem órfãos e sem duplicatas exercitando as 14 FKs, com controles positivos | — |
| └ Segunda execução de silver e gold | ✅ | `test_reprodutibilidade__segunda_execucao_de_silver_e_gold` (warehouse, reports e logs em `tmp_path`); o hash também foi o mesmo entre os cmds 6 e 8 | — |
| **Auditoria final do projeto** — Relatório final presente e aprovado | ✅ | este arquivo: sete dimensões e veredito ⚠️ sem ❌ | — |
| **Resumo final do projeto** — Resumo final completo | ✅ | seções (a)–(e) abaixo; os números saem do banco, de `data/reports/*.json` e de `lauda/reproducao.json` | — |
| └ Changes anteriores arquivadas e aprovadas | ✅ | `openspec list`: só esta change está ativa; as 4 estão em `openspec/changes/archive/` com todas as tasks `[x]`. Última seção de cada auditoria: setup "Re-auditoria 1" ✅; bronze "Re-auditoria 1" ✅; silver "Re-auditoria 1" ✅; gold "Veredito final" ⚠️ sem ❌ + "Fechamento de T1" sem ❌ | — |
| Tasks 1.1–1.3, 2.1 | ✅ (2.1 ⚠️ W1) | implementadas e verificadas nos cmds 6–18 | 2.1 está implementada e verificada, mas continua `[ ]` (ver W1) |
| Task 3.1 (revisão da `lauda/`) | ✅ (⚠️ W3) | ver dimensão "Documentação"; os dados brutos de `06` estão transcritos e a aritmética confere; a 3.ª medição confirma a conclusão | `data/benchmarks/*.json` das medições 1 e 2 não existe mais; a transcrição basta (ver "Terceira medição") |
| Nada a mais | ✅ | nenhuma tabela, fonte ou coluna nova; `src/gold/load.py` e `schema.sql` mudaram só pelas ressalvas G1/C3 | — |

## Projeto inteiro — sete dimensões

| Item | Status | Evidência | Motivo / ação exigida |
|---|---|---|---|
| **Código** — legibilidade, funções pequenas, type hints, docstrings | ✅ | cmd 20. Módulos coesos; a única função longa é uma consulta SQL | Observação, sem ação: os 18 verificadores privados em `silver/quality.py` e `gold/quality.py` não têm docstring própria, mas cada um tem `descricao` no registro de validações |
| **Código** — tratamento de erros e logging | ✅ | erros nomeiam o objeto (cmd 9); `logging` em tudo, com caminhos relativos nos logs (R4 da Bronze resolvida); rollback da Silver e da Gold com o erro original preservado | — |
| **Código** — segurança e configuração | ✅ | cmd 20; `subprocess.run` com lista fixa, sem shell; `_quote` só em nomes do catálogo; o zip tem teto de descompactação; tudo vem de `config.yaml`, e o oráculo dos testes é independente dele de propósito | — |
| **Código** — performance | ✅ | pipeline em 1,2 s com a Bronze presente; a impressão digital leva centésimos de segundo; o paralelismo só onde ganha (download) | — |
| **Dados** — Bronze | ✅ | 10 arquivos, 22.464.291 bytes, sha256 = manifesto = referência = blobs; `.gitattributes` com `-text` (`git check-attr`: `text: unset`) | — |
| **Dados** — Silver e Gold contra a fonte | ✅ | cmd 11 (0 divergências), cmd 12 (validações). Ordens de grandeza coerentes: taxa pós-neonatal do PA 2,93‰ e neonatal precoce 3,97‰ (abaixo das estimativas, pelo sub-registro já documentado); exposições entre 7,09–96,92 % e 9,45–99,45 %; 17 municípios com 0 óbito pós-neonatal; nenhum NV = 0 | — |
| **Modelagem** — Silver 3FN, PK/FK/índices/tipos | ✅ | cmd 10: 12 PK, 12 FK, índice explícito em toda FK, contagens INTEGER, percentuais DECIMAL(5,2), anos SMALLINT, código `VARCHAR` (o DuckDB não guarda o comprimento 7; o formato é garantido por `CHECK regexp '15[0-9]{5}'` em `municipio` e pela FK nas demais, como em `lauda/04`) | — |
| **Modelagem** — Gold em star schema | ✅ | fato no grão município com FK para as 2 dimensões e índice em cada FK; taxas DECIMAL(7,2) anuláveis (NV = 0) e o resto NOT NULL | — |
| **Aderência às specs** — 4 specs principais + delta | ✅ | `validate --all --strict` ok; os cenários das changes anteriores continuam cobertos pela suíte (cmd 14); os desta change estão na tabela acima | — |
| **Testes** — cobrem o que importa e podem falhar | ✅ | cmds 13–18; mutação do tester 63/63 nesta change (e rodadas anteriores por change em `lauda/07`); meu mutante semântico morto por 7 testes; nenhum `assert True`; os oráculos independentes recalculam a Bronze e a serialização | — |
| **Documentação** — `lauda/` × código × dados | ✅ (⚠️ W3) | README com o passo a passo final (`setup`/`all`/`reproduce`, o clone já traz a Bronze, `--refresh`, como ler cada falha); `02` (tamanhos, totais por ano, 116 SINISA, sha256 abreviados) = manifesto e oráculo; `04` = catálogo; `05`/`03` descrevem a impressão digital e o `reproduce`; `06`: tempos da Silver e da Gold batem com o log (silver 0,97–1,08 s, gold 0,16–0,17 s) e a aritmética das medições 1 e 2 confere; `07` = meus números (935/2/82; 1017/2; 29/0; 99 %, 2.562/24); `08` = cmd 11 número a número; `09` decisões 46–51 com hipótese e resultado (a 47 registra −0,4753, que é o valor exato) | W3 (06, terceira medição) |
| **Documentação** — `CLAUDE.md` e `RETOMAR.md` (só verificação) | ⚠️ W2 | `CLAUDE.md` é coerente com o código (`sidra.py`: o erro nomeia tabela/arquivo, município, categoria, ano e símbolo; regra de archive; `make all`/`reproduce`). `RETOMAR.md` está desatualizado: ainda lista como "pendente com o usuário" o alinhamento dos símbolos, já resolvido em `b9d9e9a`, e descreve a change atual como "tester escrevendo os testes" | W2 |
| **Gold sem nada sobrando** | ✅ | as 15 colunas das 3 tabelas estão no mapa coluna → hipótese → figura de `lauda/08` e são usadas no `03_gold` (o notebook só lê o esquema `gold`: 0 menções a `silver.`, sem scipy/statsmodels, sem saída de erro) | — |

## Ressalvas abertas de cada change (situação nesta auditoria)

| Change | Ressalva | Situação | Evidência |
|---|---|---|---|
| `setup-projeto` | Nota: `paths.benchmarks` no espelho Makefile ↔ config; 6 ids de fonte obrigatórios | resolvida | resolvida na `ingestao-bronze`; o teste de espelho confere os 4 caminhos |
| `setup-projeto` | Sugestão: prefixo "Configuração inválida" repetido | resolvida | `src/config.py` não repete mais o prefixo |
| `ingestao-bronze` | R0 tasks; R2 `.gitattributes`; R3 log sem teste; R4 caminhos absolutos em logs | resolvidas | tasks `[x]`; `.gitattributes`; `tests/test_ressalvas_auditoria_bronze.py`; logs com `path.name`/`display_path` |
| `ingestao-bronze` | R1 ganho depende da rede | resolvida em `06` (duas medições), mas ver W3 | a 3.ª medição deu 1,26× |
| `ingestao-bronze` | R5 notebook `01_bronze` sem o benchmark (JSON não versionado) | **aberta**, sem ação obrigatória | depois do `make clean`, o notebook mostra "Benchmark ainda não executado"; os números ficam em `06` e neste relatório |
| `limpeza-silver` | O1 (`# pragma: no cover` justificado), O2 (comentário do Makefile), O3 (notebook sem valores fixos), R1 (`CLAUDE.md` × spec) | resolvidas | `sinisa.py:70-73`; Makefile "um teste confere os quatro"; `02_silver` usa `config`; `CLAUDE.md` alterado pelo usuário em `b9d9e9a` |
| `agregacao-gold` | G1 `COALESCE`, D2 Q4 − Q1 exato, D3 mediana única, C3 limites do DDL no config, C5 `src/utils/quality.py`, C6 shim removido, T1 suíte | resolvidas | `load.py:220`; `08` −0,48/+0,68 = cmd 11; relatório com 2,595/76,735; `N_QUANTIS_DDL_GOLD`/`ID_GRUPO_MAX_DDL_GOLD`; nenhum `src.silver` em `src/gold`; `src/silver/db.py` não existe; testes passam |
| `testes-e-auditoria-final` | F1 views fora do hash; F2 esquema vazio tem hash; F3 falha da impressão digital depois do `COMMIT` | aceitas, sem ação | conforme a spec ("tabela ou coluna a mais"); F2 não gera falso "idêntica"; F3 é inalcançável com o DDL atual (testes de esquema) |
| `testes-e-auditoria-final` | W1–W3 (abaixo) | **abertas** | — |

### Ressalvas desta auditoria (⚠️, nenhuma bloqueia)

| # | Item | Evidência | Ação exigida |
|---|---|---|---|
| W1 | Task 2.1 continua `[ ]` em `tasks.md` | `openspec list`: 3/7 antes desta auditoria; 2.1 foi verificada aqui (cmds 14–16: 29 passed / 0 skipped; 1017 passed / 0 falhas; pulos em `lauda/07`) | **Antes do `openspec archive`** (tester ou orquestrador): marcar `[x]` na 2.1. É mecânico e não exige nova rodada |
| W2 | `RETOMAR.md` desatualizado | linhas "Pendente com o usuário: o `CLAUDE.md` diz que `..`/`...`/`X` … viram NULL" e "`testes-e-auditoria-final` … **tester** escrevendo os testes" | **Orquestrador**, no commit do archive: atualizar o estado (5 changes arquivadas, auditoria final ⚠️ sem ❌) e tirar a pendência já resolvida em `b9d9e9a` |
| W3 | `lauda/06` apresenta o ganho como "1,3–1,6×, conforme a rede" | a 3.ª medição (abaixo) deu 1,26× com teto de 1,33 (95 % do teto). A conclusão (as threads escondem quase todo o tempo do IBGE atrás do zip, sempre ≥ 90 % do teto) se mantém | **Coder, opcional** (não exige nova rodada): acrescentar a medição 3 em `06` (dados transcritos abaixo) e escrever "1,26–1,64×", ou manter "≈ 1,3–1,6×" e citar a medição 3 |

### Terceira medição do benchmark (para transcrição em `06`, se a equipe quiser)

`python -m src.bronze.benchmark` com a config copiada para o scratchpad (`paths.*` descartáveis), de 2026-12-02T12:29:55Z
a 12:32:47Z, sessão em nuvem, 10 arquivos, 22.464.291 bytes.

| Configuração | Execução 1 | Execução 2 | Execução 3 | Mediana |
|---|---|---|---|---|
| Sequencial (1 worker) | 33,143 s | 31,911 s | 30,272 s | **31,911 s** |
| Paralelo (6 workers) | 25,030 s | 25,572 s | 25,546 s | **25,546 s** |
| Zip na execução sequencial | 23,818 s | 24,011 s | 23,605 s | 23,818 s |
| Zip na execução paralela | 23,711 s | 24,368 s | 24,181 s | 24,181 s |
| `T − Z` sequencial | 9,33 s | 7,90 s | 6,67 s | **7,90 s** |
| `T − Z` paralelo | 1,32 s | 1,20 s | 1,37 s | **1,32 s** |

Bloco `amdahl`: *Z* = 23,915 s; *S* = 7,890 s; fração serial 0,752; **teto 1,33**; tempo paralelo ÷ zip = 1,06;
`speedup` (razão das medianas) = 1,25. Ganho com o zip fixo na mediana: `(23,915 + 7,90) / (23,915 + 1,32) = 31,82 /
25,23 =` **1,26×**, ou 95 % do teto. Desta vez o zip ficou muito estável (23,6–24,4 s) e os 9 arquivos do IBGE somaram
só ~7,9 s, por isso o teto ficou baixo. Conferi a aritmética das medições 1 e 2 de `06` a partir das tabelas
transcritas: 1,34×/1,39 e 1,64×/1,76, com `T − Z` e razões batendo até a 2.ª casa. **Parecer sobre a task 3.1:** a
transcrição dos dados brutos em `06` basta. Não é preciso versionar o JSON, porque a conta é reproduzível a partir das
tabelas, e a medição nova confirma a conclusão. JSON desta medição:
`/tmp/claude-0/-home-user-isaac-projetofinal/ab544403-851f-5ca2-b7e0-2be356e84c69/scratchpad/reviewer-final/bench/data/benchmarks/bronze_download.json`.

## Resumo final do projeto

### (a) Pergunta, o que a Gold mostra e a análise seguinte

**Pergunta:** nos 144 municípios do Pará, municípios com menor acesso domiciliar à rede geral de água e maior proporção
de esgotamento sanitário precário (Censo 2022) apresentam maior taxa de mortalidade pós-neonatal (óbitos de 28 a 364 dias
por 1.000 nascidos vivos, triênio 2021–2023)?

**Panorama:** 371.017 nascidos vivos registrados, 1.087 óbitos pós-neonatais (taxa agregada 2,93‰) e 1.472 neonatais
precoces (3,97‰). Taxa pós-neonatal municipal: mín. 0, mediana 2,60 e máx. 10,24; 17 municípios com 0 óbito
pós-neonatal e 85 com menos de 5. Todos os números são **descritivos e de taxas registradas** (sub-registro do Registro
Civil, a limitação central). Nenhum teste estatístico foi feito, e nada abaixo é confirmação ou refutação estatística.

- **H1 (água):** taxa agregada pós-neonatal por quartil de `pct_dom_sem_rede_agua`: Q1 3,03 · Q2 3,50 · Q3 2,52 · Q4
  2,56 (Q4 − Q1 = −0,48‰); neonatal precoce: 3,52 · 4,70 · 3,27 · 4,19. Não aparece o gradiente esperado. Sem Belém, Q2
  cai para 3,02, e a ordem se mantém. **Não sustentada descritivamente.** O padrão é compatível com sub-registro maior
  onde o saneamento é pior.
- **H2 (esgoto):** Q1 3,34 · Q2 2,50 · Q3 2,66 · Q4 2,24 (Q4 − Q1 = −1,10‰; neonatal precoce −0,80‰). O gradiente é
  invertido, e sem Belém Q1 continua o maior (3,04). **Não sustentada descritivamente.** Só 14 municípios estão no Q1
  das duas exposições e 16 no Q4 das duas.
- **H3 (prestador):** COSANPA tem n = 51, mediana de % sem rede 59,01 e taxa 2,91; serviço municipal tem 46, 38,02 e
  2,99; empresa privada tem 18, 59,62 e 3,13 (mais "Mais de um prestador" 1 e "Sem informação" 28, só por
  transparência). A COSANPA não fica acima das duas outras no acesso (empatada com a privada) e tem a menor taxa.
  **Não sustentada descritivamente.**
- **Análise que viria em seguida:**
  - Spearman exposição × taxa pós-neonatal e, como contraste, × neonatal precoce.
  - Razão de taxas Q4/Q1 com IC 95 %.
  - Poisson ou binomial negativa de `obitos_pos_neonatal` com offset `log(nascidos_vivos)` (exposição contínua e em
    quartis; as duas exposições juntas em H2; o grupo de prestador como fator, ajustado pelo % sem rede, em H3).
  - Kruskal-Wallis do % sem rede entre os grupos.
  - Suavização bayesiana empírica.
  - Covariáveis socioeconômicas e um indicador de cobertura do registro civil (fora da Gold), sem os quais o gradiente
    invertido não se separa do sub-registro diferencial.

### (b) Datasets usados (10 arquivos da Bronze; URL e sha256 do `data/bronze/manifest.json`, iguais a `lauda/reproducao.json`)

Coleta de 2026-12-01, 19:04 UTC; total de 22.464.291 bytes.

| Arquivo | Bytes | URL | sha256 |
|---|---|---|---|
| `ibge_municipios/ibge_municipios.json` | 59.973 | `https://servicodados.ibge.gov.br/api/v1/localidades/estados/15/municipios` | `734d69f1c4e123d6fa37df6074c361cc5379c57e6f570627b0804ecf63314b9d` |
| `censo2022_agua/censo2022_agua.json` | 1.025.022 | `https://apisidra.ibge.gov.br/values/t/6803/n6/in%20n3%2015/v/381/p/all/c1821/all` | `ce53dd86b3c9dc3fc524b94ce0bb9a6ff5781368a9b3b581ffdb62b7ed1f2025` |
| `censo2022_esgoto/censo2022_esgoto.json` | 505.138 | `https://apisidra.ibge.gov.br/values/t/6805/n6/in%20n3%2015/v/381/p/all/c11558/all` | `003b10c585e2da5408674e7e170864b076ac6fb14073bce18572a0c554bbfa73` |
| `rc_obitos/rc_obitos_2021.json` | 272.992 | `https://apisidra.ibge.gov.br/values/t/2654/n6/in%20n3%2015/v/343/p/2021/c244/0/c1836/0/c2/0/c260/5922,5923,5931,5935/c257/0` | `ef234cbff09e6b0559ddcb172ee4f7c55b97574f1ae6456f1e4aadfaab4bf801` |
| `rc_obitos/rc_obitos_2022.json` | 272.991 | idem, `p/2022` | `9b6a8e89a9f41a1be265d16b121a49ebf7b523113cca82636ce18a35169c2f98` |
| `rc_obitos/rc_obitos_2023.json` | 272.992 | idem, `p/2023` | `05861994ee9ae3d4ffb978ef4a80ae394c6713cc834dff4316d509ed76d68c1a` |
| `rc_nascidos/rc_nascidos_2021.json` | 66.942 | `https://apisidra.ibge.gov.br/values/t/2612/n6/in%20n3%2015/v/218/p/2021/c235/0/c2/0/c237/0/c238/0/c240/0` | `5970fec483ef524058cc62a5351891da74cdc824d8dd7316c8c284dc6f4f5b60` |
| `rc_nascidos/rc_nascidos_2022.json` | 66.938 | idem, `p/2022` | `e1baf1cd2ac058b893e4e76b29165325c43f9fc1ada6e88f59cbfc2c155d7691` |
| `rc_nascidos/rc_nascidos_2023.json` | 66.938 | idem, `p/2023` | `a1833a4f1e39b37c2a3865eb9aaba30d119c6920eab432d20028de388029e344` |
| `sinisa2023/SINISA_Resultados_Ref2023.zip` | 19.854.365 | `https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa/arquivos/SINISA_Resultados_Ref2023.zip` | `1af66e823f534d5f2e513de5c4484cf5c12e8feb727ae602427af1a559bf9fea` |

Do zip, o projeto usa só o membro `SINISA_AGUA_Indicadores_Base Municipal_2023.xlsx`, aba `Atendimento`: 116 municípios
do PA. Nenhuma fonte do DATASUS é usada.

### (c) Tabelas da Silver e da Gold com PK e FK (de `duckdb_constraints()`, banco reconstruído nesta auditoria)

| Esquema.tabela | Linhas | PK | FKs |
|---|---|---|---|
| `silver.municipio` | 144 | `cod_municipio` | — |
| `silver.forma_abastecimento_agua` | 15 | `cod_forma` | — |
| `silver.censo_domicilio_agua` | 2.160 | (`cod_municipio`, `cod_forma`) | `cod_municipio` → `municipio`; `cod_forma` → `forma_abastecimento_agua` |
| `silver.tipo_esgotamento` | 8 | `cod_tipo` | — |
| `silver.censo_domicilio_esgoto` | 1.152 | (`cod_municipio`, `cod_tipo`) | `cod_municipio` → `municipio`; `cod_tipo` → `tipo_esgotamento` |
| `silver.faixa_idade_obito` | 3 | `cod_faixa` | — |
| `silver.obito_infantil` | 1.296 | (`cod_municipio`, `ano`, `cod_faixa`) | `cod_municipio` → `municipio`; `cod_faixa` → `faixa_idade_obito` |
| `silver.nascido_vivo` | 432 | (`cod_municipio`, `ano`) | `cod_municipio` → `municipio` |
| `silver.natureza_juridica` | 4 | `id_natureza` | — |
| `silver.prestador_agua` | 56 | `id_prestador` | `id_natureza` → `natureza_juridica`; `cod_municipio_sede` → `municipio` |
| `silver.municipio_prestador_agua` | 117 | (`cod_municipio`, `id_prestador`, `ano_referencia`) | `cod_municipio` → `municipio`; `id_prestador` → `prestador_agua` |
| `silver.sinisa_atendimento_agua` | 116 | (`cod_municipio`, `ano_referencia`) | `cod_municipio` → `municipio` |
| `gold.dim_municipio` | 144 | `cod_municipio` | — |
| `gold.dim_tipo_prestador_agua` | 5 | `id_tipo_prestador` | — |
| `gold.fato_saneamento_mortalidade` | 144 | `cod_municipio` | `cod_municipio` → `dim_municipio`; `id_tipo_prestador` → `dim_tipo_prestador_agua` |

Totais do catálogo: Silver com 12 PK, 12 FK, 5 UNIQUE, 12 CHECK, 37 NOT NULL e 5.503 linhas; Gold com 3 PK, 2 FK,
1 UNIQUE, 11 CHECK, 13 NOT NULL e 293 linhas. Hashes da Gold: `dim_municipio` `54b42a25…24f8`,
`dim_tipo_prestador_agua` `af854644…a61e`, `fato_saneamento_mortalidade` `b66ca07b…2acc`; global
`1d8dd5be102496bda19ec7d659de6bc18ff7b5cd3f11d30adb31179764622237`.

### (d) Testes e cobertura (rodados por mim nesta auditoria)

- `make test`: **935 passed, 2 skipped, 82 deselected**.
- `make test-all`: **1017 passed, 2 skipped, 0 falhas**. Os 2 pulos são de permissão, que não se reproduz como root;
  estão justificados em `lauda/07`, e o ramo é coberto por outro teste.
- `pytest tests/integration -rs` depois do `make all`: **29 passed, 0 skipped** (conservação, integridade,
  idempotência, referência e clone novo).
- Cobertura da suíte completa: **99 %** de `src/` (2.562 instruções, 24 não cobertas, todas explicadas em `lauda/07`);
  `src/gold/fingerprint.py` 99 %.
- Mutação: 63/63 mutantes mortos pelo tester nesta change. Meu mutante semântico (troca de componentes no config) foi
  morto por 7 testes de integração.

### (e) Pontos da auditoria final e ⚠️ abertas de cada change

- **Pontos fortes:**
  - Reprodução bit a bit da Gold, com prova executável (`make reproduce`).
  - Oráculo de conservação independente do código e do config.
  - Bronze versionada com bytes protegidos.
  - Todas as ressalvas técnicas anteriores resolvidas (G1, D2, D3, C3, C5, C6, O1–O3, R1–R4 e o alinhamento do
    `CLAUDE.md`).
  - Resultados apresentados só de forma descritiva, com as hipóteses v1 intactas.
- **Abertas:**
  - `ingestao-bronze` R5 (notebook `01_bronze` sem o benchmark num clone; sem ação obrigatória).
  - Desta change, W1 (marcar a task 2.1 antes do archive), W2 (atualizar o `RETOMAR.md`) e W3 (3.ª medição em `06`,
    opcional).
  - Observações aceitas: F1–F3.
- **`setup-projeto`, `limpeza-silver` e `agregacao-gold`:** nenhuma ⚠️ aberta.
- **Observação sem ação obrigatória (cmd 18):** a Silver não confere se o `componente` de cada faixa do config bate com
  `idade_min_dias`/`idade_max_dias`. Uma troca no `config.yaml` passa pelo pipeline e só é pega pelos testes de
  integração (o oráculo tem os códigos como constantes). Se a equipe quiser endurecer, a validação cabe no `load_config`.
