"""Testes de `src.utils.logging_setup`: formato, arquivo e ausência de duplicação."""

from __future__ import annotations

import logging
import re
from pathlib import Path

import pytest

from src.utils.logging_setup import setup_logging

LINE_RE = re.compile(r"^\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2} \| (INFO|WARNING|ERROR|DEBUG) \| [\w.]+ \| .+$")


def test_arquivo_recebe_linhas_no_formato(tmp_path: Path) -> None:
    log_file = tmp_path / "logs" / "pipeline.log"
    setup_logging("INFO", log_file)

    logging.getLogger("src.teste").info("mensagem de teste")
    logging.getLogger("src.teste").warning("aviso de teste")

    lines = log_file.read_text(encoding="utf-8").splitlines()
    assert len(lines) == 2
    assert all(LINE_RE.match(line) for line in lines)
    assert lines[0].endswith("| INFO | src.teste | mensagem de teste")
    assert lines[1].endswith("| WARNING | src.teste | aviso de teste")


def test_nivel_filtra_mensagens(tmp_path: Path) -> None:
    log_file = tmp_path / "pipeline.log"
    setup_logging("WARNING", log_file)

    logging.getLogger("src.teste").info("não deve aparecer")
    logging.getLogger("src.teste").error("deve aparecer")

    content = log_file.read_text(encoding="utf-8")
    assert "não deve aparecer" not in content
    assert "deve aparecer" in content


def test_reconfigurar_nao_duplica_linhas(tmp_path: Path) -> None:
    log_file = tmp_path / "pipeline.log"
    setup_logging("INFO", log_file)
    setup_logging("INFO", log_file)

    logging.getLogger("src.teste").info("uma vez")

    assert log_file.read_text(encoding="utf-8").count("uma vez") == 1


def test_console_em_stderr(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    setup_logging("INFO")

    logging.getLogger("src.teste").info("no console")

    captured = capsys.readouterr()
    assert "| INFO | src.teste | no console" in captured.err
    assert captured.out == ""
