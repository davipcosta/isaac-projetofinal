# 05 — Transformações

**Objetivo do documento:** registrar o que cada camada faz — e o que deliberadamente não faz — com os dados, passo a
passo, de modo que alguém de fora consiga refazer o caminho das fontes até a Gold.

> Esqueleto criado na change `setup-projeto`.

## Bronze

A Bronze (`src/bronze/`, executada por `make run` ou `python -m src.pipeline --camadas bronze`) **não transforma
dados**: ela coleta, confere e guarda. Passo a passo:

0. **Limpa resíduos**: apaga qualquer `*.part` sob `data/bronze/` deixado por uma execução anterior interrompida no
   meio da gravação (processo morto, queda de energia), com um aviso no log por arquivo. O caminho final nunca é afetado
   por um `.part`; a limpeza só garante que a Bronze saia de qualquer execução sem arquivos parciais.
1. **Planeja** os arquivos a partir de `sources` do `config.yaml` (`plan_downloads`): uma tarefa por fonte e, nas fontes
   anuais (`rc_obitos`, `rc_nascidos`), uma por ano, com `{ano}` substituído na URL e no nome do arquivo. Resultado: 11
   arquivos (10 até a change `dashboard-streamlit`, que acrescentou a malha municipal), ordenados por (fonte, nome do
   arquivo).
2. **Pula** o que já está íntegro: arquivo em `data/bronze/<fonte>/<arquivo>` **e** entrada no manifesto com a mesma
   URL, o mesmo formato e o mesmo sha256 do arquivo em disco. Arquivo alterado, sem entrada ou com URL diferente é
   baixado de novo. Entrada malformada é ignorada; chave (fonte, arquivo) **repetida** no manifesto torna-o ambíguo para
   aquele arquivo, e todas as entradas dessa chave são descartadas (o arquivo é recoletado). `--refresh` baixa tudo.
3. **Baixa** os demais em paralelo (`ThreadPoolExecutor`, `http.max_workers` threads, só GET, retry com backoff
   exponencial; detalhes em `06_paralelismo.md`).
4. **Confere a estrutura** na chegada, sem alterar os bytes: JSON do SIDRA = lista cujo item 0 é o cabeçalho (chave `V`)
   e com ao menos uma linha de dados; Localidades = lista JSON não vazia; malha municipal = objeto JSON com
   `type = FeatureCollection` e lista `features` não vazia; SINISA = zip válido que contém o membro
   `SINISA_Resultados_Ref2023/Água - Base Municipal/SINISA_AGUA_Indicadores_Base Municipal_2023.xlsx` (nomes comparados em
   Unicode NFC). Resposta reprovada (por exemplo, HTML de erro com status 200) conta como tentativa falha e é repetida.
5. **Grava de forma atômica**: os bytes vão para `<arquivo>.part`, o sha256 do que foi escrito é conferido com o dos
   bytes recebidos e só então `os.replace` coloca o arquivo no lugar. Em erro, o `.part` é apagado e a versão anterior
   (se havia) fica intacta.
6. **Registra a proveniência** em `data/bronze/manifest.json` (só a thread principal escreve, ao fim, de forma atômica):
   fonte, caminho, URL, data/hora UTC da coleta, sha256, tamanho e formato. Se a recoleta de um arquivo falhar, a versão
   anterior e a sua entrada são mantidas.
7. **Termina com erro** se algum arquivo falhar em todas as tentativas, nomeando todos os que falharam — depois de gravar
   os demais e o manifesto.

O que a Bronze **não** faz (fica para a Silver): converter tipos; interpretar os símbolos do SIDRA (`-` = zero absoluto;
`..`, `...`, `X` = não disponível); descartar a linha 0 (cabeçalho) dos JSON do SIDRA; filtrar categorias, idades ou
municípios; somar os anos do triênio; extrair o zip ou ler a planilha do SINISA; tratar os textos "Não Calc." do SINISA.
O conteúdo baixado nunca é executado: é lido só como dados (JSON, GeoJSON e metadados do zip).

Volumes medidos nos arquivos brutos e limitações de cada fonte: `02_datasets.md`. Vitrine da camada:
`notebooks/01_bronze.ipynb` (`make notebooks`).

## Silver

A Silver (`src/silver/`, executada por `make run` ou `python -m src.pipeline --camadas silver`) transforma os 11
arquivos da Bronze no modelo relacional do esquema `silver` (13 tabelas em 3FN; ver `04_modelagem_dados.md`). Lê
**só** a Bronze local, nunca a rede. Toda regra está na seção `silver` do `config.yaml` (códigos de categoria, rótulos,
marcações, símbolos, colunas do SINISA); o código não tem nenhum desses valores fixo. Cada regra tem a hipótese e a
verificação registradas em `09_registro_decisoes.md` (decisões 15–33; as da malha municipal, 54–58).

### Passo a passo

1. **Confere a Bronze** (`bronze_input.py`): cada arquivo do plano precisa existir e ter o sha256 do manifesto. Se
   algum faltar ou divergir, a camada para **antes de abrir o banco**, com erro que lista todos os arquivos com
   problema (o esquema `silver` anterior fica intacto).
2. **Lê e limpa em memória** (`readers/`, `transform.py`, `build.py`), sem tocar no banco. Qualquer dado que contrarie
   as regras interrompe a camada com mensagem que identifica arquivo, linha/célula e valor.
3. **Recria e carrega o esquema numa transação** (`load.py`): executa `schema.sql` (`DROP SCHEMA IF EXISTS silver
   CASCADE` + DDL) e insere as tabelas em ordem de dependência, conferindo o número de linhas de cada inserção.
4. **Valida** (`quality.py`) dentro da mesma transação: 12 validações bloqueantes e 4 alertas. Grava o relatório
   `paths.reports/silver.relatorio_qualidade` (= `data/reports/silver_qualidade.json`). Se uma bloqueante falhar, faz
   `ROLLBACK` (o esquema anterior fica) e termina com erro que nomeia as validações; senão, `COMMIT`.

Duas execuções seguidas sobre a mesma Bronze produzem tabelas idênticas: o esquema é recriado do zero, as linhas são
inseridas ordenadas pela PK e os ids substitutos saem de `ROW_NUMBER()` sobre a chave natural ordenada.

### Regras por fonte

**API de Localidades → `municipio`.** Lista JSON de objetos com `id` e `nome`. O `id` (inteiro) vira texto de 7
dígitos; o nome é normalizado (NFC, sem espaços extras). Todo código precisa começar por `silver.uf_codigo` (15) e não
pode repetir; o total precisa ser `silver.municipios_esperados` (144, validação bloqueante). É a **única** fonte de
nomes: os nomes que o SIDRA e o SINISA repetem só são conferidos (alerta `nomes_municipio_entre_fontes`).

**API de Malhas → `municipio_geometria`.** Lido só com `json` da biblioteca padrão (`readers/malha.py`), nunca
executado. Antes de decodificar, o tamanho do arquivo é conferido contra `silver.geometria.max_bytes` (10 MiB; a malha
tem 755.558 bytes) e a leitura para no teto; `NaN`, `Infinity` e `-Infinity` são decodificados como número não finito
(`parse_constant`) e recusados na validação de coordenadas, como o `1e400`, nomeando o município; JSON aninhado demais
para decodificar também é erro de formato (decisão 54). O arquivo precisa ser uma `FeatureCollection`; de cada
feature, o código vem de `properties.codarea`
(`silver.geometria.campo_codigo`, mesma conversão de código das demais fontes) e a geometria precisa ser `Polygon` ou
`MultiPolygon` (`silver.geometria.tipos_aceitos`), com anéis de ao menos 4 posições e toda posição um par
(longitude, latitude) de números finitos — não booleanos — dentro da caixa do Pará (`silver.geometria.bbox`: lon −59,5
a −45,5; lat −10,5 a 3,0). Qualquer violação interrompe a camada nomeando o município (código e nome) e o problema,
antes de abrir o banco. A geometria é gravada como texto JSON **canônico** (`sort_keys`, sem espaços, `allow_nan=False`),
para a Gold e a impressão digital serem determinísticas; nenhuma coordenada é alterada (decisões 54–58). A cobertura —
uma feature por município da lista de referência, nenhum código a mais nem repetido — é a validação bloqueante
`geometria_uma_por_municipio`. Na Bronze de 2026-12-03: 144 features (137 `Polygon`, 7 `MultiPolygon`), 144
geometrias gravadas.

**Código do município (todas as fontes).** Aceita inteiro (`1500107`), float integral (`1500107.0`) ou texto
(`"1500107"`, `"1500107.0"`) e grava `"1500107"`. Não há preenchimento com zeros à esquerda: um código de 6 dígitos é
rejeitado (seria o formato sem dígito verificador de outros sistemas, e "corrigi-lo" com zero geraria um código
errado). Código de fonte que não está na API de Localidades interrompe a camada, listando os códigos.

**SIDRA (6803, 6805, 2654, 2612) — leitor genérico.** O item 0 do JSON é o cabeçalho: é conferido (precisa declarar
os campos usados, `silver.sidra_campos` e o campo da categoria) e descartado. Valor só com dígitos vira inteiro; `-`
vira 0 (`silver.sidra_simbolos`: zero absoluto); **qualquer outro** valor não numérico (`..`, `...`, `X`, vírgula,
negativo) interrompe a camada com erro que lista tabela, arquivo, município, categoria, ano e símbolo de cada célula.
Linha repetida (município, ano, categoria) também interrompe. Na Bronze de 2026-12-01 o único símbolo é `-` (414
células na água, 15 no esgoto, 592 nos óbitos, nenhuma nos nascidos) e o SIDRA nunca escreve `0`.

**Censo 2022 — água (6803) e esgoto (6805).** Só as categorias-folha configuradas entram nos fatos: 15 formas de
abastecimento e 8 tipos de esgotamento. O Total (72129; 46292) é guardado à parte só para a validação bloqueante
"soma das folhas = total" e **não** é gravado; os subtotais 72145 e 72153 (água) e 46290 (esgoto = 72110 + 72111) são
descartados (288 e 144 linhas). Categoria presente no arquivo e não prevista no config, ou categoria configurada
ausente, interrompe a camada; o rótulo de cada categoria no arquivo precisa ser igual ao `descricao` do config. As
marcações `rede_geral_principal` (só 72144) e `precario` (72113, 92858, 72114, 72115, 92861) vêm do config e definem as
medidas de H1 e H2 (`01_objetivo_e_recorte.md`).

**Registro Civil — óbitos (2654).** Os três arquivos anuais são juntados; cada linha precisa ser do ano do seu arquivo.
Gravam-se as faixas 5923 (< 7 dias, neonatal precoce, 0–6 dias), 5931 (7–27 dias, neonatal tardio) e 5935 (28–364
dias, pós-neonatal); a faixa 5922 ("menos de 1 ano") fica à parte, só para a validação bloqueante "componentes somam o
total". Município = lugar de residência (decisão 1).

**Registro Civil — nascidos vivos (2612).** Um valor por município e ano (todas as classificações em Total), lugar de
residência da mãe (decisão 2).

**SINISA 2023 — planilha de água por município.** O zip da Bronze **não é extraído**: o membro esperado é lido para a
memória com `zipfile` (no máximo `silver.sinisa.max_bytes_membro` = 50 MiB descompactados, conferidos antes de
descompactar; decisão 32) e aberto com `openpyxl` em modo somente leitura e `data_only=True` (valores; nada do arquivo é
executado). Aba `Atendimento`; nomes das colunas na linha 8 (`silver.sinisa.linha_cabecalho`), localizadas pelo nome
(falta de coluna interrompe a camada). As linhas 9 (unidades: "Percentual", com o código vazio) e 10 (rótulos técnicos:
`cod_IBGE`, `CAD0002`, `IAG0004`…) e as de outras UFs são descartadas pelo filtro `UF = PA`; o código só é convertido
**depois** do filtro. Restam 116 linhas (116 municípios).
- *Prestadores múltiplos:* natureza, nome e sigla são separados por `;` (`silver.sinisa.separador_prestadores`),
  normalizados e alinhados pela posição. Número de partes diferente entre nome e natureza (ou sigla não vazia com outro
  número de partes) interrompe a camada, nomeando a linha e o município. Sigla vazia vira NULL; natureza ou nome
  vazio interrompe a camada nomeando o município (decisão 33).
- *Chave do prestador:* natureza Município ou Autarquia (`silver.sinisa.naturezas_locais`) → prestador local,
  chave = (nome normalizado, município atendido = `cod_municipio_sede`); demais naturezas → chave = nome normalizado,
  sede NULL. "Normalizado" = NFC, `strip`, espaços internos colapsados; caixa e acentos preservados. O mesmo prestador
  com natureza ou sigla diferente entre municípios interrompe a camada. Resultado: 56 prestadores (47 locais + 9
  regionais), 4 naturezas e 117 vínculos município–prestador (Breu Branco tem dois).
- *Indicador:* só IAG0004 (% de domicílios totais atendidos com rede de água). Número entre 0 e 100 com até 2 casas →
  `DECIMAL(5,2)` e status `calculado`; texto que começa por "Não Calc." → NULL, com o texto original no status (4
  municípios, todos "Não Calc.- Regra 2 Não Atend."); qualquer outro texto, célula vazia, valor fora de 0–100 ou com
  mais de 2 casas interrompe a camada.

### Validações (relatório `data/reports/silver_qualidade.json`)

| Validação | Severidade | Resultado em 2026-12-01 |
|---|---|---|
| `municipios_esperados` | bloqueante | 144 = 144 |
| `geometria_uma_por_municipio` | bloqueante | 144 features, 144 geometrias (137 `Polygon`, 7 `MultiPolygon`); 0 sem geometria, 0 a mais, 0 repetidas (Bronze de 2026-12-03) |
| `agua_folhas_somam_total` / `esgoto_folhas_somam_total` | bloqueante | 0 divergências em 144 municípios; total do PA 2.444.319 domicílios nas duas |
| `obitos_componentes_somam_menos_1_ano` | bloqueante | 0 divergências em 432 pares município × ano |
| `cobertura_censo_agua` / `_esgoto` / `_obito_infantil` / `_nascido_vivo` | bloqueante | 2.160 / 1.152 / 1.296 / 432 linhas (= produto das dimensões) |
| `sinisa_municipios_existem` | bloqueante | 116 municípios, 0 desconhecidos |
| `percentuais_entre_0_e_100` | bloqueante | 112 calculados (mín. 0, máx. 100), 4 nulos |
| `sede_coerente_com_natureza` | bloqueante | 0 violações (47 locais, 9 regionais) |
| `municipios_sem_prestador_sinisa` | alerta | 28 municípios sem prestador (status `falhou` = encontrou ocorrências) |
| `prestadores_regionais_nomes_parecidos` | alerta | 0 pares com similaridade ≥ 0,85 entre os 9 regionais |
| `concordancia_censo_sinisa_agua` | alerta | 112 pares; Spearman 0,44; mediana SINISA − Censo = −14,6 p.p. (decisão 26) |
| `nomes_municipio_entre_fontes` | alerta | SIDRA: 144/144 iguais; SINISA: 1 divergência ("Pau D Arco" × "Pau D'Arco") |

### O que foi descartado, e por quê

| Descartado | Por quê |
|---|---|
| Linha 0 dos JSON do SIDRA | É o cabeçalho (rótulos), não dado. |
| Totais (72129, 46292, 5922) | Derivados da soma das folhas/componentes; guardá-los violaria a 3FN. Usados só para validar. |
| Subtotais 72145, 72153, 46290 | Somariam duas vezes os mesmos domicílios. |
| Nomes de município do SIDRA e do SINISA | Repetiriam o atributo de `municipio` (3FN); usados só na conferência. |
| Linhas 1–7, 9 e 10 da aba do SINISA e linhas de outras UFs | Título, unidades e rótulos técnicos; fora do recorte. |
| Colunas do SINISA além de código, UF, município, natureza, prestador, sigla e IAG0004 | Não respondem à pergunta (decisão 26: o indicador só valida a medida do Censo). |
| As 8 outras planilhas do zip do SINISA | Fora do escopo (decisão 5). |

O que a Silver **não** faz (fica para a Gold): percentuais por município, soma do triênio, taxas por 1.000 nascidos
vivos, quartis e o agrupamento dos prestadores em COSANPA / municipal / privado / sem informação. Nenhum valor ausente
é imputado.

Vitrine da camada: `notebooks/02_silver.ipynb` (`make notebooks`).

## Gold

A Gold (`src/gold/`, executada por `make run` ou `python -m src.pipeline --camadas gold`) lê **só** o esquema `silver`
e reconstrói o esquema `gold` (3 tabelas; ver `04_modelagem_dados.md`). Toda regra está na seção `gold` do
`config.yaml` (multiplicador das taxas, número de quantis, grupos de prestador e a natureza jurídica de cada grupo); o
código não tem rótulos de grupo nem naturezas fixos. As hipóteses operacionais de cada agregação e junção estão em
`09_registro_decisoes.md` (decisões 34–45; ajustes da change `testes-e-auditoria-final` nas decisões 46–51).

### Passo a passo

1. **Confere a entrada** (`load.py`): o banco e as 13 tabelas da Silver lidas pela Gold existem (senão: erro "execute a
   camada silver antes da gold"); os componentes `neonatal_precoce` e `pos_neonatal` existem em
   `silver.faixa_idade_obito`; todo município tem domicílios (> 0) no Censo de água e no de esgoto; todo município com
   **um** prestador tem natureza jurídica mapeada a um grupo de `gold.grupos_prestador`. Qualquer violação interrompe a
   camada com erro que nomeia o município (código e nome) e o valor, **antes** de alterar o esquema `gold`.
2. **Recria e carrega o esquema numa transação**: executa `schema.sql` (`DROP SCHEMA IF EXISTS gold CASCADE` + DDL +
   `COMMENT ON` de toda tabela e coluna) e insere, por `INSERT … SELECT` sobre a Silver, `dim_municipio` (cópia de
   `silver.municipio` com a geometria de `silver.municipio_geometria`), `dim_tipo_prestador_agua` (grupos do config, ids fixos) e `fato_saneamento_mortalidade`,
   conferindo o número de linhas de cada inserção (144, 5, 144).
3. **Valida** (`quality.py`) dentro da mesma transação: 8 validações, todas bloqueantes. Grava o relatório
   `paths.reports/gold.relatorio_qualidade` (= `data/reports/gold_qualidade.json`) com o status e o detalhe numérico de
   cada uma, as contagens por tabela, os municípios por grupo de prestador e os totais do Pará. Se uma falhar, faz
   `ROLLBACK` (o esquema `gold` anterior fica) e termina com erro que nomeia as validações (e, na da sigla, o prestador);
   senão, `COMMIT`.
4. **Grava a impressão digital** (`fingerprint.py`) depois do `COMMIT`: sha256 de cada tabela do esquema `gold` sobre uma
   serialização canônica (linhas ordenadas pela PK, colunas na ordem do DDL, DECIMAL com a escala do tipo, NULL como
   `null`) e sha256 global, em `paths.reports/reproducao.impressao_digital` (= `data/reports/gold_fingerprint.json`),
   com a versão do servidor PostgreSQL (antes, do DuckDB) e o sha256 do manifesto da Bronze fora do hash (decisão 50).

Duas execuções seguidas sobre a mesma Silver produzem tabelas idênticas (mesma impressão digital): o esquema é
recriado do zero, as linhas são inseridas ordenadas pela PK, os ids dos grupos são fixos e os quartis têm desempate
pelo código do município. `make reproduce` confere isso de ponta a ponta contra a referência versionada
`lauda/reproducao.json` (decisão 51).

### Agregações e cálculos

| Coluna(s) | Regra | Decisão |
|---|---|---|
| `pct_dom_sem_rede_agua` | 100 × domicílios das formas **sem** a marcação `rede_geral_principal` ÷ total do município (soma das 15 folhas); sem nenhuma linha dessas formas o numerador é 0 (`COALESCE`) | 34, 46 |
| `pct_dom_esgoto_precario` | 100 × domicílios dos 5 tipos com `precario = true` ÷ total do município (soma das 8 folhas); sem nenhuma linha desses tipos o numerador é 0 (`COALESCE`) | 34, 46 |
| arredondamento | cálculo em `DOUBLE`; gravação com `CAST(ROUND(valor, 2) AS DECIMAL(5,2))` (percentuais) ou `DECIMAL(7,2)` (taxas), meio para longe do zero | 35 |
| `quartil_sem_rede_agua`, `quartil_esgoto_precario` | `NTILE(4) OVER (ORDER BY percentual exato, cod_municipio)`: 36 municípios por quartil, 1 = menor percentual | 36 |
| `nascidos_vivos`, `obitos_neonatal_precoce`, `obitos_pos_neonatal` | soma de 2021, 2022 e 2023 (todos os anos da Silver) por município | 37 |
| `tx_mort_neonatal_precoce`, `tx_mort_pos_neonatal` | óbitos × `gold.multiplicador_taxa` (1.000) ÷ nascidos vivos; NULL se não houver nascidos vivos | 38, 39 |
| `id_tipo_prestador` | 0 prestadores no SINISA → "Sem informação no SINISA 2023"; > 1 → "Mais de um prestador"; 1 → grupo da natureza jurídica (Sociedade de economia mista → COSANPA; Município ou Autarquia → Serviço municipal; Empresa privada → Empresa privada) | 40–43 |
| limites do DDL | `gold.n_quantis` tem de ser 4 e os ids de `gold.grupos_prestador` têm de estar em 1–5 (os CHECKs do `schema.sql`); outro valor para em `load_config` com `ConfigError` que nomeia a chave | 49 |

**Medianas** (relatório, notebook e `08_resultados_gold.md`, um único método; decisão 48): média dos dois valores
centrais dos valores gravados na Gold (144 é par), calculada em DOUBLE (`MEDIAN(CAST(col AS DOUBLE))`); o relatório
a guarda com 3 casas (exata: 2,595) e o notebook e a `lauda/` a apresentam com 2 casas, meio para cima (2,60). O
`MEDIAN` direto sobre o DECIMAL truncaria a 3.ª casa (2,59).

### Validações (relatório `data/reports/gold_qualidade.json`)

| Validação | Resultado em 2026-12-02 (Bronze de 2026-12-01) |
|---|---|
| `uma_linha_por_municipio` | 144 linhas no fato, 144 códigos distintos, 144 em `dim_municipio` e em `silver.municipio` |
| `conservacao_de_totais` | anos 2021–2023 somados; NV 371.017, neonatal precoce 1.472, pós-neonatal 1.087 — iguais na Silver e na Gold, 0 municípios divergentes |
| `percentuais_entre_0_e_100` | 0 fora de 0–100; água 7,09–96,92 (mediana 54,63); esgoto 9,45–99,45 (mediana 76,735 → 76,74) |
| `quantis_balanceados_e_ordenados` | 36 municípios em cada quartil das duas exposições; nenhum quartil com percentual acima do mínimo do seguinte |
| `taxas_coerentes` | 0 nascidos vivos em nenhum município → 0 taxas NULL; 0 taxas divergentes do recálculo; medianas municipais: pós-neonatal 2,595 → 2,60, neonatal precoce 3,26 |
| `sem_fk_orfa` | 0 órfãos nas duas FKs |
| `sigla_exigida_por_natureza` | 1 prestador "Sociedade de economia mista" (Companhia de Saneamento do Pará), sigla COSANPA |
| `municipios_por_grupo_somam_esperado` | 51 + 46 + 18 + 1 + 28 = 144 |

### O que a Gold não faz

- **Nenhum teste estatístico nem modelo** (Spearman, razão de taxas, Poisson, Kruskal-Wallis): ficam como "análise
  seguinte" no notebook e em `08_resultados_gold.md`.
- Não leva para a Gold o componente **neonatal tardio** (7–27 dias), o indicador de atendimento do SINISA
  (`sinisa_atendimento_agua`, decisão 26), os nomes e siglas dos prestadores nem a série anual: nenhuma hipótese os usa.
- Não suaviza taxas nem imputa nada; não usa covariáveis socioeconômicas.

Vitrine da camada: `notebooks/03_gold.ipynb` (`make notebooks`), que só lê o esquema `gold` (somente leitura) e o
relatório da camada.

## Dashboard (change `dashboard-streamlit`)

O dashboard (`make dashboard`, `src/dashboard/`) **não grava nada**: lê as três tabelas do esquema `gold` com
`read_only=True`, fecha a conexão e trabalha sobre os DataFrames (decisão 60). Os cálculos são os do notebook
`03_gold`, sem nenhum novo:

- **KPIs do Pará** e taxas agregadas por quartil e por grupo de prestador: Σ óbitos ÷ Σ nascidos vivos × 1.000,
  arredondadas a 2 casas (meio para cima) só no fim; a diferença Q4 − Q1 também sai das taxas exatas (decisão 47). Sem
  filtro: 371.017 nascidos vivos, 1.087 óbitos pós-neonatais, taxas 2,93 e 3,97, iguais ao `resumo_uf` da Gold.
- **Filtros** (grupo de prestador e mínimo de nascidos vivos) só escolhem municípios: quartis e grupos continuam os
  gravados na Gold, nada é recalculado (decisão 61). Os KPIs do topo ficam sempre no Pará inteiro; a seleção aparece
  numa linha à parte.
- **Mediana** do % sem rede por grupo: média dos dois centrais quando n é par, 2 casas meio para cima (decisão 48).
- **Ranking**: ordenado pela métrica, desempate pelo código do município, ausentes por último.
- **Mapa**: a FeatureCollection usa `dim_municipio.geometria_geojson`; para o Plotly, só a ordem dos vértices de cada
  anel é invertida (decisão 62). Nada é suavizado, projetado ou simplificado no código.
- Nenhuma correlação, teste, modelo, linha de tendência ou novo agrupamento (`.corr(`, `qcut`, `NTILE`, `trendline`
  não aparecem em `src/dashboard/`); a "Análise seguinte" de cada hipótese é só texto lido de `08_resultados_gold.md`
  (decisão 63).

### Apresentação por seções (change `dashboard-apresentacao`)

A change reorganiza a tela para a apresentação oral, **sem nenhum cálculo novo sobre a Gold** além do critério
descritivo de cada hipótese (abaixo). O dashboard continua sem gravar nada.

- **Seções**: `Introdução`, `Dados e ligações`, `H1 — Água`, `H2 — Esgoto`, `H3 — Prestador de água` e `Municípios`,
  na ordem de `config.yaml` → `dashboard.secoes` (o `load_config` recusa seção ausente, repetida ou fora de ordem e
  apresentador vazio, nomeando a chave). Os filtros ficam numa barra no topo e valem para todas as seções; os KPIs da
  Introdução e os pontos de leitura são sempre do Pará inteiro.
- **Textos** (`src/dashboard/conteudo.yaml`, lido com `yaml.safe_load` só pelo dashboard; o pipeline não depende dele):
  esquema de chaves obrigatórias e textos não vazios. Todo número que viria da Gold é um marcador `{nome}` de um
  conjunto fechado (`data.MARCADORES`), preenchido por `data.marcadores(gold, config)` a partir da Gold **sem filtro**
  e formatado em pt-BR (ex.: `{nascidos_vivos}` → 371.017, `{agua_taxa_quartil_maior_sem_ele}` → 3,02,
  `{sinisa_cobertos}` → 116, `{sem_informacao}` → 28). Arquivo ausente, YAML inválido, chave faltando ou marcador
  desconhecido → aviso na tela e no log, sem exceção.
- **Manifesto da Bronze** (`paths.bronze/manifest.json`): lido só para leitura (`read_text` + `json.loads`), com leitor
  próprio (não importa `src.bronze`); entrada sem campo obrigatório ou de fonte desconhecida é omitida com aviso que
  cita o número da entrada; fonte do config sem arquivo também gera aviso. Hoje: 11 arquivos, 7 fontes, 23.219.849
  bytes, nenhum aviso. Os municípios cobertos por fonte vêm da Gold (144 em todas; SINISA 116).
- **Diagrama de ligação**: texto DOT gerado de `conteudo.yaml` → `ligacoes` (fonte → tabelas da Silver → tabelas da
  Gold) e do campo do código IBGE de cada fonte (`config.yaml`), desenhado no navegador por `st.graphviz_chart`.
- **Critério descritivo** (cartão 5 de cada hipótese), sobre as taxas exatas (`Fraction` de Σ óbitos ÷ Σ nascidos
  vivos, decisão 47): H1/H2 → *atendido* se Q4 − Q1 da taxa pós-neonatal > 0 **e** maior que Q4 − Q1 da neonatal
  precoce; H3 → *atendido* se a mediana do % sem rede **e** a taxa pós-neonatal do grupo COSANPA forem estritamente
  maiores que o maior valor entre os grupos de comparação (serviço municipal, empresa privada). Empate conta como
  *não atendido*; quartil ou grupo sem municípios ou sem nascidos vivos → *indisponível*. Na Gold real, sem filtro:
  H1 −0,48 / +0,68, H2 −1,10 / −0,80, H3 COSANPA 59,01 % / 2,91 contra 59,62 % / 3,13 → os três *não atendidos*.
- **Figuras**: barras, mapas, dispersões em `mode="markers"` e roscas de grupo de prestador (sem linhas de referência,
  linhas de tendência, pizza cheia nem eixo duplo); os KPIs têm uma minissérie do `st.metric` com a distribuição entre
  municípios, quartis ou grupos (decisão 82); a taxa do Pará aparece no título da legenda das barras. Tema escuro: o
  desfecho usa a escala rosa `#6B1F50 → #FF8CCB` (escura → clara; lista usada inteira; o recorte `escala_inicio` vale
  só para escalas nomeadas: `ice`, `Agsunset`, `Tealgrn_r`) e municípios fora do filtro ficam em `#30333A`.
- **Tempo de um rerun** após trocar o filtro (R11, medido em 2026-12-03 com a Gold real): no servidor, com
  `AppTest`, 1,3–1,9 s (1,9–2,3 s na primeira execução, sem cache); no navegador (Playwright, Chromium headless, do
  toque no controle deslizante até a página sem elementos desatualizados), 1,7–2,4 s em quatro trocas seguidas
  (2.370, 2.027, 1.809 e 1.735 ms). Cada rerun envia ≈ 5,1 MB de figuras Plotly (sete mapas de ≈ 700 KB); as
  FeatureCollections e as figuras dos mapas ficam em `st.cache_data` com chave (data de modificação e tamanho do
  banco, municípios selecionados, cores), então uma seleção repetida não refaz os mapas.
