# Auditoria — change `agregacao-gold`

- **Data:** 2026-12-02
- **Auditor:** reviewer (modo 2, auditoria completa)
- **Escopo:** implementação commitada em `ccd537c`: `src/gold/**` (`__init__.py`, `load.py`, `quality.py`,
  `schema.sql`), `src/config.py` (seção `gold`), `config.yaml`, `src/utils/db.py` (utilitários movidos) e
  `src/silver/db.py` (reexportação), `notebooks/03_gold.ipynb`, ajuste do `notebooks/02_silver.ipynb` (ressalva O3 da
  Silver), `tests/conftest.py`, `tests/test_layers.py`, `tests/test_pipeline.py`, documentação (`lauda/03`, `04`, `05`,
  `06`, `07`, `08`, `09` decisões 34–45, `README`) e artefatos da change (`openspec/changes/agregacao-gold/`). Dados: Bronze
  versionada em `data/bronze/` (só leitura) e os esquemas `silver`/`gold` de `data/warehouse.duckdb`.
- **Fontes da verdade usadas:** `CLAUDE.md`, `lauda/01_objetivo_e_recorte.md` (hipóteses v1), proposal/design/spec/tasks
  da change.
- **Testes de aceitação do tester:** estão sendo escritos em paralelo. No momento desta auditoria existiam só
  `tests/gold_support.py` e `tests/test_gold_schema.py`, ambos não versionados (ver item T1).

## Comandos rodados (saída resumida)

| # | Comando | Resultado |
|---|---|---|
| 1 | `openspec validate agregacao-gold --strict` | `Change 'agregacao-gold' is valid` |
| 2 | `make run` (1ª vez) | exit 0, 1,2 s. Bronze: 10 arquivos pulados (sha256 confere), 0 requisições. Silver: 12 tabelas, 5.503 linhas. Gold: `dim_municipio` 144, `dim_tipo_prestador_agua` 5, fato 144; as 8 validações bloqueantes `ok`; 0,101 s |
| 3 | `make run` (2ª vez) + hash próprio do conteúdo das 3 tabelas (`python -I scratchpad/dump.py`) | exit 0. Hashes iguais nas duas execuções (`e51b133d…`, `b873eade…`, `a6928e59…`): **idempotente** |
| 4 | catálogo: `duckdb_tables()`, `duckdb_constraints()`, `duckdb_indexes()`, `duckdb_columns()` | Exatamente 3 tabelas, todas com `COMMENT`. PK nas 3. FKs `fato.cod_municipio → dim_municipio` e `fato.id_tipo_prestador → dim_tipo_prestador_agua`. Índices `ix_fato_saneamento_mortalidade_municipio` e `…_tipo_prestador`. UNIQUE em `descricao`. 9 CHECKs no fato, 1 em cada dimensão. Tipos SMALLINT/INTEGER/DECIMAL(5,2)/DECIMAL(7,2) como no design (`VARCHAR(7)` aparece como `VARCHAR` no DuckDB; o formato fica garantido pelo CHECK `15[0-9]{5}` da dimensão mais a FK). As 15 colunas têm comentário não vazio |
| 5 | **recálculo independente da Bronze** (`python -I scratchpad/recalc.py data/bronze`, sem importar `src/`; lê os JSON do SIDRA e o xlsx do SINISA de dentro do zip) | Folhas = Total do SIDRA nos 144 municípios (água e esgoto). NV por ano 126.664 / 122.205 / 122.148; óbitos <1 ano 1.006 / 982 / 1.028. Triênio: NV **371.017**, neonatal precoce **1.472**, pós-neonatal **1.087**. Taxas agregadas do PA 2,93 e 3,97. Nenhum município com NV = 0. SINISA PA: 116 municípios. Grupos 1:51, 2:46, 3:18, 4:1, 5:28 |
| 6 | `python -I scratchpad/compare.py` (recálculo × Gold, município a município) | **0 divergências** em 11 campos × 144 municípios: nome, grupo, os 2 percentuais (half-up a 2 casas), os 2 quartis (`rank*4//144+1` sobre o valor exato com desempate pelo código), NV, os 2 óbitos e as 2 taxas |
| 7 | caso de fronteira dos quartis | Vigia 54,632386 (Q2) e Cumaru do Norte 54,633205 (Q3) ficam ambos 54,63 depois de arredondados. Pelo valor exato a ordem está certa; com o DECIMAL e desempate pelo código os dois trocariam de quartil. No esgoto, Salvaterra/Tucuruí também empatam no arredondado (66,04), mas os dois caem no Q2, então nenhum muda. Bate com a decisão 35 ("1 empate após o arredondamento em cada exposição") |
| 8 | números da `lauda/08` e da `lauda/09` × recálculo | Conferidos: faixas e taxas por quartil; Belém (45.770 NV, 4,28, Q2 água/Q1 esgoto); taxa sem Belém (água Q2 3,02, esgoto Q1 3,04); 14 municípios no Q1 das duas exposições e 16 no Q4 das duas; NV de 145 a 45.770, 48 municípios abaixo de 1.000; 17 municípios com 0 óbito pós-neonatal e 85 com menos de 5; médias simples 2,62 e 3,58; por grupo NV 208.995/92.026/34.511/2.222/33.263 e óbitos 609/275/108/0/95; Breu Branco; 33 Município + 13 Autarquia; 8 empresas privadas; domicílios de 1.323 a 422.975. Divergências de ±0,01 só em diferenças e medianas (itens D2 e D3) |
| 9 | medianas por grupo (H3) | Valor exato (sem arredondar): 59,0076 / 38,0169 / 59,6137. Pandas sobre os valores de 2 casas (notebook): 59,01 / 38,02 (38,015) / 59,62 (59,615). `MEDIAN` do DuckDB sobre DECIMAL: 59,01 / 38,01 / 59,61, porque trunca a média dos dois valores centrais. A mediana municipal da taxa pós-neonatal no relatório é 2,59 (DuckDB), e a exata é 2,5996 |
| 10 | cenários adversariais em cópias do banco (`scratchpad/adversarial.py`, `nq5.py`) | (a) Sigla da COSANPA trocada → `GoldQualityError` que nomeia o prestador, a sigla, a natureza e o grupo; Gold anterior intacta. (b) Prestador único com natureza "Consórcio público" → `GoldDataError` "1500131 Abel Figueiredo: natureza 'Consórcio público'"; Gold intacta. (c) NV = 0 em Abaetetuba → as 2 taxas ficam NULL e as contagens (0, 42, 19) se mantêm. (d) Sem Silver → `GoldInputError` com a lista das tabelas. (e) Município com 0 domicílios → `GoldDataError` que nomeia o município; Gold intacta. (f) `n_quantis = 5` → `ConstraintException` do CHECK 1–4, com ROLLBACK (fato anterior mantido) e nenhum relatório gravado |
| 11 | `make notebooks` | exit 0: `01_bronze`, `02_silver` 1,7 s, `03_gold` 1,8 s. Comparei as saídas célula a célula, normalizando timestamps e durações: 0 diferenças no `01` e no `03` e 1 no `02` (só tempos). **Notebooks restaurados** com `git checkout -- notebooks/` |
| 12 | `03_gold.ipynb` inspecionado | Lê só `gold.*`, o catálogo do DuckDB (`read_only=True`), o `config.yaml` e o relatório da Gold. Não faz requisições de rede, não grava (`CREATE`/`INSERT`) e não usa `print`. Nenhuma célula com erro. As 15 colunas aparecem em figura ou tabela; Figuras 1–5, Tabelas 1–3 e "Análise seguinte" de H1/H2 e de H3 estão presentes |
| 13 | dicionário `lauda/04` × `duckdb_columns().comment` (script) | 15 = 15, **0 diferenças de texto**. Mapa da `lauda/08`: as 15 colunas têm linha |
| 14 | `git log -- lauda/01_objetivo_e_recorte.md` | Só `f28b81b` (first commit): **hipóteses v1 não alteradas** |
| 15 | `make test` | 620 passed, 2 skipped, 40 deselected (29,5 s) |
| 16 | `make test-all` | 706 passed, 2 skipped (70,4 s), já com `tests/test_gold_schema.py` do tester (não versionado) |
| 17 | `pytest -k gold` | 49 passed |

## Itens auditados

| Item | Status | Evidência | Motivo / ação exigida |
|---|---|---|---|
| **S1** Star schema mínimo: 3 tabelas, colunas, tipos, chaves e restrições do design | ✅ | cmd 4; `src/gold/schema.sql` | Igual à tabela "Esquema gold" do design, coluna a coluna. |
| **S2** Índice explícito em cada FK do fato | ✅ | cmd 4 | Os dois índices existem. O índice em `cod_municipio` é redundante com a PK, mas a spec o exige. |
| **S3** Reconstrução idempotente | ✅ | cmd 3 | Hash do conteúdo igual. DDL `DROP SCHEMA … CASCADE` + `INSERT … ORDER BY` com ids fixos. |
| **S4** Grão e cobertura (144 linhas, sem código repetido ou ausente) | ✅ | cmds 2, 6; validação `uma_linha_por_municipio` | — |
| **S5** Exposições: fórmula, DECIMAL(5,2), 0–100, arredondamento meio para longe do zero | ✅ | cmd 6 (0 divergências contra half-up feito à parte) | — |
| **S6** Quartis: `NTILE(4) OVER (ORDER BY pct exato, cod_municipio)`, 36 em cada, ordenados | ✅ | cmds 6, 7 | Caso Vigia × Cumaru do Norte correto pelo valor exato e explicado na decisão 35 e nas faixas "54,63–54,63" do notebook. |
| **S7** Contagens e taxas do triênio, NULL sem NV, conservação de totais | ✅ | cmds 5, 6, 10c | Totais iguais à Bronze. NV = 0 → taxas NULL, contagens mantidas. |
| **S8** Grupo de prestador (5 grupos; sem SINISA = 28; mais de um = 1; COSANPA só se sigla; natureza não mapeada falha) | ✅ | cmds 5, 10a, 10b | Erros nomeiam prestador / município + natureza, como os cenários pedem. |
| **S9** Validações e relatório `gold_qualidade.json` (status e detalhe numérico de cada uma; falha → ROLLBACK) | ✅ | relatório lido; cmd 10 | Cada uma das 8 validações aparece com status e detalhe. Esquema anterior preservado em todas as falhas testadas. |
| **S10** "Nada sem uso": toda coluna usada no notebook e mapeada a hipótese na `lauda/08` | ✅ | cmds 12, 13 | Neonatal tardio, indicador do SINISA, nomes e siglas dos prestadores ficaram fora da Gold, de propósito e documentado. Nenhuma coluna sobrando. |
| **S11** Notebook reexecutável e "somente Gold" | ✅ | cmds 11, 12 | Lê também o relatório JSON da própria camada Gold, que é artefato da Gold e não consulta a outra camada. Aceitável. |
| **S12** Notebook descritivo, sem teste/modelo, com "Análise seguinte" por hipótese | ✅ | cmd 12; células 21 e 26 | Spearman, razão de taxas com IC, Poisson/BN com offset, Kruskal-Wallis, suavização bayesiana empírica e covariáveis aparecem só como próximo passo. Nenhum import de scipy/statsmodels. |
| **R1** Resultado: H1/H2 com gradiente invertido, H3 não sustentada; leitura de sub-registro | ✅ | cmd 8; `lauda/08`; decisão 44 | Os números conferem. O texto diz "não é sustentada **descritivamente**" e chama o resultado nulo ou negativo de inconclusivo, coerente com o item 2 da limitação central de `lauda/01`. Não afirma confirmação nem refutação estatística e não ajusta hipótese depois de ver o dado (decisão 44, alternativa descartada). |
| **R2** Hipóteses inalteradas | ✅ | cmd 14 | O resumo das hipóteses na célula 0 do notebook é fiel a `lauda/01`. |
| **D1** Recálculo independente Bronze → Gold | ✅ | cmds 5, 6 | 0 divergências em 1.584 valores. |
| **D2** Diferenças Q4 − Q1 publicadas | ⚠️ | cmd 8 | `−0,47` (água) e `+0,67` (neonatal precoce, água) vêm da subtração das taxas **já arredondadas**. As diferenças exatas são −0,4754 → **−0,48** e +0,6775 → **+0,68**. O esgoto (−1,10 / −0,80) não muda. Nenhuma conclusão muda. Ação: em `criterio_quartis` (notebook) calcular a diferença sobre Σóbitos/ΣNV sem arredondar e arredondar só no fim, e atualizar `lauda/08` (−0,48 / +0,68). Outra opção é escrever que a diferença é entre taxas arredondadas. |
| **D3** Medianas: pandas no notebook (38,02 / 59,62) × `MEDIAN` do DuckDB no relatório (38,01 / 59,61; taxa municipal 2,59) | ⚠️ | cmd 9 | A divergência é imaterial (0,01 p.p.) e não altera o critério de H3: COSANPA 59,01 fica abaixo do privado de qualquer forma. A `lauda/08` documenta o método das medianas de H3 ("pandas, média dos dois centrais"), mas o "Panorama" mistura medianas do DuckDB, que truncam o meio. A mediana da taxa pós-neonatal sai 2,59, e a exata é 2,60. Nenhum dos dois métodos acerta o valor exato nos dois grupos. Ação: em `src/gold/quality.py` usar `MEDIAN(CAST(col AS DOUBLE))` (ou `quantile_cont` sobre DOUBLE) e arredondar no relatório; depois atualizar o "Panorama" da `lauda/08` e a seção de validações da `lauda/05`. |
| **M1** Modelagem: PK em toda tabela, FK declarada, índices nas FKs, tipos, COMMENTs | ✅ | cmd 4 | Gold desnormalizada de propósito, justificada em `lauda/04` ("Por que não está em 3FN"). |
| **C1** Transação, rollback, erros e logging | ✅ | `src/gold/__init__.py`; cmd 10 | `begin` → checagens → DDL → carga → validações → `commit`/`rollback`. `_rollback_quietly` preserva o erro original. Logging por tabela e por validação, sem `print`. |
| **C2** Nada hardcoded | ✅ | `config.yaml` seção `gold`; grep em `src/gold` | Multiplicador, quantis, grupos, naturezas e sigla vêm do config. Os componentes `neonatal_precoce`/`pos_neonatal` são constantes de domínio da Silver (CHECK), conferidas por `check_inputs`. |
| **C3** CHECKs 1–5 e 1–4 fixos no DDL enquanto `n_quantis` e os ids são configuráveis | ⚠️ | cmd 10f | Bate com o design (os CHECKs estão na spec), e o comentário do `config.yaml` avisa. Mas `n_quantis: 5` (ou um id 6) passa por `load_config` e só falha na carga, com `ConstraintException` crua do DuckDB, sem relatório. Ação: em `_parse_gold`, exigir `n_quantis == 4` e ids em 1–5, ou derivar o limite do DDL, levantando `ConfigError` que nomeie a chave. |
| **C4** Validação de quartis tolera diferença de 1 no tamanho | ✅ | `quality._quantiles` | Com 144 municípios e 4 quartis, o conjunto aceito é {36}, então o cenário "36 em cada" é exigido de fato. A tolerância só vale para totais que não sejam múltiplos de `n_quantis`. Coerente com a decisão 36. |
| **C5** Acoplamento Gold → Silver (`CheckResult`, `blocking_failures`, `write_report`, `BLOQUEANTE`, `STATUS_*` importados de `src.silver.quality`) | ⚠️ | `src/gold/__init__.py`, `src/gold/quality.py` | Funciona e evita duplicar código, mas a Gold passa a depender de um módulo da Silver. É a mesma razão que levou o coder a mover o `db.py` para `src/utils`, e aqui não moveu. Ação (na `testes-e-auditoria-final`): mover esses tipos e funções genéricos para `src/utils/quality.py` (ou `report.py`) e importá-los de lá nas duas camadas. |
| **C6** `src/silver/db.py` mantido só como reexportação | ⚠️ | grep: só `tests/test_silver_real.py`, `test_silver_run.py` e `test_silver_schema.py` ainda importam `src.silver.db` | Shim de compatibilidade usado apenas pelos testes. Ação: trocar os imports dos testes por `src.utils.db` e remover o shim na `testes-e-auditoria-final`. |
| **C7** O3 da Silver (`02_silver` com `"V"` e caminhos da Bronze escritos direto) | ✅ | diff de `ccd537c` no `02_silver.ipynb` | Agora usa `config.source(...)`, `YEAR_PLACEHOLDER`, `s.sidra_campos.valor` e `anos_*` do config. Saídas iguais (cmd 11). Ressalva O3 resolvida. |
| **DOC1** `lauda/08` × banco | ✅ (com D2/D3) | cmd 8 | Mapa coluna → hipótese → figura completo, números conferidos, "Análise seguinte" por hipótese. |
| **DOC2** `lauda/04` (DER, dicionário) × COMMENTs × catálogo | ✅ | cmd 13 | Texto idêntico. DER mermaid coerente. |
| **DOC3** `lauda/05` seção Gold | ✅ | leitura | Passo a passo, tabela de regras → decisões e resultados das validações conferem com o relatório. |
| **DOC4** `lauda/09` decisões 34–45 com hipótese operacional, verificação e resultado | ✅ | leitura; cmd 8 | Cada ação de agregação, junção ou classificação tem hipótese, como verificar, resultado (inclusive "não ocorre nos dados" na 38) e alternativa descartada. |
| **DOC5** `lauda/06` (Gold sem paralelismo, ~0,1 s) | ✅ | relatório `duracao_s` 0,099–0,101 s | — |
| **T1** Testes da change | ⚠️ | cmds 15–17 | Até o fim desta auditoria o tester só tinha entregue `test_gold_schema.py`: catálogo, DDL, restrições e dicionário, 49 testes passando, que podem falhar de verdade. Faltavam os testes de carga sobre a Silver sintética (cenários de percentual, taxa, arredondamento, NV = 0, grupos, natureza não mapeada, sigla), das validações e do relatório, da idempotência, da integração com contagem por grupo, de "Colunas rastreáveis" e "Somente Gold" no notebook, e da config `gold` (grupo sem id → `ConfigError`). As tasks 1.1–4.1 estão marcadas `[x]` com a verificação por teste ainda pendente do tester. Todos os cenários conferi à mão (cmds 3, 6, 10, 12, 13) e o comportamento está correto. Ação: **o archive fica condicionado** à suíte do tester cobrindo esses cenários e passando em `make test-all`. Basta conferir; não precisa de nova rodada do reviewer, a menos que algum teste revele defeito. |

## Veredito final

**⚠️ Aprovado com ressalvas.** Nenhum bloqueio. A Gold reproduz a Bronze sem divergência (recálculo independente,
1.584 valores), atende à spec exatamente (3 tabelas, 15 colunas, PK/FK/índices/CHECK/COMMENT, 8 validações
bloqueantes com rollback), é idempotente e não tem coluna sem uso. O notebook e a `lauda/08` apresentam o resultado
(gradiente invertido em H1/H2, H3 não sustentada) de forma só descritiva, com a análise seguinte de cada hipótese e as
hipóteses v1 intactas.

Ressalvas a registrar, sem nova rodada:
- **D2**: diferenças Q4 − Q1 calculadas sobre taxas arredondadas (−0,47 / +0,67 contra −0,48 / +0,68 exatos).
- **D3**: medianas por métodos diferentes (pandas × `MEDIAN` sobre DECIMAL, que trunca).
- **C3**: config aceita `n_quantis`/ids fora dos CHECKs do DDL.
- **C5**: Gold importa as primitivas de relatório de `src.silver.quality`.
- **C6**: shim `src/silver/db.py` mantido só por causa de testes.
- **T1**: suíte do tester incompleta no momento da auditoria; o archive depende dela completa e verde.

## Fechamento de T1 (orquestrador, 2026-12-02)

Suíte de aceitação do tester entregue e verde: `make test` 803 passed, 2 skipped, 2 xfailed; `make test-all` 862
passed, 2 skipped, 2 xfailed; cobertura de `src/gold/` 100 %; mutação 73/75 (2 equivalentes). Todos os cenários da
spec têm `test_agregacao_gold__<cenario>`. O tester achou o defeito latente **G1** (`SUM … FILTER` sem `COALESCE` em
`src/gold/load.py` → NOT NULL em vez de 0,00 quando a Silver não tem nenhuma linha das categorias contadas; inalcançável
no pipeline porque a validação de cobertura da Silver exige todas as categorias), marcado como `xfail` estrito, e
confirmou D2, D3 e C3. Condição de archive atendida. G1, D2, D3, C3, C5 e C6 seguem para a rodada do coder da
`testes-e-auditoria-final` e serão conferidos na auditoria final.
