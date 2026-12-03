# Design

## Context

A Silver (change `limpeza-silver`) entrega as categorias-folha do Censo com marcações (`rede_geral_principal`,
`precario`), os óbitos por componente e ano, os nascidos vivos por ano e os vínculos município–prestador–natureza
jurídica. A Gold só agrega e classifica. Motivação: ver `proposal.md`.

### Esquema `gold` (lista fechada de colunas)

| Tabela | Coluna | Tipo / restrição | Chave | Uso no notebook (hipótese) |
|---|---|---|---|---|
| `dim_municipio` | `cod_municipio` | `VARCHAR(7)` CHECK `15[0-9]{5}` | PK | join com o fato (todas) |
| | `nome_municipio` | `VARCHAR NOT NULL` | | rótulos dos 5 municípios de maior taxa pós-neonatal na dispersão e tabela "municípios extremos" (H1/H2) |
| `dim_tipo_prestador_agua` | `id_tipo_prestador` | `SMALLINT` CHECK 1–5 | PK | join com o fato (H3) |
| | `descricao` | `VARCHAR NOT NULL UNIQUE` | | rótulo das barras por grupo (H3) |
| `fato_saneamento_mortalidade` | `cod_municipio` | `VARCHAR(7) NOT NULL` | PK, FK → `dim_municipio` (índice explícito) | todas |
| | `id_tipo_prestador` | `SMALLINT NOT NULL` | FK → `dim_tipo_prestador_agua` (índice explícito) | H3 |
| | `pct_dom_sem_rede_agua` | `DECIMAL(5,2) NOT NULL` CHECK 0–100 | | dispersões e mediana por grupo (H1, H3) |
| | `pct_dom_esgoto_precario` | `DECIMAL(5,2) NOT NULL` CHECK 0–100 | | dispersões (H2) |
| | `quartil_sem_rede_agua` | `SMALLINT NOT NULL` CHECK 1–4 | | barras por quartil (H1) |
| | `quartil_esgoto_precario` | `SMALLINT NOT NULL` CHECK 1–4 | | barras por quartil (H2) |
| | `nascidos_vivos` | `INTEGER NOT NULL` CHECK ≥ 0 | | denominador das taxas agregadas e tamanho dos pontos (todas) |
| | `obitos_neonatal_precoce` | `INTEGER NOT NULL` CHECK ≥ 0 | | taxa agregada neonatal precoce por quartil (contraste H1/H2) |
| | `obitos_pos_neonatal` | `INTEGER NOT NULL` CHECK ≥ 0 | | taxas agregadas por quartil e grupo (H1–H3) |
| | `tx_mort_neonatal_precoce` | `DECIMAL(7,2)`, nulo se NV = 0, CHECK ≥ 0 | | dispersão exposição × neonatal precoce, ao lado da pós-neonatal (contraste H1/H2) |
| | `tx_mort_pos_neonatal` | `DECIMAL(7,2)`, nulo se NV = 0, CHECK ≥ 0 | | dispersões (H1/H2) e tabela de extremos |

- Total de domicílios do município = soma das categorias-folha da Silver (o mesmo denominador para água e esgoto
  é conferido pela validação da Silver: as folhas somam o total do SIDRA).
- Arredondamento: `CAST(ROUND(valor_exato, 2) AS DECIMAL(…))`, meio arredondado para longe do zero (comportamento do
  `ROUND` do DuckDB para DOUBLE). Os quartis usam o valor exato.
- Dicionário com fonte única: cada coluna recebe `COMMENT ON COLUMN` no `schema.sql`. O notebook lê as descrições de
  `duckdb_columns()`, e um teste confere que `lauda/04_modelagem_dados.md` traz a mesma descrição.

## Goals / Non-Goals

**Goals:** uma tabela de fatos no grão município que atende H1, H2 e H3; dimensões só para rotular; notebook que
mostra os dados e indica a análise seguinte.

**Non-Goals:**
- Testes de hipótese, regressões e suavização bayesiana. São o "próximo passo" descrito no notebook.
- Covariáveis socioeconômicas.
- Série anual. O triênio é somado, como definido em `01_objetivo_e_recorte.md`.
- Componente neonatal tardio: fica na Silver e não vai para a Gold, porque nenhuma hipótese o usa.

## Decisions

1. **Um fato, duas dimensões.** O fato tem grão município (o triênio é fixo). Separar a exposição e o desfecho em dois
   fatos com o mesmo grão obrigaria todo uso a fazer join 1:1 sem ganho. Por isso as medidas ficam juntas e as
   dimensões ficam com os atributos descritivos. Alternativa descartada: uma tabela por hipótese, que repetiria as
   mesmas colunas três vezes.
2. **Contagens junto com as taxas.** A análise seguinte (taxas agregadas por quartil, Poisson ou binomial negativa com
   offset `log(nascidos_vivos)`) precisa das contagens. A taxa municipal arredondada não serve para agregar.
3. **Quartis no SQL** com `NTILE(4) OVER (ORDER BY pct, cod_municipio)`: 144/4 = 36 por quartil, desempate
   determinístico. Os percentuais usados na ordenação são os exatos, antes do arredondamento para DECIMAL(5,2).
4. **Grupo de prestador** por regra configurável (`config.gold.grupos_prestador`): conta os prestadores do município
   (0 → sem informação; >1 → mais de um), e para um único prestador mapeia a natureza jurídica para o grupo.
   O rótulo "Companhia estadual (COSANPA)" depende de toda "Sociedade de economia mista" do PA ser a COSANPA. Por isso
   há uma validação bloqueante: todo prestador com essa natureza tem sigla `COSANPA`. O relatório traz a contagem de
   municípios por grupo; a soma 144 é bloqueante, e os valores esperados (28 sem informação, 1 com mais de um) são
   conferidos pelo tester.
   `dim_tipo_prestador_agua.id_tipo_prestador` tem ids fixos (1–5) definidos na config, na ordem de apresentação.
5. **DDL em `src/gold/schema.sql`** (DROP SCHEMA gold CASCADE + CREATE), com carga via `INSERT … SELECT` a partir da
   Silver, na mesma conexão e em uma transação.
6. **Notebook**: gerado e versionado como `.ipynb`. Usa DuckDB em modo somente leitura e matplotlib. Executado por
   `make notebooks` (executor genérico `src.utils.notebooks` criado na `ingestao-bronze`; esta change só acrescenta
   `03_gold` à lista `notebooks.camadas`). Gráficos:
   - H1/H2: dispersão do % de exposição × taxa pós-neonatal, com tamanho do ponto proporcional aos nascidos vivos, e
     barras das taxas agregadas (Σóbitos/ΣNV) por quartil, lado a lado para pós-neonatal e neonatal precoce;
   - H1/H2: dispersão exposição × taxa neonatal precoce, ao lado da pós-neonatal (contraste de especificidade),
     e tabela dos 5 municípios com maior taxa pós-neonatal (nome, NV, exposições);
   - H3: barras da taxa agregada pós-neonatal e da mediana do % sem rede por grupo de prestador, com o n de cada grupo
     anotado. O critério sustenta/refuta de H3 compara só COSANPA × Serviço municipal × Empresa privada; os grupos
     "Mais de um prestador" (n = 1) e "Sem informação no SINISA 2023" aparecem nos gráficos, mas não entram no critério.
   Cada seção termina com "Análise seguinte" (H1/H2: Spearman, razão de taxas Q4/Q1 com IC, Poisson/binomial negativa
   com offset e comparação com a neonatal precoce; H3: Kruskal-Wallis no % sem rede e Poisson com o grupo como fator;
   e, para todas, suavização bayesiana empírica para municípios pequenos e controle por renda/urbanização).

## Risks / Trade-offs

- [Taxas instáveis em municípios com poucos nascidos] → o notebook mostra o tamanho do ponto proporcional ao número de nascidos e usa taxas agregadas por grupo; a suavização fica indicada como próximo passo.
- [Sub-registro do Registro Civil] → nome das colunas e textos falam em taxa *registrada*; o contraste com a neonatal precoce está no fato.
- [Grupo "Mais de um prestador" com pouquíssimos municípios] → mantido por honestidade (não forçamos o município num grupo) e sinalizado no notebook.
