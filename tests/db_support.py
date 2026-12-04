"""Banco PostgreSQL dos testes: um banco temporário por teste, criado sob demanda e apagado ao fim do teste.

A fixture autouse `_banco_temporario` (em `conftest.py`) põe em `PGDATABASE` um nome único
(`saneamento_teste_<pid>_<n>`), que `load_config` aplica sobre a seção `database` de qualquer configuração montada no
teste — então o pipeline, o dashboard e os auxiliares abaixo usam o banco do teste, nunca o do projeto. O servidor, a
porta, o usuário e a senha vêm das variáveis `PGHOST`, `PGPORT`, `PGUSER` e `PGPASSWORD` (o `make test` as lê do
`.env`); sem elas, valem os padrões do `config.yaml` (localhost:5432, usuário postgres).
"""

from __future__ import annotations

import contextlib
import dataclasses
import itertools
import os
from collections.abc import Iterator
from typing import Any

import psycopg
from psycopg import sql

from src.config import DATABASE_ENV, DatabaseConfig
from src.utils.db import Connection, connect, ensure_database, fetch_all

PREFIXO: str = "saneamento_teste"
"""Prefixo dos bancos temporários dos testes (nunca o nome do banco do projeto)."""

PADRAO: dict[str, object] = {
    "host": "localhost", "port": 5432, "dbname": PREFIXO, "user": "postgres", "connect_timeout": 5,
    "maintenance_dbname": "postgres",
}
"""Seção `database` das configurações de teste (as variáveis `PG*` do ambiente têm precedência)."""

ConstraintError = psycopg.errors.IntegrityError
"""Violação de PK, FK, UNIQUE, CHECK ou NOT NULL."""


def banco_do_teste(sufixo: str | None = None) -> DatabaseConfig:
    """Configuração do banco temporário do teste corrente (ou de um banco irmão `<nome>_<sufixo>`).

    Bancos irmãos servem a testes que comparam dois bancos; todos os que começam pelo nome do banco do teste são
    apagados no fim do teste.
    """
    valores = dict(PADRAO)
    for campo, variavel in DATABASE_ENV.items():
        if os.environ.get(variavel):
            valores[campo] = os.environ[variavel]
    nome = str(valores["dbname"]) + (f"_{sufixo}" if sufixo else "")
    return DatabaseConfig(host=str(valores["host"]), port=int(valores["port"]), dbname=nome, user=str(valores["user"]),
                          connect_timeout=int(valores["connect_timeout"]),
                          maintenance_dbname=str(valores["maintenance_dbname"]))


def abrir(db: DatabaseConfig | None = None, *, read_only: bool = False, autocommit: bool = True) -> Connection:
    """Abre uma conexão com o banco dado (padrão: o do teste), criando-o se faltar.

    Por padrão em autocommit (cada comando confirmado sozinho), para que um erro esperado num `pytest.raises` não
    deixe a transação abortada para os comandos seguintes do teste.
    """
    db = db or banco_do_teste()
    if not read_only:
        ensure_database(db)
    return connect(db, read_only=read_only, autocommit=autocommit)


# --- Catálogo -------------------------------------------------------------------------------------------------------
# Subconsultas sobre o catálogo do PostgreSQL com colunas de nomes estáveis, para os testes de esquema conferirem
# tabelas, colunas, restrições e índices. `catalogo(sql)` troca os marcadores {tabelas}, {colunas}, {restricoes},
# {indices} e {esquemas} pelas subconsultas. Os tipos das colunas saem no vocabulário canônico da impressão digital
# (`VARCHAR`, `DECIMAL(p,s)`, `INTEGER`, `SMALLINT`, `BOOLEAN`), o mesmo usado nos testes; `declared_type` mantém o
# comprimento do texto (`VARCHAR(7)`), que o PostgreSQL guarda no catálogo.

_TABELAS = """(SELECT n.nspname AS schema_name, c.relname AS table_name, obj_description(c.oid, 'pg_class') AS comment
    FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace WHERE c.relkind = 'r') AS tabelas"""

_COLUNAS = """(SELECT n.nspname AS schema_name, c.relname AS table_name, a.attname AS column_name,
           a.attnum AS column_index,
           CASE WHEN format_type(a.atttypid, a.atttypmod) LIKE 'character varying%' OR a.atttypid = 'text'::regtype
                THEN 'VARCHAR'
                WHEN format_type(a.atttypid, a.atttypmod) LIKE 'numeric(%'
                THEN 'DECIMAL' || substr(format_type(a.atttypid, a.atttypmod), 8)
                ELSE upper(format_type(a.atttypid, a.atttypmod)) END AS data_type,
           CASE WHEN format_type(a.atttypid, a.atttypmod) LIKE 'character varying%'
                THEN 'VARCHAR' || substr(format_type(a.atttypid, a.atttypmod), 18)
                WHEN format_type(a.atttypid, a.atttypmod) LIKE 'numeric(%'
                THEN 'DECIMAL' || substr(format_type(a.atttypid, a.atttypmod), 8)
                ELSE upper(format_type(a.atttypid, a.atttypmod)) END AS declared_type,
           NOT a.attnotnull AS is_nullable, col_description(c.oid, a.attnum) AS comment
    FROM pg_attribute AS a JOIN pg_class AS c ON c.oid = a.attrelid JOIN pg_namespace AS n ON n.oid = c.relnamespace
    WHERE c.relkind = 'r' AND a.attnum > 0 AND NOT a.attisdropped) AS colunas"""

_RESTRICOES = """(SELECT n.nspname AS schema_name, c.relname AS table_name, k.conname AS constraint_name,
           CASE k.contype WHEN 'p' THEN 'PRIMARY KEY' WHEN 'f' THEN 'FOREIGN KEY' WHEN 'u' THEN 'UNIQUE'
                          WHEN 'c' THEN 'CHECK' WHEN 'n' THEN 'NOT NULL' ELSE k.contype::text END AS constraint_type,
           ARRAY(SELECT a.attname::text FROM unnest(k.conkey) WITH ORDINALITY AS u(attnum, ord)
                 JOIN pg_attribute AS a ON a.attrelid = k.conrelid AND a.attnum = u.attnum ORDER BY u.ord)
               AS constraint_column_names,
           r.relname AS referenced_table,
           ARRAY(SELECT a.attname::text FROM unnest(k.confkey) WITH ORDINALITY AS u(attnum, ord)
                 JOIN pg_attribute AS a ON a.attrelid = k.confrelid AND a.attnum = u.attnum ORDER BY u.ord)
               AS referenced_column_names,
           pg_get_constraintdef(k.oid) AS constraint_text
    FROM pg_constraint AS k JOIN pg_class AS c ON c.oid = k.conrelid JOIN pg_namespace AS n ON n.oid = c.relnamespace
    LEFT JOIN pg_class AS r ON r.oid = k.confrelid) AS restricoes"""

_INDICES = """(SELECT n.nspname AS schema_name, t.relname AS table_name, i.relname AS index_name,
           '[' || array_to_string(ARRAY(SELECT pg_get_indexdef(x.indexrelid, g, true)
                                        FROM generate_series(1, x.indnkeyatts) AS g), ', ') || ']' AS expressions,
           x.indisunique AS is_unique, pg_get_indexdef(x.indexrelid) AS sql
    FROM pg_index AS x JOIN pg_class AS i ON i.oid = x.indexrelid JOIN pg_class AS t ON t.oid = x.indrelid
    JOIN pg_namespace AS n ON n.oid = t.relnamespace
    WHERE NOT EXISTS (SELECT 1 FROM pg_constraint AS k WHERE k.conindid = x.indexrelid)) AS indices"""

_ESQUEMAS = "(SELECT nspname AS schema_name FROM pg_namespace) AS esquemas"

_MARCADORES: dict[str, str] = {
    "{tabelas}": _TABELAS, "{colunas}": _COLUNAS, "{restricoes}": _RESTRICOES, "{indices}": _INDICES,
    "{esquemas}": _ESQUEMAS,
}


def catalogo(sql: str) -> str:
    """Troca os marcadores de catálogo (`{tabelas}`, `{colunas}`, `{restricoes}`, `{indices}`, `{esquemas}`) de `sql`.

    `{indices}` lista só os índices criados por `CREATE INDEX` (sem os que o banco cria para PK e `UNIQUE`).
    """
    for marcador, subconsulta in _MARCADORES.items():
        sql = sql.replace(marcador, subconsulta)
    return sql


# --- Bancos compartilhados, cópias e estado ---------------------------------------------------------------------

_COMPARTILHADOS = itertools.count(1)


def banco_compartilhado() -> DatabaseConfig:
    """Banco para fixtures de módulo (ex.: o ambiente do dashboard), com nome próprio fixado no config do ambiente.

    Não começa pelo nome do banco de nenhum teste, então sobrevive à limpeza por teste; `pytest_sessionfinish`
    (conftest) apaga todos os `saneamento_teste_<pid>_env*` no fim da sessão.
    """
    return dataclasses.replace(banco_do_teste(), dbname=f"{PREFIXO}_{os.getpid()}_env{next(_COMPARTILHADOS)}")


@contextlib.contextmanager
def usando_banco(dbname: str) -> Iterator[None]:
    """Põe `dbname` em `PGDATABASE` durante o bloco e restaura o valor anterior (o do teste, posto pelo conftest).

    Para fixtures de módulo e subprocessos (kernel de notebook, pipeline) que leem o banco do ambiente.
    """
    anterior = os.environ.get("PGDATABASE")
    os.environ["PGDATABASE"] = dbname
    try:
        yield
    finally:
        if anterior is None:
            os.environ.pop("PGDATABASE", None)
        else:
            os.environ["PGDATABASE"] = anterior


def copia_do_banco(origem: DatabaseConfig, sufixo: str) -> DatabaseConfig:
    """Cria `<banco do teste>_<sufixo>` como cópia de `origem` (`CREATE DATABASE … TEMPLATE`; `origem` sem conexões)."""
    destino = banco_do_teste(sufixo)
    with connect(destino, dbname=destino.maintenance_dbname, autocommit=True) as con:
        con.execute(sql.SQL("CREATE DATABASE {} TEMPLATE {}").format(sql.Identifier(destino.dbname),
                                                                    sql.Identifier(origem.dbname)))
    return destino


def estado_do_banco(db: DatabaseConfig) -> list[tuple[Any, ...]]:
    """Tabelas dos esquemas do projeto com OID (muda se a tabela for recriada) e md5 do conteúdo ordenado.

    Serve para provar que uma leitura não alterou nada (o equivalente ao sha256 do arquivo no banco embutido).
    """
    with connect(db, read_only=True) as con:
        tabelas = fetch_all(con, "SELECT n.nspname, c.relname, c.oid::BIGINT FROM pg_class c "
                                 "JOIN pg_namespace n ON n.oid = c.relnamespace WHERE c.relkind = 'r' "
                                 "AND n.nspname NOT IN ('pg_catalog', 'information_schema') "
                                 "AND n.nspname NOT LIKE 'pg_toast%%' AND n.nspname NOT LIKE 'pg_temp%%' ORDER BY 1, 2")
        return [(esquema, tabela, oid, fetch_all(con, sql.SQL(
            "SELECT md5(COALESCE(string_agg(t::text, '|' ORDER BY t::text), '')), COUNT(*) FROM {}.{} AS t"
        ).format(sql.Identifier(esquema), sql.Identifier(tabela)))[0]) for esquema, tabela, oid in tabelas]
