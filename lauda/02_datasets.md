# 02 — Datasets

**Objetivo do documento:** descrever cada fonte de dados usada no projeto — de onde vem, quem a produz, em que termos
pode ser usada, o que cobre, como se conecta às demais e o que ela **não** mostra — com números medidos nos arquivos
brutos da camada Bronze.

Todos os volumes abaixo foram medidos nos arquivos coletados em **2026-12-01** (exceto a malha municipal
`ibge_malha_municipal`, acrescentada pela change `dashboard-streamlit` e coletada em **2026-12-03**) (datas exatas de coleta, em UTC, e sha256
no manifesto `data/bronze/manifest.json`; a coleta versionada no repositório é a de 19:04 UTC). Os arquivos ficam em
`data/bronze/<fonte>/`, byte a byte como vieram, e **são versionados no git** (ver decisão 12 em
`09_registro_decisoes.md`); as URLs exatas estão em `config.yaml` (`sources`) e repetidas no manifesto. Os números desta
página foram conferidos de novo nos arquivos da coleta de 19:04 UTC (mesmos tamanhos, mesmas contagens e totais da
coleta de 17:25 UTC usada na primeira medição). Prévia e volume de cada arquivo também aparecem em
`notebooks/01_bronze.ipynb`.

## Visão geral das fontes

| id | Órgão | Conteúdo | Período | Granularidade | Formato | Arquivos na Bronze |
|---|---|---|---|---|---|---|
| `ibge_municipios` | IBGE | Lista oficial dos municípios do PA | situação atual | município | JSON (API de Localidades) | 1 (59.973 bytes) |
| `ibge_malha_municipal` | IBGE | Malha municipal do PA (contornos dos municípios), qualidade intermediária — só para os mapas | malha vigente | município | GeoJSON (API de Malhas v3) | 1 (755.558 bytes) |
| `censo2022_agua` | IBGE | Censo 2022 — domicílios por ligação à rede geral e forma principal de abastecimento de água (SIDRA 6803) | 2022 | município × categoria | JSON (API SIDRA) | 1 (1.025.022 bytes) |
| `censo2022_esgoto` | IBGE | Censo 2022 — domicílios por tipo de esgotamento sanitário (SIDRA 6805) | 2022 | município × categoria | JSON (API SIDRA) | 1 (505.138 bytes) |
| `rc_obitos` | IBGE | Estatísticas do Registro Civil — óbitos de menores de 1 ano por idade, por lugar de residência (SIDRA 2654) | 2021, 2022, 2023 | município × faixa de idade × ano | JSON (API SIDRA), 1 por ano | 3 (272.991–272.992 bytes cada) |
| `rc_nascidos` | IBGE | Estatísticas do Registro Civil — nascidos vivos por lugar de residência da mãe (SIDRA 2612) | 2021, 2022, 2023 | município × ano | JSON (API SIDRA), 1 por ano | 3 (66.938–66.942 bytes cada) |
| `sinisa2023` | Ministério das Cidades | SINISA, Resultados ano de referência 2023 — indicadores de água por município (com prestador) | 2023 | município (× prestador) | zip com planilhas `.xlsx` | 1 (19.854.365 bytes) |

Total na Bronze: 11 arquivos, 23.219.849 bytes (o zip do SINISA é 86% do volume; sem a malha eram 10 arquivos e 22.464.291 bytes).

## Fichas das fontes

### `ibge_municipios` — IBGE, API de Localidades

- **Órgão:** Instituto Brasileiro de Geografia e Estatística (IBGE).
- **Link:** <https://servicodados.ibge.gov.br/api/v1/localidades/estados/15/municipios> (documentação:
  <https://servicodados.ibge.gov.br/api/docs/localidades>, que pode recusar clientes que não sejam navegador).
- **Acesso:** 2026-12-01T19:04:00Z (manifesto; sha256 `734d69f1…14b9d`).
- **Licença/termos:** informação pública (Lei 12.527/2011); o IBGE permite a reprodução e o reuso com citação da fonte.
- **Período e granularidade:** divisão territorial vigente; uma linha por município.
- **Volume:** 144 municípios × 4 campos de topo (`id`, `nome`, `microrregiao`, `regiao-imediata`), que viram 22 colunas
  depois de achatar os objetos aninhados (micro/mesorregião, região imediata/intermediária, UF, região). Códigos de
  1500107 a 1508407.
- **Para que serve:** é a lista de referência dos 144 municípios e a chave (código IBGE de 7 dígitos) de todas as
  junções; as demais fontes são conferidas contra ela na Silver.
- **O que não mostra:** nenhum dado de saneamento ou saúde; não traz população.

### `ibge_malha_municipal` — IBGE, API de Malhas v3 (malha municipal do Pará)

- **Órgão:** Instituto Brasileiro de Geografia e Estatística (IBGE).
- **Link:**
  <https://servicodados.ibge.gov.br/api/v3/malhas/estados/15?formato=application/vnd.geo%2Bjson&intrarregiao=municipio&qualidade=intermediaria>
  (documentação: <https://servicodados.ibge.gov.br/api/docs/malhas?versao=3>).
- **Acesso:** 2026-12-03T12:55:48Z (manifesto; sha256 `88ec5a36…d9a163`).
- **Licença/termos:** informação pública (Lei 12.527/2011); o IBGE permite a reprodução e o reuso com citação da fonte.
- **Período e granularidade:** malha territorial vigente na data de acesso; um polígono (ou multipolígono) por
  município, em longitude/latitude (WGS 84, ordem do GeoJSON).
- **Volume:** 755.558 bytes; `FeatureCollection` com **144 features** (137 `Polygon` e 7 `MultiPolygon`, 161 polígonos,
  nenhum buraco, 35.683 vértices) e uma única propriedade, `codarea` (código IBGE de 7 dígitos, como texto). Extensão:
  longitude −58,8983 a −46,0618 e latitude −9,8412 a 2,5910, dentro da caixa configurada em `silver.geometria.bbox`.
- **Para que serve:** só para **desenhar** os mapas coropléticos (figura 6 do notebook `03_gold` e o dashboard). Não
  entra em nenhuma taxa, percentual ou agrupamento.
- **O que não mostra:** nenhum dado de saneamento ou saúde, nem área, população ou nome (o nome vem de
  `ibge_municipios`). A qualidade intermediária simplifica os contornos: serve para mapa do estado inteiro, não para
  medir área ou distância. Os anéis seguem a regra da mão direita do GeoJSON (externo anti-horário); o dashboard
  inverte só a ordem dos vértices para o Plotly (decisão 62 em `09_registro_decisoes.md`).

### `censo2022_agua` — IBGE, Censo Demográfico 2022, SIDRA 6803

- **Tabela:** "Domicílios particulares permanentes ocupados, por existência de ligação à rede geral de distribuição de
  água e principal forma de abastecimento de água" — variável 381 (domicílios, unidade "Unidades"), classificação 1821
  com todas as categorias (`c1821/all`), nível município (`n6`) dentro do PA (`in n3 15`).
- **Link:** <https://apisidra.ibge.gov.br/values/t/6803/n6/in%20n3%2015/v/381/p/all/c1821/all> (página:
  <https://sidra.ibge.gov.br/tabela/6803>).
- **Acesso:** 2026-12-01T19:04:01Z (sha256 `ce53dd86…1f2025`).
- **Licença/termos:** como acima (IBGE).
- **Período e granularidade:** data de referência do Censo 2022; município × categoria de abastecimento.
- **Volume:** 2.592 linhas de dados × 13 colunas (144 municípios × 18 categorias; a linha 0 do JSON é o cabeçalho e não
  conta). 414 valores são `-` (zero absoluto); não há `..`, `...` nem `X`.
- **Para que serve:** `pct_dom_sem_rede_agua` = 1 − (categoria 72144 "Possui ligação à rede geral e a utiliza como forma
  principal" ÷ categoria 72129 Total) → **H1** e **H3**.
- **O que não mostra:** regularidade, qualidade ou intermitência do abastecimento (um domicílio ligado à rede pode
  receber água poucas horas por semana); a medida é por domicílio, não por pessoa.

### `censo2022_esgoto` — IBGE, Censo Demográfico 2022, SIDRA 6805

- **Tabela:** "Domicílios particulares permanentes ocupados, por tipo de esgotamento sanitário" — variável 381,
  classificação 11558 com todas as categorias, municípios do PA.
- **Link:** <https://apisidra.ibge.gov.br/values/t/6805/n6/in%20n3%2015/v/381/p/all/c11558/all> (página:
  <https://sidra.ibge.gov.br/tabela/6805>).
- **Acesso:** 2026-12-01T19:04:00Z (sha256 `003b10c5…bbfa73`).
- **Licença/termos:** como acima (IBGE).
- **Período e granularidade:** Censo 2022; município × tipo de esgotamento.
- **Volume:** 1.440 linhas de dados × 13 colunas (144 municípios × 10 categorias); 15 valores `-`.
- **Para que serve:** `pct_dom_esgoto_precario` = (72113 fossa rudimentar/buraco + 92858 vala + 72114 rio/lago/córrego/mar
  + 72115 outra forma + 92861 sem banheiro nem sanitário) ÷ 46292 Total → **H2**. A categoria 46290 é subtotal de
  72110 + 72111 e não pode ser somada junto com elas.
- **O que não mostra:** se a fossa séptica é adequada (manutenção, distância de poços), nem tratamento do esgoto coletado.

### `rc_obitos` — IBGE, Estatísticas do Registro Civil, SIDRA 2654 (2021, 2022, 2023)

- **Tabela:** "Óbitos, ocorridos no ano, por mês de ocorrência, natureza do óbito, sexo, idade, local de ocorrência e
  lugar de residência do falecido" — variável 343 (pessoas). Filtros: mês, natureza, sexo e local de ocorrência = Total
  (`c244/0`, `c1836/0`, `c2/0`, `c257/0`); idade (`c260`) = 5922 menos de 1 ano, 5923 menos de 7 dias (neonatal
  precoce), 5931 7 a 27 dias (neonatal tardio), 5935 28 a 364 dias (pós-neonatal). Nível município = lugar de residência.
- **Link (modelo):** `https://apisidra.ibge.gov.br/values/t/2654/n6/in%20n3%2015/v/343/p/{ano}/c244/0/c1836/0/c2/0/c260/5922,5923,5931,5935/c257/0`
  — uma requisição por ano (página: <https://sidra.ibge.gov.br/tabela/2654>).
- **Acesso:** 2026-12-01T19:04:02Z (os três anos; sha256 de cada ano no manifesto).
- **Licença/termos:** como acima (IBGE).
- **Período e granularidade:** óbitos ocorridos e registrados em cada ano; município de residência × faixa de idade.
- **Volume:** por ano, 576 linhas de dados × 21 colunas (144 municípios × 4 faixas de idade). Valores `-`: 186 (2021),
  210 (2022), 196 (2023).
- **Totais do PA (soma dos municípios, `-` = 0):**

  | Ano | < 1 ano | < 7 dias | 7–27 dias | 28–364 dias |
  |---|---|---|---|---|
  | 2021 | 1.006 | 510 | 142 | 354 |
  | 2022 | 982 | 468 | 152 | 362 |
  | 2023 | 1.028 | 494 | 163 | 371 |

  Em todos os anos as três faixas somam exatamente o total de menores de 1 ano. Triênio pós-neonatal: 1.087 óbitos.
- **Para que serve:** numeradores de `tx_mort_pos_neonatal` (28–364 dias; desfecho de H1–H3) e de
  `tx_mort_neonatal_precoce` (< 7 dias; contraste).
- **O que não mostra:** causa do óbito (exigiria o SIM/DATASUS); óbitos não registrados em cartório; óbitos registrados
  depois do prazo de apuração do ano.

### `rc_nascidos` — IBGE, Estatísticas do Registro Civil, SIDRA 2612 (2021, 2022, 2023)

- **Tabela:** "Nascidos vivos, ocorridos no ano, por mês do nascimento, sexo, local de nascimento, número de nascidos por
  parto, idade da mãe na ocasião do parto e lugar de residência da mãe" — variável 218 (pessoas), todas as
  classificações = Total (`c235/0`, `c2/0`, `c237/0`, `c238/0`, `c240/0`). Nível município = residência da mãe.
- **Link (modelo):** `https://apisidra.ibge.gov.br/values/t/2612/n6/in%20n3%2015/v/218/p/{ano}/c235/0/c2/0/c237/0/c238/0/c240/0`
  (página: <https://sidra.ibge.gov.br/tabela/2612>).
- **Acesso:** 2026-12-01T19:04:01Z (os três anos; sha256 de cada ano no manifesto).
- **Licença/termos:** como acima (IBGE).
- **Período e granularidade:** nascimentos ocorridos e registrados em cada ano; município de residência da mãe.
- **Volume:** por ano, 144 linhas de dados × 21 colunas; nenhum valor `-`. Totais do PA: 126.664 (2021), 122.205
  (2022), 122.148 (2023); triênio: 371.017.
- **Para que serve:** denominador das taxas (por 1.000 nascidos vivos).
- **O que não mostra:** nascimentos não registrados no prazo (sub-registro, menor que o de óbitos); características do
  recém-nascido (peso, idade gestacional), que estão no SINASC.

### `sinisa2023` — Ministério das Cidades, SINISA, Resultados ano de referência 2023

- **Órgão:** Ministério das Cidades — Secretaria Nacional de Saneamento Ambiental (SINISA, sucessor do SNIS).
- **Link:** <https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa/arquivos/SINISA_Resultados_Ref2023.zip>
  (página: <https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa>). O servidor
  responde 403 a `HEAD` (conferido em 2026-12-01); a coleta usa só `GET`.
- **Acesso:** 2026-12-01T19:04:25Z (sha256 `1af66e82…bf9fea`).
- **Licença/termos:** informação pública do Governo Federal (Lei 12.527/2011; Decreto 8.777/2016, Política de Dados
  Abertos); reuso livre com citação da fonte.
- **Período e granularidade:** ano de referência 2023; município (com o prestador do serviço de água).
- **Conteúdo do zip:** 9 planilhas, todas do módulo **água** (indicadores, informações administrativo-financeiras e de
  gestão técnica, cada uma em três recortes: base municipal, prestadores locais e regionais, UF/macrorregião/Brasil). A
  Bronze guarda o zip inteiro; o projeto usa só o membro
  `SINISA_Resultados_Ref2023/Água - Base Municipal/SINISA_AGUA_Indicadores_Base Municipal_2023.xlsx` (3.162.607 bytes
  descompactado; nome gravado em UTF-8, já em NFC).
- **Volume da planilha usada:** 5 abas (`Atendimento`, `Estruturais e Operacionais`, `Qualidade`, `Administrativo e
  Financeiro`, `Nota metodológica`). A aba `Atendimento` tem 5.251 linhas: 7 de título, o cabeçalho na linha 8, uma
  linha de unidades ("Percentual") na linha 9 e **5.242 linhas de municípios (Brasil) × 15 colunas** (`Codigo do IBGE`,
  `Macrorregião`, `Município`, `UF`, `Capital`, `RM/RIDE`, `Natureza Jurídica`, `Nome do Prestador`, `Sigla` e seis
  indicadores percentuais de atendimento). **Pará: 116 linhas, 116 municípios distintos** (dos 144). Medido abrindo o
  membro em memória com `openpyxl` (modo somente leitura), sem extrair o zip.
- **Para que serve:** `Natureza Jurídica` (e o prestador) → `tipo_prestador_agua` → **H3**.
- **O que não mostra:** 28 municípios do PA não aparecem na planilha de 2023; indicadores podem vir como texto
  ("Não Calc.- Dados Não Inf.", "Não Calc.- Div/0", "Não Calc.- Regra 2 Não Atend."); quando há mais de um prestador a
  natureza jurídica vem com vários valores separados por `;`. Os dados são autodeclarados pelos prestadores/municípios.

## Como as fontes se conectam

A chave comum é o **código IBGE do município com 7 dígitos** (texto, `VARCHAR(7)` na Silver):

| Fonte | Campo com o código | Municípios do PA no arquivo bruto |
|---|---|---|
| `ibge_municipios` | `id` | 144 (referência) |
| `ibge_malha_municipal` | `properties.codarea` | 144 |
| `censo2022_agua`, `censo2022_esgoto` | `D1C` | 144 |
| `rc_obitos`, `rc_nascidos` (cada ano) | `D1C` | 144 |
| `sinisa2023` (aba `Atendimento`, `UF` = PA) | `Codigo do IBGE` | 116 |

Censo e Registro Civil cobrem os 144 municípios; o SINISA cobre 116, o que limita H3 a esses municípios (ou exige uma
categoria "sem informação" na Gold). A conferência de que todos os códigos existem na lista de referência é feita na
Silver (chaves estrangeiras).

## Limitações e fontes descartadas

- **Sub-registro do Registro Civil (limitação central).** As Estatísticas do Registro Civil contam só os eventos
  registrados em cartório no prazo de apuração. No Norte há sub-registro relevante, sobretudo de óbitos infantis. Medido
  nos arquivos: o PA registrou 982 óbitos de menores de 1 ano para 122.205 nascidos vivos em 2022 (≈ 8,0 por mil), e a
  taxa pós-neonatal registrada do triênio é 1.087 / 371.017 ≈ 2,9 por mil. As taxas da Gold serão, portanto, **taxas
  registradas**; consequências em `01_objetivo_e_recorte.md`.
- **Eventos raros por município.** Num único ano, 46 a 54 dos 144 municípios têm zero óbito pós-neonatal registrado; no
  triênio somado, 17. Mesmo no triênio, 85 municípios têm menos de 5 óbitos pós-neonatais — a instabilidade das taxas
  municipais continua e deve ser considerada na leitura da Gold.
- **Malha simplificada e vigente.** A malha é a da data de acesso (2026-12-03), em qualidade intermediária; a
  alternativa `minima` (~0,2 MB) foi descartada porque deforma os municípios pequenos da Região Metropolitana de Belém
  (decisão 52). Como só desenha o mapa, uma revisão de contornos não muda nenhum número da Gold além da própria
  coluna de geometria.
- **Fuso entre exposição e desfecho.** Exposição medida em 2022 (Censo) e 2023 (SINISA); desfecho em 2021–2023. Supõe-se
  que o saneamento domiciliar muda devagar nesse intervalo.
- **DATASUS descartado (decisão da equipe).** SIM e SINASC dariam causa do óbito e melhor cobertura, mas o projeto usa só
  IBGE e Ministério das Cidades; a perda (sem causa, mais sub-registro) está documentada acima.
- **Módulo de esgoto do SINISA descartado.** O zip coletado traz só o módulo de água; o módulo de esgoto do SINISA 2023
  é uma publicação separada e cobre só **22 municípios do PA**, por isso não é usado: H2 usa o Censo 2022, que cobre os
  144. Evidência (verificada em 2026-12-01, download em diretório isolado, fora da Bronze): zip
  `https://www.gov.br/cidades/pt-br/acesso-a-informacao/acoes-e-programas/saneamento/sinisa/resultados-sinisa/SINISA_ESGOTO_Planilhas_2023_v2.zip`
  (10.223.000 bytes, sha256 `2ae2b09d…b1e6`) → membro `Esgoto - Base Municipal/SINISA_ESGOTO_Indicadores_Base Municipal_2023_V2.xlsx`, aba
  `Atendimento`, cabeçalho na linha 8 (`header=7`), filtro `UF = PA` → **22 linhas / 22 municípios**, de 2.756 linhas no
  Brasil (decisão 11 em `09_registro_decisoes.md`).
- **Revisões das fontes.** O IBGE pode revisar séries do Registro Civil; a Bronze guarda o sha256 e a data de coleta de
  cada arquivo, é versionada no git (os bytes exatos usados pela pesquisa ficam preservados mesmo que a fonte mude) e
  uma recoleta só acontece com `--refresh` explícito. Os sha256 dos 11 arquivos também estão em `lauda/reproducao.json`:
  se uma recoleta trouxer bytes diferentes, `make reproduce` acusa "a fonte mudou", nomeia os arquivos e não compara a
  Gold (ver `README.md`, "Passo a passo").
