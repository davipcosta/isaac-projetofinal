"""DDL da Gold (`src/gold/schema.sql`) aplicado num DuckDB em memória: catálogo, tipos, restrições em ação e
dicionário (`COMMENT ON COLUMN` × `lauda/04_modelagem_dados.md`).

Cenários da spec `openspec/changes/agregacao-gold/specs/camada-gold/spec.md`: "Tabelas da Gold" e "Dicionário com
fonte única"; integridade referencial de verdade (FK órfã e PK duplicada rejeitadas) e CHECKs do design.
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from typing import Any

import duckdb
import pytest

from src.gold.load import SCHEMA_FILE, apply_schema
from src.utils.db import execute, fetch_all, fetch_dicts
from tests.conftest import PROJECT_ROOT

TABELAS = {"dim_municipio", "dim_tipo_prestador_agua", "fato_saneamento_mortalidade"}

# Lista fechada de colunas do design (tabela "Esquema gold"): (tipo no catálogo, aceita nulo).
COLUNAS: dict[str, dict[str, tuple[str, bool]]] = {
    "dim_municipio": {"cod_municipio": ("VARCHAR", False), "nome_municipio": ("VARCHAR", False),
                      "geometria_geojson": ("VARCHAR", False)},
    "dim_tipo_prestador_agua": {"id_tipo_prestador": ("SMALLINT", False), "descricao": ("VARCHAR", False)},
    "fato_saneamento_mortalidade": {
        "cod_municipio": ("VARCHAR", False),
        "id_tipo_prestador": ("SMALLINT", False),
        "pct_dom_sem_rede_agua": ("DECIMAL(5,2)", False),
        "pct_dom_esgoto_precario": ("DECIMAL(5,2)", False),
        "quartil_sem_rede_agua": ("SMALLINT", False),
        "quartil_esgoto_precario": ("SMALLINT", False),
        "nascidos_vivos": ("INTEGER", False),
        "obitos_neonatal_precoce": ("INTEGER", False),
        "obitos_pos_neonatal": ("INTEGER", False),
        "tx_mort_neonatal_precoce": ("DECIMAL(7,2)", True),
        "tx_mort_pos_neonatal": ("DECIMAL(7,2)", True),
    },
}

FATO_OK: dict[str, Any] = {
    "cod_municipio": "1500107", "id_tipo_prestador": 1, "pct_dom_sem_rede_agua": 30, "pct_dom_esgoto_precario": 31,
    "quartil_sem_rede_agua": 1, "quartil_esgoto_precario": 4, "nascidos_vivos": 10, "obitos_neonatal_precoce": 0,
    "obitos_pos_neonatal": 0, "tx_mort_neonatal_precoce": 0, "tx_mort_pos_neonatal": None,
}


@pytest.fixture
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    connection = duckdb.connect()
    apply_schema(connection)
    execute(connection, """
        INSERT INTO gold.dim_municipio VALUES ('1500107', 'Abaetetuba', '{}'), ('1501782', 'Breu Branco', '{}');
        INSERT INTO gold.dim_tipo_prestador_agua VALUES (1, 'Grupo 1'), (5, 'Grupo 5');
    """)
    yield connection
    connection.close()


def _insert_fato(con: duckdb.DuckDBPyConnection, **changes: Any) -> None:
    row = {**FATO_OK, **changes}
    cols = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    con.execute(f"INSERT INTO gold.fato_saneamento_mortalidade ({cols}) VALUES ({marks})", list(row.values()))


# --- Cenário "Tabelas da Gold" ----------------------------------------------------------------------------------


def test_agregacao_gold__tabelas_da_gold__exatamente_tres_tabelas_e_colunas_do_design(
    con: duckdb.DuckDBPyConnection,
) -> None:
    tabelas = {r[0] for r in fetch_all(con, "SELECT table_name FROM duckdb_tables() WHERE schema_name = 'gold'")}
    colunas = fetch_dicts(con, """
        SELECT table_name, column_name, data_type, is_nullable FROM duckdb_columns()
        WHERE schema_name = 'gold' ORDER BY table_name, column_index
    """)
    views = fetch_all(con, "SELECT view_name FROM duckdb_views() WHERE schema_name = 'gold'")

    assert tabelas == TABELAS
    assert views == []
    encontrado: dict[str, dict[str, tuple[str, bool]]] = {}
    for c in colunas:
        encontrado.setdefault(c["table_name"], {})[c["column_name"]] = (c["data_type"], bool(c["is_nullable"]))
    assert encontrado == COLUNAS
    # a ordem das colunas do fato é a do design (INSERT … SELECT posicional depende dela)
    ordem = [c["column_name"] for c in colunas if c["table_name"] == "fato_saneamento_mortalidade"]
    assert ordem == list(COLUNAS["fato_saneamento_mortalidade"])


def test_agregacao_gold__tabelas_da_gold__pk_em_cada_tabela_e_duas_fks(con: duckdb.DuckDBPyConnection) -> None:
    restricoes = fetch_dicts(con, """
        SELECT table_name, constraint_type, constraint_column_names AS cols, referenced_table, referenced_column_names AS ref
        FROM duckdb_constraints() WHERE schema_name = 'gold'
    """)
    pks = {r["table_name"]: list(r["cols"]) for r in restricoes if r["constraint_type"] == "PRIMARY KEY"}
    fks = sorted((r["table_name"], tuple(r["cols"]), r["referenced_table"], tuple(r["ref"]))
                 for r in restricoes if r["constraint_type"] == "FOREIGN KEY")
    uniques = {(r["table_name"], tuple(r["cols"])) for r in restricoes if r["constraint_type"] == "UNIQUE"}

    assert pks == {"dim_municipio": ["cod_municipio"], "dim_tipo_prestador_agua": ["id_tipo_prestador"],
                   "fato_saneamento_mortalidade": ["cod_municipio"]}
    assert fks == [
        ("fato_saneamento_mortalidade", ("cod_municipio",), "dim_municipio", ("cod_municipio",)),
        ("fato_saneamento_mortalidade", ("id_tipo_prestador",), "dim_tipo_prestador_agua", ("id_tipo_prestador",)),
    ]
    assert ("dim_tipo_prestador_agua", ("descricao",)) in uniques


def test_agregacao_gold__tabelas_da_gold__indice_explicito_em_cada_fk_do_fato(con: duckdb.DuckDBPyConnection) -> None:
    indices = fetch_dicts(con, "SELECT index_name, table_name, expressions, is_unique FROM duckdb_indexes() "
                               "WHERE schema_name = 'gold' ORDER BY index_name")
    por_coluna = {(i["table_name"], re.sub(r"[\[\]'\"\s]", "", str(i["expressions"]))): i for i in indices}

    assert ("fato_saneamento_mortalidade", "cod_municipio") in por_coluna
    assert ("fato_saneamento_mortalidade", "id_tipo_prestador") in por_coluna
    assert len(indices) == 2
    assert {i["index_name"] for i in indices} == {"ix_fato_saneamento_mortalidade_municipio",
                                                   "ix_fato_saneamento_mortalidade_tipo_prestador"}
    assert not any(i["is_unique"] for i in indices)


def test_schema_sql_declara_varchar_7_e_decimais_do_design() -> None:
    sql = SCHEMA_FILE.read_text(encoding="utf-8")

    # o catálogo mostra VARCHAR; o comprimento só aparece no DDL
    assert len(re.findall(r"\bcod_municipio\s+VARCHAR\(7\)", sql)) == 2
    assert re.search(r"pct_dom_sem_rede_agua\s+DECIMAL\(5,2\)", sql)
    assert re.search(r"tx_mort_pos_neonatal\s+DECIMAL\(7,2\)", sql)
    assert sql.lstrip("-").find("DROP SCHEMA IF EXISTS gold CASCADE") >= 0
    assert "silver." not in sql  # o DDL da Gold não toca a Silver


def test_reaplicar_o_ddl_recria_o_esquema_vazio(con: duckdb.DuckDBPyConnection) -> None:
    _insert_fato(con)
    apply_schema(con)

    assert fetch_all(con, "SELECT COUNT(*) FROM gold.fato_saneamento_mortalidade") == [(0,)]
    assert fetch_all(con, "SELECT COUNT(*) FROM gold.dim_municipio") == [(0,)]


# --- Integridade referencial e CHECKs em ação -------------------------------------------------------------------


def test_linha_valida_e_aceita(con: duckdb.DuckDBPyConnection) -> None:
    _insert_fato(con)
    _insert_fato(con, cod_municipio="1501782", id_tipo_prestador=5, tx_mort_neonatal_precoce=None,
                 pct_dom_sem_rede_agua=100, pct_dom_esgoto_precario=0)

    assert fetch_all(con, "SELECT COUNT(*) FROM gold.fato_saneamento_mortalidade") == [(2,)]


def test_fk_orfa_de_municipio_rejeitada_e_aceita_depois_de_existir(con: duckdb.DuckDBPyConnection) -> None:
    with pytest.raises(duckdb.ConstraintException, match="foreign key"):
        _insert_fato(con, cod_municipio="1599999")
    con.execute("INSERT INTO gold.dim_municipio VALUES ('1599999', 'Inexistente', '{}')")
    _insert_fato(con, cod_municipio="1599999")  # a recusa foi a FK, não outra regra

    assert fetch_all(con, "SELECT COUNT(*) FROM gold.fato_saneamento_mortalidade") == [(1,)]


def test_fk_orfa_de_tipo_prestador_rejeitada(con: duckdb.DuckDBPyConnection) -> None:
    with pytest.raises(duckdb.ConstraintException, match="foreign key"):
        _insert_fato(con, id_tipo_prestador=3)  # 3 está no CHECK mas não existe na dimensão


def test_pk_duplicada_rejeitada(con: duckdb.DuckDBPyConnection) -> None:
    _insert_fato(con)
    with pytest.raises(duckdb.ConstraintException):
        _insert_fato(con, id_tipo_prestador=5)
    with pytest.raises(duckdb.ConstraintException):
        con.execute("INSERT INTO gold.dim_municipio VALUES ('1500107', 'Outro nome', '{}')")
    with pytest.raises(duckdb.ConstraintException):
        con.execute("INSERT INTO gold.dim_tipo_prestador_agua VALUES (1, 'Outro rótulo')")


def test_descricao_do_grupo_unica(con: duckdb.DuckDBPyConnection) -> None:
    with pytest.raises(duckdb.ConstraintException):
        con.execute("INSERT INTO gold.dim_tipo_prestador_agua VALUES (2, 'Grupo 1')")


@pytest.mark.parametrize("codigo", ["1600000", "150010", "15001070", "15OO107", " 1500107", "1500107 ", "2500107"])
def test_check_do_codigo_do_municipio(con: duckdb.DuckDBPyConnection, codigo: str) -> None:
    with pytest.raises(duckdb.Error):
        con.execute("INSERT INTO gold.dim_municipio VALUES (?, 'X', '{}')", [codigo])


@pytest.mark.parametrize("id_grupo", [0, 6, -1])
def test_check_do_id_do_grupo(con: duckdb.DuckDBPyConnection, id_grupo: int) -> None:
    with pytest.raises(duckdb.ConstraintException):
        con.execute("INSERT INTO gold.dim_tipo_prestador_agua VALUES (?, 'Novo')", [id_grupo])


@pytest.mark.parametrize(("coluna", "valor"), [
    ("pct_dom_sem_rede_agua", 100.01), ("pct_dom_sem_rede_agua", -0.01),
    ("pct_dom_esgoto_precario", 100.01), ("pct_dom_esgoto_precario", -0.01),
    ("quartil_sem_rede_agua", 0), ("quartil_sem_rede_agua", 5),
    ("quartil_esgoto_precario", 0), ("quartil_esgoto_precario", 5),
    ("nascidos_vivos", -1), ("obitos_neonatal_precoce", -1), ("obitos_pos_neonatal", -1),
    ("tx_mort_neonatal_precoce", -0.01), ("tx_mort_pos_neonatal", -0.01),
])
def test_check_das_colunas_do_fato(con: duckdb.DuckDBPyConnection, coluna: str, valor: float) -> None:
    with pytest.raises(duckdb.ConstraintException, match="CHECK"):
        _insert_fato(con, **{coluna: valor})


@pytest.mark.parametrize("coluna", [c for c, (_, nulo) in COLUNAS["fato_saneamento_mortalidade"].items() if not nulo])
def test_not_null_do_fato(con: duckdb.DuckDBPyConnection, coluna: str) -> None:
    with pytest.raises(duckdb.ConstraintException, match="NOT NULL"):
        _insert_fato(con, **{coluna: None})


def test_decimal_guarda_duas_casas_exatas(con: duckdb.DuckDBPyConnection) -> None:
    _insert_fato(con, pct_dom_sem_rede_agua=99.99, tx_mort_pos_neonatal=99999.99)

    assert fetch_all(con, "SELECT CAST(pct_dom_sem_rede_agua AS VARCHAR), CAST(tx_mort_pos_neonatal AS VARCHAR) "
                          "FROM gold.fato_saneamento_mortalidade") == [("99.99", "99999.99")]
    with pytest.raises(duckdb.Error):
        _insert_fato(con, cod_municipio="1501782", tx_mort_pos_neonatal=100000)  # estoura DECIMAL(7,2)


# --- Cenário "Dicionário com fonte única" -------------------------------------------------------------------------


def _dicionario_lauda() -> dict[tuple[str, str], dict[str, str]]:
    texto = (PROJECT_ROOT / "lauda" / "04_modelagem_dados.md").read_text(encoding="utf-8")
    secao = texto.split("### Gold", 1)[1]
    linhas: dict[tuple[str, str], dict[str, str]] = {}
    for linha in secao.splitlines():
        m = re.match(r"^\| `(\w+)` \| `(\w+)` \| ([^|]+) \| ([^|]+) \| ([^|]+) \| (.+) \|$", linha)
        if m:
            linhas[(m[1], m[2])] = {"tipo": m[3].strip(), "chave": m[4].strip(), "restricoes": m[5].strip(),
                                    "descricao": m[6].strip()}
    return linhas


def test_agregacao_gold__dicionario_com_fonte_unica(con: duckdb.DuckDBPyConnection) -> None:
    comentarios = {(r[0], r[1]): r[2] for r in fetch_all(con, """
        SELECT table_name, column_name, comment FROM duckdb_columns() WHERE schema_name = 'gold'
    """)}
    lauda = _dicionario_lauda()

    assert len(comentarios) == 16
    assert all(c and c.strip() for c in comentarios.values()), comentarios
    assert set(lauda) == set(comentarios)
    divergentes = {k: (comentarios[k], lauda[k]["descricao"]) for k in comentarios
                   if comentarios[k] != lauda[k]["descricao"]}
    assert divergentes == {}


def test_dicionario_da_lauda_tem_os_tipos_do_ddl() -> None:
    lauda = _dicionario_lauda()
    tipos_ddl = {(t, c): tipo for t, cols in COLUNAS.items() for c, (tipo, _) in cols.items()}

    for chave, tipo in tipos_ddl.items():
        esperado = "VARCHAR(7)" if chave[1] == "cod_municipio" else tipo
        assert lauda[chave]["tipo"] == esperado, chave


def test_tabelas_tem_comentario(con: duckdb.DuckDBPyConnection) -> None:
    comentarios = dict(fetch_all(con, "SELECT table_name, comment FROM duckdb_tables() WHERE schema_name = 'gold'"))

    assert set(comentarios) == TABELAS
    assert all(c and c.strip() for c in comentarios.values())


# --- Utilitários movidos para src/utils/db.py (ajuste do coder nesta change) ---------------------------------------


def test_shim_src_silver_db_foi_removido() -> None:
    # ressalva C6 (testes-e-auditoria-final): o módulo de compatibilidade src/silver/db.py deixou de existir
    import importlib

    assert not (PROJECT_ROOT / "src" / "silver" / "db.py").exists()
    with pytest.raises(ModuleNotFoundError, match="src.silver.db"):
        importlib.import_module("src.silver.db")


def _importados(arquivo: Any) -> set[str]:
    """Módulos importados por um arquivo Python (`import x` e `from x import y`), lidos pela AST."""
    import ast

    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    nomes: set[str] = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            nomes.update(alias.name for alias in no.names)
        elif isinstance(no, ast.ImportFrom) and no.module:
            nomes.add(no.module)
    return nomes


def test_ninguem_importa_src_silver_db() -> None:
    arquivos = [*(PROJECT_ROOT / "src").rglob("*.py"), *(PROJECT_ROOT / "tests").rglob("*.py")]
    assert len(arquivos) > 40
    culpados = [str(a.relative_to(PROJECT_ROOT)) for a in arquivos if "src.silver.db" in _importados(a)]
    assert culpados == []
    for notebook in (PROJECT_ROOT / "notebooks").glob("*.ipynb"):
        assert "src.silver.db" not in notebook.read_text(encoding="utf-8"), notebook.name


def test_silver_e_gold_importam_de_src_utils_db() -> None:
    for modulo in ("silver/load.py", "silver/quality.py", "gold/load.py", "gold/quality.py", "gold/fingerprint.py"):
        assert "src.utils.db" in _importados(PROJECT_ROOT / "src" / modulo), modulo


def test_utils_db_consome_o_resultado() -> None:
    con = duckdb.connect()
    try:
        execute(con, "CREATE TABLE t (x INTEGER); INSERT INTO t VALUES (1), (2)")
        assert fetch_dicts(con, "SELECT x FROM t WHERE x > $m ORDER BY x", {"m": 0}) == [{"x": 1}, {"x": 2}]
        from src.utils.db import fetch_frame, scalar
        assert scalar(con, "SELECT COUNT(*) FROM t") == 2
        assert scalar(con, "SELECT x FROM t WHERE x > 5") is None
        assert fetch_frame(con, "SELECT x FROM t ORDER BY x")["x"].tolist() == [1, 2]
        execute(con, "INSERT INTO t VALUES (?)", [3])  # a conexão não ficou ocupada pelos resultados anteriores
        assert fetch_all(con, "SELECT SUM(x) FROM t") == [(6,)]
    finally:
        con.close()
