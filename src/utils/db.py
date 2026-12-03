"""Acesso ao DuckDB usado pelas camadas Silver e Gold (e pelos notebooks).

Comandos e consultas que sempre consomem o resultado.

No DuckDB 2.x, um `execute()` cujo resultado não foi lido até o fim deixa a conexão ocupada (`ResourceInUseError`
na operação seguinte). Estas funções garantem que todo resultado é consumido.
"""

from __future__ import annotations

from typing import Any

import duckdb
import pandas as pd


def execute(con: duckdb.DuckDBPyConnection, sql: str, params: Any = None) -> None:
    """Executa um comando (DDL ou DML) e consome o resultado.

    Args:
        con: Conexão.
        sql: Comando(s) SQL.
        params: Parâmetros posicionais ou nomeados, se houver.
    """
    con.execute(sql, params) if params is not None else con.execute(sql)
    con.complete()


def fetch_all(con: duckdb.DuckDBPyConnection, sql: str, params: Any = None) -> list[tuple[Any, ...]]:
    """Executa uma consulta e devolve todas as linhas.

    Args:
        con: Conexão.
        sql: Consulta SQL.
        params: Parâmetros posicionais ou nomeados, se houver.

    Returns:
        As linhas como tuplas.
    """
    cursor = con.execute(sql, params) if params is not None else con.execute(sql)
    return cursor.fetchall()


def fetch_dicts(con: duckdb.DuckDBPyConnection, sql: str, params: Any = None) -> list[dict[str, Any]]:
    """Executa uma consulta e devolve as linhas como dicionários (coluna → valor).

    Args:
        con: Conexão.
        sql: Consulta SQL.
        params: Parâmetros posicionais ou nomeados, se houver.

    Returns:
        As linhas como dicionários.
    """
    cursor = con.execute(sql, params) if params is not None else con.execute(sql)
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor.fetchall()]


def scalar(con: duckdb.DuckDBPyConnection, sql: str, params: Any = None) -> Any:
    """Primeira coluna da primeira linha de uma consulta (o resultado é consumido inteiro).

    Args:
        con: Conexão.
        sql: Consulta SQL.
        params: Parâmetros, se houver.

    Returns:
        O valor, ou `None` se a consulta não devolver linhas.
    """
    rows = fetch_all(con, sql, params)
    return rows[0][0] if rows else None


def fetch_frame(con: duckdb.DuckDBPyConnection, sql: str, params: Any = None) -> pd.DataFrame:
    """Executa uma consulta e devolve um DataFrame (para exibição no notebook).

    Args:
        con: Conexão.
        sql: Consulta SQL.
        params: Parâmetros, se houver.

    Returns:
        O resultado como `pandas.DataFrame`.
    """
    cursor = con.execute(sql, params) if params is not None else con.execute(sql)
    return cursor.df()
