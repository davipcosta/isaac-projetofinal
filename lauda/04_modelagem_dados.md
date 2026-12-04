# 04 — Modelagem de dados

**Objetivo do documento:** descrever o modelo relacional das camadas Silver e Gold no PostgreSQL — tabelas, grão, chaves
primárias e estrangeiras, restrições (NOT NULL, CHECK), índices e tipos — e justificar por que a Silver está em 3FN.

> Esqueleto criado na change `setup-projeto`; Silver preenchida na change `limpeza-silver`; Gold na change
> `agregacao-gold`; geometria municipal (`silver.municipio_geometria` e `gold.dim_municipio.geometria_geojson`) na change
> `dashboard-streamlit`; banco migrado do DuckDB para o PostgreSQL na change `migracao-postgresql` (decisões 75–79).

## Convenções

| Item | Convenção | Por quê |
|---|---|---|
| Banco | Um banco PostgreSQL (seção `database` do `config.yaml`, padrão `saneamento_para`; variáveis `PG*`), schemas `silver` e `gold`, criado com codificação UTF8 e ordenação `C`. | É o banco instalado nos computadores da faculdade; SQL completo com PK/FK/CHECK e DDL transacional; ordenação por bytes deixa os ids substitutos iguais em qualquer máquina (decisão 77). |
| Nomes | `snake_case`, em português, sem acento; tabela no singular (`municipio`, `obito_infantil`). | Legível e sem aspas no SQL. |
| Código do município | `cod_municipio VARCHAR(7)` em todas as tabelas. O formato é garantido por `CHECK (cod_municipio ~ '^15[0-9]{5}$')` em `municipio`; nas demais tabelas (incluindo `prestador_agua.cod_municipio_sede`), pela FK para `municipio`. | É a chave que liga as três fontes. O PostgreSQL impõe o comprimento de `VARCHAR(7)` (no catálogo, `character varying(7)`); os 7 dígitos e a UF 15 são garantidos pelo `CHECK` de `municipio`, herdado pelas demais via FK. (No DuckDB, até a change `migracao-postgresql`, só o `CHECK` garantia o comprimento.) Outros `CHECK` do DDL: contagens `>= 0` (`censo_domicilio_agua`, `censo_domicilio_esgoto`, `obito_infantil`, `nascido_vivo`); `ano BETWEEN 2021 AND 2023` (`obito_infantil`, `nascido_vivo`); `ano_referencia = 2023` (`municipio_prestador_agua`, `sinisa_atendimento_agua`); `pct_dom_atendidos BETWEEN 0 AND 100`; `componente IN (…)` e `idade_min_dias <= idade_max_dias` (`faixa_idade_obito`). |
| Contagens | `INTEGER NOT NULL CHECK (>= 0)`. | Domicílios, óbitos e nascidos são inteiros não negativos. |
| Anos | `SMALLINT` com `CHECK` do intervalo (`BETWEEN 2021 AND 2023` no Registro Civil; `= 2023` no SINISA). | O ano faz parte da chave dos fatos anuais. |
| Percentuais | `DECIMAL(5,2) CHECK (BETWEEN 0 AND 100)`. | Valor exato com 2 casas, como publicado. |
| Flags | `BOOLEAN NOT NULL`. | Classificações sem terceiro estado. |
| Códigos de categoria | Código oficial do SIDRA como PK natural (`INTEGER`). | Estável e rastreável até a fonte. |
| Ids substitutos | `id_natureza`, `id_prestador`: `ROW_NUMBER()` sobre a chave natural ordenada. | Mesmo id em toda execução (determinístico). |
| Geometria | `geometria_geojson VARCHAR NOT NULL`: o objeto GeoJSON `geometry` (Polygon ou MultiPolygon, lon/lat WGS 84) em JSON canônico (`sort_keys`, sem espaços). | Texto, sem extensão espacial (PostGIS) no banco; o mapa (Plotly/matplotlib) lê o GeoJSON direto. A forma canônica torna a Gold e a impressão digital determinísticas. |
| Ausentes | Nenhuma imputação. Só `prestador_agua.sigla`, `prestador_agua.cod_municipio_sede` e `sinisa_atendimento_agua.pct_dom_atendidos` aceitam NULL, cada um com motivo: sigla não informada; prestador regional (sem sede); indicador "Não Calc." (o texto fica em `status_calculo`). Município sem dado do SINISA = ausência de linha, não NULL. | O motivo do ausente fica explícito no modelo. |
| Índices | `CREATE INDEX` explícito em **toda** coluna de FK, mesmo quando ela já é a primeira coluna de uma PK composta. | O PostgreSQL não cria índice para FK sozinho (só para PK e UNIQUE); as consultas por município (Gold) usam esses índices. |
| DDL | `src/silver/schema.sql` (versionado), executado na mesma transação da carga, começando por `DROP SCHEMA IF EXISTS silver CASCADE`. | Reconstrução completa e idempotente; se algo falha, o esquema anterior fica intacto. |

## Modelo da Silver (3FN)

13 tabelas: 6 entidades de referência, 6 fatos e 1 atributo 1:1 do município com fonte própria (`municipio_geometria`).
Contagens da execução sobre a Bronze de 2026-12-01 (malha municipal coletada em 2026-12-03) na coluna "Linhas".

```mermaid
erDiagram
    municipio ||--|| municipio_geometria : "cod_municipio"
    municipio ||--o{ censo_domicilio_agua : "cod_municipio"
    forma_abastecimento_agua ||--o{ censo_domicilio_agua : "cod_forma"
    municipio ||--o{ censo_domicilio_esgoto : "cod_municipio"
    tipo_esgotamento ||--o{ censo_domicilio_esgoto : "cod_tipo"
    municipio ||--o{ obito_infantil : "cod_municipio"
    faixa_idade_obito ||--o{ obito_infantil : "cod_faixa"
    municipio ||--o{ nascido_vivo : "cod_municipio"
    natureza_juridica ||--o{ prestador_agua : "id_natureza"
    municipio |o--o{ prestador_agua : "cod_municipio_sede"
    municipio ||--o{ municipio_prestador_agua : "cod_municipio"
    prestador_agua ||--o{ municipio_prestador_agua : "id_prestador"
    municipio ||--o| sinisa_atendimento_agua : "cod_municipio"
```

| Tabela | Tipo | Grão (uma linha por…) | PK | FKs | Linhas |
|---|---|---|---|---|---|
| `municipio` | referência | município do PA (API de Localidades) | `cod_municipio` | — | 144 |
| `municipio_geometria` | atributo 1:1 (fonte própria) | município do PA (malha municipal do IBGE) | `cod_municipio` | `cod_municipio` → `municipio` | 144 |
| `forma_abastecimento_agua` | referência | categoria-folha da SIDRA 6803 | `cod_forma` | — | 15 |
| `censo_domicilio_agua` | fato | município × forma de abastecimento (Censo 2022) | (`cod_municipio`, `cod_forma`) | `cod_municipio` → `municipio`; `cod_forma` → `forma_abastecimento_agua` | 2.160 |
| `tipo_esgotamento` | referência | categoria-folha da SIDRA 6805 | `cod_tipo` | — | 8 |
| `censo_domicilio_esgoto` | fato | município × tipo de esgotamento (Censo 2022) | (`cod_municipio`, `cod_tipo`) | `cod_municipio` → `municipio`; `cod_tipo` → `tipo_esgotamento` | 1.152 |
| `faixa_idade_obito` | referência | faixa de idade (componente da mortalidade infantil) | `cod_faixa` | — | 3 |
| `obito_infantil` | fato | município de residência × ano × faixa | (`cod_municipio`, `ano`, `cod_faixa`) | `cod_municipio` → `municipio`; `cod_faixa` → `faixa_idade_obito` | 1.296 |
| `nascido_vivo` | fato | município de residência da mãe × ano | (`cod_municipio`, `ano`) | `cod_municipio` → `municipio` | 432 |
| `natureza_juridica` | referência | natureza jurídica de prestador (SINISA) | `id_natureza` | — | 4 |
| `prestador_agua` | referência | prestador de água (chave natural: nome normalizado + sede se local) | `id_prestador` | `id_natureza` → `natureza_juridica`; `cod_municipio_sede` → `municipio` | 56 |
| `municipio_prestador_agua` | fato (associação N:N) | município × prestador × ano de referência | (`cod_municipio`, `id_prestador`, `ano_referencia`) | `cod_municipio` → `municipio`; `id_prestador` → `prestador_agua` | 117 |
| `sinisa_atendimento_agua` | fato | município × ano de referência do SINISA | (`cod_municipio`, `ano_referencia`) | `cod_municipio` → `municipio` | 116 |

Restrições além de PK/FK: `UNIQUE` em `descricao` das 4 tabelas de categoria e em `faixa_idade_obito.componente`;
`CHECK` do componente (`neonatal_precoce`, `neonatal_tardio`, `pos_neonatal`) e de `idade_min_dias <= idade_max_dias`;
índice único `ux_prestador_chave ON prestador_agua (nome, COALESCE(cod_municipio_sede, ''))` (um `UNIQUE(nome,
cod_municipio_sede)` comum aceitaria dois prestadores regionais homônimos, porque `NULL` não é igual a `NULL`).
Índices das FKs: `ix_<tabela>_<coluna>` (13 índices) + `ux_prestador_chave`.

### Por que está em 3FN

- **1FN:** todo atributo é atômico. A célula do SINISA com vários prestadores ("Município;Sociedade de economia
  mista") é separada em linhas de `municipio_prestador_agua`; nenhuma coluna guarda lista.
- **2FN:** nas tabelas de PK composta, cada atributo não-chave depende da chave inteira: `domicilios` depende de
  (município, categoria), `obitos` de (município, ano, faixa), `nascidos_vivos` de (município, ano). Atributos que
  dependeriam só de parte da chave foram para a entidade própria: o nome do município (só de `cod_municipio`) está
  só em `municipio`; a descrição e a classificação da categoria (só de `cod_forma`/`cod_tipo`/`cod_faixa`) estão só
  nas tabelas de categoria.
- **3FN:** não há dependência transitiva entre atributos não-chave. A natureza jurídica depende do prestador, não do
  município (está em `prestador_agua` via `id_natureza`, e a descrição só em `natureza_juridica`); `rede_geral_principal`,
  `precario` e `componente` dependem da categoria, não do fato. Nenhum valor derivado é guardado: totais por município
  saem da soma das folhas (a igualdade com o Total do SIDRA é validada, não armazenada), e percentuais e taxas são da
  Gold. O ano do Censo (2022) é uma constante das duas tabelas `censo_*`, documentada aqui, e não uma coluna repetida.
- **Por que `municipio_geometria` é uma tabela à parte (1:1).** A geometria depende só de `cod_municipio` (a 3FN
  aceitaria a coluna em `municipio`), mas vem de outra fonte (API de Malhas, não de Localidades), com proveniência,
  data de coleta e validações próprias (tipo, caixa do Pará, cobertura). Separada, `municipio` continua sendo a lista
  oficial vinda de uma só fonte, e a cobertura da malha (um polígono por município, sem códigos a mais nem repetidos) é
  uma validação explícita, em vez de um `NULL` silencioso (decisão 58 de `09_registro_decisoes.md`).

## Modelo da Gold

Star schema mínimo, recriado do zero a cada execução a partir da Silver (`src/gold/schema.sql` + `src/gold/load.py`,
numa transação): **um fato no grão município** e **duas dimensões só para rotular**. Só entram as colunas usadas no
notebook `notebooks/03_gold.ipynb` e mapeadas a uma hipótese em `08_resultados_gold.md` (nada sem uso). Contagens da
execução sobre a Bronze de 2026-12-01 entre parênteses.

```mermaid
erDiagram
    dim_municipio ||--|| fato_saneamento_mortalidade : "cod_municipio"
    dim_tipo_prestador_agua ||--o{ fato_saneamento_mortalidade : "id_tipo_prestador"

    dim_municipio { VARCHAR7 cod_municipio PK
        VARCHAR nome_municipio
        VARCHAR geometria_geojson }
    dim_tipo_prestador_agua { SMALLINT id_tipo_prestador PK
        VARCHAR descricao UK }
    fato_saneamento_mortalidade { VARCHAR7 cod_municipio PK,FK
        SMALLINT id_tipo_prestador FK
        DECIMAL5_2 pct_dom_sem_rede_agua
        DECIMAL5_2 pct_dom_esgoto_precario
        SMALLINT quartil_sem_rede_agua
        SMALLINT quartil_esgoto_precario
        INTEGER nascidos_vivos
        INTEGER obitos_neonatal_precoce
        INTEGER obitos_pos_neonatal
        DECIMAL7_2 tx_mort_neonatal_precoce
        DECIMAL7_2 tx_mort_pos_neonatal }
```

| Tabela | Tipo | Grão (uma linha por…) | PK | FKs | Origem na Silver | Linhas |
|---|---|---|---|---|---|---|
| `dim_municipio` | dimensão | município do PA | `cod_municipio` | — | `silver.municipio` + `silver.municipio_geometria` (cópia, junção 1:1) | 144 |
| `dim_tipo_prestador_agua` | dimensão | grupo de prestador de água (H3) | `id_tipo_prestador` | — | `gold.grupos_prestador` do `config.yaml` (ids fixos 1–5) | 5 |
| `fato_saneamento_mortalidade` | fato | município (triênio 2021–2023 fixo) | `cod_municipio` | `cod_municipio` → `dim_municipio`; `id_tipo_prestador` → `dim_tipo_prestador_agua` | ver abaixo | 144 |

Origem de cada coluna do fato:

| Coluna | Cálculo a partir da Silver |
|---|---|
| `pct_dom_sem_rede_agua` | 100 × Σ `censo_domicilio_agua.domicilios` das formas com `rede_geral_principal = false` ÷ Σ de todas as formas do município |
| `pct_dom_esgoto_precario` | 100 × Σ `censo_domicilio_esgoto.domicilios` dos tipos com `precario = true` ÷ Σ de todos os tipos do município |
| `quartil_sem_rede_agua`, `quartil_esgoto_precario` | `NTILE(4) OVER (ORDER BY percentual exato, cod_municipio)` |
| `nascidos_vivos` | Σ `nascido_vivo.nascidos_vivos` dos 3 anos |
| `obitos_neonatal_precoce`, `obitos_pos_neonatal` | Σ `obito_infantil.obitos` dos 3 anos, das faixas com `componente` = `neonatal_precoce` / `pos_neonatal` |
| `tx_mort_neonatal_precoce`, `tx_mort_pos_neonatal` | óbitos × 1.000 ÷ `nascidos_vivos` (NULL se `nascidos_vivos` = 0) |
| `id_tipo_prestador` | nº de prestadores do município em `municipio_prestador_agua`: 0 → "Sem informação no SINISA 2023"; > 1 → "Mais de um prestador"; 1 → grupo da `natureza_juridica` do prestador |

Percentuais e taxas são calculados em `DOUBLE` e gravados com `CAST(ROUND(valor, 2) AS DECIMAL(…))` (meio arredondado
para longe do zero); os quartis usam o valor exato, antes do arredondamento. Índices explícitos nas FKs do fato:
`ix_fato_saneamento_mortalidade_municipio` e `ix_fato_saneamento_mortalidade_tipo_prestador`.

**Por que não está em 3FN (e não precisa estar).** A Gold é desnormalizada de propósito para a análise: as taxas e os
quartis são derivados das contagens e dos percentuais guardados na mesma linha. Isso é seguro porque a Gold nunca é
editada — é recriada inteira a partir da Silver (que é a fonte normalizada) e validada a cada execução (taxa coerente com
as contagens, quartis coerentes com os percentuais). As contagens ficam ao lado das taxas porque a análise seguinte
(taxas agregadas por grupo, Poisson com offset `log(nascidos_vivos)`) precisa delas.

## Dicionário de dados

### Silver

Tipos como no DDL (`src/silver/schema.sql`); no catálogo do PostgreSQL `VARCHAR(7)` aparece como
`character varying(7)` e `DECIMAL` como `numeric` (ver Convenções). "PK"/"FK" indicam a participação da coluna na chave.

| Tabela | Coluna | Tipo | Chave | Restrições | Descrição |
|---|---|---|---|---|---|
| `municipio` | `cod_municipio` | VARCHAR(7) | PK | NOT NULL; CHECK `15[0-9]{5}` | Código IBGE do município (7 dígitos, UF 15). |
| `municipio` | `nome_municipio` | VARCHAR | — | NOT NULL | Nome oficial (API de Localidades), Unicode NFC. Única fonte de nomes na Silver. |
| `municipio_geometria` | `cod_municipio` | VARCHAR(7) | PK, FK → `municipio` | NOT NULL; índice `ix_municipio_geometria_municipio` | Município (uma geometria por município, validação bloqueante `geometria_uma_por_municipio`). |
| `municipio_geometria` | `geometria_geojson` | VARCHAR | — | NOT NULL | Objeto GeoJSON `geometry` da malha municipal do IBGE (Polygon ou MultiPolygon; toda coordenada [lon, lat] finita e dentro da caixa do Pará), em JSON canônico. |
| `forma_abastecimento_agua` | `cod_forma` | INTEGER | PK | NOT NULL | Código da categoria-folha na classificação 1821 da SIDRA 6803. |
| `forma_abastecimento_agua` | `descricao` | VARCHAR | — | NOT NULL; UNIQUE | Rótulo oficial da categoria (conferido com o arquivo). |
| `forma_abastecimento_agua` | `rede_geral_principal` | BOOLEAN | — | NOT NULL | `true` só para 72144 ("Possui ligação à rede geral e a utiliza como forma principal"); define a medida de H1. |
| `censo_domicilio_agua` | `cod_municipio` | VARCHAR(7) | PK, FK → `municipio` | NOT NULL; formato garantido pela FK (CHECK em `municipio`) | Município. |
| `censo_domicilio_agua` | `cod_forma` | INTEGER | PK, FK → `forma_abastecimento_agua` | NOT NULL | Forma de abastecimento (só folhas). |
| `censo_domicilio_agua` | `domicilios` | INTEGER | — | NOT NULL; CHECK `>= 0` | Domicílios particulares permanentes ocupados (v381), Censo 2022. `-` do SIDRA = 0. |
| `tipo_esgotamento` | `cod_tipo` | INTEGER | PK | NOT NULL | Código da categoria-folha na classificação 11558 da SIDRA 6805. |
| `tipo_esgotamento` | `descricao` | VARCHAR | — | NOT NULL; UNIQUE | Rótulo oficial da categoria. |
| `tipo_esgotamento` | `precario` | BOOLEAN | — | NOT NULL | `true` para 72113, 92858, 72114, 72115 e 92861; define a medida de H2. |
| `censo_domicilio_esgoto` | `cod_municipio` | VARCHAR(7) | PK, FK → `municipio` | NOT NULL | Município. |
| `censo_domicilio_esgoto` | `cod_tipo` | INTEGER | PK, FK → `tipo_esgotamento` | NOT NULL | Tipo de esgotamento (só folhas; o subtotal 46290 não entra). |
| `censo_domicilio_esgoto` | `domicilios` | INTEGER | — | NOT NULL; CHECK `>= 0` | Domicílios particulares permanentes ocupados, Censo 2022. |
| `faixa_idade_obito` | `cod_faixa` | INTEGER | PK | NOT NULL | Código da idade na classificação 260 da SIDRA 2654 (5923, 5931, 5935). |
| `faixa_idade_obito` | `descricao` | VARCHAR | — | NOT NULL; UNIQUE | Rótulo oficial ("Menos de 7 dias", "7 a 27 dias", "28 a 364 dias"). |
| `faixa_idade_obito` | `componente` | VARCHAR | — | NOT NULL; UNIQUE; CHECK IN (`neonatal_precoce`, `neonatal_tardio`, `pos_neonatal`) | Componente da mortalidade infantil. |
| `faixa_idade_obito` | `idade_min_dias` | SMALLINT | — | NOT NULL; CHECK `<= idade_max_dias` | Idade mínima, em dias completos. |
| `faixa_idade_obito` | `idade_max_dias` | SMALLINT | — | NOT NULL | Idade máxima, em dias completos. |
| `obito_infantil` | `cod_municipio` | VARCHAR(7) | PK, FK → `municipio` | NOT NULL | Município de **residência** do falecido. |
| `obito_infantil` | `ano` | SMALLINT | PK | NOT NULL; CHECK `BETWEEN 2021 AND 2023` | Ano do registro do óbito. |
| `obito_infantil` | `cod_faixa` | INTEGER | PK, FK → `faixa_idade_obito` | NOT NULL | Faixa de idade. "Menos de 1 ano" (5922) não é gravada: só valida a soma. |
| `obito_infantil` | `obitos` | INTEGER | — | NOT NULL; CHECK `>= 0` | Óbitos registrados (Registro Civil, v343). |
| `nascido_vivo` | `cod_municipio` | VARCHAR(7) | PK, FK → `municipio` | NOT NULL | Município de residência da mãe. |
| `nascido_vivo` | `ano` | SMALLINT | PK | NOT NULL; CHECK `BETWEEN 2021 AND 2023` | Ano do registro. |
| `nascido_vivo` | `nascidos_vivos` | INTEGER | — | NOT NULL; CHECK `>= 0` | Nascidos vivos registrados (Registro Civil, v218). |
| `natureza_juridica` | `id_natureza` | SMALLINT | PK | NOT NULL | Id substituto (ordem alfabética da descrição). |
| `natureza_juridica` | `descricao` | VARCHAR | — | NOT NULL; UNIQUE | Natureza jurídica do prestador como no SINISA (Autarquia, Empresa privada, Município, Sociedade de economia mista). |
| `prestador_agua` | `id_prestador` | INTEGER | PK | NOT NULL | Id substituto (ordem de nome, sede). |
| `prestador_agua` | `nome` | VARCHAR | — | NOT NULL; único com a sede (`ux_prestador_chave`) | Nome do prestador normalizado (NFC, `strip`, espaços colapsados; caixa e acentos preservados). |
| `prestador_agua` | `sigla` | VARCHAR | — | NULL permitido | Sigla como no SINISA (normalizada); NULL se não informada. Não identifica o prestador (repete-se entre municípios). |
| `prestador_agua` | `id_natureza` | SMALLINT | FK → `natureza_juridica` | NOT NULL | Natureza jurídica. |
| `prestador_agua` | `cod_municipio_sede` | VARCHAR(7) | FK → `municipio` | NULL permitido; preenchido ⇔ natureza Município/Autarquia (validação bloqueante) | Município do prestador local; NULL para prestador regional ou empresa. |
| `municipio_prestador_agua` | `cod_municipio` | VARCHAR(7) | PK, FK → `municipio` | NOT NULL | Município atendido. |
| `municipio_prestador_agua` | `id_prestador` | INTEGER | PK, FK → `prestador_agua` | NOT NULL | Prestador de água no município. |
| `municipio_prestador_agua` | `ano_referencia` | SMALLINT | PK | NOT NULL; CHECK `= 2023` | Ano de referência do SINISA. |
| `sinisa_atendimento_agua` | `cod_municipio` | VARCHAR(7) | PK, FK → `municipio` | NOT NULL | Município. |
| `sinisa_atendimento_agua` | `ano_referencia` | SMALLINT | PK | NOT NULL; CHECK `= 2023` | Ano de referência do SINISA. |
| `sinisa_atendimento_agua` | `pct_dom_atendidos` | DECIMAL(5,2) | — | NULL permitido; CHECK `BETWEEN 0 AND 100` | IAG0004 — % de domicílios totais atendidos com rede de água; NULL quando o SINISA informa "Não Calc.". Usado só para validar a medida do Censo entre fontes. |
| `sinisa_atendimento_agua` | `status_calculo` | VARCHAR | — | NOT NULL | `calculado`, ou o texto original do SINISA (ex.: "Não Calc.- Regra 2 Não Atend."). |

### Gold

A coluna "Descrição" é idêntica ao `COMMENT ON COLUMN` de `src/gold/schema.sql` (fonte única: o notebook da Gold lê a
descrição de `col_description` no catálogo do PostgreSQL). Tipos como no DDL; no catálogo, `VARCHAR(7)` aparece como
`character varying(7)`.

| Tabela | Coluna | Tipo | Chave | Restrições | Descrição |
|---|---|---|---|---|---|
| `dim_municipio` | `cod_municipio` | VARCHAR(7) | PK | NOT NULL; CHECK `15[0-9]{5}` | Código IBGE do município (7 dígitos, UF 15). |
| `dim_municipio` | `nome_municipio` | VARCHAR | — | NOT NULL | Nome oficial do município (API de Localidades do IBGE). |
| `dim_municipio` | `geometria_geojson` | VARCHAR | — | NOT NULL | Contorno do município: objeto GeoJSON geometry (Polygon ou MultiPolygon, lon/lat WGS 84) da malha municipal do IBGE (API de Malhas v3, qualidade intermediária), em JSON canônico. Usado só nos mapas coropléticos (H1, H2). |
| `dim_tipo_prestador_agua` | `id_tipo_prestador` | SMALLINT | PK | NOT NULL; CHECK `BETWEEN 1 AND 5` | Id fixo do grupo de prestador de água (1 a 5, na ordem de apresentação; gold.grupos_prestador do config.yaml). |
| `dim_tipo_prestador_agua` | `descricao` | VARCHAR | — | NOT NULL; UNIQUE | Grupo de prestador de água de H3: Companhia estadual (COSANPA), Serviço municipal, Empresa privada, Mais de um prestador ou Sem informação no SINISA 2023. |
| `fato_saneamento_mortalidade` | `cod_municipio` | VARCHAR(7) | PK, FK → `dim_municipio` | NOT NULL; índice `ix_fato_saneamento_mortalidade_municipio` | Município do Pará (grão do fato: uma linha por município). |
| `fato_saneamento_mortalidade` | `id_tipo_prestador` | SMALLINT | FK → `dim_tipo_prestador_agua` | NOT NULL; índice `ix_fato_saneamento_mortalidade_tipo_prestador` | Grupo do prestador de água do município no SINISA 2023 (exposição de H3). |
| `fato_saneamento_mortalidade` | `pct_dom_sem_rede_agua` | DECIMAL(5,2) | — | NOT NULL; CHECK `BETWEEN 0 AND 100` | % de domicílios particulares permanentes ocupados que não usam a rede geral como forma principal de abastecimento de água (Censo 2022, SIDRA 6803; exposição de H1 e H3). |
| `fato_saneamento_mortalidade` | `pct_dom_esgoto_precario` | DECIMAL(5,2) | — | NOT NULL; CHECK `BETWEEN 0 AND 100` | % de domicílios particulares permanentes ocupados com esgotamento precário: fossa rudimentar ou buraco, vala, rio, lago, córrego ou mar, outra forma, ou sem banheiro nem sanitário (Censo 2022, SIDRA 6805; exposição de H2). |
| `fato_saneamento_mortalidade` | `quartil_sem_rede_agua` | SMALLINT | — | NOT NULL; CHECK `BETWEEN 1 AND 4` | Quartil de pct_dom_sem_rede_agua entre os municípios (1 = menor percentual, 4 = maior; desempate pelo código do município). |
| `fato_saneamento_mortalidade` | `quartil_esgoto_precario` | SMALLINT | — | NOT NULL; CHECK `BETWEEN 1 AND 4` | Quartil de pct_dom_esgoto_precario entre os municípios (1 = menor percentual, 4 = maior; desempate pelo código do município). |
| `fato_saneamento_mortalidade` | `nascidos_vivos` | INTEGER | — | NOT NULL; CHECK `>= 0` | Nascidos vivos registrados de mães residentes no município, soma de 2021 a 2023 (Registro Civil, SIDRA 2612). |
| `fato_saneamento_mortalidade` | `obitos_neonatal_precoce` | INTEGER | — | NOT NULL; CHECK `>= 0` | Óbitos registrados de residentes com 0 a 6 dias de idade, soma de 2021 a 2023 (Registro Civil, SIDRA 2654). |
| `fato_saneamento_mortalidade` | `obitos_pos_neonatal` | INTEGER | — | NOT NULL; CHECK `>= 0` | Óbitos registrados de residentes com 28 a 364 dias de idade, soma de 2021 a 2023 (Registro Civil, SIDRA 2654). |
| `fato_saneamento_mortalidade` | `tx_mort_neonatal_precoce` | DECIMAL(7,2) | — | NULL só se `nascidos_vivos` = 0; CHECK `>= 0` | Taxa registrada de mortalidade neonatal precoce: obitos_neonatal_precoce / nascidos_vivos x 1.000 (2021 a 2023); NULL sem nascidos vivos. Contraste de H1 e H2. |
| `fato_saneamento_mortalidade` | `tx_mort_pos_neonatal` | DECIMAL(7,2) | — | NULL só se `nascidos_vivos` = 0; CHECK `>= 0` | Taxa registrada de mortalidade pós-neonatal: obitos_pos_neonatal / nascidos_vivos x 1.000 (2021 a 2023); NULL sem nascidos vivos. Desfecho de H1, H2 e H3. |
