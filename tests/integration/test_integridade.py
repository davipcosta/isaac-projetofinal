"""Integridade referencial genérica e idempotência de silver + gold sobre a Bronze real (integration).

Spec `reprodutibilidade`, requisito "Integridade e idempotência do pipeline completo": cenários "Integridade
genérica" (PKs e FKs lidas de `duckdb_constraints()` em `data/warehouse.duckdb`, sem lista fixa de tabelas) e "Segunda
execução de silver e gold" (`python -m src.pipeline --camadas silver gold` duas vezes num subprocesso, com warehouse,
reports e logs em `tmp_path`). Além de procurar órfãos e duplicatas, tenta **inserir** uma FK órfã e uma PK duplicada
em cada tabela de uma cópia do banco: o DuckDB precisa recusar, e a linha original reinserida precisa ser aceita
(controle de que a recusa vem da restrição testada).
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import duckdb
import pytest
import yaml

from tests.integration import oraculo_bronze as ob

pytestmark = pytest.mark.integration

ESQUEMAS = ("silver", "gold")
ESPERADO = {"silver": {"PRIMARY KEY": 13, "FOREIGN KEY": 13}, "gold": {"PRIMARY KEY": 3, "FOREIGN KEY": 2}}


def _exige_banco() -> None:
    if not ob.WAREHOUSE.is_file():
        pytest.skip("data/warehouse.duckdb não existe: rode `make run` antes de `pytest tests/integration`")


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    _exige_banco()
    conexao = duckdb.connect(str(ob.WAREHOUSE), read_only=True)
    yield conexao
    conexao.close()


def _restricoes(con: duckdb.DuckDBPyConnection, tipo: str) -> list[dict[str, Any]]:
    cursor = con.execute("""
        SELECT schema_name, table_name, constraint_column_names AS cols, referenced_table AS ref,
               referenced_column_names AS ref_cols
        FROM duckdb_constraints()
        WHERE schema_name IN ('silver', 'gold') AND constraint_type = ?
        ORDER BY schema_name, table_name, constraint_index
    """, [tipo])
    nomes = [d[0] for d in cursor.description]
    return [dict(zip(nomes, r, strict=True)) for r in cursor.fetchall()]


def _q(nome: str) -> str:
    return '"' + nome.replace('"', '""') + '"'


def test_reprodutibilidade__integridade_generica__catalogo(con: duckdb.DuckDBPyConnection) -> None:
    contagem = {e: {t: sum(1 for r in _restricoes(con, t) if r["schema_name"] == e) for t in ESPERADO[e]}
                for e in ESQUEMAS}
    tabelas = {e: {r[0] for r in con.execute(
        "SELECT table_name FROM duckdb_tables() WHERE schema_name = ?", [e]).fetchall()} for e in ESQUEMAS}

    assert contagem == ESPERADO
    # toda tabela tem PK (nenhum esquema passa com zero restrições)
    for e in ESQUEMAS:
        com_pk = {r["table_name"] for r in _restricoes(con, "PRIMARY KEY") if r["schema_name"] == e}
        assert com_pk == tabelas[e], e
    # as FKs da Gold são as do fato para as duas dimensões
    assert {(r["table_name"], tuple(r["cols"]), r["ref"]) for r in _restricoes(con, "FOREIGN KEY")
            if r["schema_name"] == "gold"} == {
        ("fato_saneamento_mortalidade", ("cod_municipio",), "dim_municipio"),
        ("fato_saneamento_mortalidade", ("id_tipo_prestador",), "dim_tipo_prestador_agua")}


def test_reprodutibilidade__integridade_generica__sem_orfaos(con: duckdb.DuckDBPyConnection) -> None:
    fks = _restricoes(con, "FOREIGN KEY")
    assert len(fks) == 15
    for fk in fks:
        e, t = fk["schema_name"], fk["table_name"]
        juncao = " AND ".join(f"f.{_q(c)} = r.{_q(rc)}" for c, rc in zip(fk["cols"], fk["ref_cols"], strict=True))
        preenchida = " AND ".join(f"f.{_q(c)} IS NOT NULL" for c in fk["cols"])
        nulo_ref = f"r.{_q(fk['ref_cols'][0])} IS NULL"
        orfaos, verificadas = con.execute(f"""
            SELECT COUNT(*) FILTER (WHERE {nulo_ref}), COUNT(*)
            FROM {e}.{_q(t)} f LEFT JOIN {e}.{_q(fk['ref'])} r ON {juncao}
            WHERE {preenchida}
        """).fetchone()  # type: ignore[misc]
        assert orfaos == 0, (e, t, fk["cols"])
        assert verificadas > 0, (e, t, fk["cols"])  # a FK é exercida por linhas reais


def test_reprodutibilidade__integridade_generica__sem_duplicatas(con: duckdb.DuckDBPyConnection) -> None:
    for tipo in ("PRIMARY KEY", "UNIQUE"):
        for r in _restricoes(con, tipo):
            cols = ", ".join(_q(c) for c in r["cols"])
            duplicadas = con.execute(f"""
                SELECT COUNT(*) FROM (SELECT {cols} FROM {r['schema_name']}.{_q(r['table_name'])}
                                      GROUP BY ALL HAVING COUNT(*) > 1)
            """).fetchone()[0]  # type: ignore[index]
            nulas = con.execute(f"SELECT COUNT(*) FROM {r['schema_name']}.{_q(r['table_name'])} "
                                f"WHERE {' OR '.join(f'{_q(c)} IS NULL' for c in r['cols'])}").fetchone()[0]  # type: ignore[index]
            assert duplicadas == 0, r
            if tipo == "PRIMARY KEY":
                assert nulas == 0, r


# --- Inserções que precisam falhar, numa cópia do banco ---------------------------------------------------------


@pytest.fixture(scope="module")
def copia(tmp_path_factory: pytest.TempPathFactory) -> Iterator[duckdb.DuckDBPyConnection]:
    _exige_banco()
    destino = tmp_path_factory.mktemp("integridade") / "copia.duckdb"
    shutil.copyfile(ob.WAREHOUSE, destino)
    conexao = duckdb.connect(str(destino))
    yield conexao
    conexao.close()


def _colunas(con: duckdb.DuckDBPyConnection, e: str, t: str) -> list[tuple[str, str]]:
    return [(str(n), str(k)) for n, k in con.execute(
        "SELECT column_name, data_type FROM duckdb_columns() WHERE schema_name = ? AND table_name = ? "
        "ORDER BY column_index", [e, t]).fetchall()]


def _orfao(tipo: str) -> Any:
    # código de município válido no formato (CHECK '15' + 5 dígitos) mas inexistente; inteiro inexistente que cabe
    # em SMALLINT
    return "1599999" if tipo.startswith("VARCHAR") else 32000


def _referenciadas(con: duckdb.DuckDBPyConnection) -> set[tuple[str, str]]:
    return {(r["schema_name"], r["ref"]) for r in _restricoes(con, "FOREIGN KEY")}


def _insere(con: duckdb.DuckDBPyConnection, e: str, t: str, nomes: list[str], valores: list[Any]) -> None:
    marcas = ", ".join("?" for _ in valores)
    con.execute(f"INSERT INTO {e}.{_q(t)} ({', '.join(_q(n) for n in nomes)}) VALUES ({marcas})", valores)


def test_pk_duplicada_e_recusada_em_todas_as_tabelas(copia: duckdb.DuckDBPyConnection) -> None:
    pks = _restricoes(copia, "PRIMARY KEY")
    assert len(pks) == 16
    for pk in pks:
        e, t = pk["schema_name"], pk["table_name"]
        nomes = [n for n, _ in _colunas(copia, e, t)]
        linha = list(copia.execute(f"SELECT * FROM {e}.{_q(t)} LIMIT 1").fetchone())  # type: ignore[arg-type]
        with pytest.raises(duckdb.ConstraintException, match=r"(?i)duplicate key|primary key"):
            _insere(copia, e, t, nomes, linha)


def test_fk_orfa_e_recusada_em_todas_as_fks(copia: duckdb.DuckDBPyConnection) -> None:
    referenciadas = _referenciadas(copia)
    fks = _restricoes(copia, "FOREIGN KEY")
    assert len(fks) == 15
    for fk in fks:
        e, t = fk["schema_name"], fk["table_name"]
        colunas = _colunas(copia, e, t)
        nomes = [n for n, _ in colunas]
        tipos = dict(colunas)
        pk = next(r["cols"] for r in _restricoes(copia, "PRIMARY KEY") if (r["schema_name"], r["table_name"]) == (e, t))
        colunas_fk = {c for r in fks if (r["schema_name"], r["table_name"]) == (e, t) for c in r["cols"]}
        # a recusa precisa ser desta FK: a mensagem cita a coluna referenciada e o valor órfão
        msg = rf"(?i)foreign key.*{fk['ref_cols'][0]}: {_orfao(tipos[fk['cols'][0]])}"
        cursor = copia.execute(f"SELECT * FROM {e}.{_q(t)} WHERE {' AND '.join(f'{_q(c)} IS NOT NULL' for c in fk['cols'])} "
                               f"ORDER BY ALL LIMIT 1")
        original = list(cursor.fetchone())  # type: ignore[arg-type]
        orfa = list(original)
        for c in fk["cols"]:
            orfa[nomes.index(c)] = _orfao(tipos[c])
        assert copia.execute(f"SELECT COUNT(*) FROM {e}.{_q(fk['ref'])} WHERE {_q(fk['ref_cols'][0])} = ?",
                             [orfa[nomes.index(fk["cols"][0])]]).fetchone() == (0,)
        if (e, t) in referenciadas:
            # tabela referenciada (ex.: prestador_agua): não dá para apagar a linha; usa uma PK nova (inteira)
            for c in pk:
                if c not in fk["cols"]:
                    orfa[nomes.index(c)] = int(copia.execute(f"SELECT MAX({_q(c)}) FROM {e}.{_q(t)}").fetchone()[0]) + 1000  # type: ignore[index]
            for c, tipo in colunas:  # textos novos: não colidem com índices únicos por expressão (nome, sede)
                if tipo.startswith("VARCHAR") and c not in colunas_fk and c not in pk:
                    orfa[nomes.index(c)] = "Linha de teste da integridade"
            with pytest.raises(duckdb.ConstraintException, match=msg):
                _insere(copia, e, t, nomes, orfa)
            controle = list(orfa)
            for c in fk["cols"]:
                controle[nomes.index(c)] = original[nomes.index(c)]
            _insere(copia, e, t, nomes, controle)  # mesma linha com a FK válida: aceita
            copia.execute(f"DELETE FROM {e}.{_q(t)} WHERE {' AND '.join(f'{_q(c)} = ?' for c in pk)}",
                          [controle[nomes.index(c)] for c in pk])
        else:
            copia.execute(f"DELETE FROM {e}.{_q(t)} WHERE {' AND '.join(f'{_q(c)} = ?' for c in pk)}",
                          [original[nomes.index(c)] for c in pk])
            with pytest.raises(duckdb.ConstraintException, match=msg):
                _insere(copia, e, t, nomes, orfa)
            _insere(copia, e, t, nomes, original)  # controle: a linha original volta sem erro


# --- Segunda execução de silver e gold ---------------------------------------------------------------------------


def _config_tmp(destino: Path) -> Path:
    dados = yaml.safe_load((ob.PROJECT_ROOT / "config.yaml").read_text(encoding="utf-8"))
    dados["paths"]["bronze"] = str(ob.BRONZE)                       # Bronze real, só leitura
    dados["paths"]["warehouse"] = str(destino / "w" / "warehouse.duckdb")
    dados["paths"]["reports"] = str(destino / "reports")
    dados["paths"]["logs"] = str(destino / "logs")
    dados["paths"]["benchmarks"] = str(destino / "benchmarks")
    dados["reproducao"]["referencia"] = str(ob.REFERENCIA)
    caminho = destino / "config.yaml"
    caminho.write_text(yaml.safe_dump(dados, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return caminho


def _contagens(warehouse: Path) -> dict[str, int]:
    con = duckdb.connect(str(warehouse), read_only=True)
    try:
        tabelas = con.execute("SELECT schema_name, table_name FROM duckdb_tables() ORDER BY 1, 2").fetchall()
        return {f"{e}.{t}": int(con.execute(f"SELECT COUNT(*) FROM {e}.{t}").fetchone()[0])  # type: ignore[index]
                for e, t in tabelas}
    finally:
        con.close()


def _git_status_bronze() -> str:
    return subprocess.run(["git", "status", "--porcelain", "--", "data/bronze"], cwd=ob.PROJECT_ROOT,
                          capture_output=True, text=True, check=True).stdout


def test_reprodutibilidade__segunda_execucao_de_silver_e_gold(tmp_path: Path) -> None:
    if not (ob.BRONZE / "manifest.json").is_file():
        pytest.skip("Bronze não encontrada em data/bronze/")
    if shutil.which("git") is None:
        pytest.skip("git indisponível: não dá para conferir `git status --porcelain data/bronze`")
    assert _git_status_bronze() == ""
    config = _config_tmp(tmp_path)
    banco_real = ob.WAREHOUSE.stat().st_mtime_ns if ob.WAREHOUSE.exists() else None
    resultados = []
    for _ in range(2):
        execucao = subprocess.run([sys.executable, "-m", "src.pipeline", "--camadas", "silver", "gold", "--config",
                                   str(config)], cwd=ob.PROJECT_ROOT, capture_output=True, text=True, timeout=600,
                                  check=False)
        assert execucao.returncode == 0, execucao.stderr[-3000:]
        impressao = json.loads((tmp_path / "reports" / "gold_fingerprint.json").read_text(encoding="utf-8"))
        resultados.append((_contagens(tmp_path / "w" / "warehouse.duckdb"), impressao["hash_global"],
                           impressao["hashes_por_tabela"]))

    (cont1, hash1, tabelas1), (cont2, hash2, tabelas2) = resultados
    assert cont1 == cont2 and len(cont1) == 16
    assert cont1["silver.obito_infantil"] == 1296 and cont1["gold.fato_saneamento_mortalidade"] == 144
    assert hash1 == hash2 and tabelas1 == tabelas2
    referencia = json.loads(ob.REFERENCIA.read_text(encoding="utf-8"))
    assert hash1 == referencia["hash_global"]  # e igual à referência versionada
    assert _git_status_bronze() == ""
    assert (ob.WAREHOUSE.stat().st_mtime_ns if ob.WAREHOUSE.exists() else None) == banco_real  # data/ intocado
    log = (tmp_path / "logs" / "pipeline.log").read_text(encoding="utf-8")
    assert log.count("Camada gold: fim") == 2
