"""Preparação do banco (`python -m src.utils.db`, alvo `make db`) e sessões de `src.utils.db` (change `migracao-postgresql`).

Cenários da spec `openspec/changes/migracao-postgresql/specs/banco-de-dados/spec.md`: "Banco criado uma vez" e
"Servidor inacessível"; mais o `--limpar` de `make clean` e a sessão somente leitura.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from src.utils import db as db_module
from src.utils.db import DatabaseError, connect, database_exists, scalar, table_names
from tests.db_support import abrir, banco_do_teste


def test_banco_criado_uma_vez(config_file: Path, caplog: pytest.LogCaptureFixture) -> None:
    alvo = banco_do_teste()
    assert not database_exists(alvo)

    assert db_module.main(["--config", str(config_file)]) == 0
    assert database_exists(alvo)
    oid = _oid_do_banco(alvo.dbname)
    assert db_module.main(["--config", str(config_file)]) == 0

    assert _oid_do_banco(alvo.dbname) == oid  # não recriado
    mensagens = [r.getMessage() for r in caplog.records if r.getMessage().startswith("Conectado a")]
    assert "criado agora" in mensagens[0] and "já existia" in mensagens[1]
    assert len(mensagens) == 2 and all(alvo.label in m and "PostgreSQL" in m for m in mensagens)
    with connect(alvo, read_only=True) as con:
        assert scalar(con, "SELECT datcollate FROM pg_database WHERE datname = current_database()") == "C"
        assert scalar(con, "SELECT pg_encoding_to_char(encoding) FROM pg_database "
                           "WHERE datname = current_database()") == "UTF8"


def _oid_do_banco(nome: str) -> int:
    con = abrir(banco_do_teste())  # o próprio banco do teste (já existe aqui)
    try:
        return int(scalar(con, "SELECT oid FROM pg_database WHERE datname = %s", [nome]))
    finally:
        con.close()


def test_limpar_apaga_so_os_esquemas_do_projeto(config_file: Path) -> None:
    con = abrir()
    con.execute("CREATE SCHEMA silver; CREATE TABLE silver.t (x INTEGER); CREATE SCHEMA gold; "
                "CREATE SCHEMA outro; CREATE TABLE outro.t (x INTEGER)")
    con.close()

    assert db_module.main(["--config", str(config_file), "--limpar"]) == 0

    con = abrir()
    try:
        esquemas = {r[0] for r in con.execute("SELECT nspname FROM pg_namespace").fetchall()}
        assert {"silver", "gold"}.isdisjoint(esquemas) and "outro" in esquemas
        assert table_names(con, "outro") == ["t"]
    finally:
        con.close()
    assert database_exists(banco_do_teste())  # o banco fica


def test_servidor_inacessivel(config_file: Path, monkeypatch: pytest.MonkeyPatch,
                              caplog: pytest.LogCaptureFixture) -> None:
    with monkeypatch.context() as m:  # desfeito antes da limpeza do banco do teste (que precisa da senha real)
        m.setenv("PGPORT", "9")  # porta fechada em loopback
        m.setenv("PGPASSWORD", "segredo-que-nao-pode-aparecer")
        assert db_module.main(["--config", str(config_file)]) == 1

    erros = [r.getMessage() for r in caplog.records if r.levelname == "ERROR"]
    assert len(erros) == 1 and f"@localhost:9/{banco_do_teste().dbname}" in erros[0]
    assert "segredo-que-nao-pode-aparecer" not in caplog.text


def test_config_invalida(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    cfg = tmp_path / "config.yaml"
    cfg.write_text("paths: [isto, nao, e, um, objeto]\n", encoding="utf-8")
    assert db_module.main(["--config", str(cfg)]) == 1
    assert "ConfigError" in caplog.text


def test_sessao_somente_leitura_recusa_escrita() -> None:
    abrir().close()  # cria o banco do teste
    with connect(banco_do_teste(), read_only=True) as con:
        with pytest.raises(DatabaseError, match="read-only transaction"):
            con.execute("CREATE TABLE intrusa (x INTEGER)")
