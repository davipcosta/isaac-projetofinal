-- Esquema `silver` (3FN) — change limpeza-silver. Executado por src/silver/load.py dentro de uma única transação
-- junto com a carga: se qualquer passo falhar, o esquema anterior fica intacto.
-- Entidades de referência: municipio, forma_abastecimento_agua, tipo_esgotamento, faixa_idade_obito,
-- natureza_juridica, prestador_agua. Fatos: censo_domicilio_agua, censo_domicilio_esgoto, obito_infantil,
-- nascido_vivo, municipio_prestador_agua, sinisa_atendimento_agua. Atributo 1:1 com fonte própria (change
-- dashboard-streamlit): municipio_geometria.
-- Toda coluna de FK tem um CREATE INDEX explícito (o PostgreSQL não indexa FKs sozinho; pg_indexes lista os índices).

DROP SCHEMA IF EXISTS silver CASCADE;
CREATE SCHEMA silver;

-- Municípios do Pará (API de Localidades do IBGE). Única fonte dos nomes.
CREATE TABLE silver.municipio (
    cod_municipio  VARCHAR(7) NOT NULL CHECK (cod_municipio ~ '^15[0-9]{5}$'),
    nome_municipio VARCHAR    NOT NULL,
    PRIMARY KEY (cod_municipio)
);

-- Geometria de cada município (malha municipal do IBGE, API de Malhas v3): objeto GeoJSON `geometry` (Polygon ou
-- MultiPolygon) serializado de forma canônica. Tabela 1:1 com municipio por ter fonte e proveniência próprias.
CREATE TABLE silver.municipio_geometria (
    cod_municipio     VARCHAR(7) NOT NULL REFERENCES silver.municipio (cod_municipio),
    geometria_geojson VARCHAR    NOT NULL,
    PRIMARY KEY (cod_municipio)
);
CREATE INDEX ix_municipio_geometria_municipio ON silver.municipio_geometria (cod_municipio);

-- Categorias-folha da SIDRA 6803 (Censo 2022, abastecimento de água).
CREATE TABLE silver.forma_abastecimento_agua (
    cod_forma            INTEGER NOT NULL,
    descricao            VARCHAR NOT NULL UNIQUE,
    rede_geral_principal BOOLEAN NOT NULL,
    PRIMARY KEY (cod_forma)
);

-- Domicílios particulares permanentes ocupados por município e forma de abastecimento (Censo 2022).
CREATE TABLE silver.censo_domicilio_agua (
    cod_municipio VARCHAR(7) NOT NULL REFERENCES silver.municipio (cod_municipio),
    cod_forma     INTEGER    NOT NULL REFERENCES silver.forma_abastecimento_agua (cod_forma),
    domicilios    INTEGER    NOT NULL CHECK (domicilios >= 0),
    PRIMARY KEY (cod_municipio, cod_forma)
);
CREATE INDEX ix_censo_domicilio_agua_municipio ON silver.censo_domicilio_agua (cod_municipio);
CREATE INDEX ix_censo_domicilio_agua_forma ON silver.censo_domicilio_agua (cod_forma);

-- Categorias-folha da SIDRA 6805 (Censo 2022, esgotamento sanitário).
CREATE TABLE silver.tipo_esgotamento (
    cod_tipo  INTEGER NOT NULL,
    descricao VARCHAR NOT NULL UNIQUE,
    precario  BOOLEAN NOT NULL,
    PRIMARY KEY (cod_tipo)
);

-- Domicílios particulares permanentes ocupados por município e tipo de esgotamento (Censo 2022).
CREATE TABLE silver.censo_domicilio_esgoto (
    cod_municipio VARCHAR(7) NOT NULL REFERENCES silver.municipio (cod_municipio),
    cod_tipo      INTEGER    NOT NULL REFERENCES silver.tipo_esgotamento (cod_tipo),
    domicilios    INTEGER    NOT NULL CHECK (domicilios >= 0),
    PRIMARY KEY (cod_municipio, cod_tipo)
);
CREATE INDEX ix_censo_domicilio_esgoto_municipio ON silver.censo_domicilio_esgoto (cod_municipio);
CREATE INDEX ix_censo_domicilio_esgoto_tipo ON silver.censo_domicilio_esgoto (cod_tipo);

-- Faixas de idade dos óbitos infantis (SIDRA 2654, classificação 260), uma por componente.
CREATE TABLE silver.faixa_idade_obito (
    cod_faixa      INTEGER  NOT NULL,
    descricao      VARCHAR  NOT NULL UNIQUE,
    componente     VARCHAR  NOT NULL UNIQUE
        CHECK (componente IN ('neonatal_precoce', 'neonatal_tardio', 'pos_neonatal')),
    idade_min_dias SMALLINT NOT NULL,
    idade_max_dias SMALLINT NOT NULL,
    PRIMARY KEY (cod_faixa),
    CHECK (idade_min_dias <= idade_max_dias)
);

-- Óbitos de residentes por município, ano e faixa de idade (Registro Civil).
CREATE TABLE silver.obito_infantil (
    cod_municipio VARCHAR(7) NOT NULL REFERENCES silver.municipio (cod_municipio),
    ano           SMALLINT   NOT NULL CHECK (ano BETWEEN 2021 AND 2023),
    cod_faixa     INTEGER    NOT NULL REFERENCES silver.faixa_idade_obito (cod_faixa),
    obitos        INTEGER    NOT NULL CHECK (obitos >= 0),
    PRIMARY KEY (cod_municipio, ano, cod_faixa)
);
CREATE INDEX ix_obito_infantil_municipio ON silver.obito_infantil (cod_municipio);
CREATE INDEX ix_obito_infantil_faixa ON silver.obito_infantil (cod_faixa);

-- Nascidos vivos por município de residência da mãe e ano (Registro Civil).
CREATE TABLE silver.nascido_vivo (
    cod_municipio  VARCHAR(7) NOT NULL REFERENCES silver.municipio (cod_municipio),
    ano            SMALLINT   NOT NULL CHECK (ano BETWEEN 2021 AND 2023),
    nascidos_vivos INTEGER    NOT NULL CHECK (nascidos_vivos >= 0),
    PRIMARY KEY (cod_municipio, ano)
);
CREATE INDEX ix_nascido_vivo_municipio ON silver.nascido_vivo (cod_municipio);

-- Naturezas jurídicas dos prestadores de água (SINISA). Id substituto determinístico (ordem da descrição).
CREATE TABLE silver.natureza_juridica (
    id_natureza SMALLINT NOT NULL,
    descricao   VARCHAR  NOT NULL UNIQUE,
    PRIMARY KEY (id_natureza)
);

-- Prestadores de água (SINISA). Chave natural: (nome normalizado, município-sede); a sede só é preenchida para
-- prestador local (natureza Município ou Autarquia). Id substituto determinístico (ordem da chave natural).
CREATE TABLE silver.prestador_agua (
    id_prestador       INTEGER    NOT NULL,
    nome               VARCHAR    NOT NULL,
    sigla              VARCHAR,
    id_natureza        SMALLINT   NOT NULL REFERENCES silver.natureza_juridica (id_natureza),
    cod_municipio_sede VARCHAR(7) REFERENCES silver.municipio (cod_municipio),
    PRIMARY KEY (id_prestador)
);
CREATE INDEX ix_prestador_agua_natureza ON silver.prestador_agua (id_natureza);
CREATE INDEX ix_prestador_agua_sede ON silver.prestador_agua (cod_municipio_sede);
-- Um UNIQUE (nome, cod_municipio_sede) comum aceitaria dois prestadores regionais homônimos com sede NULL.
CREATE UNIQUE INDEX ux_prestador_chave ON silver.prestador_agua (nome, COALESCE(cod_municipio_sede, ''));

-- Vínculo município–prestador de água no ano de referência do SINISA.
CREATE TABLE silver.municipio_prestador_agua (
    cod_municipio  VARCHAR(7) NOT NULL REFERENCES silver.municipio (cod_municipio),
    id_prestador   INTEGER    NOT NULL REFERENCES silver.prestador_agua (id_prestador),
    ano_referencia SMALLINT   NOT NULL CHECK (ano_referencia = 2023),
    PRIMARY KEY (cod_municipio, id_prestador, ano_referencia)
);
CREATE INDEX ix_municipio_prestador_agua_municipio ON silver.municipio_prestador_agua (cod_municipio);
CREATE INDEX ix_municipio_prestador_agua_prestador ON silver.municipio_prestador_agua (id_prestador);

-- Indicador IAG0004 do SINISA (% de domicílios totais atendidos com rede de água); NULL quando "Não Calc.".
CREATE TABLE silver.sinisa_atendimento_agua (
    cod_municipio     VARCHAR(7)   NOT NULL REFERENCES silver.municipio (cod_municipio),
    ano_referencia    SMALLINT     NOT NULL CHECK (ano_referencia = 2023),
    pct_dom_atendidos DECIMAL(5,2) CHECK (pct_dom_atendidos BETWEEN 0 AND 100),
    status_calculo    VARCHAR      NOT NULL,
    PRIMARY KEY (cod_municipio, ano_referencia)
);
CREATE INDEX ix_sinisa_atendimento_agua_municipio ON silver.sinisa_atendimento_agua (cod_municipio);
