"""Testes dos pontos de entrada das camadas e de `RunOptions`."""

from __future__ import annotations

import dataclasses
import importlib
import logging
from pathlib import Path

import pytest

from src.config import load_config
from src.utils.run_options import RunOptions


# A Silver ganhou etapas na change limpeza-silver (testada em tests/test_silver_*.py); só a Gold segue vazia.
@pytest.mark.parametrize("camada", ["gold"])
def test_camada_importa_e_registra_que_nao_tem_etapas(
    camada: str, config_file: Path, caplog: pytest.LogCaptureFixture
) -> None:
    module = importlib.import_module(f"src.{camada}")

    with caplog.at_level(logging.INFO):
        result = module.run(load_config(config_file), RunOptions(refresh=False))

    assert result is None
    assert any(r.name == f"src.{camada}" and "ainda não tem etapas" in r.getMessage() for r in caplog.records)


def test_camada_bronze_com_tudo_coletado_so_pula(config_file: Path, caplog: pytest.LogCaptureFixture) -> None:
    """Com a Bronze já íntegra (fixture `config_file`), `run` não baixa nada e registra o resumo."""
    module = importlib.import_module("src.bronze")

    with caplog.at_level(logging.INFO):
        result = module.run(load_config(config_file), RunOptions(refresh=False))

    assert result is None
    assert any("0 baixados, 10 pulados, 0 falhos" in r.getMessage() for r in caplog.records)


def test_run_options_padrao_e_congelado() -> None:
    options = RunOptions()

    assert options.refresh is False
    with pytest.raises(dataclasses.FrozenInstanceError):
        options.refresh = True  # type: ignore[misc]
