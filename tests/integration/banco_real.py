"""Conexão com o banco PostgreSQL de `make run` para os testes de integração, **sem importar `src`**.

O nome do banco é o de `PGDATABASE` no momento da coleta (antes de a fixture `_banco_temporario` trocá-lo pelo banco
temporário de cada teste) ou, sem a variável, o `dbname` da seção `database` do `config.yaml` (lido como texto). O
servidor, a porta, o usuário e a senha vêm de `PGHOST`, `PGPORT`, `PGUSER` e `PGPASSWORD` (o `make test-all` os lê do
`.env`), com os mesmos padrões do `config.yaml` (localhost, 5432, postgres).
"""

from __future__ import annotations

import os
import re
from pathlib import Path

import psycopg
import pytest

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]

_DBNAME_RE = re.compile(r"^database:\s*$(?:\n[ \t]+.*$)*?\n[ \t]+dbname:\s*([A-Za-z0-9_]+)", re.MULTILINE)


def _dbname_do_projeto() -> str:
    """`PGDATABASE` do ambiente ou `database.dbname` do arquivo de configuração da raiz."""
    if os.environ.get("PGDATABASE"):
        return os.environ["PGDATABASE"]
    achado = _DBNAME_RE.search((PROJECT_ROOT / "config.yaml").read_text(encoding="utf-8"))
    assert achado, "seção database sem dbname na configuração da raiz"
    return achado.group(1)


BANCO: str = _dbname_do_projeto()
"""Banco do projeto (o de `make run`), fixado na importação do módulo."""


def conectar(dbname: str = BANCO, *, autocommit: bool = True) -> psycopg.Connection:
    """Abre uma conexão (psycopg direto, sem `src`) com o servidor das variáveis `PG*`.

    Raises:
        psycopg.OperationalError: Servidor indisponível ou banco inexistente.
    """
    return psycopg.connect(host=os.environ.get("PGHOST") or "localhost", port=int(os.environ.get("PGPORT") or 5432),
                           user=os.environ.get("PGUSER") or "postgres", dbname=dbname, autocommit=autocommit,
                           connect_timeout=10)


def conectar_ou_pular(*, autocommit: bool = True) -> psycopg.Connection:
    """Conexão com o banco do projeto com a Gold construída; pula o teste com o motivo se não houver."""
    try:
        con = conectar(autocommit=autocommit)
    except psycopg.OperationalError as exc:
        pytest.skip(f"banco {BANCO} indisponível ({str(exc).strip().splitlines()[0]}): rode `make run` antes")
    if con.execute("SELECT to_regclass('gold.fato_saneamento_mortalidade')").fetchone() == (None,):
        con.close()
        pytest.skip(f"banco {BANCO} sem o esquema gold: rode `make run` antes de `pytest tests/integration`")
    return con


def assinatura_gold(dbname: str = BANCO) -> tuple[int, ...]:
    """OIDs das tabelas do esquema `gold` (mudam a cada reconstrução): prova de que o banco não foi reescrito."""
    with conectar(dbname) as con:
        return tuple(int(r[0]) for r in con.execute(
            "SELECT c.oid FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
            "WHERE n.nspname = 'gold' AND c.relkind = 'r' ORDER BY c.relname").fetchall())
