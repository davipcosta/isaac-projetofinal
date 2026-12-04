# 08 — Resultados da Gold

**Objetivo do documento:** mapear cada tabela e coluna da Gold a uma hipótese (H1–H3 de `01_objetivo_e_recorte.md`),
mostrar o que a Gold permite ver para cada hipótese e deixar claro qual análise estatística viria em seguida.

Gold construída pela change `agregacao-gold` (`make run`; DDL em `src/gold/schema.sql`) a partir da Silver da Bronze de
2026-12-01. Vitrine: `notebooks/03_gold.ipynb` (`make notebooks`), que lê **só** o esquema `gold`; apresentação interativa:
`make dashboard` (seção "Dashboard", abaixo). Números abaixo
conferidos contra o banco (esquema `gold` do PostgreSQL; antes da change `migracao-postgresql`, `data/warehouse.duckdb`, com os mesmos valores) e o relatório `data/reports/gold_qualidade.json`. A Gold descrita
aqui tem hash global `f9bc7e65fc595423d4c2767e1c237dfa950178927363c258c8009a476d3b014f` (impressão digital registrada em
`lauda/reproducao.json`; `make reproduce` confere que uma reexecução do zero chega a ela). Todos os números são
**descritivos**: nenhum teste estatístico nem modelo foi executado (fora do escopo; ver "Análise seguinte").

**Convenções numéricas.** Taxa agregada e diferença Q4 − Q1 saem das contagens (Σ óbitos ÷ Σ nascidos vivos × 1.000),
sem arredondar no meio, e só o resultado final é arredondado a 2 casas (decisão 47). Mediana = média dos dois valores
centrais (quando n é par) dos valores gravados na Gold, calculada em DOUBLE (`MEDIAN(CAST(col AS DOUBLE))` no relatório,
`median()` do pandas no notebook) e apresentada com 2 casas, meio para cima: 2,595 → 2,60 (decisão 48). O relatório
guarda a mediana com 3 casas.

## Tabelas da Gold × hipóteses

| Tabela | Grão | Linhas | Pergunta que responde | Onde é usada (notebook) | Hipóteses |
|---|---|---|---|---|---|
| `fato_saneamento_mortalidade` | município | 144 | Em cada município, quanto falta de saneamento (água, esgoto), quantos nascidos vivos e óbitos neonatais precoces e pós-neonatais foram registrados no triênio 2021–2023, com que taxa, e quem presta o serviço de água? | Figuras 1–5, Tabelas 1–3 | H1, H2, H3 |
| `dim_municipio` | município | 144 | Qual é o nome do município (para rotular extremos) e qual é o seu contorno (para o mapa)? | Figuras 1 e 3 (rótulos dos 5 maiores), Figura 6 (mapas), Tabela 1 | H1, H2 |
| `dim_tipo_prestador_agua` | grupo de prestador | 5 | Qual é o rótulo de cada grupo de prestador de água? | Figura 5, Tabela 3 | H3 |

Figuras e tabelas do notebook: **Figura 1** (H1, dispersões % sem rede × taxa pós-neonatal e × neonatal precoce),
**Figura 2** (H1, taxas agregadas por quartil de água), **Figura 3** (H2, dispersões do % de esgoto precário),
**Figura 4** (H2, taxas agregadas por quartil de esgoto), **Tabela 1** (H1/H2, 5 municípios com maior taxa
pós-neonatal), **Tabela 2** (H1/H2, taxas agregadas por quartil e critério descritivo), **Figura 5** (H3, taxa agregada
pós-neonatal e mediana do % sem rede por grupo de prestador, com o n), **Tabela 3** (H3, números da Figura 5 e critério),
**Figura 6** (H1/H2, mapas coropléticos da taxa pós-neonatal e das duas exposições, a partir de
`dim_municipio.geometria_geojson`).

### Mapa coluna → hipótese → figura/tabela do notebook

| Tabela | Coluna | Hipótese | Figura/tabela do notebook | Papel |
|---|---|---|---|---|
| `dim_municipio` | `cod_municipio` | H1, H2, H3 | Figuras 1–6, Tabelas 1–3 (junção com o fato; na Figura 6, com a geometria) | chave de junção |
| `dim_municipio` | `nome_municipio` | H1, H2 | Figura 1, Figura 3 (rótulos dos 5 maiores), Tabela 1 | rótulo |
| `dim_municipio` | `geometria_geojson` | H1, H2 | Figura 6 (contorno de cada município nos mapas coropléticos) | geometria do mapa |
| `dim_tipo_prestador_agua` | `id_tipo_prestador` | H3 | Figura 5, Tabela 3 (ordem dos grupos) | chave de junção e ordem |
| `dim_tipo_prestador_agua` | `descricao` | H3 | Figura 5, Tabela 3 (rótulo dos grupos); Tabela 1 (contexto) | rótulo |
| `fato_saneamento_mortalidade` | `cod_municipio` | H1, H2, H3 | Figuras 2, 4 e 5 e Tabelas 2 e 3 (n de municípios = contagem de `cod_municipio`) | grão e contagem |
| `fato_saneamento_mortalidade` | `id_tipo_prestador` | H3 | Figura 5, Tabela 3 | exposição de H3 |
| `fato_saneamento_mortalidade` | `pct_dom_sem_rede_agua` | H1, H3 | Figura 1 (eixo x), Figura 2 (faixa de cada quartil), Tabela 1; Figura 5 e Tabela 3 (mediana por grupo); Figura 6 (mapa central) | exposição |
| `fato_saneamento_mortalidade` | `pct_dom_esgoto_precario` | H2 | Figura 3 (eixo x), Figura 4 (faixa de cada quartil), Tabela 1; Figura 6 (mapa da direita) | exposição |
| `fato_saneamento_mortalidade` | `quartil_sem_rede_agua` | H1 | Figura 2, Tabela 2, Tabela 1 | exposição em quartis |
| `fato_saneamento_mortalidade` | `quartil_esgoto_precario` | H2 | Figura 4, Tabela 2, Tabela 1 | exposição em quartis |
| `fato_saneamento_mortalidade` | `nascidos_vivos` | H1, H2, H3 | Figuras 1 e 3 (tamanho do ponto); Figuras 2, 4 e 5 e Tabelas 2 e 3 (denominador das taxas agregadas); Tabela 1 | denominador e peso |
| `fato_saneamento_mortalidade` | `obitos_neonatal_precoce` | H1, H2 (contraste) | Figuras 2 e 4, Tabela 2 (taxa agregada neonatal precoce), Tabela 1 | contraste |
| `fato_saneamento_mortalidade` | `obitos_pos_neonatal` | H1, H2, H3 | Figuras 2, 4 e 5, Tabelas 2 e 3 (taxa agregada pós-neonatal), Tabela 1 | desfecho |
| `fato_saneamento_mortalidade` | `tx_mort_neonatal_precoce` | H1, H2 (contraste) | Figura 1 e Figura 3 (painel da direita), Tabela 1 | contraste |
| `fato_saneamento_mortalidade` | `tx_mort_pos_neonatal` | H1, H2 | Figura 1 e Figura 3 (painel da esquerda e escolha dos 5 rotulados), Tabela 1 (ordenação); Figura 6 (mapa da esquerda) | desfecho |

**Taxa agregada** de um grupo de municípios (quartil ou grupo de prestador) = Σ óbitos ÷ Σ nascidos vivos × 1.000, a
partir das contagens do fato. É por isso que o fato guarda as contagens ao lado das taxas: a média de taxas municipais
daria o mesmo peso a um município com 145 e a outro com 45.770 nascidos vivos.

## Panorama do fato (Pará, triênio 2021–2023)

| Medida | Valor |
|---|---|
| Nascidos vivos registrados (mães residentes) | 371.017 (145 a 45.770 por município; 48 municípios com menos de 1.000) |
| Óbitos pós-neonatais registrados (28–364 dias) | 1.087 → taxa agregada **2,93** por 1.000 NV (municipal: mín. 0, mediana 2,60, máx. 10,24) |
| Óbitos neonatais precoces registrados (0–6 dias) | 1.472 → taxa agregada **3,97** por 1.000 NV (municipal: mín. 0, mediana 3,26, máx. 12,47) |
| Municípios com 0 óbito pós-neonatal / com menos de 5 | 17 / 85 |
| `pct_dom_sem_rede_agua` | mín. 7,09 · mediana 54,63 · máx. 96,92 |
| `pct_dom_esgoto_precario` | mín. 9,45 · mediana 76,74 · máx. 99,45 |
| Grupos de prestador | COSANPA 51 · Serviço municipal 46 · Empresa privada 18 · Mais de um prestador 1 (Breu Branco) · Sem informação no SINISA 2023 28 (soma 144) |

Nenhum município tem 0 nascido vivo no triênio, então nenhuma taxa é NULL. Validações da camada (todas bloqueantes,
todas `ok`): uma linha por município; conservação dos totais em relação à Silver; percentuais em 0–100; quartis com 36
municípios cada e sem sobreposição; taxas coerentes com as contagens; nenhuma FK órfã; a única "Sociedade de economia
mista" é a COSANPA; soma dos grupos = 144.

## H1 — Acesso à rede geral de água × mortalidade pós-neonatal

**O que a Gold mostra** (Figuras 1 e 2, Tabelas 1 e 2):

| Quartil de `pct_dom_sem_rede_agua` | Faixa (%) | Nascidos vivos | Taxa agregada pós-neonatal | Taxa agregada neonatal precoce |
|---|---|---|---|---|
| 1 (melhor acesso) | 7,09–30,21 | 59.709 | 3,03 | 3,52 |
| 2 | 30,51–54,63 | 120.511 | 3,50 | 4,70 |
| 3 | 54,63–72,05 | 114.507 | 2,52 | 3,27 |
| 4 (pior acesso) | 72,11–96,92 | 76.290 | 2,56 | 4,19 |

- **Não há o gradiente esperado.** A taxa pós-neonatal do quartil de pior acesso (2,56) é **menor** que a do quartil de
  melhor acesso (3,03): Q4 − Q1 = −0,48 por mil. Os quartis 1 e 2 (melhor acesso) têm as maiores taxas.
- **Contraste:** a neonatal precoce também não acompanha a exposição (Q4 − Q1 = +0,68, mas Q2 é o maior). Pelo critério
  de `01_objetivo_e_recorte.md` (gradiente entre quartis e associação mais forte na pós-neonatal do que na neonatal
  precoce), **H1 não é sustentada descritivamente**.
- O quartil 2 contém Belém (45.770 NV, 12% do Pará; taxa pós-neonatal 4,28). Sem Belém a taxa do Q2 cai para 3,02, igual
  à do Q1, e a ordem (Q1–Q2 acima de Q3–Q4) se mantém: o resultado não é efeito de um único município.
- A dispersão (Figura 1) não mostra tendência visível; os pontos mais altos são municípios pequenos (Tabela 1).
- Leitura cautelosa: um gradiente invertido é compatível com **sub-registro maior onde o saneamento é pior** (municípios
  mais rurais e ribeirinhos registram menos óbitos infantis) — exatamente o viés previsto na limitação central de
  `01_objetivo_e_recorte.md`. A Gold não permite separar as duas explicações; daí a análise seguinte.

**Análise seguinte (H1):** correlação de Spearman entre `pct_dom_sem_rede_agua` e `tx_mort_pos_neonatal` e, à parte, com
`tx_mort_neonatal_precoce` (comparando as duas); razão de taxas Q4/Q1 (Σ óbitos/Σ NV) com IC 95%; regressão de Poisson
ou binomial negativa de `obitos_pos_neonatal` com offset `log(nascidos_vivos)` e a exposição (contínua e em quartis),
repetida para `obitos_neonatal_precoce` como contraste; suavização bayesiana empírica das taxas municipais; controle
por renda e urbanização (covariáveis fora da Gold) e, se possível, por um indicador de cobertura do registro civil.

## H2 — Esgotamento precário × mortalidade pós-neonatal

**O que a Gold mostra** (Figuras 3 e 4, Tabelas 1 e 2):

| Quartil de `pct_dom_esgoto_precario` | Faixa (%) | Nascidos vivos | Taxa agregada pós-neonatal | Taxa agregada neonatal precoce |
|---|---|---|---|---|
| 1 (menos precário) | 9,45–59,47 | 192.681 | 3,34 | 4,36 |
| 2 | 60,56–76,28 | 61.553 | 2,50 | 3,09 |
| 3 | 77,19–85,92 | 68.478 | 2,66 | 3,94 |
| 4 (mais precário) | 86,09–99,45 | 48.305 | 2,24 | 3,56 |

- **Gradiente invertido, mais nítido que em H1:** o quartil mais precário tem a menor taxa pós-neonatal (2,24) e o
  menos precário a maior (3,34): Q4 − Q1 = −1,10 por mil. A neonatal precoce cai menos (Q4 − Q1 = −0,80).
- Belém está no quartil 1 (16,05% precário); sem Belém a taxa do Q1 cai para 3,04 e continua a maior.
- Pelo critério de `01_objetivo_e_recorte.md`, **H2 não é sustentada descritivamente**; como em H1, o padrão é o que se
  esperaria se o registro de óbitos fosse mais incompleto nos municípios com pior saneamento (atenuação ou inversão).
- Os quartis de água e de esgoto não coincidem: só 14 municípios estão no Q1 dos dois e 16 no Q4 dos dois (as duas
  exposições medem carências diferentes).

**Análise seguinte (H2):** a mesma de H1, com `pct_dom_esgoto_precario`/`quartil_esgoto_precario`, e um modelo com as
duas exposições juntas (são correlacionadas, mas não redundantes).

## H3 — Tipo de prestador de água

**O que a Gold mostra** (Figura 5, Tabela 3; o n de cada grupo está anotado na figura):

| Grupo (`dim_tipo_prestador_agua`) | n | Mediana `pct_dom_sem_rede_agua` | Nascidos vivos | Óbitos pós-neonatais | Taxa agregada pós-neonatal |
|---|---|---|---|---|---|
| Companhia estadual (COSANPA) | 51 | 59,01 | 208.995 | 609 | 2,91 |
| Serviço municipal | 46 | 38,02 | 92.026 | 275 | 2,99 |
| Empresa privada | 18 | 59,62 | 34.511 | 108 | 3,13 |
| Mais de um prestador | 1 | 71,87 | 2.222 | 0 | 0,00 |
| Sem informação no SINISA 2023 | 28 | 57,90 | 33.263 | 95 | 2,86 |

(Medianas pela convenção acima: média dos dois valores centrais quando n é par, 2 casas meio para cima; Serviço
municipal 38,015 → 38,02 e Empresa privada 59,615 → 59,62.)

- **Escopo do critério:** compara só COSANPA × Serviço municipal × Empresa privada; "Mais de um prestador" (n = 1) e
  "Sem informação" aparecem só por transparência.
- **Acesso:** a mediana do % sem rede do grupo COSANPA (59,01) é bem maior que a do serviço municipal (38,02), mas
  praticamente igual à das empresas privadas (59,62) — o critério pede "acima dos dois", e não é.
- **Mortalidade:** a taxa agregada pós-neonatal da COSANPA (2,91) é a **menor** dos três grupos (municipal 2,99,
  privado 3,13); as diferenças são pequenas (≤ 0,22 por mil).
- **H3 não é sustentada descritivamente** (nem na parte do acesso, frente ao privado, nem na da mortalidade). A COSANPA
  atende Belém e outros municípios grandes (209 mil dos 371 mil nascidos vivos), o que pesa na taxa agregada do grupo.

**Análise seguinte (H3):** Kruskal-Wallis do `pct_dom_sem_rede_agua` entre os três grupos (com comparações par a par);
Poisson ou binomial negativa de `obitos_pos_neonatal` com offset `log(nascidos_vivos)` e o grupo de prestador como
fator (referência COSANPA), depois ajustada pelo % sem rede, para separar "quem presta" de "quanto falta de rede";
suavização bayesiana empírica e controle por porte/urbanização (o grupo COSANPA concentra os municípios maiores).

## Dashboard (changes `dashboard-streamlit` e `dashboard-apresentacao`)

`make dashboard` abre em `http://localhost:8501` uma apresentação interativa **da mesma Gold**, só descritiva, que lê o
esquema `gold` em modo somente leitura (nenhuma tabela nova; detalhes em `03_arquitetura.md` e `05_transformacoes.md`).
Desde a change `dashboard-apresentacao` ela é organizada para a apresentação oral do trabalho: uma barra de navegação
escura, uma barra de filtros no topo (sem barra lateral) e seis seções em pílulas, na ordem de `config.yaml` →
`dashboard.secoes`, cada uma com o nome de quem a apresenta. Os textos longos ficam em `src/dashboard/conteudo.yaml` e
todo número citado neles é preenchido pelo app a partir da Gold sem filtro (marcadores `{nome}`). Cada elemento usa
colunas já mapeadas acima e chega aos mesmos números deste documento:

| Seção (apresentador) | Elementos | Colunas da Gold | Hipóteses | Equivalente no notebook |
|---|---|---|---|---|
| Barra de filtros (todas as seções) | Grupo de prestador e mínimo de nascidos vivos (não recalculam quartis nem grupos) e a contagem "Municípios selecionados" | `id_tipo_prestador`, `nascidos_vivos` | H1, H2, H3 | — (o notebook mostra sempre os 144) |
| **Introdução** (Rafael da Cruz Diniz) | Contexto (por que o componente pós-neonatal, contraste neonatal precoce), pergunta central e recorte, três cartões das hipóteses com o apresentador de cada uma, KPIs do Pará (144 municípios, 371.017 nascidos vivos, 1.087 óbitos pós-neonatais, taxas 2,93 e 3,97), aviso "taxas registradas", mapa panorama com métrica selecionável (taxa pós-neonatal em escala rosa) e ranking pela mesma métrica, limitações gerais | `geometria_geojson`, `nome_municipio`, `nascidos_vivos`, `obitos_pos_neonatal`, `obitos_neonatal_precoce`, as quatro métricas | H1, H2, H3 | Panorama do fato (`resumo_uf`), Figura 6 e Tabela 1 |
| **Dados e ligações** (Rafael da Cruz Diniz) | KPIs das fontes (7 fontes, 11 arquivos brutos, 23.219.849 bytes, chave comum), tabela da chave (campo do código IBGE em cada fonte e municípios cobertos: 144; SINISA 116), diagrama fonte → Silver → Gold rotulado por `cod_municipio`, cartão por fonte com os arquivos do manifesto da Bronze (tamanho, coleta UTC, sha256 abreviado, URL, formato) e regras de ligação | `dim_municipio.cod_municipio`, `id_tipo_prestador` (cobertura do SINISA); fora da Gold, só `data/bronze/manifest.json` e `config.yaml` | — | Notebooks `01_bronze` e `02_silver` |
| **H1 — Água** (Ramon Silva de Souza) | Cinco cartões: 1 a hipótese (mecanismo, o que sustentaria/contrariaria); 2 como medimos (SIDRA 6803, categoria 72144 sobre o total 72129, desfecho e contraste); 3 onde (mapa do % sem rede ao lado do mapa da taxa pós-neonatal); 4 o que os dados mostram (Q4 − Q1 pós-neonatal −0,48 e neonatal precoce +0,68, barras por quartil, dispersão com ponto ∝ nascidos vivos, tabela); 5 leitura (critério descritivo de `01_objetivo_e_recorte.md` avaliado na seleção: **não atendido** no Pará inteiro, pontos de leitura, limitação específica, Análise seguinte) | `pct_dom_sem_rede_agua`, `quartil_sem_rede_agua`, contagens e taxas | H1 | Figuras 1–2, Tabela 2, Análise seguinte (H1) |
| **H2 — Esgoto** (Thiago Gomes Beltrão Pamplona) | Os mesmos cinco cartões, com SIDRA 6805 e as 5 categorias precárias (72113, 92858, 72114, 72115, 92861) sobre o total 46292; Q4 − Q1 pós-neonatal −1,10 e neonatal precoce −0,80 → critério **não atendido** | `pct_dom_esgoto_precario`, `quartil_esgoto_precario`, contagens e taxas | H2 | Figuras 3–4, Tabela 2, Análise seguinte (H2) |
| **H3 — Prestador de água** (Davi Pimentel Costa) | Cinco cartões: hipótese; como medimos (grupos de `gold.grupos_prestador`, papel de cada um no critério); mapa categórico por grupo com o n na legenda; taxa agregada pós-neonatal e mediana do % sem rede por grupo em duas figuras de barras separadas (grupos fora do critério esmaecidos), dispersão por grupo, tabela; leitura (COSANPA 59,01 % / 2,91 contra o maior dos grupos serviço municipal e empresa privada, 59,62 % / 3,13 → **não atendido**) | `id_tipo_prestador` + `dim_tipo_prestador_agua.descricao`, `pct_dom_sem_rede_agua`, contagens | H3 | Figura 5, Tabela 3, Análise seguinte (H3) |
| **Municípios** (sem apresentador) | Ficha do município (exposições e quartis, grupo, contagens, taxas e diferença para o Pará, aviso de taxa instável abaixo de 1.000 nascidos vivos, localização no mapa) e tabela com busca e download CSV (sem a geometria) | todas as colunas do fato e de `dim_municipio` | H1, H2, H3 | Tabela 1 e dicionário |
| Rodapé | Fontes e hash da impressão digital atual × `lauda/reproducao.json` | — | — | Validações |

O **critério descritivo** de cada hipótese (cartão 5) é só a parte descritiva do critério de `01_objetivo_e_recorte.md`,
comparada com as taxas exatas (frações dos totais, empate = não atendido): H1/H2 pedem Q4 − Q1 da taxa pós-neonatal
positivo **e** maior que a diferença da neonatal precoce; H3 pede a mediana do % sem rede e a taxa pós-neonatal do grupo
COSANPA estritamente acima do maior valor entre serviço municipal e empresa privada. Com filtros, o critério é refeito
sobre os municípios selecionados (quartis e grupos continuam os da Gold) e vira "indisponível" se um quartil ou grupo
ficar vazio. A parte inferencial (Spearman, razões de taxas com IC, modelos de contagem) continua na Análise seguinte;
nada no dashboard diz "confirmada" ou "refutada".

## Próximos passos (fora do escopo do projeto)

1. **Testes e modelos** listados em "Análise seguinte" de cada hipótese (Spearman, razão de taxas com IC, Poisson /
   binomial negativa com offset `log(nascidos_vivos)`, Kruskal-Wallis), todos possíveis só com as colunas da Gold.
2. **Suavização bayesiana empírica** das taxas municipais: 85 municípios têm menos de 5 óbitos pós-neonatais no triênio
   e os 5 maiores valores (Tabela 1) vêm de municípios com 293 a 1.689 nascidos vivos.
3. **Covariáveis socioeconômicas** (renda, escolaridade, urbanização; Censo 2022) e um **indicador de cobertura do
   registro civil** por município: sem eles, o gradiente invertido de H1/H2 não pode ser distinguido de sub-registro
   diferencial.
4. **Fonte alternativa de desfecho** (SIM/SINASC), descartada por decisão da equipe, seria a forma direta de medir o
   sub-registro do Registro Civil por município.
