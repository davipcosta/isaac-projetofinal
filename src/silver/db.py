"""Compatibilidade: os utilitários de acesso ao DuckDB foram movidos para `src.utils.db` (Silver e Gold).

Mantido só para quem ainda importa `src.silver.db`; código novo deve importar de `src.utils.db`.
"""

from __future__ import annotations

from src.utils.db import execute, fetch_all, fetch_dicts, fetch_frame, scalar

__all__ = ["execute", "fetch_all", "fetch_dicts", "fetch_frame", "scalar"]
