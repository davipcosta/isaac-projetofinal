"""Acesso ao PostgreSQL usado pelas camadas Silver e Gold, pela impressão digital, pelo dashboard e pelos notebooks.

- `connect`: conexão psycopg 3 a partir da seção `database` do `config.yaml` (a senha vem de `PGPASSWORD` ou do
  `~/.pgpass`, lidos pela libpq); `read_only=True` abre uma sessão em que toda transação é somente leitura.
- `ensure_database`: cria o banco do projeto, se faltar, com codificação UTF-8 e collation `C` (ordem de texto byte a
  byte, a mesma em qualquer máquina, para que `ORDER BY`/`ROW_NUMBER()` sobre texto sejam determinísticos).
- `drop_project_schemas`: apaga os esquemas `silver` e `gold` (usado por `make reproduce` e `make clean`);
- `register_frame`/`unregister_frame`: expõem um DataFrame como tabela temporária (`CREATE TEMP TABLE` + `COPY`), para
  as cargas fazerem `INSERT … SELECT … FROM <nome>`.
- `execute`, `fetch_all`, `fetch_dicts`, `scalar`, `fetch_frame`: comandos e consultas; parâmetros no estilo do psycopg
  (`%(nome)s` com dicionário, `%s` com sequência). Sem parâmetros, um texto pode ter vários comandos (o DDL).

Linha de comando (`make db`): `python -m src.utils.db [--limpar]` confere a conexão, cria o banco se faltar e mostra a
versão do servidor; com `--limpar`, apaga os esquemas do projeto.

As conexões não usam autocommit: a primeira instrução abre a transação, que o chamador confirma (`commit`) ou desfaz
(`rollback`) — o DDL do PostgreSQL é transacional, então um erro no meio da carga devolve o esquema anterior intacto.
"""

from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pandas as pd
import psycopg
from psycopg import sql

from src.config import ConfigError, DatabaseConfig, load_config
from src.utils.logging_setup import setup_logging

# Sob `python -m src.utils.db`, `__name__` é "__main__"; `__spec__.name` mantém o nome do módulo no log.
logger = logging.getLogger(__spec__.name if __spec__ is not None else __name__)

Connection = psycopg.Connection
"""Tipo da conexão usada em todo o projeto."""

DatabaseError = psycopg.Error
"""Classe base dos erros do banco (restrição violada, conexão recusada, objeto inexistente…)."""

APPLICATION_NAME: str = "saneamento-mortalidade-para"
"""Nome da aplicação visto em `pg_stat_activity`."""

PROJECT_SCHEMAS: tuple[str, ...] = ("gold", "silver")
"""Esquemas do projeto, na ordem em que são apagados (a Gold depende da Silver só pelos dados, não por FK)."""

COLLATION: str = "C"
"""Collation e ctype do banco criado por `ensure_database` (ordem de texto byte a byte)."""

_TIPOS_INFERIDOS: dict[str, str] = {
    "boolean": "BOOLEAN",
    "integer": "BIGINT",
    "floating": "DOUBLE PRECISION",
    "mixed-integer-float": "DOUBLE PRECISION",
    "decimal": "NUMERIC",
}
"""`pandas.api.types.infer_dtype` → tipo da coluna temporária (o resto vira `TEXT`)."""

_NUMERIC_OID: int = psycopg.postgres.types["numeric"].oid
"""OID do tipo `numeric` (= `DECIMAL`) no catálogo, usado por `fetch_frame`."""

_INT32_MIN: int = -(2**31)
_INT32_MAX: int = 2**31 - 1


def connect(db: DatabaseConfig, *, read_only: bool = False, dbname: str | None = None,
            autocommit: bool = False) -> Connection:
    """Abre uma conexão com o PostgreSQL.

    Args:
        db: Seção `database` da configuração.
        read_only: Se verdadeiro, toda transação da sessão é somente leitura (`default_transaction_read_only`) e a
            espera por bloqueios (`lock_timeout`) é limitada a `db.connect_timeout` segundos: um leitor (dashboard,
            notebook) não fica preso atrás de uma carga em andamento, recebe um erro e pode orientar o usuário.
        dbname: Banco a usar no lugar de `db.dbname` (ex.: o de manutenção, para `CREATE DATABASE`).
        autocommit: Se verdadeiro, cada comando é confirmado sozinho (exigido por `CREATE/DROP DATABASE`).

    Returns:
        A conexão (codificação do cliente UTF-8).

    Raises:
        DatabaseError: Se o servidor não aceitar a conexão (host, porta, usuário, senha ou banco errados).
    """
    options = f"-c default_transaction_read_only=on -c lock_timeout={db.connect_timeout * 1000}" if read_only else ""
    return psycopg.connect(
        host=db.host, port=db.port, dbname=dbname or db.dbname, user=db.user, connect_timeout=db.connect_timeout,
        application_name=APPLICATION_NAME, client_encoding="UTF8", options=options, autocommit=autocommit,
    )


def database_exists(db: DatabaseConfig) -> bool:
    """Diz se o banco `db.dbname` existe (consulta feita pelo banco de manutenção)."""
    with connect(db, dbname=db.maintenance_dbname, autocommit=True) as con:
        return scalar(con, "SELECT 1 FROM pg_database WHERE datname = %s", [db.dbname]) is not None


def ensure_database(db: DatabaseConfig) -> bool:
    """Cria o banco do projeto se ele ainda não existir.

    Args:
        db: Seção `database` da configuração.

    Returns:
        `True` se o banco foi criado agora, `False` se já existia.

    Raises:
        DatabaseError: Sem conexão com o banco de manutenção ou sem permissão `CREATEDB`.
    """
    if database_exists(db):
        return False
    with connect(db, dbname=db.maintenance_dbname, autocommit=True) as con:
        execute(con, sql.SQL(
            "CREATE DATABASE {} TEMPLATE template0 ENCODING 'UTF8' LC_COLLATE {} LC_CTYPE {}"
        ).format(sql.Identifier(db.dbname), sql.Literal(COLLATION), sql.Literal(COLLATION)))
    logger.info("Banco %s criado (UTF-8, collation %s)", db.label, COLLATION)
    return True


def drop_database(db: DatabaseConfig) -> None:
    """Apaga o banco `db.dbname`, se existir (usado pelos testes para descartar bancos temporários)."""
    with connect(db, dbname=db.maintenance_dbname, autocommit=True) as con:
        execute(con, sql.SQL("DROP DATABASE IF EXISTS {} WITH (FORCE)").format(sql.Identifier(db.dbname)))


def drop_project_schemas(db: DatabaseConfig) -> bool:
    """Apaga os esquemas `silver` e `gold` do banco do projeto (o banco em si é mantido).

    Returns:
        `True` se o banco existia (e os esquemas, se havia, foram apagados); `False` se o banco não existe.
    """
    if not database_exists(db):
        return False
    with connect(db) as con:
        for schema in PROJECT_SCHEMAS:
            execute(con, sql.SQL("DROP SCHEMA IF EXISTS {} CASCADE").format(sql.Identifier(schema)))
    logger.info("Esquemas %s removidos de %s", " e ".join(PROJECT_SCHEMAS), db.label)
    return True


def table_names(con: Connection, schema: str) -> list[str]:
    """Tabelas (não visões) de um esquema, em ordem alfabética (de `information_schema.tables`)."""
    rows = fetch_all(con, """
        SELECT table_name FROM information_schema.tables
        WHERE table_schema = %s AND table_type = 'BASE TABLE' ORDER BY table_name
    """, [schema])
    return [str(row[0]) for row in rows]


def execute(con: Connection, query: Any, params: Any = None) -> None:
    """Executa um comando (DDL ou DML).

    Args:
        con: Conexão.
        query: Comando(s) SQL (texto ou `psycopg.sql.Composed`); sem parâmetros pode ter vários comandos.
        params: Parâmetros (`%(nome)s` com dicionário, `%s` com sequência), se houver.
    """
    con.execute(query, params)


def fetch_all(con: Connection, query: Any, params: Any = None) -> list[tuple[Any, ...]]:
    """Executa uma consulta e devolve todas as linhas.

    Args:
        con: Conexão.
        query: Consulta SQL.
        params: Parâmetros, se houver.

    Returns:
        As linhas como tuplas.
    """
    return con.execute(query, params).fetchall()


def fetch_dicts(con: Connection, query: Any, params: Any = None) -> list[dict[str, Any]]:
    """Executa uma consulta e devolve as linhas como dicionários (coluna → valor).

    Args:
        con: Conexão.
        query: Consulta SQL.
        params: Parâmetros, se houver.

    Returns:
        As linhas como dicionários.
    """
    cursor = con.execute(query, params)
    names = [column.name for column in cursor.description or ()]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def scalar(con: Connection, query: Any, params: Any = None) -> Any:
    """Primeira coluna da primeira linha de uma consulta.

    Args:
        con: Conexão.
        query: Consulta SQL.
        params: Parâmetros, se houver.

    Returns:
        O valor, ou `None` se a consulta não devolver linhas.
    """
    rows = fetch_all(con, query, params)
    return rows[0][0] if rows else None


def fetch_frame(con: Connection, query: Any, params: Any = None) -> pd.DataFrame:
    """Executa uma consulta e devolve um DataFrame (para exibição no notebook e para o dashboard).

    Colunas `NUMERIC`/`DECIMAL` viram `float64` (NULL → `NaN`), para exibição e gráficos; quem precisa do valor
    exato (a impressão digital, as validações) usa `fetch_all`, que mantém `decimal.Decimal`.

    Args:
        con: Conexão.
        query: Consulta SQL.
        params: Parâmetros, se houver.

    Returns:
        O resultado como `pandas.DataFrame`, com as colunas na ordem da consulta.
    """
    cursor = con.execute(query, params)
    description = cursor.description or ()
    frame = pd.DataFrame.from_records(cursor.fetchall(), columns=[column.name for column in description])
    for position, column in enumerate(description):
        if column.type_code == _NUMERIC_OID:
            frame.isetitem(position, pd.to_numeric(frame.iloc[:, position], errors="raise").astype("float64"))
    return frame


def register_frame(con: Connection, name: str, frame: pd.DataFrame) -> None:
    """Cria a tabela temporária `name` com as colunas e linhas de `frame`.

    O tipo de cada coluna é inferido do conteúdo (`BOOLEAN`, `BIGINT`, `DOUBLE PRECISION`, `NUMERIC` ou `TEXT`);
    `None`, `NaN` e `pd.NA` viram NULL. A tabela vive só na sessão; `unregister_frame` a apaga.

    Args:
        con: Conexão (com transação aberta).
        name: Nome da tabela temporária.
        frame: Dados.
    """
    columns = [str(column) for column in frame.columns]
    definitions = sql.SQL(", ").join(
        sql.SQL("{} {}").format(sql.Identifier(column), sql.SQL(_column_type(frame[column]))) for column in columns
    )
    execute(con, sql.SQL("CREATE TEMP TABLE {} ({})").format(sql.Identifier(name), definitions))
    copy_sql = sql.SQL("COPY {} ({}) FROM STDIN").format(
        sql.Identifier(name), sql.SQL(", ").join(sql.Identifier(column) for column in columns))
    with con.cursor().copy(copy_sql) as copy:
        for row in frame.itertuples(index=False, name=None):
            copy.write_row([_python_value(value) for value in row])


def unregister_frame(con: Connection, name: str) -> None:
    """Apaga a tabela temporária criada por `register_frame`."""
    execute(con, sql.SQL("DROP TABLE IF EXISTS pg_temp.{}").format(sql.Identifier(name)))


def _column_type(series: pd.Series) -> str:
    """Tipo SQL da coluna temporária, inferido dos valores não nulos.

    Inteiros que cabem em 32 bits viram `INTEGER` (como as contagens da Silver), para que `SUM` devolva `BIGINT` e
    não `NUMERIC`.
    """
    kind = pd.api.types.infer_dtype(series, skipna=True)
    if kind == "integer":
        values = series.dropna()
        if values.empty or (int(values.min()) >= _INT32_MIN and int(values.max()) <= _INT32_MAX):
            return "INTEGER"
    return _TIPOS_INFERIDOS.get(kind, "TEXT")


def _python_value(value: Any) -> Any:
    """Converte um valor do pandas/NumPy no tipo Python equivalente (ausente → `None`)."""
    if value is None or value is pd.NA:
        return None
    if isinstance(value, float) and value != value:  # NaN
        return None
    if hasattr(value, "item") and not isinstance(value, str | bytes):
        converted = value.item()
        return None if isinstance(converted, float) and converted != converted else converted
    return value



def main(argv: Sequence[str] | None = None) -> int:
    """`python -m src.utils.db [--limpar] [--config CAMINHO]`: prepara (ou limpa) o banco do projeto.

    Sem opções: confere a conexão com o servidor, cria o banco da seção `database` se ele ainda não existir e mostra a
    versão do PostgreSQL. Com `--limpar`: apaga os esquemas `silver` e `gold` (usado por `make clean`).

    Returns:
        0 em caso de sucesso; 1 se a configuração for inválida ou o servidor recusar a conexão.
    """
    parser = argparse.ArgumentParser(prog="python -m src.utils.db",
                                     description="Prepara o banco PostgreSQL do projeto (ou apaga seus esquemas).")
    parser.add_argument("--limpar", action="store_true", help="apaga os esquemas silver e gold do banco do projeto")
    parser.add_argument("--config", type=Path, default=Path(__file__).resolve().parents[2] / "config.yaml",
                        help="caminho do config.yaml (padrão: o da raiz do projeto)")
    args = parser.parse_args(argv)
    setup_logging("INFO")
    try:
        db = load_config(args.config).database
    except ConfigError as exc:
        logger.error("%s: %s", type(exc).__name__, exc)
        return 1
    try:
        if args.limpar:
            drop_project_schemas(db)
            return 0
        created = ensure_database(db)
        with connect(db, read_only=True) as con:
            version = scalar(con, "SHOW server_version")
        logger.info("Conectado a %s (PostgreSQL %s); banco %s", db.label, version, "criado agora" if created else "já existia")
        return 0
    except DatabaseError as exc:
        logger.error("Falha no banco %s (confira o servidor e as variáveis PG* do .env): %s", db.label, exc)
        return 1


if __name__ == "__main__":
    sys.exit(main())
