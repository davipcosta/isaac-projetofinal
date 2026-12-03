# Auditoria — change `limpeza-silver`

- **Data:** 2026-12-01
- **Auditor:** reviewer (modo 2 — auditoria completa)
- **Escopo:** implementação commitada em `8388a30` (`src/silver/**`, `src/config.py` seção `silver`, `config.yaml`,
  `Makefile`, `notebooks/02_silver.ipynb`, `tests/silver_support.py`, ajustes em `tests/conftest.py`,
  `tests/test_pipeline.py`, `tests/test_layers.py`), documentação (`lauda/03`, `04`, `05`, `06`, `09`, `README`) e
  artefatos da change (`openspec/changes/limpeza-silver/`). Dados: Bronze versionada em `data/bronze/` (só leitura) e o
  esquema `silver` de `data/warehouse.duckdb`.
- **Fontes da verdade usadas:** `CLAUDE.md`, `lauda/01_objetivo_e_recorte.md` (hipóteses v1), spec/design/tasks da change.
- **Testes de aceitação do tester:** escritos em paralelo; no momento desta auditoria só existia
  `tests/test_silver_leitores.py` (não versionado, em andamento). Ver item T1.

## Comandos rodados (saída resumida)

| # | Comando | Resultado |
|---|---|---|
| 1 | `openspec validate limpeza-silver --strict` | `Change 'limpeza-silver' is valid` |
| 2 | `python -I scratchpad/recalc.py data/bronze` (script próprio, sem importar `src/`) | 144 municípios; único símbolo não numérico `-` (414 água, 15 esgoto, 186/210/196 óbitos, 0 nascidos); 0 municípios com folhas ≠ total (água e esgoto); 46290 = 72110 + 72111 em todos; total PA 2.444.319 domicílios; 72144 = 1.195.348; precário = 1.292.566; 0 divergências componentes × "<1 ano" (432 pares); PA <1 ano 1.006/982/1.028; nascidos 126.664/122.205/122.148; SINISA PA 116 linhas, códigos todos `int`, IAG0004 112 números (0–100, nenhum com > 2 casas) + 4 "Não Calc.- Regra 2 Não Atend."; 117 vínculos, 56 prestadores (47 locais + 9 regionais), 6 SAAE homônimas, só Breu Branco com 2 prestadores; concordância: n = 112, Spearman 0,4426, Pearson 0,4367, mediana SINISA − Censo −14,5615 p.p., 11 zeros, 85 abaixo do Censo |
| 3 | `python -I scratchpad/celldiff.py` (DuckDB × Bronze célula a célula) | 0 divergências em `censo_domicilio_agua` (2.160), `censo_domicilio_esgoto` (1.152), `obito_infantil` (1.296), `nascido_vivo` (432); `municipio` idêntico à API; nenhum total/subtotal gravado; 15 zeros no esgoto = 15 `-`; 533 zeros nas faixas gravadas de óbitos; `natureza_juridica` ids 1–4 em ordem alfabética; COSANPA 1 prestador / 52 vínculos; todo prestador local tem vínculo com a própria sede; nenhum prestador sem vínculo |
| 4 | `python -I scratchpad/pct.py` | 112 percentuais do SINISA idênticos à planilha (0 divergências após `DECIMAL(5,2)`); chaves iguais |
| 5 | `python -I scratchpad/claims.py` | confere afirmações da `lauda/09`: 5.243 linhas de dados (5.241 int, 1 vazio, 1 texto); linha 9 = "Percentual", linha 10 = "IAG0004"; 100 float + 12 int; "Dados Não Inf." 4× só fora do PA; 51 nomes distintos se a chave fosse só o nome; siglas SAAE 9×, PMA/PMB 4×, PMC/PMTA 2×; sigla `'1506401'` em Santa Cruz do Arari e `' SAAE'` em Curuçá; zeros do SINISA com Censo 12,4–84,7% |
| 6 | catálogo: `duckdb_constraints()`, `duckdb_indexes()`, `information_schema.columns` | 12 tabelas; PK em todas; 14 FKs exatamente como no design; 12 índices `ix_*` (um por coluna de FK) + `ux_prestador_chave`; CHECKs do design; tipos corretos (`VARCHAR(7)` aparece como `VARCHAR`, ver M3) |
| 7 | dicionário `lauda/04` × `information_schema.columns` (script) | 40 colunas no documento = 40 no banco, mesmos tipos; 0 sobrando de cada lado |
| 8 | sondas de restrição numa cópia do banco | rejeitados: FK órfã `1599999`, PK duplicada em `nascido_vivo`, regional duplicado (`ux_prestador_chave`), código de 6 e de 8 dígitos, `pct` 100,01, ano 2024, componente inválido, `DELETE` de município referenciado; aceito: autarquia homônima com outra sede |
| 9 | Silver 2× num banco de rascunho (`--config` com `paths` no scratchpad) | exit 0 nas duas; hash do conteúdo **e da ordem física** das 12 tabelas idêntico (`49b908164173c161`); 5 execuções extras: arquivo não cresce indefinidamente |
| 10 | rollback: tabela-marcador em `silver` + `municipios_esperados: 145` | exit 1, erro nomeia `municipios_esperados`; relatório `status: falhou`, `esquema_gravado: false`; marcador **continua** no banco (esquema anterior intacto; `DROP SCHEMA … CASCADE` desfeito) |
| 11 | Bronze de rascunho com `X` e `...` (manifesto ajustado) | `SidraFormatError: SIDRA 6805 (…): 2 valor(es) … município 1500107, categoria 72112, ano 2022: símbolo 'X'; … categoria 72115 … símbolo '...'` |
| 12 | Bronze de rascunho sem `rc_nascidos_2022.json` | `BronzeInputError: … a Silver não foi alterada … rc_nascidos/rc_nascidos_2022.json (arquivo não encontrado)`; marcador mantido |
| 13 | `load_config` com mutações da seção `silver` | `ConfigError` nomeando a chave para: categoria sem `rede_geral_principal`/`precario`, componente inválido, fonte inexistente, símbolo negativo, subtotal repetido como folha, limiar > 1 |
| 14 | `make run` | Bronze: 10 pulados, 0 requisições; Silver: 12 tabelas, 5.503 linhas, 0,649 s; Gold vazia; exit 0 |
| 15 | `make notebooks` | `01_bronze` 0,9 s, `02_silver` 1,7 s, exit 0, 0 células com erro; sem `CREATE TABLE`/`INSERT`/`print`. Notebooks restaurados com `git checkout` depois (só mudaram timestamps e a ordem de um `string_agg`, ver M5) |
| 16 | `make test` | 339 passed, 2 skipped, 20 deselected (14,6 s) — antes dos testes do tester |
| 17 | `make test-all` | 359 passed, 2 skipped (33,7 s) |
| 18 | `pytest tests/test_silver_leitores.py` (em andamento, não versionado) | 92 passed (37 funções) |
| 19 | `pytest -q -rf` (suíte inteira, já com `test_silver_leitores.py` e `test_silver_transform.py` do tester, não versionados) | **4 failed**, 502 passed, 2 skipped: `test_sinisa_sigla_vazia_num_municipio_e_preenchida_noutro_vira_nula_na_transformacao`, `test_sinisa_natureza_vazia_num_municipio_falha_com_erro_que_nomeia_o_municipio`, `test_sigla_ausente_vira_nula_e_sigla_parcial_alinha` (`AttributeError: 'float' object has no attribute 'split'` em `transform.py:261`) e `test_execucao_pipeline__instalacao_do_zero` (roda a suíte numa cópia e cai nos mesmos testes) |
| 20 | reprodução própria, sem os testes do tester: `sinisa_tables` sobre 2 linhas do SINISA, uma com `sigla=None` | `pandas 3.1.2`; colunas de texto com `StringDtype(storage='python', na_value=nan)`; `f.loc[1,'sigla']` → `nan`; `AttributeError: 'float' object has no attribute 'split'`. **Defeito confirmado** (item B1) |

## Itens auditados

| Item | Status | Evidência | Motivo / ação exigida |
|---|---|---|---|
| **C1** Aderência à spec — requisitos e cenários | ✅ | Cmds 6, 8–13; leitura de `src/silver/**` | Todos os 11 requisitos têm implementação: reconstrução idempotente, Bronze ausente antes do banco, catálogo, FK órfã, PK duplicada, código numérico, linhas técnicas, filtro UF, município desconhecido, traço = 0, símbolo inesperado, só folhas, soma = total, classificação, componentes, cobertura 1.296/432, prestadores (dois prestadores, partes desalinhadas, COSANPA única, homônimas, regional repetido, sede ⇔ natureza, NFC), indicador "Não Calc."/numérico, relatório e notebook. Acréscimos (alerta `nomes_municipio_entre_fontes`, conferência de rótulos/categorias do SIDRA, coberturas de água/esgoto) seguem a meta do design ("falhas ruidosas") e estão registrados nas decisões 27 e 29: aceitos. |
| **B1** Célula vazia do SINISA (sigla ou natureza) | ❌ | Cmds 19–20; `src/silver/transform.py:257-261` (`_split`) | **Defeito em regra declarada.** Com pandas 3.1.2, `pd.DataFrame.from_records` em `read_atendimento` infere `StringDtype(na_value=nan)` nas colunas de texto, e o `None` de uma célula vazia vira `nan` (float). `_split` só testa `text is None`, por isso `text.split(...)` levanta `AttributeError: 'float' object has no attribute 'split'`. Efeitos: (a) sigla vazia num município, com outros municípios preenchidos, derruba a camada em vez de virar NULL, o que contraria o design §6 ("a sigla pode faltar; nesse caso fica NULL"), a `lauda/05` ("Sigla vazia vira NULL"), o dicionário da `lauda/04` e a docstring do leitor; (b) natureza ou nome vazio gera `AttributeError` genérico em vez do `SilverDataError` que nomeia o município (o ramo `if not nomes or not naturezas` nunca é alcançado). A Bronze atual não tem célula vazia (0 siglas nulas), então os dados gravados estão certos, mas a regra documentada não funciona. **Ação (coder):** tratar ausente como vazio na fronteira do leitor, por exemplo construindo o DataFrame do SINISA com `dtype=object` nas colunas de texto ou usando `pd.isna(text)` em `_split`, e conferir os outros pontos que testam `is None` sobre colunas de DataFrame. Verificação: os testes do tester `test_sinisa_sigla_vazia_num_municipio_e_preenchida_noutro_vira_nula_na_transformacao`, `test_sinisa_natureza_vazia_num_municipio_falha_com_erro_que_nomeia_o_municipio` e `test_sigla_ausente_vira_nula_e_sigla_parcial_alinha` passam, e `test_execucao_pipeline__instalacao_do_zero` também (ele roda a suíte numa cópia e falha pelo mesmo motivo). |
| **C2** Transação e rollback | ✅ | Cmds 10, 12 | DDL + carga + validações numa transação; bloqueante → relatório gravado + `ROLLBACK`; exceção → `_rollback_quietly` + re-raise; Bronze inválida falha antes de abrir o banco. |
| **C3** Idempotência e determinismo | ✅ | Cmd 9 | Conteúdo e ordem idênticos entre execuções; ids substitutos por `ROW_NUMBER()` sobre chave natural ordenada. |
| **C4** Config sem hardcode | ✅ | `grep` em `src/silver` | Códigos, rótulos, marcações, colunas, símbolos e limiares vêm do `config.yaml`. Os literais `2021–2023`, `2023` e `15[0-9]{5}` do `schema.sql` são os exigidos pelo design (CHECKs) e falham ruidosamente se o config divergir. |
| **C5** Logging, type hints, docstrings, erros | ✅ | leitura do código | Sem `print`; exceções específicas por fonte com arquivo/linha/célula na mensagem; funções pequenas e documentadas. |
| **C6** Segurança da leitura de dados baixados | ⚠️ | `readers/sinisa.py`, `requirements.txt` | Zip lido em memória sem extrair, `openpyxl` `read_only=True, data_only=True`, nada executado; `json.loads` nos JSON. Ressalva **S1**: `archive.read(info)` não limita o tamanho descompactado do membro (o real tem 3,16 MB). Ação: conferir `info.file_size` contra um teto configurável antes de ler (defesa contra zip bomb numa recoleta). Não bloqueia: a Bronze é versionada e conferida por sha256. |
| **M1** 3FN | ✅ | `lauda/04` §3FN; catálogo | Listas separadas em linhas (1FN); atributos de categoria/município nas entidades próprias (2FN); natureza via prestador, classificações na categoria, nenhum derivado gravado (3FN). |
| **M2** PK, FK, índices | ✅ | Cmd 6 | 12/12 tabelas com PK; 14 FKs = design; 12 índices explícitos, um por coluna de FK, + índice único da chave natural do prestador. |
| **M3** Tipos; `VARCHAR(7)` não imposto pelo DuckDB | ✅ | Cmds 6, 8 | O catálogo mostra `VARCHAR`; o `CHECK regexp_full_match('15[0-9]{5}')` em `municipio` + FK de **toda** coluna de código para `municipio` (inclusive `cod_municipio_sede`) garante 7 dígitos/UF 15 em todas as tabelas (sondas de 6 e 8 dígitos rejeitadas). Parecer: solução correta. Ver D1 sobre a redação da documentação. |
| **M4** Chave do prestador (nome, sede) — decisão 22 | ✅ | Cmds 2, 3, 5, 8 | Verificado: 6 autarquias "Serviço Autônomo de Água e Esgoto" distintas (Baião, Cametá, Canaã dos Carajás, Curuçá, Gurupá, Primavera); só pelo nome seriam 51 prestadores e um SAAE fictício com 6 municípios. `ux_prestador_chave` com `COALESCE` cobre o caso NULL. Decisão correta e já prevista no design aprovado. |
| **D-dados1** Censo (água, esgoto) | ✅ | Cmds 2, 3 | Folhas = total em 144/144; total PA 2.444.319 nas duas tabelas (mesmo universo de domicílios); subtotais descartados; zeros = `-`. |
| **D-dados2** Registro Civil | ✅ | Cmds 2, 3 | 0 divergências célula a célula; componentes somam "<1 ano"; nascidos min 43, mediana 481, máx 16.000 (Belém); nenhum município com 0 nascidos; pós-neonatal triênio PA 1.087 óbitos / 371.017 nascidos ≈ 2,93 ‰ (registrado; sub-registro já é a limitação central). |
| **D-dados3** SINISA | ✅ | Cmds 2–5 | 116 municípios, 117 vínculos, 56 prestadores, 4 naturezas, 112 percentuais idênticos à planilha, 4 NULL com status. |
| **H1** Decisão 26 (SINISA × Censo) contra `lauda/01` | ✅ | `lauda/01` (tabela de variáveis e H1–H3); relatório | Números conferidos (Spearman 0,44; mediana −14,6 p.p.; 11 zeros, todos prestador municipal/autarquia, Censo 12–85%). **Não altera hipótese:** em `lauda/01`, H1 e H2 já são definidas só com o Censo (6803, 6805) e o SINISA entra só como `tipo_prestador_agua` (H3); a proposta aprovada já dizia que o indicador servia "só para validar a medida do Censo". A decisão confirma o desenho original; não precisa ir ao usuário. Sugestão (não exigida nesta change): levar o achado às limitações de H3 em `08_resultados_gold.md` na change `agregacao-gold` (qualidade do SINISA para prestadores municipais). |
| **H2** `paths.reports` (decisão 31) | ✅ | `config.yaml`, `Makefile`, cmd 14 | Arquivo final = o da proposta (`data/reports/silver_qualidade.json`); proposta/design atualizados; `make clean` limpa `REPORTS_DIR`. Ver T2 (teste de espelho do Makefile). |
| **H3** Divergência `CLAUDE.md` × spec sobre `..`/`...`/`X` | ⚠️ | `CLAUDE.md` ("NULL com motivo"); spec "Símbolo inesperado" (parar); cmd 11 | Parecer: o coder fez certo ao seguir a spec aprovada. Parar é a opção conservadora, porque não inventa dado e não tira município da Gold sem ninguém ver, e na Bronze de 2026-12-01 nenhum desses símbolos ocorre (cmd 2), então o resultado é o mesmo. Ressalva **R1**: a divergência continua escrita nas duas fontes de regra. Ação: **levar ao usuário** a troca, no `CLAUDE.md`, de "→ NULL com motivo" por "→ interrompe a Silver; tratamento decidido e registrado quando ocorrer" (só o usuário altera o `CLAUDE.md`). Até lá a decisão 15 da `lauda/09` documenta a escolha. |
| **SP1** Spec × implementação (texto) | ⚠️ | spec, cenário "Linhas técnicas abaixo do cabeçalho do SINISA"; design §5 corrigido; decisão 19 | Ressalva **R2**: o cenário ainda diz que abaixo do cabeçalho há "uma linha vazia", e a decisão 19 mostrou que é uma linha de unidades ("Percentual"). O comportamento está certo. Ação antes do archive: trocar "uma linha vazia" por "uma linha de unidades" no delta `specs/modelo-silver/spec.md`, para a spec principal não herdar a premissa errada. |
| **SP2** Edição de design/proposal/tasks depois da aprovação | ✅ | `git show 8388a30 -- openspec/` | Só correção factual (design §5), registro do caminho do relatório (§7/proposal) e checkboxes. Nenhum requisito mudou. |
| **D1** `lauda/04` | ⚠️ | `lauda/04` §Convenções, cmd 7 | Dicionário = catálogo (40/40). Ressalva **R3**: a linha "Código do município" diz que o `CHECK` está "em **todas** as tabelas", mas ele está só em `municipio`, e as demais tabelas ficam cobertas pela FK. Ação: corrigir a redação para "CHECK em `municipio`; nas demais tabelas, garantido pela FK para `municipio`". |
| **D2** `lauda/05` | ✅ | leitura × cmds 2–5 | Regras por fonte, descartes e tabela de validações coerentes com o código e com o relatório (11 bloqueantes + 4 alertas; números conferidos). |
| **D3** `lauda/06` | ✅ | cmds 9, 14 | ~0,6 s medidos (0,55–0,65 s nas minhas execuções); justificativa de não paralelizar coerente com o design. |
| **D4** `lauda/09` (15–31) | ✅ | cmds 2, 3, 5 | Toda ação tem hipótese, verificação, resultado e alternativa. Hipóteses erradas registradas como tal (19 parcialmente, 22). Todos os números que conferi batem: 5.503 linhas, 533 zeros, 51 nomes, siglas repetidas, 100 float + 12 int, lista "Não Calc." e Tucuruí 0 × 84,7. |
| **N1** Notebook `02_silver.ipynb` | ⚠️ | cmd 15; inspeção das células | Executa sem erro, só chama `src` e consulta/exibe (sem DDL/DML). Ressalva **R4**: a célula da decisão 23 usa `string_agg(DISTINCT p.nome, '; ')` sem `ORDER BY`, e a saída muda a cada execução (diff entre `make notebooks` seguidos). Ação: usar `string_agg(DISTINCT p.nome, '; ' ORDER BY p.nome)`. |
| **T1** Testes da change | ⚠️ pendente | cmds 16–20 | Os testes versionados passam (359 + 2 skipped), e o `silver_support.py` do coder monta uma Bronze sintética coerente que roda a Silver de ponta a ponta no `test_pipeline`. A suíte de aceitação do tester ainda estava em andamento (`test_silver_leitores.py`, `test_silver_transform.py`, não versionados). Os testes já escritos **falham de verdade**: acharam o defeito B1, que eu reproduzi por conta própria, e os outros passam. Faltam DDL/catálogo, transformações (folhas, componentes, prestadores), validações/relatório, idempotência e notebook. **Condição do archive:** suíte do tester completa, versionada e verde em `make test`/`make test-all`, cobrindo todos os cenários da spec (as tasks 1.1–5.1 citam testes que ainda não existem no repositório). Não exige nova rodada do coder. |
| **T2** Teste de espelho do Makefile | ⚠️ | `tests/test_project_files.py:284` | Ressalva **R5**: o comentário do Makefile diz que "um teste confere os três primeiros", e `REPORTS_DIR` × `paths.reports` não é conferido. Ação (tester): incluir `REPORTS_DIR` no teste de espelho e no de `make clean`. |
| **G1** Gold | n/a | — | A change não cria Gold. Nota para a `agregacao-gold`: `DROP SCHEMA silver CASCADE` vai derrubar ou invalidar objetos da Gold que dependam da Silver, então a Gold tem de ser reconstruída depois da Silver na mesma execução. |

## Veredito final

**❌ Bloqueado (1 item).** Dados, modelagem (3FN, PK/FK/índices), transação/rollback, idempotência e documentação
estão corretos e foram conferidos contra a Bronze com scripts próprios. O que bloqueia é um defeito de código numa
regra declarada:

- **B1:** célula vazia do SINISA (sigla, natureza ou nome) vira `nan` no DataFrame do pandas 3 e derruba a camada com
  `AttributeError` em `transform._split`. Pelo design, a sigla vazia deveria virar NULL, e a natureza vazia deveria dar
  `SilverDataError` que nomeia o município. **Ação (coder):** tratar ausente como vazio no leitor/`_split` (`dtype=object`
  ou `pd.isna`) e fazer passar os 3 testes do tester citados em B1, mais `test_execucao_pipeline__instalacao_do_zero`.
  Na re-auditoria só reconfiro B1 e a suíte; o resto não precisa ser refeito se só `src/silver/transform.py` e/ou
  `src/silver/readers/sinisa.py` mudarem.

Ressalvas (registradas; não geram rodada própria):

- **R1:** levar ao usuário o alinhamento do `CLAUDE.md` sobre `..`/`...`/`X` (a spec aprovada manda parar a camada).
- **R2:** corrigir "uma linha vazia" no cenário de linhas técnicas do delta da spec, antes do archive.
- **R3:** corrigir em `lauda/04` a frase "CHECK em todas as tabelas" (o CHECK está em `municipio` e a FK cobre as demais).
- **R4:** `ORDER BY` no `string_agg` da célula da decisão 23 do notebook.
- **R5 / T1:** archive só depois que a suíte de aceitação do tester estiver completa e verde, incluindo `REPORTS_DIR` no teste de espelho do Makefile.
- **S1:** teto de tamanho descompactado do membro do zip, configurável (endurecimento).

## Re-auditoria 1

- **Data:** 2026-12-01/02 (a sessão foi interrompida e retomada; o repositório não mudou entre as duas partes).
- **Escopo:** correções do coder em `1346500` (B1, causa original da violação de restrição na carga — chamada aqui de
  D2 —, S1, R2, R3, R4, decisões 32–33) e suíte de aceitação do tester em `18d43b2`. Repositório em `18d43b2`, sem
  mudanças pendentes.

### Comandos rodados (saída resumida)

| # | Comando | Resultado |
|---|---|---|
| 1 | `make test` | **620 passed**, 2 skipped, 40 deselected (29,7 s) |
| 2 | `make test-all` | **660 passed**, 2 skipped (66,3 s) |
| 3 | reprodução própria do B1: planilha `.xlsx` gerada em memória → `read_atendimento` → `sinisa_tables` | sigla vazia → prestador com `sigla = None`; natureza vazia → `SilverDataError: …, linha 10, município 1504208 (Marabá): natureza jurídica ou nome do prestador vazio`; indicador vazio → `SilverDataError … indicador vazio ou não numérico (None)` |
| 4 | mutante B1 numa cópia de `src/` e `tests/` no scratchpad (volta `from_records` sem `dtype=object` e `_split` só com `is None`) | 3 testes falham (`test_sinisa_sigla_vazia_…`, `test_sinisa_natureza_vazia_…`, `test_sigla_ausente_vira_nula_…`), ou seja, a correção está protegida |
| 5 | mutante D2 na cópia (volta o `try/finally: con.unregister("src")` em `load._insert`) | `test_violacao_de_restricao_na_carga_e_o_erro_levantado` falha, ou seja, a correção está protegida |
| 6 | Silver 2× num banco de rascunho com o `config.yaml` atual | exit 0 nas duas; hash do conteúdo e da ordem física = `49b908164173c161`, **igual** ao da 1ª auditoria |
| 7 | `celldiff.py` e `pct.py` (scripts próprios, `python -I`) sobre esse banco | 0 divergências em água, esgoto, óbitos, nascidos e municípios; 112 percentuais iguais à planilha; COSANPA 52 vínculos; 0 siglas nulas |
| 8 | `make run` / `make notebooks` | exit 0 / exit 0. Entre execuções, o diff do `02_silver.ipynb` agora é só de timestamps e durações (R4 resolvido). Notebooks restaurados com `git checkout` |
| 9 | varredura cenário × teste (30 cenários da spec, nome do cenário em slug contra os nomes dos testes, conferida à mão) | 30/30 cenários com teste; "Rede geral como forma principal" está em `test_silver_run.py::test_limpeza_silver__rede_geral_principal` |
| 10 | inspeção de `src/silver/readers/sinisa.py`, `load.py`, `transform.py`, `config.yaml`, spec, `lauda/04`, `lauda/09` (32–33), `tests/test_project_files.py` | ver tabela abaixo |

### Itens

| Item | Status | Evidência | Motivo / ação |
|---|---|---|---|
| **B1** Célula vazia do SINISA | ✅ | Cmds 1–4 | `dtype=object` no leitor e `_split` tolerante a `nan`; os 3 testes do tester passam e falham no mutante; reproduzido de forma independente; decisão 33 registra a hipótese errada. |
| **D2** Causa original escondida pelo `finally` | ✅ | Cmd 5; `load._insert` | Sem o `finally`, a `ConstraintException` chega ao chamador, que faz rollback e fecha a conexão (a visão `src` some com ela). Teste dedicado, que falha no mutante. |
| **S1** Teto do membro do zip | ✅ | `read_member(max_bytes)`, `silver.sinisa.max_bytes_membro = 52428800`, `ConfigError` se faltar (constatado no cmd 6 com um config antigo) | Confere `ZipInfo.file_size` antes de descompactar e lê no máximo teto + 1. Decisão 32. |
| **R2** Texto do cenário | ✅ | spec, linha 44 | "uma linha de unidades (código e UF vazios, "Percentual" …)". |
| **R3** `lauda/04` | ✅ | `lauda/04`, linhas 14 e 99 | CHECK em `municipio`; demais tabelas garantidas pela FK. |
| **R4** `ORDER BY` no notebook | ✅ | Cmd 8 | `string_agg(DISTINCT p.nome, '; ' ORDER BY p.nome)`; saída estável. |
| **T1** Suíte de aceitação completa, versionada e verde | ✅ | Cmds 1, 2, 9; `lauda/07_testes.md` §limpeza-silver | 5 arquivos `test_silver_*` versionados (leitores, transform, schema, run e real/integration); 30/30 cenários; os testes acharam um defeito real (B1); mutantes B1/D2 capturados. |
| **R5** `REPORTS_DIR` no teste de espelho | ✅ | `tests/test_project_files.py:272-275` | `$(REPORTS_DIR)` conferido no espelho e no `make clean`. |
| **O1** Ramo `sinisa.py:71` ("passou do teto ao descompactar") inalcançável com o `zipfile` da stdlib | ⚠️ | observação do tester; leitura do código | Parecer: aceitável como defesa em profundidade. O `ZipExtFile` não devolve mais que `file_size` e dá CRC/`BadZipFile` se o cabeçalho mentir, então o ramo só seria alcançado com outra implementação de zip. Ação opcional: marcar com `# pragma: no cover` e um comentário dizendo por que não é coberto, ou removê-lo. Não bloqueia. |
| **O2** Comentário do Makefile diz "um teste confere os três primeiros" | ⚠️ | `Makefile`, linha 2 | O teste agora confere os quatro (`REPORTS_DIR` incluído). Ação: trocar por "um teste confere os quatro" na próxima change que tocar o Makefile. |
| **O3** Notebook `02_silver` com o campo `"V"` e os caminhos da Bronze escritos direto | ⚠️ | células das decisões 15 e 29 | Só exibição (evidência das decisões), sem efeito no pipeline, mas contraria "nada hardcoded". Ação: usar `config.silver.sidra_campos.valor` e `config.paths.bronze / src.id / src.filename` (via `config.source(...)`) na próxima change que tocar o notebook (ou na `testes-e-auditoria-final`). |
| **R1** `CLAUDE.md` × spec sobre `..`/`...`/`X` | ⚠️ (mantida) | — | Continua pendente com o usuário, porque só ele altera o `CLAUDE.md`. Não bloqueia: a spec aprovada e a decisão 15 documentam o comportamento. |

### Veredito da re-auditoria 1

**✅ Aprovado.** O bloqueio B1 foi corrigido e está protegido por testes que falham no mutante; a correção D2 e o
endurecimento S1 conferem; R2–R5 estão resolvidos. A suíte de aceitação está completa, versionada e verde
(620 passed em `make test`; 660 passed em `make test-all`). A Silver sobre a Bronze real continua idêntica à da 1ª
auditoria (mesmo hash, 0 divergências célula a célula). Ressalvas apenas registradas: O1, O2, O3 e R1 (esta com o
usuário). A change `limpeza-silver` está liberada para o archive.
