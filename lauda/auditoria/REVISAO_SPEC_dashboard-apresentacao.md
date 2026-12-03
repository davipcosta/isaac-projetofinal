# Revisão de spec (Modo 1) — `dashboard-apresentacao`

- **Data:** 2026-12-03. **Revisor:** reviewer. `openspec validate dashboard-apresentacao --strict` → `Change 'dashboard-apresentacao' is valid`.
- **Escopo lido:** `proposal.md`, `design.md` (D1–D9), `tasks.md`, `specs/dashboard/spec.md`; spec principal
  `openspec/specs/dashboard/spec.md`; `lauda/01`, `lauda/08`, `lauda/09` (decisões 44, 47, 48, 62);
  `src/dashboard/app.py`, `src/dashboard/data.py`, `src/config.py`, `config.yaml`, `tests/conftest.py`,
  `tests/dashboard_support.py`, `tests/test_dashboard_app.py`.
- **Veredito:** ❌ **reprovada**, com **1 bloqueio** (B1) e 12 ressalvas. O B1 é pequeno de corrigir (design D4 + tasks 1.2/1.3
  + um cenário). Corrigido o B1, a spec pode ser aprovada com as ressalvas abaixo, sem nova rodada completa.
- **Fora de questão (decisão do usuário):** a falta de `AUDITORIA_dashboard-apresentacao.md` não é bloqueio. O
  `CLAUDE.md` exige a auditoria para arquivar a change, então a dispensa precisa ficar registrada (follow-up do `tasks.md`:
  `RETOMAR.md`; recomendo também uma linha em `lauda/09`).

## Fatos conferidos (comandos de leitura)

| Fato citado na change | Conferência | Resultado |
|---|---|---|
| KPIs 371.017 NV, 1.087 óbitos pós-neonatais, 2,93, 3,97 | `SUM` no `gold.fato_saneamento_mortalidade` (read_only) → 371017, 1087, 2,9298, 3,9675; `resumo_uf` de `gold_qualidade.json` → 371017 / 1087 / 2.93 / 3.97 | ✅ batem |
| H1 Q4 − Q1 = −0,48 | taxas exatas por quartil: Q1 3,0314, Q4 2,5560 → −0,4753 → −0,48 (neonatal precoce +0,6775 → +0,68) | ✅ (só com as taxas exatas; com as arredondadas daria −0,47: decisão 47) |
| H2 Q4 − Q1 = −1,10 | Q1 3,3371, Q4 2,2358 → −1,1013 (precoce −0,7988 → −0,80) | ✅ |
| H3 COSANPA 59,01 / 2,91; municipal 38,02 / 2,99; privada 59,62 / 3,13 | mediana em DOUBLE: 59,01 / 38,015 / 59,615 (meio para cima → 38,02 / 59,62); taxas 2,9139 / 2,9883 / 3,1294; n 51/46/18 | ✅ |
| Critério → "não atendido" nos três | H1/H2: Q4 − Q1 pós-neonatal < 0; H3: COSANPA 59,01 < privada 59,62 e 2,91 < 2,99 | ✅ coerente com `lauda/08` e com a Tabela 2/3 do notebook `03_gold` |
| Manifesto: 11 arquivos, 7 fontes, 23.219.849 bytes | `data/bronze/manifest.json` (lista de 11 entradas, 7 `source_id`, soma `size_bytes` = 23.219.849 = soma dos tamanhos em disco); campos `source_id, filename, path, url, collected_at_utc, sha256, size_bytes, format` | ✅ |
| Campos do código IBGE (`id`, `properties.codarea`, `D1C`, `Codigo do IBGE`) | `src/silver/readers/localidades.py` (`id`); `config.yaml` `silver.geometria.campo_codigo: codarea`, `silver.sidra_campos.municipio: D1C`, `silver.sinisa.colunas.cod_municipio: Codigo do IBGE` | ✅ (3 dos 4 já estão no config — ver R4) |
| Escala rosa (D8) com matiz 300°–350° e 1ª cor com L ≥ 80% | HSL: `#FCE4EF` 332,5°/94,1%; `#F7D6E6` 330,9°; `#EFADCE` 330,0°; `#E685B5` 330,3°; `#DE5C9D` 330,0°; `#D63384` 330,2°/52,0% | ✅ (mas ver R7) |
| Streamlit 1.68.0 / Plotly 7.2.0 | `.venv` | ✅ |
| `st.graphviz_chart` sem rede | `GraphVizChart.*.js` (769 KB) embute o Graphviz em WASM (`wasmBinary`); só URLs de namespace SVG/XLink; DOT em string não exige o pacote `graphviz` | ✅ |
| AppTest com `st.tabs` + `st.graphviz_chart` + Plotly | script de sonda no scratchpad: `at.tabs` → rótulos; `at.get("graphviz_chart")` → `UnknownElement` com `proto.spec` = DOT; `at.get("plotly_chart")` → JSON; `at.sidebar.children` → 0 | ✅ viável |
| `go.Choropleth` com legenda (mapa categórico de H3) | `'showlegend' in go.Choropleth()._valid_props` → `True` | ✅ |
| Base atual verde | `pytest -m "not integration"` nos 3 arquivos de teste do dashboard → 179 passed | ✅ |
| MODIFIED copia o bloco inteiro | "Dashboard reexecutável sobre a Gold" 3/3 cenários; "Conteúdo por hipótese e por município" 4/4 (+1 novo); "Leitura descritiva" 2/2; títulos idênticos aos da spec principal; "Números iguais aos da Gold" não é tocado e não menciona abas | ✅ |
| Peso dos mapas | `SUM(length(geometria_geojson))` = 673.349 bytes por mapa; a change passa de 2 para 7 mapas por execução (≈ 4,7 MB de figura por rerun) | ⚠️ ver R11 |

## Bloqueios (❌)

1. **B1 — `conteudo.yaml` validado dentro de `load_config` acopla o pipeline inteiro a um arquivo de texto do dashboard
   e quebra as fixtures de teste.** D4, task 1.2 ("`ConfigError` … arquivo de conteúdo ausente") e task 1.3 ("validado
   por `load_config`") fazem `load_config`, usado por Bronze, Silver, Gold, `make run` e `make reproduce`, depender da
   existência e do conteúdo de `src/dashboard/conteudo.yaml`. Isso tem duas consequências:
   - (a) um erro de digitação num parágrafo de apresentação derruba `make run`/`make reproduce`, o que contradiz o
     `proposal.md` ("Sem impacto na Bronze, Silver, Gold…");
   - (b) `tests/conftest.py` copia a seção `dashboard` do config do repositório para `tmp_path/config.yaml`, e
     `load_config` resolve caminhos relativos contra o diretório do arquivo (`root = config_path.parent`). Com isso,
     `dashboard.conteudo: src/dashboard/conteudo.yaml` aponta para `tmp_path/src/dashboard/conteudo.yaml`, que não existe,
     e quebram todos os testes que gravam config em `tmp_path` (26 arquivos usam `load_config`/`BASE_CONFIG`).

   O mesmo vale para `dashboard_support.build_dashboard_env` e para `paths.bronze` (o manifesto, ver R10).

   **O que mudar:** `load_config` valida só os parâmetros curtos que estão no próprio `config.yaml` (`secoes`, `cores`,
   escala em lista) e apenas resolve o caminho de `dashboard.conteudo`, sem abrir o arquivo. A leitura e a validação do
   YAML de textos vão para o dashboard (ex.: `data.carregar_conteudo(caminho)`), com mensagem na tela e log de erro,
   como já é feito com `resultados_gold`/"Análise seguinte". Acrescentar à spec um cenário "Conteúdo ausente ou inválido":
   - WHEN `dashboard.conteudo` não existe ou falta uma chave obrigatória;
   - THEN o dashboard mostra um aviso nomeando o arquivo/chave, sem stack trace, e `load_config` (pipeline) continua
     funcionando.

   Ajustar as tasks 1.2/1.3 e incluir na 4.1 os caminhos absolutos de `conteudo` e `paths.bronze` em `conftest.py` e
   `dashboard_support.py`.

## Ressalvas (⚠️) — ação exigida

| # | Ressalva | Ação exigida | Onde |
|---|---|---|---|
| R1 | **Rótulo do critério não pode virar inferência nem veredito sobre a hipótese.** O critério de `lauda/01` para H1/H2 inclui o Spearman, e o cenário diz "mostra o critério de `lauda/01` (Q4 − Q1 …)". O dashboard avalia só a **parte descritiva**, como a Tabela 2 do notebook e o `lauda/08`. Para H1/H2, `lauda/01` diz que um resultado nulo é inconclusivo (sub-registro). Para H3, a regra de refutação de `lauda/01` ("acesso igual ou melhor **e** mortalidade igual ou menor") não é o complemento do critério. | O texto do bloco deve dizer "parte descritiva do critério de `lauda/01` (a correlação de Spearman fica na Análise seguinte)". "Atendido" deve aparecer como "critério descritivo atendido, sem teste"; "não atendido" como "não sustentada descritivamente". Acrescentar ao cenário: o texto do critério não contém "confirmada", "refutada", "significativ", "comprova" nem "correlação" como resultado. | spec (cenários de critério), D6, task 2.3/3.5 |
| R2 | **"Melhor dos outros dois" (D6, KPIs de H3) é o comparador errado.** O critério é "COSANPA acima dos **dois**", ou seja, maior que o **máximo** dos outros dois. "Melhor" (menor taxa ou menor % sem rede) leva ao mínimo. | Trocar por "maior dos outros dois" ou mostrar os três grupos (o cenário já exige os três pares). Definir se a comparação usa os valores exibidos (2 casas, meio para cima) ou os exatos, igual ao notebook `03_gold`, e testar empate. | D6 |
| R3 | **Contraste no cenário de H1/H2.** O cenário fixa só Q4 − Q1 pós-neonatal, e a segunda metade do critério (comparação com a neonatal precoce) fica sem número. | Incluir no cenário "Critério descritivo…" os Q4 − Q1 neonatal precoce **+0,68** (H1) e **−0,80** (H2). Exigir no teste que a diferença saia das taxas exatas (decisão 47): subtrair as taxas arredondadas dá −0,47 em H1. | spec, task 2.3 |
| R4 | **Campo do código IBGE duplicado.** D5 tira de `conteudo.yaml` o "campo do código IBGE", mas `D1C`, `codarea` e `Codigo do IBGE` já estão no `config.yaml` (`silver.sidra_campos.municipio`, `silver.geometria.campo_codigo`, `silver.sinisa.colunas.cod_municipio`). D4 já adota essa regra para os códigos de categoria. | Ler esses três do config (só `id` da API de Localidades fica no texto, porque é fixo no leitor). Dar ao `conteudo.yaml` só a frase de uso. | D5, task 2.4 |
| R5 | **Origem do mapa fonte → Silver → Gold do diagrama não definida.** `diagrama_ligacao(config)` precisa saber que, por exemplo, `rc_obitos` gera `faixa_idade_obito`/`obito_infantil`. O config não tem esse mapa, e um dicionário fixo em `data.py` desatualiza sem aviso (são 13 tabelas na Silver). | Declarar o mapa em `conteudo.yaml` (ou no config) e testar, **em tempo de teste**, que todo nome de tabela citado existe em `src/silver/schema.sql`/`src/gold/schema.sql` (`CREATE TABLE`) e que toda fonte do config aparece. Escapar aspas nos rótulos do DOT. | D5, task 2.2 |
| R6 | **Números fixos em `conteudo.yaml` sem mecanismo de checagem definido.** A task 1.3 fala em "teste que confere os números fixos citados contra a Gold sintética/real", mas a Gold sintética não tem os números reais. "Municípios cobertos" (144/116) e "28 sem informação" (D5) são números que a Gold dá. | (a) Calcular da Gold o que ela dá: cobertura do SINISA = municípios fora do grupo `sem_informacao`; 28 = `municipios_por_grupo`. (b) Para os demais números do texto ("Pará inteiro"), declarar cada um de forma estruturada (ex.: `{texto, valor, coluna/consulta de referência}`). Um teste `integration` os confere contra a Gold real, e um teste unitário garante que nenhum número solto aparece fora dessa lista (regex). | D4, D5, task 1.3 |
| R7 | **Rosa-claro × cinza "fora do filtro" × fundo branco.** A 1ª cor `#FCE4EF` (L 94%) fica quase igual ao cinza `#E5E8EB` (L 91%) dos municípios fora do filtro e some no branco nas barras do ranking. Esse é exatamente o motivo de existir o `escala_inicio` (comentário do config), que D8 desliga para escalas em lista. | Manter o rosa-claro pedido pelo usuário, mas garantir a distinção: contorno visível (`marker.line`) nas barras do ranking e/ou cinza "fora do filtro" mais escuro ou com contorno próprio. Acrescentar ao cenário "Escala rosa do mapa": a 1ª cor da escala difere do `COR_FORA` em luminosidade ou saturação por uma margem fixa (ex.: ΔS ≥ 50 p.p. em HSL), e a conferência visual entra no screenshot da task 4.3. | spec, D8, task 3.7 |
| R8 | **Cores sem dono no config.** D6 pede a mediana do % sem rede "em azul" em H3, e a paleta `Safe` dos grupos tem `rgb(204,102,119)` (rosado, matiz ~350°), o que fere "uma cor só por medida" (proposal). | Pôr a cor da exposição de água em `dashboard.cores` (ou tirá-la da escala `Blues` da métrica) e excluir da paleta dos grupos tons a menos de ~30° do rosa do desfecho. H3 deve ter **duas figuras de barras separadas** (como hoje em `_barras_grupo`): taxa e % no mesmo eixo misturariam unidades, e `yaxis2` é proibido. | D6, D8 |
| R9 | **Cenários e verificações faltantes ou a mais.** (a) A task 1.2 valida seção "fora de ordem", que não está no cenário "Configuração inválida das seções". (b) O cenário "Barra de navegação" não tem teste nomeado em nenhuma task. (c) Na checagem "Figuras renderizadas sem linhas", traço `scatter` sem `mode` deve contar como violação: o padrão do Plotly para ≤ 20 pontos é `lines+markers`. O teste atual já exige `mode == "markers"`, e isso deve ser mantido. | (a) acrescentar "fora de ordem" ao cenário; (b) citar o teste "Barra de navegação" na task 3.1/3.3; (c) explicitar no cenário que `mode` deve ser exatamente `markers`. Opcional: incluir `make_subplots(… secondary_y` e `st.bar_chart`/`st.altair_chart`/`st.vega_lite_chart` na lista do cenário "Código sem linhas". | spec, tasks 1.2, 3.1, 4.1 |
| R10 | **Leitura do manifesto.** (a) Não importar `src.bronze.manifest`: `src/bronze/__init__.py` importa `collect` e traria biblioteca de rede para o processo do dashboard. (b) D5 não diz o que fazer com entrada malformada, `source_id` fora do config ou fonte sem arquivo. (c) Em AppTest sintético, `paths.bronze` relativo aponta para `tmp_path` (sem manifesto). | (a) Leitor próprio em `data.py` (`read_text` + `json.loads`, sem `open()`, que o teste atual proíbe) ou mover um leitor puro para `src/utils`. (b) Especificar: entrada malformada é ignorada com aviso no log e na tela, e a fonte sem arquivo aparece com "sem arquivo no manifesto". (c) `dashboard_support` aponta `paths.bronze` para a Bronze versionada (só leitura) ou para um manifesto sintético. URL, nome de arquivo e sha256 do manifesto vão para a tela via `st.dataframe` ou `html.escape`, nunca como HTML cru. | D5, task 2.1, 4.1 |
| R11 | **Desempenho com 7 mapas por execução.** `st.tabs` renderiza todas as seções a cada rerun: panorama, H1×2, H2×2, H3 e ficha, cada um com ~673 KB de geometria, ≈ 4,7 MB por interação de filtro. | Montar a FeatureCollection uma vez por seleção (`st.cache_data`, chave = códigos selecionados + métrica). Medir na task 4.3 o tempo de um rerun e o tamanho total das figuras, e registrar os valores em `lauda/09` junto com D1. | D1, task 4.3 |
| R12 | **Requisito "Dashboard reexecutável" e leituras fora da Gold.** O app passa a ler `manifest.json` e `conteudo.yaml`, além de `lauda/08`, `lauda/reproducao.json` e do relatório de impressão digital. O `CLAUDE.md` fala em "somente leitura da Gold". | Explicitar no texto do requisito MODIFIED (ou no de "Seção de dados e ligações") a lista fechada de arquivos não-Gold que o app lê, todos só leitura, e que nenhum dado da Bronze além do manifesto é aberto. Atualizar `lauda/03_arquitetura.md` com a mesma lista (task 4.2). | spec, task 4.2 |

## O que está bom (sem ação)

- A change serve à pergunta central sem ampliar o recorte. Não toca Bronze, Silver, Gold, notebooks nem a impressão
  digital (task 4.3 confere `make reproduce`). Os números exibidos continuam vindo de `data.py`.
- O critério (D6) reproduz a comparação descritiva já publicada (`lauda/08`, Tabelas 2 e 3 do notebook, decisões 44/47/48),
  sem Spearman, sem quantis recalculados e sem modelos. Os ids dos grupos vêm de `gold.grupos_prestador`.
- Os cenários são testáveis por pytest/AppTest, e os testes podem falhar de verdade: a task 2.3 pede casos sintéticos
  "atendido" e "indisponível", além do "não atendido" real. A proibição de linhas tem checagem em duas frentes (JSON
  das figuras renderizadas e código-fonte).
- D1 (`st.tabs` estilizado), D2 (CSS próprio, sem `bootstrap.min.css`/CDN) e o `st.graphviz_chart` offline são viáveis
  no Streamlit 1.68 / Plotly 7.2 (sondado acima). Não há dependência nova. Playwright está disponível
  (`/opt/node22/bin/playwright`) para as capturas.
- O MODIFIED repete o bloco inteiro dos três requisitos alterados, com todos os cenários originais.

## Veredito

❌ **Reprovada.** Bloqueio a corrigir antes do `coder`:

1. **B1** — tirar de `load_config` a leitura e validação de `src/dashboard/conteudo.yaml` (validar no dashboard, com
   aviso na tela). Acrescentar o cenário "Conteúdo ausente ou inválido" e ajustar as tasks 1.2, 1.3 e 4.1 (caminhos
   absolutos de `conteudo` e `paths.bronze` nas fixtures).

Com o B1 resolvido, a spec fica ⚠️ **aprovada com ressalvas** (R1–R12). Destas, R1, R2, R3 e R7 devem entrar na spec ou
no design antes da implementação; as demais podem ser aplicadas pelo `coder`/`tester` durante as tasks indicadas.

## Re-revisão 1

- **Data:** 2026-12-03. **Revisor:** reviewer. **Objeto:** commit `b5eb8bf` (proposal, design, tasks e delta da spec).
  `openspec validate dashboard-apresentacao --strict` → `Change 'dashboard-apresentacao' is valid`.
- **Veredito:** ❌ **reprovada**, com **1 bloqueio novo** (B2, de uma linha) e 7 ressalvas. O B1 e as ressalvas R1–R12
  foram resolvidos.

### Conferência de B1 e R1–R12

| Item | Status | Evidência no commit |
|---|---|---|
| B1 | ✅ | D4: "`load_config` só resolve o caminho"; `data.carregar_conteudo` faz a validação e mostra aviso na tela; cenários "Pipeline independente dos textos do dashboard" e "Conteúdo ausente ou inválido"; tasks 1.2, 2.5 e 4.1 (caminhos absolutos nas fixtures) |
| R1 | ✅ | Cenários de critério: "parte descritiva", Spearman na Análise seguinte, proibidas as palavras "confirmada", "refutada" e "significativo"; D6 item 5 (resultado nulo ou invertido = inconclusivo) |
| R2 | ✅ | Cenário de H3 e D6: estritamente acima do **maior** dos outros dois, valores não arredondados, empate = não atendida; task 2.3 testa o empate |
| R3 | ✅ | O cenário traz −0,48/+0,68 (H1) e −1,10/−0,80 (H2), "das contagens sem arredondar no meio" |
| R4 | ✅ (spec) / ⚠️ (texto residual) | Spec: "campo … lido do `config.yaml`"; D4 também. D5 (linha 86) e a task 1.3 ainda põem "campo do código IBGE" no `conteudo.yaml` (ver RR2) |
| R5 | ✅ | `ligacoes` em `conteudo.yaml` e cenário "Diagrama fiel ao esquema" contra os `CREATE TABLE` |
| R6 | ✅ (com RR4) | Marcadores `{nome}` de conjunto fechado e cenário "Textos sem números da Gold digitados". Valores conferidos na Gold real: Q2 de água sem Belém = 3,0238 → 3,02; Q1 de esgoto sem Belém = 3,0427 → 3,04; SINISA 116; sem informação 28 |
| R7 | ❌ (ver B2) | O cenário exige o cinza fora do filtro com S ≤ 10% e L pelo menos 5 pontos abaixo da 1ª cor rosa; a cor escolhida não cumpre |
| R8 | ✅ (com RR6) | `cores.agua`/`fora`/`grupos` no config; H3 em duas figuras separadas; grupos sem matiz 300°–350° |
| R9 | ✅ | "Fora de ordem" no cenário; teste "Barra de navegação" citado na task 3.1; `mode` exatamente `markers` |
| R10 | ✅ (com RR7) | Leitor próprio, "nenhum módulo de `src.bronze` é importado" no cenário "Somente Gold"; cenário "Entrada malformada"; textos escapados |
| R11 | ✅ | Task 3.8 (cache) e task 4.3 (tempo de rerun registrado em `lauda/05` e `lauda/09`) |
| R12 | ✅ | Requisito ADDED "Arquivos lidos fora da Gold" com lista fechada e cenário |

### Bloqueio (❌)

2. **B2 — A cor do cinza "fora do filtro" escolhida no design viola o cenário da própria spec.** O cenário "Escala rosa
   do mapa" exige que o cinza dos municípios fora do filtro tenha **saturação HSL ≤ 10%**. D8 e as tasks 1.1/3.7 fixam
   `#CED4DA` dizendo "S ≈ 10%", mas o valor real é **S = 14,0%** (H 210°, L 83,1%;
   `colorsys.rgb_to_hls` sobre (206, 212, 218)). Um teste escrito pela spec falha com a cor do design, e o `coder` teria
   de divergir de um dos dois. A parte de luminosidade passa (83,1% contra 90,4% de `#F7D6E6`, 7,3 pontos abaixo).
   **O que mudar (uma das duas):**
   - trocar a cor por um cinza neutro que cumpra os dois limites, por exemplo `#D3D3D3` (S 0%, L 82,7%);
   - ou subir o limite do cenário para S ≤ 15%, mantendo `#CED4DA`.

   Corrigir também o "S ≈ 10%" do D8.

### Ressalvas (⚠️) restantes — texto desatualizado e reforço de testes

| # | Ressalva | Ação exigida |
|---|---|---|
| RR1 | D8, última frase, ainda diz "distinto do cinza-claro `#E5E8EB` dos municípios fora do filtro", o que contradiz `cores.fora`. | Trocar pela cor de `cores.fora` (depois do B2). |
| RR2 | D5 (linha 86: "campo do código IBGE, uso no projeto e municípios cobertos de `conteudo.yaml`" e o "28 sem informação" das Regras de ligação) e a task 1.3 ("por fonte: campo do código IBGE, … municípios cobertos") contradizem a spec (campo lido do config; 116/28 calculados da Gold). | Em D5 e na task 1.3, deixar no `conteudo.yaml` só o "uso no projeto". O campo vem do config, e cobertura e "sem informação" entram por marcador. |
| RR3 | Riscos do design (linha 158): "um teste confere que os números citados em `conteudo.yaml` existem na Gold" descreve o mecanismo antigo. | Trocar por "o texto usa marcadores `{nome}`; teste 'Textos sem números da Gold digitados'". |
| RR4 | O teste descrito em D4 (regex `\d+,\d+` e separador de milhar) é mais fraco que o cenário ("nem contagens da Gold"): deixa passar inteiros soltos como 28, 116, 144, 51 ou 36. | O teste deve rejeitar **todo** número no `conteudo.yaml` fora de uma lista explícita de permitidos (anos 2021–2023, 2022, 2033, nº da Lei 14.026/2020, percentuais da meta 99/90). |
| RR5 | `str.format_map` aceita `{nome.atributo}` e `{nome[0]}`. | `carregar_conteudo` valida os campos com `string.Formatter().parse` e só aceita nomes simples do conjunto fechado, sem atributo, índice ou especificador de conversão. Cobrir com teste. |
| RR6 | A faixa 300°–350° proibida para `cores.grupos` deixa passar tons rosados no limite: o rosa da paleta `Safe`, `rgb(204,102,119)`, tem matiz 350,0°. | Exigir distância de matiz ≥ 30° do desfecho (330°), ou seja, proibir 300°–360°, ou checar saturação baixa para tons nessa faixa. |
| RR7 | "Entrada malformada": a entrada sem `filename` não tem arquivo para nomear. | O aviso nomeia o `filename` ou, na falta dele, a posição da entrada no manifesto. |

### Veredito da re-revisão 1

❌ **Reprovada**, só pelo **B2**: o cinza `#CED4DA` tem S = 14% e o cenário exige S ≤ 10%. É uma correção de uma linha
(cor ou limite) e não exige nova rodada completa. Com o B2 corrigido, a spec fica ⚠️ **aprovada com ressalvas**
(RR1–RR7). RR1–RR3 são ajustes de texto do design e das tasks; RR4–RR7 entram nos testes das tasks 1.3, 2.1, 2.5 e 3.7.

## Correções pós re-revisão 1 (orquestrador, 2026-12-03)

O revisor declarou na re-revisão 1 que, corrigido o B2, a spec fica ⚠️ aprovada com ressalvas. Correções aplicadas:

| Item | Correção |
|---|---|
| B2 | `cores.fora` = `#D3D3D3` (S 0%, L 82,7%; 7,7 pontos abaixo dos 90,4% de `#F7D6E6`) em D8 e nas tasks 1.1 e 3.7; "S ≈ 10%" removido. |
| RR1 | D8 cita `cores.fora` no lugar de `#E5E8EB`. |
| RR2 | D5 e task 1.3: campo do código IBGE do config, municípios cobertos e n "sem informação" da Gold; no `conteudo.yaml` só o uso no projeto. |
| RR3 | Riscos do design apontam para os marcadores e o teste de números digitados. |
| RR4 | D4: o teste rejeita todo número fora de uma lista explícita de permitidos. |
| RR5 | D4: campos validados com `string.Formatter().parse`; só nomes simples do conjunto fechado. |
| RR6 | Cenário "Mesma cor nas barras": grupos fora de 300°–360°. |
| RR7 | Cenário "Entrada malformada": aviso cita a posição da entrada no manifesto. |

`openspec validate dashboard-apresentacao --strict`: válida.

**Veredito: ⚠️ aprovada com ressalvas** (sem ❌; ressalvas RR1–RR7 incorporadas). Liberada para o `coder`.
