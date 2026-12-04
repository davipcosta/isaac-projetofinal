"""Integridade referencial genérica e idempotência de silver + gold sobre a Bronze real (integration).

Spec `reprodutibilidade`, requisito "Integridade e idempotência do pipeline completo": cenários "Integridade
genérica" (PKs e FKs lidas de `pg_constraint` no banco PostgreSQL de `make run`, sem lista fixa de tabelas) e
"Segunda execução de silver e gold" (`python -m src.pipeline --camadas silver gold` duas vezes num subprocesso, com o
banco temporário do teste e reports e logs em `tmp_path`). Além de procurar órfãos e duplicatas, tenta **inserir** uma
FK órfã e uma PK duplicada em cada tabela, numa transação que é sempre desfeita no fim (o banco real não muda): o
PostgreSQL precisa recusar, e a linha original reinserida precisa ser aceita (controle de que a recusa vem da
restrição testada).
"""

from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import psycopg
import pytest
import yaml

from tests.integration import banco_real
from tests.integration import oraculo_bronze as ob

pytestmark = pytest.mark.integration

ESQUEMAS = ("silver", "gold")
ESPERADO = {"silver": {"PRIMARY KEY": 13, "FOREIGN KEY": 13}, "gold": {"PRIMARY KEY": 3, "FOREIGN KEY": 2}}


@pytest.fixture(scope="module")
def con() -> Iterator[psycopg.Connection]:
    conexao = banco_real.conectar_ou_pular()
    yield conexao
    conexao.close()


def _restricoes(con: psycopg.Connection, tipo: str) -> list[dict[str, Any]]:
    cursor = con.execute("""
        SELECT n.nspname AS schema_name, c.relname AS table_name,
               ARRAY(SELECT a.attname::text FROM unnest(k.conkey) WITH ORDINALITY AS u(attnum, ord)
                     JOIN pg_attribute AS a ON a.attrelid = k.conrelid AND a.attnum = u.attnum ORDER BY u.ord) AS cols,
               r.relname AS ref,
               ARRAY(SELECT a.attname::text FROM unnest(k.confkey) WITH ORDINALITY AS u(attnum, ord)
                     JOIN pg_attribute AS a ON a.attrelid = k.confrelid AND a.attnum = u.attnum ORDER BY u.ord)
                   AS ref_cols
        FROM pg_constraint AS k
        JOIN pg_class AS c ON c.oid = k.conrelid JOIN pg_namespace AS n ON n.oid = c.relnamespace
        LEFT JOIN pg_class AS r ON r.oid = k.confrelid
        WHERE n.nspname IN ('silver', 'gold') AND k.contype = %s
        ORDER BY n.nspname, c.relname, k.oid
    """, [{"PRIMARY KEY": "p", "FOREIGN KEY": "f", "UNIQUE": "u"}[tipo]])
    nomes = [d.name for d in cursor.description or ()]
    return [dict(zip(nomes, r, strict=True)) for r in cursor.fetchall()]


def _q(nome: str) -> str:
    return '"' + nome.replace('"', '""') + '"'


def test_reprodutibilidade__integridade_generica__catalogo(con: psycopg.Connection) -> None:
    contagem = {e: {t: sum(1 for r in _restricoes(con, t) if r["schema_name"] == e) for t in ESPERADO[e]}
                for e in ESQUEMAS}
    tabelas = {e: {r[0] for r in con.execute(
        "SELECT table_name FROM information_schema.tables WHERE table_schema = %s AND table_type = 'BASE TABLE'",
        [e]).fetchall()} for e in ESQUEMAS}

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


def test_reprodutibilidade__integridade_generica__sem_orfaos(con: psycopg.Connection) -> None:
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


def test_reprodutibilidade__integridade_generica__sem_duplicatas(con: psycopg.Connection) -> None:
    unicas = {(r["schema_name"], r["table_name"], tuple(r["cols"])) for r in _restricoes(con, "UNIQUE")}
    assert len(unicas) == 6 and ("gold", "dim_tipo_prestador_agua", ("descricao",)) in unicas  # 5 na Silver, 1 na Gold
    for tipo in ("PRIMARY KEY", "UNIQUE"):
        for r in _restricoes(con, tipo):
            cols = ", ".join(_q(c) for c in r["cols"])
            duplicadas = con.execute(f"""
                SELECT COUNT(*) FROM (SELECT {cols} FROM {r['schema_name']}.{_q(r['table_name'])}
                                      GROUP BY {cols} HAVING COUNT(*) > 1) AS d
            """).fetchone()[0]  # type: ignore[index]
            nulas = con.execute(f"SELECT COUNT(*) FROM {r['schema_name']}.{_q(r['table_name'])} "
                                f"WHERE {' OR '.join(f'{_q(c)} IS NULL' for c in r['cols'])}").fetchone()[0]  # type: ignore[index]
            assert duplicadas == 0, r
            if tipo == "PRIMARY KEY":
                assert nulas == 0, r


# --- Inserções que precisam falhar, numa transação sempre desfeita -----------------------------------------------


@pytest.fixture
def copia() -> Iterator[psycopg.Connection]:
    """Conexão com o banco real numa transação que é desfeita no fim: as alterações nunca são confirmadas."""
    conexao = banco_real.conectar_ou_pular(autocommit=False)
    yield conexao
    conexao.rollback()
    conexao.close()


def _recusa(con: psycopg.Connection, match: str, e: str, t: str, nomes: list[str], valores: list[Any]) -> None:
    """Confere que a inserção é recusada com `match`; o savepoint desfaz só ela, e a transação continua utilizável."""
    with pytest.raises(psycopg.errors.IntegrityError, match=match):
        with con.transaction():
            _insere(con, e, t, nomes, valores)


def _colunas(con: psycopg.Connection, e: str, t: str) -> list[tuple[str, str]]:
    return [(str(n), str(k)) for n, k in con.execute(
        "SELECT column_name, data_type FROM information_schema.columns WHERE table_schema = %s AND table_name = %s "
        "ORDER BY ordinal_position", [e, t]).fetchall()]


def _orfao(tipo: str) -> Any:
    # código de município válido no formato (CHECK '15' + 5 dígitos) mas inexistente; inteiro inexistente que cabe
    # em SMALLINT
    return "1599999" if tipo == "character varying" else 32000


def _referenciadas(con: psycopg.Connection) -> set[tuple[str, str]]:
    return {(r["schema_name"], r["ref"]) for r in _restricoes(con, "FOREIGN KEY")}


def _insere(con: psycopg.Connection, e: str, t: str, nomes: list[str], valores: list[Any]) -> None:
    marcas = ", ".join("%s" for _ in valores)
    con.execute(f"INSERT INTO {e}.{_q(t)} ({', '.join(_q(n) for n in nomes)}) VALUES ({marcas})", valores)


def test_pk_duplicada_e_recusada_em_todas_as_tabelas(copia: psycopg.Connection) -> None:
    pks = _restricoes(copia, "PRIMARY KEY")
    assert len(pks) == 16
    for pk in pks:
        e, t = pk["schema_name"], pk["table_name"]
        nomes = [n for n, _ in _colunas(copia, e, t)]
        linha = list(copia.execute(f"SELECT * FROM {e}.{_q(t)} LIMIT 1").fetchone())  # type: ignore[arg-type]
        _recusa(copia, r"(?i)duplicate key", e, t, nomes, linha)


def test_fk_orfa_e_recusada_em_todas_as_fks(copia: psycopg.Connection) -> None:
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
        # a recusa precisa ser desta FK: o detalhe cita a coluna da FK, o valor órfão e a tabela referenciada
        msg = rf"(?is)foreign key.*Key \({fk['cols'][0]}\)=\({_orfao(tipos[fk['cols'][0]])}\).*\"{fk['ref']}\""
        cursor = copia.execute(f"SELECT * FROM {e}.{_q(t)} WHERE {' AND '.join(f'{_q(c)} IS NOT NULL' for c in fk['cols'])} "
                               f"ORDER BY {', '.join(_q(n) for n in nomes)} LIMIT 1")
        original = list(cursor.fetchone())  # type: ignore[arg-type]
        orfa = list(original)
        for c in fk["cols"]:
            orfa[nomes.index(c)] = _orfao(tipos[c])
        assert copia.execute(f"SELECT COUNT(*) FROM {e}.{_q(fk['ref'])} WHERE {_q(fk['ref_cols'][0])} = %s",
                             [orfa[nomes.index(fk["cols"][0])]]).fetchone() == (0,)
        if (e, t) in referenciadas:
            # tabela referenciada (ex.: prestador_agua): não dá para apagar a linha; usa uma PK nova (inteira)
            for c in pk:
                if c not in fk["cols"]:
                    orfa[nomes.index(c)] = int(copia.execute(f"SELECT MAX({_q(c)}) FROM {e}.{_q(t)}").fetchone()[0]) + 1000  # type: ignore[index]
            for c, tipo in colunas:  # textos novos: não colidem com índices únicos por expressão (nome, sede)
                if tipo == "character varying" and c not in colunas_fk and c not in pk:
                    orfa[nomes.index(c)] = "Linha de teste da integridade"
            _recusa(copia, msg, e, t, nomes, orfa)
            controle = list(orfa)
            for c in fk["cols"]:
                controle[nomes.index(c)] = original[nomes.index(c)]
            _insere(copia, e, t, nomes, controle)  # mesma linha com a FK válida: aceita
            copia.execute(f"DELETE FROM {e}.{_q(t)} WHERE {' AND '.join(f'{_q(c)} = %s' for c in pk)}",
                          [controle[nomes.index(c)] for c in pk])
        else:
            copia.execute(f"DELETE FROM {e}.{_q(t)} WHERE {' AND '.join(f'{_q(c)} = %s' for c in pk)}",
                          [original[nomes.index(c)] for c in pk])
            _recusa(copia, msg, e, t, nomes, orfa)
            _insere(copia, e, t, nomes, original)  # controle: a linha original volta sem erro


# --- Segunda execução de silver e gold ---------------------------------------------------------------------------


def _config_tmp(destino: Path) -> Path:
    dados = yaml.safe_load((ob.PROJECT_ROOT / "config.yaml").read_text(encoding="utf-8"))
    dados["paths"]["bronze"] = str(ob.BRONZE)                       # Bronze real, só leitura
    dados["database"]["dbname"] = os.environ["PGDATABASE"]          # banco temporário do teste (conftest)
    dados["paths"]["reports"] = str(destino / "reports")
    dados["paths"]["logs"] = str(destino / "logs")
    dados["paths"]["benchmarks"] = str(destino / "benchmarks")
    dados["reproducao"]["referencia"] = str(ob.REFERENCIA)
    caminho = destino / "config.yaml"
    caminho.write_text(yaml.safe_dump(dados, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return caminho


def _contagens(dbname: str) -> dict[str, int]:
    with banco_real.conectar(dbname) as con:
        tabelas = con.execute("SELECT table_schema, table_name FROM information_schema.tables "
                              "WHERE table_schema IN ('silver', 'gold') AND table_type = 'BASE TABLE' ORDER BY 1, 2"
                              ).fetchall()
        return {f"{e}.{t}": int(con.execute(f"SELECT COUNT(*) FROM {e}.{t}").fetchone()[0])  # type: ignore[index]
                for e, t in tabelas}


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
    assert os.environ["PGDATABASE"] != banco_real.BANCO  # o subprocesso usa o banco temporário do teste
    try:
        gold_real = banco_real.assinatura_gold()
    except psycopg.OperationalError:
        gold_real = None
    resultados = []
    for _ in range(2):
        execucao = subprocess.run([sys.executable, "-m", "src.pipeline", "--camadas", "silver", "gold", "--config",
                                   str(config)], cwd=ob.PROJECT_ROOT, capture_output=True, text=True, timeout=600,
                                  check=False)
        assert execucao.returncode == 0, execucao.stderr[-3000:]
        impressao = json.loads((tmp_path / "reports" / "gold_fingerprint.json").read_text(encoding="utf-8"))
        resultados.append((_contagens(os.environ["PGDATABASE"]), impressao["hash_global"],
                           impressao["hashes_por_tabela"]))

    (cont1, hash1, tabelas1), (cont2, hash2, tabelas2) = resultados
    assert cont1 == cont2 and len(cont1) == 16
    assert cont1["silver.obito_infantil"] == 1296 and cont1["gold.fato_saneamento_mortalidade"] == 144
    assert hash1 == hash2 and tabelas1 == tabelas2
    referencia = json.loads(ob.REFERENCIA.read_text(encoding="utf-8"))
    assert hash1 == referencia["hash_global"]  # e igual à referência versionada
    assert _git_status_bronze() == ""
    if gold_real is not None:
        assert banco_real.assinatura_gold() == gold_real  # o banco de `make run` não foi reconstruído
    log = (tmp_path / "logs" / "pipeline.log").read_text(encoding="utf-8")
    assert log.count("Camada gold: fim") == 2
