"""Opções de execução repassadas pelo orquestrador a cada camada."""

from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class RunOptions:
    """Opções de linha de comando que as camadas podem consultar.

    Attributes:
        refresh: Força a recoleta dos arquivos brutos mesmo que já existam (usado só pela Bronze).
    """

    refresh: bool = False
