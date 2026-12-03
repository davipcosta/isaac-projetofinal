"""Testes do DDL da Silver (`src/silver/schema.sql`) aplicado num DuckDB temporário (change `limpeza-silver`).

Cenários da spec: "Catálogo de restrições", "FK órfã rejeitada", "PK duplicada rejeitada", "Prestador regional
repetido rejeitado" e os tipos do Requirement "Município como chave harmonizada". O oráculo é a tabela "Esquema
silver" do `design.md`, transcrita aqui como constante (não lida do código). Também confere o dicionário de dados de
`lauda/04_modelagem_dados.md` contra o catálogo (task 4.1).
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from pathlib import Path

import duckdb
import pytest

from src.utils.db import fetch_all
from src.silver.load import SILVER_TABLES, apply_schema
from tests.conftest import PROJECT_ROOT

# --- Oráculo: design.md, tabela "Esquema silver" ---------------------------------------------------------------

PKS: dict[str, tuple[str, ...]] = {
    "municipio": ("cod_municipio",),
    "municipio_geometria": ("cod_municipio",),
    "forma_abastecimento_agua": ("cod_forma",),
    "censo_domicilio_agua": ("cod_municipio", "cod_forma"),
    "tipo_esgotamento": ("cod_tipo",),
    "censo_domicilio_esgoto": ("cod_municipio", "cod_tipo"),
    "faixa_idade_obito": ("cod_faixa",),
    "obito_infantil": ("cod_municipio", "ano", "cod_faixa"),
    "nascido_vivo": ("cod_municipio", "ano"),
    "natureza_juridica": ("id_natureza",),
    "prestador_agua": ("id_prestador",),
    "municipio_prestador_agua": ("cod_municipio", "id_prestador", "ano_referencia"),
    "sinisa_atendimento_agua": ("cod_municipio", "ano_referencia"),
}

FKS: set[tuple[str, str, str, str]] = {
    ("municipio_geometria", "cod_municipio", "municipio", "cod_municipio"),
    ("censo_domicilio_agua", "cod_municipio", "municipio", "cod_municipio"),
    ("censo_domicilio_agua", "cod_forma", "forma_abastecimento_agua", "cod_forma"),
    ("censo_domicilio_esgoto", "cod_municipio", "municipio", "cod_municipio"),
    ("censo_domicilio_esgoto", "cod_tipo", "tipo_esgotamento", "cod_tipo"),
    ("obito_infantil", "cod_municipio", "municipio", "cod_municipio"),
    ("obito_infantil", "cod_faixa", "faixa_idade_obito", "cod_faixa"),
    ("nascido_vivo", "cod_municipio", "municipio", "cod_municipio"),
    ("prestador_agua", "id_natureza", "natureza_juridica", "id_natureza"),
    ("prestador_agua", "cod_municipio_sede", "municipio", "cod_municipio"),
    ("municipio_prestador_agua", "cod_municipio", "municipio", "cod_municipio"),
    ("municipio_prestador_agua", "id_prestador", "prestador_agua", "id_prestador"),
    ("sinisa_atendimento_agua", "cod_municipio", "municipio", "cod_municipio"),
}

# (tabela, coluna) → (tipo no catálogo do DuckDB, aceita NULL). VARCHAR(7) aparece como VARCHAR (decisão 20).
COLUNAS: dict[tuple[str, str], tuple[str, bool]] = {
    ("municipio", "cod_municipio"): ("VARCHAR", False),
    ("municipio", "nome_municipio"): ("VARCHAR", False),
    ("municipio_geometria", "cod_municipio"): ("VARCHAR", False),
    ("municipio_geometria", "geometria_geojson"): ("VARCHAR", False),
    ("forma_abastecimento_agua", "cod_forma"): ("INTEGER", False),
    ("forma_abastecimento_agua", "descricao"): ("VARCHAR", False),
    ("forma_abastecimento_agua", "rede_geral_principal"): ("BOOLEAN", False),
    ("censo_domicilio_agua", "cod_municipio"): ("VARCHAR", False),
    ("censo_domicilio_agua", "cod_forma"): ("INTEGER", False),
    ("censo_domicilio_agua", "domicilios"): ("INTEGER", False),
    ("tipo_esgotamento", "cod_tipo"): ("INTEGER", False),
    ("tipo_esgotamento", "descricao"): ("VARCHAR", False),
    ("tipo_esgotamento", "precario"): ("BOOLEAN", False),
    ("censo_domicilio_esgoto", "cod_municipio"): ("VARCHAR", False),
    ("censo_domicilio_esgoto", "cod_tipo"): ("INTEGER", False),
    ("censo_domicilio_esgoto", "domicilios"): ("INTEGER", False),
    ("faixa_idade_obito", "cod_faixa"): ("INTEGER", False),
    ("faixa_idade_obito", "descricao"): ("VARCHAR", False),
    ("faixa_idade_obito", "componente"): ("VARCHAR", False),
    ("faixa_idade_obito", "idade_min_dias"): ("SMALLINT", False),
    ("faixa_idade_obito", "idade_max_dias"): ("SMALLINT", False),
    ("obito_infantil", "cod_municipio"): ("VARCHAR", False),
    ("obito_infantil", "ano"): ("SMALLINT", False),
    ("obito_infantil", "cod_faixa"): ("INTEGER", False),
    ("obito_infantil", "obitos"): ("INTEGER", False),
    ("nascido_vivo", "cod_municipio"): ("VARCHAR", False),
    ("nascido_vivo", "ano"): ("SMALLINT", False),
    ("nascido_vivo", "nascidos_vivos"): ("INTEGER", False),
    ("natureza_juridica", "id_natureza"): ("SMALLINT", False),
    ("natureza_juridica", "descricao"): ("VARCHAR", False),
    ("prestador_agua", "id_prestador"): ("INTEGER", False),
    ("prestador_agua", "nome"): ("VARCHAR", False),
    ("prestador_agua", "sigla"): ("VARCHAR", True),
    ("prestador_agua", "id_natureza"): ("SMALLINT", False),
    ("prestador_agua", "cod_municipio_sede"): ("VARCHAR", True),
    ("municipio_prestador_agua", "cod_municipio"): ("VARCHAR", False),
    ("municipio_prestador_agua", "id_prestador"): ("INTEGER", False),
    ("municipio_prestador_agua", "ano_referencia"): ("SMALLINT", False),
    ("sinisa_atendimento_agua", "cod_municipio"): ("VARCHAR", False),
    ("sinisa_atendimento_agua", "ano_referencia"): ("SMALLINT", False),
    ("sinisa_atendimento_agua", "pct_dom_atendidos"): ("DECIMAL(5,2)", True),
    ("sinisa_atendimento_agua", "status_calculo"): ("VARCHAR", False),
}


@pytest.fixture
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    """DuckDB em memória com o esquema `silver` recém-criado pelo DDL versionado."""
    connection = duckdb.connect()
    apply_schema(connection)
    yield connection
    connection.close()


def _seed(con: duckdb.DuckDBPyConnection) -> None:
    """Linhas mínimas de referência para os testes de inserção."""
    con.execute("INSERT INTO silver.municipio VALUES ('1500107', 'Abaetetuba'), ('1501402', 'Belém')")
    con.execute("INSERT INTO silver.faixa_idade_obito VALUES (5935, '28 a 364 dias', 'pos_neonatal', 28, 364)")
    con.execute("INSERT INTO silver.natureza_juridica VALUES (1, 'Autarquia'), (2, 'Sociedade de economia mista')")


# --- Catálogo ---------------------------------------------------------------------------------------------------


def test_limpeza_silver__catalogo_de_restricoes__13_tabelas_com_pk(con: duckdb.DuckDBPyConnection) -> None:
    tabelas = {r[0] for r in fetch_all(con, "SELECT table_name FROM duckdb_tables() WHERE schema_name = 'silver'")}
    pks = {
        r[0]: tuple(r[1])
        for r in fetch_all(con, "SELECT table_name, constraint_column_names FROM duckdb_constraints() "
                                "WHERE schema_name = 'silver' AND constraint_type = 'PRIMARY KEY'")
    }

    assert tabelas == set(PKS)
    assert len(tabelas) == 13
    assert pks == PKS
    assert set(SILVER_TABLES) == set(PKS)


def test_limpeza_silver__catalogo_de_restricoes__13_fks(con: duckdb.DuckDBPyConnection) -> None:
    rows = fetch_all(con, """
        SELECT table_name, constraint_column_names, referenced_table, referenced_column_names
        FROM duckdb_constraints() WHERE schema_name = 'silver' AND constraint_type = 'FOREIGN KEY'
    """)
    fks = [(t, c[0], rt, rc[0]) for t, c, rt, rc in rows if len(c) == 1 and len(rc) == 1]

    assert len(rows) == 13 and len(fks) == 13
    assert set(fks) == FKS


def test_limpeza_silver__catalogo_de_restricoes__indice_explicito_em_toda_fk(con: duckdb.DuckDBPyConnection) -> None:
    indices = fetch_all(con, "SELECT table_name, expressions, is_unique FROM duckdb_indexes() WHERE schema_name = 'silver'")
    simples = {(t, e.strip("[]")) for t, e, unique in indices if not unique}

    faltando = sorted((t, c) for t, c, _, _ in FKS if (t, c) not in simples)
    assert faltando == []
    assert len(simples) == 13  # um índice por coluna de FK, nenhum a mais


def test_ordem_de_carga_respeita_dependencias() -> None:
    """SILVER_TABLES é a ordem de inserção: toda tabela referenciada vem antes de quem a referencia."""
    posicao = {t: i for i, t in enumerate(SILVER_TABLES)}

    assert all(posicao[ref] < posicao[t] for t, _, ref, _ in FKS)


def test_chave_natural_do_prestador_e_indice_unico_com_coalesce(con: duckdb.DuckDBPyConnection) -> None:
    rows = fetch_all(con, "SELECT index_name, expressions, is_unique FROM duckdb_indexes() "
                          "WHERE schema_name = 'silver' AND table_name = 'prestador_agua' AND is_unique")

    assert len(rows) == 1
    nome, expressoes, _ = rows[0]
    assert nome == "ux_prestador_chave"
    assert "nome" in expressoes and "COALESCE(cod_municipio_sede" in expressoes


def test_tipos_e_nulidade_das_colunas(con: duckdb.DuckDBPyConnection) -> None:
    rows = fetch_all(con, "SELECT table_name, column_name, data_type, is_nullable FROM information_schema.columns "
                          "WHERE table_schema = 'silver'")
    catalogo = {(t, c): (tipo, nullable == "YES") for t, c, tipo, nullable in rows}

    assert catalogo == COLUNAS


def test_unique_nas_descricoes_e_no_componente(con: duckdb.DuckDBPyConnection) -> None:
    rows = fetch_all(con, "SELECT table_name, constraint_column_names FROM duckdb_constraints() "
                          "WHERE schema_name = 'silver' AND constraint_type = 'UNIQUE'")

    assert sorted((t, tuple(c)) for t, c in rows) == sorted([
        ("forma_abastecimento_agua", ("descricao",)), ("tipo_esgotamento", ("descricao",)),
        ("faixa_idade_obito", ("descricao",)), ("faixa_idade_obito", ("componente",)),
        ("natureza_juridica", ("descricao",)),
    ])


def test_ddl_recria_o_esquema_do_zero(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("INSERT INTO silver.municipio VALUES ('1500107', 'A')")
    con.execute("CREATE TABLE silver.sobra (x INTEGER)")

    apply_schema(con)

    assert fetch_all(con, "SELECT COUNT(*) FROM silver.municipio") == [(0,)]
    assert "sobra" not in {r[0] for r in fetch_all(con, "SELECT table_name FROM duckdb_tables() WHERE schema_name='silver'")}


# --- Restrições em ação -----------------------------------------------------------------------------------------


def test_limpeza_silver__fk_orfa_rejeitada(con: duckdb.DuckDBPyConnection) -> None:
    _seed(con)
    with pytest.raises(duckdb.ConstraintException, match="foreign key"):
        con.execute("INSERT INTO silver.obito_infantil VALUES ('1599999', 2022, 5935, 1)")
    assert fetch_all(con, "SELECT COUNT(*) FROM silver.obito_infantil") == [(0,)]

    # 1599999 é válido no CHECK: depois de existir em `municipio`, a mesma linha é aceita (quem barrou foi a FK).
    con.execute("INSERT INTO silver.municipio VALUES ('1599999', 'Fictício')")
    con.execute("INSERT INTO silver.obito_infantil VALUES ('1599999', 2022, 5935, 1)")
    assert fetch_all(con, "SELECT COUNT(*) FROM silver.obito_infantil") == [(1,)]


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO silver.nascido_vivo VALUES ('1599999', 2022, 10)",
        "INSERT INTO silver.obito_infantil VALUES ('1500107', 2022, 5931, 1)",       # faixa inexistente
        "INSERT INTO silver.censo_domicilio_agua VALUES ('1500107', 72144, 1)",       # forma inexistente
        "INSERT INTO silver.censo_domicilio_esgoto VALUES ('1500107', 46290, 1)",     # subtotal não é categoria
        "INSERT INTO silver.prestador_agua VALUES (1, 'X', NULL, 9, NULL)",           # natureza inexistente
        "INSERT INTO silver.prestador_agua VALUES (1, 'X', NULL, 1, '1599999')",      # sede inexistente
        "INSERT INTO silver.municipio_prestador_agua VALUES ('1500107', 77, 2023)",   # prestador inexistente
        "INSERT INTO silver.sinisa_atendimento_agua VALUES ('1599999', 2023, 1.0, 'calculado')",
    ],
)
def test_fk_orfa_rejeitada_em_todas_as_tabelas_de_fato(con: duckdb.DuckDBPyConnection, sql: str) -> None:
    _seed(con)

    with pytest.raises(duckdb.ConstraintException, match="foreign key"):
        con.execute(sql)


def test_limpeza_silver__pk_duplicada_rejeitada(con: duckdb.DuckDBPyConnection) -> None:
    _seed(con)
    con.execute("INSERT INTO silver.nascido_vivo VALUES ('1500107', 2022, 2954)")

    with pytest.raises(duckdb.ConstraintException, match="[Dd]uplicate key"):
        con.execute("INSERT INTO silver.nascido_vivo VALUES ('1500107', 2022, 1)")
    con.execute("INSERT INTO silver.nascido_vivo VALUES ('1500107', 2023, 1)")  # outro ano: aceito
    assert fetch_all(con, "SELECT ano, nascidos_vivos FROM silver.nascido_vivo ORDER BY ano") == [(2022, 2954), (2023, 1)]


def test_limpeza_silver__prestador_regional_repetido_rejeitado(con: duckdb.DuckDBPyConnection) -> None:
    _seed(con)
    con.execute("INSERT INTO silver.prestador_agua VALUES (1, 'Companhia de Saneamento do Pará', 'COSANPA', 2, NULL)")

    with pytest.raises(duckdb.ConstraintException, match="[Dd]uplicate key"):
        con.execute("INSERT INTO silver.prestador_agua VALUES (2, 'Companhia de Saneamento do Pará', 'X', 2, NULL)")


def test_autarquias_homonimas_aceitas_no_banco_mas_nao_na_mesma_sede(con: duckdb.DuckDBPyConnection) -> None:
    _seed(con)
    saae = "Serviço Autônomo de Água e Esgoto"
    con.execute("INSERT INTO silver.prestador_agua VALUES (1, ?, 'SAAE', 1, '1500107')", [saae])
    con.execute("INSERT INTO silver.prestador_agua VALUES (2, ?, 'SAAE', 1, '1501402')", [saae])
    con.execute("INSERT INTO silver.prestador_agua VALUES (3, ?, 'SAAE', 1, NULL)", [saae])  # regional homônimo

    with pytest.raises(duckdb.ConstraintException, match="[Dd]uplicate key"):
        con.execute("INSERT INTO silver.prestador_agua VALUES (4, ?, 'S', 1, '1500107')", [saae])
    assert fetch_all(con, "SELECT COUNT(*) FROM silver.prestador_agua") == [(3,)]


@pytest.mark.parametrize(
    "sql",
    [
        "INSERT INTO silver.municipio VALUES ('1600105', 'Amapá')",          # outra UF
        "INSERT INTO silver.municipio VALUES ('150010', 'Seis dígitos')",
        "INSERT INTO silver.municipio VALUES ('15001070', 'Oito dígitos')",
        "INSERT INTO silver.municipio VALUES ('15OO107', 'Letras')",
        "INSERT INTO silver.municipio VALUES (' 1500108', 'Espaço')",
        "INSERT INTO silver.municipio VALUES (NULL, 'Nulo')",
        "INSERT INTO silver.municipio VALUES ('1500108', NULL)",
        "INSERT INTO silver.nascido_vivo VALUES ('1500107', 2020, 1)",
        "INSERT INTO silver.nascido_vivo VALUES ('1500107', 2024, 1)",
        "INSERT INTO silver.nascido_vivo VALUES ('1500107', 2022, -1)",
        "INSERT INTO silver.nascido_vivo VALUES ('1500107', 2022, NULL)",
        "INSERT INTO silver.obito_infantil VALUES ('1500107', 2022, 5935, -1)",
        "INSERT INTO silver.obito_infantil VALUES ('1500107', 2019, 5935, 1)",
        "INSERT INTO silver.faixa_idade_obito VALUES (1, 'x', 'infantil', 0, 1)",
        "INSERT INTO silver.faixa_idade_obito VALUES (1, 'x', 'neonatal_precoce', 7, 6)",
        "INSERT INTO silver.faixa_idade_obito VALUES (1, '28 a 364 dias', 'neonatal_precoce', 0, 6)",  # descrição repetida
        "INSERT INTO silver.forma_abastecimento_agua VALUES (1, 'x', NULL)",
        "INSERT INTO silver.sinisa_atendimento_agua VALUES ('1500107', 2022, 1.0, 'calculado')",
        "INSERT INTO silver.sinisa_atendimento_agua VALUES ('1500107', 2023, 100.01, 'calculado')",
        "INSERT INTO silver.sinisa_atendimento_agua VALUES ('1500107', 2023, -0.01, 'calculado')",
        "INSERT INTO silver.sinisa_atendimento_agua VALUES ('1500107', 2023, NULL, NULL)",
        "INSERT INTO silver.municipio_prestador_agua VALUES ('1500107', 1, 2022)",
        "INSERT INTO silver.natureza_juridica VALUES (3, 'Autarquia')",
    ],
)
def test_check_not_null_e_unique_rejeitam(con: duckdb.DuckDBPyConnection, sql: str) -> None:
    _seed(con)
    con.execute("INSERT INTO silver.prestador_agua VALUES (1, 'P', NULL, 1, '1500107')")

    with pytest.raises((duckdb.ConstraintException, duckdb.ConversionException)):
        con.execute(sql)


def test_percentual_decimal_exato_e_nulo_permitido(con: duckdb.DuckDBPyConnection) -> None:
    _seed(con)
    con.execute("INSERT INTO silver.sinisa_atendimento_agua VALUES ('1500107', 2023, 85.71, 'calculado'), "
                "('1501402', 2023, NULL, 'Não Calc.- Dados Não Inf.')")

    rows = fetch_all(con, "SELECT CAST(pct_dom_atendidos AS VARCHAR), status_calculo FROM silver.sinisa_atendimento_agua "
                          "ORDER BY cod_municipio")
    assert rows == [("85.71", "calculado"), (None, "Não Calc.- Dados Não Inf.")]


# --- Dicionário de dados (lauda/04) × catálogo (task 4.1) --------------------------------------------------------


def _dicionario_silver() -> dict[tuple[str, str], str]:
    texto = (PROJECT_ROOT / "lauda" / "04_modelagem_dados.md").read_text(encoding="utf-8")
    secao = texto.split("### Silver", 1)[1].split("### Gold", 1)[0]
    linhas = re.findall(r"^\| `(\w+)` \| `(\w+)` \| ([A-Z]+(?:\(\d+(?:,\d+)?\))?) \|", secao, flags=re.MULTILINE)
    return {(t, c): tipo for t, c, tipo in linhas}


def test_dicionario_de_dados_da_lauda_bate_com_o_banco(con: duckdb.DuckDBPyConnection) -> None:
    dicionario = _dicionario_silver()
    rows = fetch_all(con, "SELECT table_name, column_name, data_type FROM information_schema.columns "
                          "WHERE table_schema = 'silver'")
    banco = {(t, c): tipo for t, c, tipo in rows}

    assert set(dicionario) == set(banco)
    divergentes = {k: (dicionario[k], banco[k]) for k in banco
                   if dicionario[k].replace("VARCHAR(7)", "VARCHAR") != banco[k]}
    assert divergentes == {}


def test_schema_sql_usa_varchar_7_para_todo_codigo_de_municipio() -> None:
    """VARCHAR(7) do design: o DuckDB não guarda o comprimento no catálogo, então a conferência é no DDL."""
    ddl = (PROJECT_ROOT / "src" / "silver" / "schema.sql").read_text(encoding="utf-8")
    colunas = re.findall(r"^\s+(cod_municipio\w*)\s+(\S+)", ddl, flags=re.MULTILINE)

    assert len(colunas) == 9  # 8 tabelas com cod_municipio + cod_municipio_sede
    assert {tipo for _, tipo in colunas} == {"VARCHAR(7)"}
    assert "CHECK (regexp_full_match(cod_municipio, '15[0-9]{5}'))" in ddl


def test_schema_sql_e_arquivo_unico_versionado() -> None:
    path = PROJECT_ROOT / "src" / "silver" / "schema.sql"
    assert path.is_file()
    assert Path(path).read_text(encoding="utf-8").count("CREATE TABLE silver.") == 13
