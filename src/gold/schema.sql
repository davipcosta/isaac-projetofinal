-- Esquema `gold` (star schema mínimo) — change agregacao-gold. Executado por src/gold/load.py dentro de uma única
-- transação junto com a carga e as validações: se qualquer passo falhar, o esquema anterior fica intacto.
-- Um fato no grão município (fato_saneamento_mortalidade) e duas dimensões só para rotular (dim_municipio, com a
-- geometria do mapa coroplético desde a change dashboard-streamlit, e dim_tipo_prestador_agua). Toda coluna é usada no notebook notebooks/03_gold.ipynb e está mapeada a uma hipótese em
-- lauda/08_resultados_gold.md. Os COMMENT ON COLUMN são a fonte única do dicionário da Gold: o notebook os lê do
-- catálogo do PostgreSQL (col_description) e lauda/04_modelagem_dados.md traz o mesmo texto.
-- Toda coluna de FK tem um CREATE INDEX explícito (o PostgreSQL não indexa FKs sozinho; pg_indexes lista os índices).

DROP SCHEMA IF EXISTS gold CASCADE;
CREATE SCHEMA gold;

CREATE TABLE gold.dim_municipio (
    cod_municipio     VARCHAR(7) NOT NULL CHECK (cod_municipio ~ '^15[0-9]{5}$'),
    nome_municipio    VARCHAR    NOT NULL,
    geometria_geojson VARCHAR    NOT NULL,
    PRIMARY KEY (cod_municipio)
);

CREATE TABLE gold.dim_tipo_prestador_agua (
    id_tipo_prestador SMALLINT NOT NULL CHECK (id_tipo_prestador BETWEEN 1 AND 5),
    descricao         VARCHAR  NOT NULL UNIQUE,
    PRIMARY KEY (id_tipo_prestador)
);

CREATE TABLE gold.fato_saneamento_mortalidade (
    cod_municipio            VARCHAR(7)   NOT NULL REFERENCES gold.dim_municipio (cod_municipio),
    id_tipo_prestador        SMALLINT     NOT NULL REFERENCES gold.dim_tipo_prestador_agua (id_tipo_prestador),
    pct_dom_sem_rede_agua    DECIMAL(5,2) NOT NULL CHECK (pct_dom_sem_rede_agua BETWEEN 0 AND 100),
    pct_dom_esgoto_precario  DECIMAL(5,2) NOT NULL CHECK (pct_dom_esgoto_precario BETWEEN 0 AND 100),
    quartil_sem_rede_agua    SMALLINT     NOT NULL CHECK (quartil_sem_rede_agua BETWEEN 1 AND 4),
    quartil_esgoto_precario  SMALLINT     NOT NULL CHECK (quartil_esgoto_precario BETWEEN 1 AND 4),
    nascidos_vivos           INTEGER      NOT NULL CHECK (nascidos_vivos >= 0),
    obitos_neonatal_precoce  INTEGER      NOT NULL CHECK (obitos_neonatal_precoce >= 0),
    obitos_pos_neonatal      INTEGER      NOT NULL CHECK (obitos_pos_neonatal >= 0),
    tx_mort_neonatal_precoce DECIMAL(7,2) CHECK (tx_mort_neonatal_precoce >= 0),
    tx_mort_pos_neonatal     DECIMAL(7,2) CHECK (tx_mort_pos_neonatal >= 0),
    PRIMARY KEY (cod_municipio)
);
CREATE INDEX ix_fato_saneamento_mortalidade_municipio ON gold.fato_saneamento_mortalidade (cod_municipio);
CREATE INDEX ix_fato_saneamento_mortalidade_tipo_prestador ON gold.fato_saneamento_mortalidade (id_tipo_prestador);

COMMENT ON TABLE gold.dim_municipio IS 'Municípios do Pará, para rotular os resultados (uma linha por município).';
COMMENT ON TABLE gold.dim_tipo_prestador_agua IS 'Grupos de prestador de água usados em H3 (uma linha por grupo).';
COMMENT ON TABLE gold.fato_saneamento_mortalidade IS 'Exposições de saneamento (Censo 2022), contagens e taxas registradas de mortalidade (Registro Civil 2021-2023) e grupo de prestador de água (SINISA 2023), uma linha por município.';

COMMENT ON COLUMN gold.dim_municipio.cod_municipio IS 'Código IBGE do município (7 dígitos, UF 15).';
COMMENT ON COLUMN gold.dim_municipio.nome_municipio IS 'Nome oficial do município (API de Localidades do IBGE).';
COMMENT ON COLUMN gold.dim_municipio.geometria_geojson IS 'Contorno do município: objeto GeoJSON geometry (Polygon ou MultiPolygon, lon/lat WGS 84) da malha municipal do IBGE (API de Malhas v3, qualidade intermediária), em JSON canônico. Usado só nos mapas coropléticos (H1, H2).';
COMMENT ON COLUMN gold.dim_tipo_prestador_agua.id_tipo_prestador IS 'Id fixo do grupo de prestador de água (1 a 5, na ordem de apresentação; gold.grupos_prestador do config.yaml).';
COMMENT ON COLUMN gold.dim_tipo_prestador_agua.descricao IS 'Grupo de prestador de água de H3: Companhia estadual (COSANPA), Serviço municipal, Empresa privada, Mais de um prestador ou Sem informação no SINISA 2023.';
COMMENT ON COLUMN gold.fato_saneamento_mortalidade.cod_municipio IS 'Município do Pará (grão do fato: uma linha por município).';
COMMENT ON COLUMN gold.fato_saneamento_mortalidade.id_tipo_prestador IS 'Grupo do prestador de água do município no SINISA 2023 (exposição de H3).';
COMMENT ON COLUMN gold.fato_saneamento_mortalidade.pct_dom_sem_rede_agua IS '% de domicílios particulares permanentes ocupados que não usam a rede geral como forma principal de abastecimento de água (Censo 2022, SIDRA 6803; exposição de H1 e H3).';
COMMENT ON COLUMN gold.fato_saneamento_mortalidade.pct_dom_esgoto_precario IS '% de domicílios particulares permanentes ocupados com esgotamento precário: fossa rudimentar ou buraco, vala, rio, lago, córrego ou mar, outra forma, ou sem banheiro nem sanitário (Censo 2022, SIDRA 6805; exposição de H2).';
COMMENT ON COLUMN gold.fato_saneamento_mortalidade.quartil_sem_rede_agua IS 'Quartil de pct_dom_sem_rede_agua entre os municípios (1 = menor percentual, 4 = maior; desempate pelo código do município).';
COMMENT ON COLUMN gold.fato_saneamento_mortalidade.quartil_esgoto_precario IS 'Quartil de pct_dom_esgoto_precario entre os municípios (1 = menor percentual, 4 = maior; desempate pelo código do município).';
COMMENT ON COLUMN gold.fato_saneamento_mortalidade.nascidos_vivos IS 'Nascidos vivos registrados de mães residentes no município, soma de 2021 a 2023 (Registro Civil, SIDRA 2612).';
COMMENT ON COLUMN gold.fato_saneamento_mortalidade.obitos_neonatal_precoce IS 'Óbitos registrados de residentes com 0 a 6 dias de idade, soma de 2021 a 2023 (Registro Civil, SIDRA 2654).';
COMMENT ON COLUMN gold.fato_saneamento_mortalidade.obitos_pos_neonatal IS 'Óbitos registrados de residentes com 28 a 364 dias de idade, soma de 2021 a 2023 (Registro Civil, SIDRA 2654).';
COMMENT ON COLUMN gold.fato_saneamento_mortalidade.tx_mort_neonatal_precoce IS 'Taxa registrada de mortalidade neonatal precoce: obitos_neonatal_precoce / nascidos_vivos x 1.000 (2021 a 2023); NULL sem nascidos vivos. Contraste de H1 e H2.';
COMMENT ON COLUMN gold.fato_saneamento_mortalidade.tx_mort_pos_neonatal IS 'Taxa registrada de mortalidade pós-neonatal: obitos_pos_neonatal / nascidos_vivos x 1.000 (2021 a 2023); NULL sem nascidos vivos. Desfecho de H1, H2 e H3.';
