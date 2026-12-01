# 01 — Objetivo, pergunta e recorte

**Equipe:** Davi Pimentel Costa · Rafael da Cruz Diniz · Ramon Silva de Souza · Thiago Gomes Beltrão Pamplona
**Tema designado:** 3 — Saúde e saneamento
**Versão das hipóteses:** v1 (formuladas em 2026-12-01, **antes** de qualquer cruzamento entre os dados; só foi checada a
*disponibilidade* das fontes — quais tabelas existem, cobertura de municípios e anos — e nenhuma relação entre variáveis.)

## Tema e justificativa

O Pará está entre os estados com pior saneamento do país: a maior parte dos domicílios não está ligada a rede de esgoto e
uma parcela relevante não tem a rede geral de água como fonte principal, sobretudo fora da Região Metropolitana de Belém.
Doenças de veiculação hídrica (diarreias, parasitoses) atingem principalmente crianças pequenas depois do primeiro mês de
vida, quando passam a ter mais contato com água e alimentos do ambiente doméstico. Por isso a literatura usa o componente
**pós-neonatal** da mortalidade infantil (28 a 364 dias) como o mais sensível às condições ambientais, enquanto o
componente **neonatal precoce** (0 a 6 dias) depende sobretudo da assistência ao pré-natal e ao parto.

O Novo Marco Legal do Saneamento (Lei 14.026/2020) fixa a meta de universalização (99% de água e 90% de esgoto até 2033).
Saber se, no Pará, os municípios com pior saneamento são também os que perdem mais crianças no período pós-neonatal ajuda
a priorizar onde a universalização tem maior retorno em saúde.

## Pergunta central

> **Nos 144 municípios do Pará, municípios com menor acesso domiciliar à rede geral de água e maior proporção de
> esgotamento sanitário precário (Censo 2022) apresentam maior taxa de mortalidade pós-neonatal (óbitos de 28 a 364 dias
> por 1.000 nascidos vivos, triênio 2021–2023)?**

## Recorte

| Dimensão | Recorte | Por quê |
|---|---|---|
| Geográfico | Os 144 municípios do Pará (UF 15) | O enunciado pede recorte no Pará; o município é o menor nível em que as três fontes se encontram (código IBGE de 7 dígitos). |
| Temporal — exposição | Censo Demográfico 2022 (saneamento dos domicílios); SINISA ano de referência 2023 (prestador do serviço de água) | O Censo é a única medida de saneamento domiciliar que cobre **todos** os municípios com a mesma metodologia; 2023 é o primeiro ano do SINISA (sucessor do SNIS). |
| Temporal — desfecho | Óbitos e nascidos vivos de 2021, 2022 e 2023 somados (triênio centrado no Censo) | Óbitos pós-neonatais são eventos raros em municípios pequenos; somar três anos reduz a instabilidade da taxa sem afastar o desfecho da medição da exposição. |
| Unidade de análise | Município (grão de todas as tabelas da Gold) | É o grão comum às fontes; não há microdados públicos que liguem óbito a domicílio. |

### Variáveis que importam (e só elas)

| Variável | Definição | Fonte |
|---|---|---|
| `pct_dom_sem_rede_agua` | % de domicílios particulares permanentes ocupados que **não** usam a rede geral de distribuição como forma principal de abastecimento | IBGE, Censo 2022, SIDRA 6803 |
| `pct_dom_esgoto_precario` | % de domicílios com esgotamento por fossa rudimentar/buraco, vala, rio/lago/córrego/mar, outra forma, ou sem banheiro nem sanitário | IBGE, Censo 2022, SIDRA 6805 |
| `tx_mort_pos_neonatal` | óbitos de 28–364 dias de residentes ÷ nascidos vivos de mães residentes × 1.000 (2021–2023) | IBGE, Estatísticas do Registro Civil, SIDRA 2654 e 2612 |
| `tx_mort_neonatal_precoce` | óbitos de 0–6 dias ÷ nascidos vivos × 1.000 (2021–2023) — **componente de contraste** | idem |
| `tipo_prestador_agua` | natureza jurídica de quem presta o serviço de água no município (companhia estadual, serviço municipal, empresa privada, mais de um, sem informação) | Ministério das Cidades, SINISA 2023 |

**Fica de fora** (não responde à pergunta): resíduos sólidos e drenagem; indicadores financeiros e operacionais do
SINISA; módulo de esgoto do SINISA (cobre só 22 municípios do PA); mortalidade por causa (exigiria o SIM/DATASUS);
covariáveis socioeconômicas (renda, escolaridade). Estas últimas seriam necessárias numa análise causal e ficam registradas
como próximo passo, não como parte da Gold.

## Hipóteses de pesquisa (v1)

| Hipótese | Variáveis envolvidas | Dataset(s) | O que a sustentaria | O que a refutaria |
|---|---|---|---|---|
| **H1** — Quanto maior a proporção de domicílios sem rede geral de água como forma principal, maior a taxa de mortalidade pós-neonatal do município. | `pct_dom_sem_rede_agua` → `tx_mort_pos_neonatal` (relação positiva) | Censo 2022 (6803) + Registro Civil (2654, 2612) | Correlação de postos (Spearman) positiva **e** taxa agregada do quartil com pior acesso à água maior que a do quartil com melhor acesso; associação mais fraca (ou ausente) com a mortalidade neonatal precoce, indicando especificidade ambiental. | Correlação nula ou negativa; ausência de gradiente entre quartis; ou associação igual ou mais forte com a neonatal precoce (o que apontaria para pobreza/assistência em geral, e não para água). |
| **H2** — Quanto maior a proporção de domicílios com esgotamento precário, maior a taxa de mortalidade pós-neonatal do município. | `pct_dom_esgoto_precario` → `tx_mort_pos_neonatal` (relação positiva) | Censo 2022 (6805) + Registro Civil (2654, 2612) | Mesmo critério de H1 (Spearman positivo, gradiente entre quartis, especificidade em relação à neonatal precoce). | Mesmo critério de H1, invertido. |
| **H3** — Municípios cujo serviço de água é prestado pela companhia estadual (COSANPA) têm menor acesso domiciliar à rede de água e maior mortalidade pós-neonatal do que municípios com serviço municipal (prefeitura ou autarquia/SAAE) ou privado. | `tipo_prestador_agua` → `pct_dom_sem_rede_agua`, `tx_mort_pos_neonatal` | SINISA 2023 + Censo 2022 + Registro Civil | Mediana de `pct_dom_sem_rede_agua` e taxa agregada de mortalidade pós-neonatal do grupo COSANPA acima das dos grupos municipal e privado. | Grupo COSANPA com acesso igual ou melhor e mortalidade igual ou menor que os demais grupos. |

Critérios de corte para "sustentar/refutar" são descritivos (o projeto termina na Gold); o teste formal que viria em seguida
está em `08_resultados_gold.md`.

### Por que H3 está aqui

H1 e H2 dizem *onde* o saneamento falta; H3 pergunta *quem* está encarregado de resolver. É a única hipótese que usa a
segunda fonte institucional (Ministério das Cidades) de forma substantiva, e responde a uma questão de política pública
concreta no Pará: a COSANPA atende a maior parte dos municípios e está no centro do debate de concessão regionalizada
após o Marco Legal.

## Limitação central (conhecida antes da análise)

O Registro Civil conta apenas os óbitos e nascimentos **registrados em cartório** no ano (ou até o 1º trimestre do ano
seguinte). No Norte há sub-registro relevante, sobretudo de óbitos infantis em municípios pequenos e ribeirinhos. Em 2022
o PA registrou 982 óbitos de menores de 1 ano para 122.205 nascidos vivos (≈ 8 por mil), abaixo das estimativas usuais
da mortalidade infantil do estado. Consequências e tratamento:
1. As taxas da Gold são **taxas registradas**, não estimativas da mortalidade verdadeira, e é assim que são nomeadas e documentadas.
2. Se o sub-registro for maior justamente onde o saneamento é pior, as associações de H1/H2 ficam **atenuadas** (viés em direção à hipótese nula). Um resultado positivo, portanto, é conservador; um resultado nulo é inconclusivo.
3. O contraste pós-neonatal × neonatal precoce, calculado com a mesma fonte e no mesmo município, é parcialmente protegido contra diferenças de cobertura do registro entre municípios.
4. A alternativa (SIM/SINASC, do DATASUS) foi descartada por decisão da equipe. Ver `02_datasets.md`.

## Referências (base bibliográfica mínima)

- BRASIL. Lei nº 14.026, de 15 de julho de 2020. Atualiza o marco legal do saneamento básico.
- GALIANI, S.; GERTLER, P.; SCHARGRODSKY, E. Water for life: the impact of the privatization of water services on child mortality. *Journal of Political Economy*, v. 113, n. 1, p. 83–120, 2005.
- CUTLER, D.; MILLER, G. The role of public health improvements in health advances: the twentieth-century United States. *Demography*, v. 42, n. 1, p. 1–22, 2005.
- MARA, D. et al. Sanitation and health. *PLoS Medicine*, v. 7, n. 11, e1000363, 2010.
- PRÜSS-USTÜN, A. et al. Burden of disease from inadequate water, sanitation and hygiene for selected adverse health outcomes: an updated analysis with a focus on low- and middle-income countries. *International Journal of Hygiene and Environmental Health*, v. 222, n. 5, p. 765–777, 2019.
- VICTORA, C. G. et al. Maternal and child health in Brazil: progress and challenges. *The Lancet*, v. 377, n. 9780, p. 1863–1876, 2011.

## Histórico de revisões das hipóteses

| Versão | Data | O que mudou | Por quê |
|---|---|---|---|
| v1 | 2026-12-01 | Versão inicial | — |
