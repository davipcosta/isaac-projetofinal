"""Testes dos pontos de entrada das camadas e de `RunOptions`."""

from __future__ import annotations

import dataclasses
import importlib
import logging
from pathlib import Path

import pytest

from src.config import load_config
from src.utils.run_options import RunOptions


# Silver (change limpeza-silver) e Gold (change agregacao-gold) ganharam etapas; a Gold sem a Silver falha com
# mensagem clara.
def test_camada_gold_sem_silver_falha_com_mensagem_clara(config_file: Path) -> None:
    module = importlib.import_module("src.gold")

    with pytest.raises(module.GoldInputError, match="execute a camada silver antes da gold"):
        module.run(load_config(config_file), RunOptions(refresh=False))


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
