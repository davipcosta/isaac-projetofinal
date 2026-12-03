# Auditoria — change `dashboard-streamlit`

- **Data:** 2026-12-03. **Revisor:** reviewer (Modo 2, auditoria completa).
- **Escopo:** implementação commitada em `f71b990` (+ `3dc6f79`, tabela de fontes do `CLAUDE.md`); artefatos em
  `openspec/changes/dashboard-streamlit/` (proposal, design, tasks, deltas `dashboard`, `ingestao-bronze`,
  `modelo-silver`, `camada-gold`, `reprodutibilidade`); revisão de spec anterior
  `REVISAO_SPEC_dashboard-streamlit.md` (R1–R14). Bronze, Silver, Gold, dashboard, reprodutibilidade, documentação e
  convenções do `CLAUDE.md`. A suíte de aceitação da change está sendo escrita pelo tester em paralelo; aqui se avalia
  a suíte **existente** no commit.

## Comandos rodados (saída resumida)

| Comando | Resultado |
|---|---|
| `openspec validate dashboard-streamlit --strict` | `Change 'dashboard-streamlit' is valid` |
| `make test` (repositório) | **937 passed, 2 skipped, 82 deselected** (1 min 47 s) |
| GET da URL da malha em diretório isolado + `sha256sum` | 200, `application/vnd.geo+json`, 755.558 bytes, sha256 `88ec5a36…a163` = arquivo da Bronze = manifesto (byte a byte) |
| sha256 dos 11 arquivos da Bronze × `manifest.json` | 11/11 conferem; `git diff a6a8eb4 f71b990 -- <10 diretórios anteriores>` vazio (intocados) |
| Consultas ao `data/warehouse.duckdb` (somente leitura) | Silver 13 tabelas, 13 PKs, 13 FKs; `municipio_geometria` 144 linhas, 144 códigos = `silver.municipio`, 137 `Polygon` + 7 `MultiPolygon`; índice `ix_municipio_geometria_municipio`; Gold 16 colunas, `dim_municipio.geometria_geojson VARCHAR NOT NULL` com COMMENT; Gold = Silver em 144/144 geometrias |
| Recomparação Bronze × Silver (script só com `json`) | 144/144 geometrias da Silver iguais (como objeto) às da Bronze; 0 buracos; 161 anéis externos, todos anti-horários; após `orientacao_d3`: 161 horários, entrada não mutada |
| Sondas no leitor da malha (cópias da Bronze alteradas, em scratchpad) | `Point`, posição 3D, `bool`, fora da caixa e `1e400` → erro **nomeando o município**; `NaN`/`Infinity` → erro "não é um JSON válido (valor não finito no JSON: NaN)" **sem nomear o município**; teto 1.000 bytes → "acima do teto … não foi decodificado"; JSON aninhado 200 mil níveis → `RecursionError` cru (não `MalhaFormatError`) |
| `src.dashboard.data` sobre a Gold real | KPIs 144 / 371.017 NV / 1.087 / 2,93 / 3,97 = `resumo_uf`; quartis água Q1–Q4 3,03 / 3,50 / 2,52 / 2,56 (precoce 3,52 / 4,70 / 3,27 / 4,19), esgoto 3,34 / 2,50 / 2,66 / 2,24 (precoce 4,36 / 3,09 / 3,94 / 3,56), faixas e NV idênticos a `lauda/08`; Q4 − Q1 −0,48/+0,68 e −1,10/−0,80; grupos (n, NV, óbitos, taxa, mediana) idênticos à tabela de H3; NV ≥ 1.000 → 96 municípios, 341.864 NV, 2,97 (= decisão 61); FeatureCollection 144 features únicas; CSV 144 linhas + cabeçalho, sem geometria; "Análise seguinte" H1/H2/H3 com 563/157/435 caracteres, iguais aos parágrafos de `lauda/08` |
| `AppTest.from_function(main, args=(config,))` sobre a Gold real | 0 exceções; KPIs, 6 abas, aviso de sub-registro, 3 "Análise seguinte", 10 gráficos Plotly, 4 tabelas, 1 download; rodapé `f9bc7e65…b014f` "idêntica à referência"; filtros NV 1.000 (96 de 144) e grupo 1 (37), seleção vazia (mensagem, sem exceção), 4 métricas do mapa e troca de município da ficha sem exceção; sha256 do `warehouse.duckdb` igual antes e depois |
| AppTest com banco inexistente / banco sem esquema `gold` | 0 exceções; `st.error` "A camada Gold não está disponível (…). Rode `make run` …" |
| Clone local em scratchpad + `make run` + `make reproduce` | Bronze "0 baixados, 11 pulados, 0 falhos"; Silver 13 tabelas / 5.647 linhas; hash `f9bc7e65…b014f`; `make reproduce` "Bronze confere com a referência (11 arquivos)", "Reprodução idêntica", código 0; `git status --porcelain data/bronze` vazio |
| No clone: `make notebooks` e `pytest -m integration` | notebooks código 0 (01, 02, 03); **82 passed** (inclui o clone novo com `make setup/all/reproduce`) |
| `streamlit run src/dashboard/app.py --server.port 8599` (no clone), depois encerrado | "Uvicorn server started on localhost:8599"; `/_stcore/health` ok; `/app/static/world_110m.json` 200 `application/json` = `{"type":"Topology","objects":{},"arcs":[]}`; processo encerrado |
| Bundle do Plotly do Streamlit 1.68.0 | contém `cdn.plot.ly/un/` como padrão de `topojsonURL` → a substituição pela URL local é necessária e é feita em todo `st.plotly_chart` de mapa |
| `grep` em `src/dashboard/` | nenhum `scipy`/`statsmodels`/`sklearn`/`.corr(`/`corrcoef`/`polyfit`/`qcut`/`NTILE`/`trendline`/`choropleth_map`/`mapbox`/biblioteca de rede/DDL/DML/`print(`; SQL só `gold.*` + `duckdb_tables()` (catálogo) |
| Capturas em `scratchpad/dashboard-shots/` (10) | mapa preenchido por dentro nas 4 métricas, cinza fora do filtro, abas H1–H3 com contraste e n por grupo, ficha, tabela, limitações; rodapé com o hash antigo (captura anterior à regeneração, como avisado) |

## Itens

| Item | Status | Evidência | Motivo / ação exigida |
|---|---|---|---|
| **Bronze** — fonte `ibge_malha_municipal` no `config.yaml` (URL, órgão, licença, página, `format: geojson`); nenhuma URL no código | ✅ | `config.yaml` `sources`; `REQUIRED_SOURCE_IDS`/`SOURCE_FORMATS` em `src/config.py` | — |
| Bronze — arquivo byte a byte, manifesto (url, UTC, sha256, tamanho, formato) | ✅ | re-GET com o mesmo sha256 `88ec5a36…`; entrada do manifesto completa | — |
| Bronze — os 10 arquivos anteriores intocados; plano com 11 | ✅ | `git diff` vazio nos 10 diretórios; clone: "11 pulados" | — |
| Bronze — checagem `geojson` (`FeatureCollection` + `features` não vazia; reprovado entra no retry) | ✅ código / ❌ teste | `check_geojson` + `_checker` | Implementado; **não há teste** dos cenários "GeoJSON da malha válido/inválido" (ver B1) |
| Bronze — notebook `01_bronze` (prévia sem coordenadas) | ✅ | `preview._geojson` (propriedades, tipo, nº de vértices); notebook executa no clone | — |
| **Silver** — `municipio_geometria`: PK, FK → `municipio`, índice explícito, `VARCHAR(7)`/`VARCHAR NOT NULL`, 3FN justificada | ✅ | `duckdb_constraints()`/`duckdb_indexes()`; decisão 58 | — |
| Silver — leitor só com `json`, teto antes de ler (stat + leitura de `max_bytes + 1`), nada executado, serialização canônica | ✅ | `src/silver/readers/malha.py`; sonda do teto; `canonical_json` com `allow_nan=False` | — |
| Silver — tipo, par 2D numérico finito (inclusive `1e400` → `inf`), `bool` recusado, caixa do Pará, anel ≥ 4 posições, mensagem com o município | ✅ | sondas `Point`, 3D, `bool`, bbox, `1e400` | — |
| Silver — `NaN`/`Infinity`: cenário "Geometria inválida" exige que a camada falhe **nomeando o município** | ❌ | sonda: "nan: não é um JSON válido (valor não finito no JSON: NaN)" — nomeia só o arquivo | Ver **B2** |
| Silver — JSON patologicamente aninhado | ⚠️ | `RecursionError` cru escapa de `_load` (e de `bronze.checks._load_json`, pré-existente) | Ver **R2** |
| Silver — cobertura (falta, sobra, repetido) bloqueante com relatório e rollback | ✅ código / ❌ teste | `_geometry_coverage` + `geometria_tables`; decisão 55 cita sintéticos não versionados | Sem teste versionado (B1) |
| Silver — contagens e catálogo (13 tabelas, 13 PKs, 13 FKs, 144 geometrias) | ✅ | banco; `test_silver_schema.py`, `test_silver_run.py`, `test_silver_real.py` atualizados | — |
| **Gold** — `dim_municipio.geometria_geojson VARCHAR NOT NULL`, COMMENT, 16 colunas, carga por junção com a Silver | ✅ | catálogo; `src/gold/schema.sql`, `load.py`; Gold = Silver 144/144 | — |
| Gold — uso comprovado: Figura 6 do `03_gold` (matplotlib, sem rede) e mapa coluna → hipótese em `lauda/08` | ✅ | célula 28 do notebook com saída PNG; linha `geometria_geojson` em `lauda/08`; dicionário de `lauda/04` = COMMENT | — |
| Gold — exposições, contagens, taxas, quartis e grupos inalterados | ✅ | `reproducao.json`: só o hash de `dim_municipio` mudou | — |
| **Dashboard** — só leitura de `gold.*`, `read_only=True`, `close()` no `finally`, cache com assinatura do arquivo | ✅ | `data.load_gold`; AppTest: sha256 do banco igual | — |
| Dashboard — sem rede: projeção `geo`, `topojsonURL` local servida por `server.enableStaticServing` (desvio registrado na decisão 62), telemetria desligada, só `localhost` | ✅ | servidor subido em localhost; arquivo estático 200; padrão CDN confirmado no bundle; `.streamlit/config.toml` | Não reproduzi o rastreio de rede do navegador (sem Playwright aqui); a evidência é a decisão 62 + capturas. Teste estático pedido em B1 |
| Dashboard — `orientacao_d3` inverte os anéis só na figura | ✅ | 161/161 externos horários após a função; Gold e entrada intactas; capturas sem inversão | — |
| Dashboard — sem inferência, sem recalcular quartis/grupos, sem tendência | ✅ | `grep`; `filtrar` só seleciona; quartis e grupos lidos da Gold | — |
| Dashboard — números = Gold = `lauda/08` = `resumo_uf` | ✅ | tabela de comandos | — |
| Dashboard — aviso de sub-registro, "Análise seguinte" extraída de `lauda/08`, pt-BR (vírgula decimal, ponto de milhar, separadores do Plotly) | ✅ | AppTest; capturas | — |
| Dashboard — banco ausente / sem `gold` → mensagem com `make run`, sem stack trace | ✅ | AppTest (2 casos) | — |
| Dashboard — conteúdo (KPIs, filtros, mapa 4 métricas, abas H1–H3 com contraste e n, dispersão, ranking com desempate, ficha, CSV sem geometria, rodapé com 2 hashes) | ✅ | AppTest + capturas + `data.ranking`/`csv_bytes` | — |
| Dashboard — "Nenhum cálculo no `app.py`" (design, decisão 5) | ⚠️ | `_delta_para` (subtração município − Pará), `value_counts` dos grupos no filtro, mín./máx. da faixa no `app.py` | Ver **R3** |
| Dashboard — acessibilidade da paleta | ⚠️ | `Safe` nos grupos (ok), vermelho × cinza no contraste (ok); cinza "fora do filtro" `#E5E8EB` quase igual ao início de `Greys` (métrica neonatal precoce) e barras do ranking quase brancas no fim baixo das escalas | Ver **R4** |
| **Reprodutibilidade** — `reproducao.json` regenerado (11 sha256, `f9bc7e65…b014f`), troca registrada (decisão 64), `make reproduce` código 0 | ✅ | clone + `make reproduce` | — |
| **Documentação** — `lauda/02`, `03`, `04`, `06`, `08`, `09` (52–64), READMEs, `RETOMAR.md`, `CLAUDE.md` | ✅ | números conferidos (755.558 bytes; 23.219.849 bytes; 13 tabelas/5.647 linhas; hash) | — |
| Documentação — contagens desatualizadas | ⚠️ | `lauda/05_transformacoes.md:187` "as 12 tabelas da Silver lidas pela Gold" (agora 13: `SILVER_TABLES_LIDAS` inclui `municipio_geometria`); `lauda/07` linhas 134/151/156/352/480 ainda citam 10 arquivos, 6 fontes, 15 colunas e nomes antigos de teste; `tests/test_bronze_real.py::test_bronze_real__exatamente_os_10_arquivos_do_plano` | Ver **R5** |
| **Convenções** — config centralizada, logging (nenhum `print`), type hints, docstrings, versões fixas (`streamlit==1.68.0`, `plotly==7.2.0`) | ✅ | `grep`; `requirements.txt` | Funções longas: `_aba_ficha` (~47 linhas) e `_figura_mapa` — aceitável, sem ação obrigatória |
| `tasks.md` — 1.1, 2.1, 4.2, 4.3 marcadas `[x]` com "verificar com os testes …" que não estão no repositório | ⚠️ | só `tests/__pycache__/test_zz_tmp_dashboard_synth…pyc` sobrou de um teste temporário | Ver **R6** |
| **Testes** — suíte existente | ❌ | nenhum teste de `src/dashboard/`, de `check_geojson`, de `read_malha` (teto, NaN/Infinity, tipo, caixa, código), da cobertura falhando nem da serialização canônica; só os testes antigos ajustados de contagem (`13 tabelas`, `16 colunas`, `11 pulados`) | Ver **B1** |

## Bloqueantes

- **B1 — Suíte de aceitação da change ausente (responsável: tester; não exige mudança no código).** Nenhum cenário
  novo da spec `dashboard` e dos cenários novos dos deltas tem teste versionado. Lacunas mínimas a cobrir:
  1. Bronze: "GeoJSON da malha válido/inválido" (não JSON, lista, `FeatureCollection` sem `features`/vazia, outro
     `type`), conta como tentativa falha e não grava.
  2. Silver: "Malha acima do teto" (provar que o JSON não é decodificado, por exemplo com `json.loads` espionado),
     "Geometria inválida" (`Point`, 3D, `bool`, fora da caixa, `NaN`, `Infinity`, `1e400`, anel < 4, `codarea`
     inválido), "Município sem geometria ou código a mais" (falta, sobra, repetido → relatório gravado, esquema anterior
     mantido), "Serialização canônica" (byte a byte em duas execuções; JSON válido; `type` aceito).
  3. `data.py`: KPIs = `resumo_uf`; quartis/grupos = `lauda/08`; "Filtro não altera a Gold" (conteúdo e impressão
     digital); FeatureCollection com 144 features e a métrica; `orientacao_d3` (externo horário, buracos anti-horários,
     entrada não mutada, Polygon e MultiPolygon); ranking com desempate por código; ficha; CSV (linhas, colunas, sem
     geometria); `analise_seguinte` não vazia para H1–H3 e vazia sem arquivo; `hashes`; `fmt_num` pt-BR.
  4. AppTest: "Renderização sem erro" sobre Gold sintética e (integration) real; "Banco ausente" (arquivo inexistente e
     banco sem `gold`), sem exceção; "Contraste neonatal precoce em H1 e H2" (2 traces por gráfico de quartis); "Aviso e
     análise seguinte"; filtros mudam a seleção.
  5. Inspeção estática: "Somente Gold" (SQL só `gold.*`/catálogo, `read_only=True`, `close`, sem bibliotecas de rede,
     sem DDL/DML, sem `choropleth_map`/`mapbox`), `.streamlit/config.toml` (`gatherUsageStats=false`,
     `address="localhost"`, `enableStaticServing=true`), `topojsonURL` local e o estático ser a topologia vazia;
     "Sem inferência" (lista proibida do cenário); alvo `make dashboard` no Makefile.
- **B2 — `NaN`/`Infinity` não nomeiam o município (cenário "Geometria inválida" do delta `modelo-silver`; responsável:
  coder).** Hoje o `parse_constant` aborta a decodificação inteira e a mensagem só cita o arquivo. Ação (uma das duas,
  antes do archive): (a) fazer `_reject_constant` devolver `float(name)` (o valor não finito segue até
  `_position_problem`, que já rejeita "coordenada não finita" nomeando feature e município, como acontece com `1e400`),
  mantendo `allow_nan=False` na serialização e atualizando a decisão 54; ou (b) se a equipe preferir a rejeição na
  decodificação, corrigir o cenário do delta para "falha nomeando o arquivo" e registrar a troca em `lauda/09`. A
  opção (a) cumpre a spec sem perder a garantia de que nada não finito chega à Silver.

## Ressalvas

- **R2 — `RecursionError`.** `_load` em `readers/malha.py` (e `_load_json` em `src/bronze/checks.py`, comportamento
  anterior que o formato `geojson` herda) não captura `RecursionError` de JSON muito aninhado (< 10 MiB): a camada falha
  com exceção crua em vez de `MalhaFormatError`/`StructureError` (na Bronze, sem retry controlado). Ação: incluir
  `RecursionError` nos `except` e um teste.
- **R3 — cálculo no `app.py`.** Mover para `data.py` a diferença município − Pará de `_delta_para` e a contagem de
  municípios por grupo do filtro (`value_counts`), como pede a decisão 5 do design; a faixa mín./máx. das cores pode
  ficar, mas vale uma função em `data.py` pela mesma regra.
- **R4 — paleta.** Com filtro ativo e a métrica "Taxa neonatal precoce" (`Greys`), `COR_FORA` `#E5E8EB` fica quase
  igual aos valores baixos da escala; e nas barras do ranking ("Menores valores") o início de `Blues`/`Purples`/`OrRd`
  é quase branco sobre fundo branco. Ação: usar para "fora do filtro" um cinza mais escuro e distinto ou uma escala
  sem tons de cinza para a neonatal precoce, e começar as escalas do ranking acima de ~0,15 (ou contornar as barras).
- **R5 — documentação desatualizada.** `lauda/05_transformacoes.md:187` (12 → 13 tabelas lidas pela Gold); `lauda/07`
  (linhas 134, 151, 156, 352, 480 com 10 arquivos, 6 fontes, 15 colunas e nomes antigos de teste) na rodada do tester;
  renomear `test_bronze_real__exatamente_os_10_arquivos_do_plano` (o corpo já não fixa 10).
- **R6 — `tasks.md`.** As tasks 1.1, 2.1, 4.2 e 4.3 dizem "verificar com os testes …", mas os testes não foram
  versionados; ao fechar B1, conferir que cada teste citado existe com o nome do cenário.

## Veredito

**❌ bloqueado.** A implementação está correta nos dados (Bronze byte a byte, Silver em 3FN com PK/FK/índice, Gold com a
coluna usada e documentada, números do dashboard iguais à Gold, a `lauda/08` e a `resumo_uf`, sem rede nem escrita,
`make reproduce` idêntico em `f9bc7e65…b014f`). O bloqueio vem de **B1** (suíte de aceitação ausente, em andamento com
o tester) e de **B2** (cenário "Geometria inválida" não cumprido para `NaN`/`Infinity`; correção de uma linha ou
ajuste formal do cenário). Re-auditoria após o tester entregar a suíte e o coder resolver B2; R2–R6 podem ser
resolvidas na mesma rodada.

## Fechamento (orquestrador, 2026-12-03) — re-auditoria dispensada pelo usuário

**Esta seção não é um veredito do reviewer.** O usuário dispensou a re-auditoria pelo reviewer, para economizar. O
orquestrador conferiu os dois bloqueantes e as ressalvas com os comandos abaixo; a decisão de arquivar com base nesta
conferência é do usuário.

| Item | Situação | Evidência |
|---|---|---|
| B1 — suíte de aceitação | Resolvido | 329 testes novos (`test_bronze_malha`, `test_silver_geometria`, `test_gold_geometria`, `test_dashboard_data`, `test_dashboard_app`, `test_dashboard_config`, `integration/test_dashboard_real`); `make test` 1253 passed / 2 skipped; integração 95 passed (inclui clone novo); cobertura `src/` 99 %, `data.py` e `readers/malha.py` 100 %; detalhes em `lauda/07_testes.md` |
| B2 — NaN/Infinity nomeiam o município | Resolvido (opção a) | commit `edb7887`; `pytest tests/test_silver_geometria.py -k "nan or infinit or nao_finit"`: 14 passed; decisão 54 de `lauda/09` atualizada |
| R2 — `RecursionError` | Resolvido | `MalhaFormatError` no leitor e `StructureError` na Bronze, com testes |
| R3 — cálculos no `app.py` | Resolvido | `municipios_por_grupo`, `faixa_metrica`, `diferenca_para` em `data.py`, com testes |
| R4 — paleta | Resolvido | neonatal precoce em `Teal`; `dashboard.escala_inicio = 0.3` validado em [0, 1) |
| R5 — contagens antigas | Resolvido | `lauda/05` (13 tabelas) e `lauda/07` atualizados; teste renomeado para `..._11_arquivos_do_plano` |
| R6 — testes citados em `tasks.md` | Resolvido | cada cenário tem ao menos um teste com o nome do cenário (tester) |

Também: `make reproduce` → "Reprodução idêntica" (`f9bc7e65…b014f`); `openspec validate dashboard-streamlit --strict`
válido. Ressalva aberta, opcional: o título do ranking "Menores valores" fica cortado no fim (só visual).

**Situação final: ⚠️ sem ❌** (bloqueantes resolvidos e conferidos pelo orquestrador; sem re-auditoria do reviewer,
por decisão do usuário).
