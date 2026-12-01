"""Configuração única do logging do pipeline (console + arquivo).

Formato: `data/hora | NÍVEL | módulo | mensagem`. Os módulos usam `logging.getLogger(__name__)`; só o
orquestrador chama `setup_logging`. Chamar de novo substitui os handlers instalados antes (útil em testes e
em reexecuções no mesmo processo), sem duplicar linhas.
"""

from __future__ import annotations

import logging
import sys
from pathlib import Path

LOG_FORMAT: str = "%(asctime)s | %(levelname)s | %(name)s | %(message)s"
DATE_FORMAT: str = "%Y-%m-%d %H:%M:%S"

_HANDLER_MARK: str = "_pipeline_handler"


def setup_logging(level: str, log_file: Path | None = None) -> None:
    """Configura o logger raiz com saída no console (stderr) e, opcionalmente, em arquivo.

    Args:
        level: Nível mínimo registrado (por exemplo, `"INFO"`).
        log_file: Arquivo de log (modo append, UTF-8). O diretório é criado se faltar. `None` registra só
            no console (usado quando a configuração ainda não pôde ser lida).
    """
    root = logging.getLogger()
    _remove_pipeline_handlers(root)
    root.setLevel(level)
    formatter = logging.Formatter(LOG_FORMAT, datefmt=DATE_FORMAT)

    console = logging.StreamHandler(sys.stderr)
    _install(root, console, formatter)

    if log_file is not None:
        log_file.parent.mkdir(parents=True, exist_ok=True)
        _install(root, logging.FileHandler(log_file, encoding="utf-8"), formatter)


def _install(root: logging.Logger, handler: logging.Handler, formatter: logging.Formatter) -> None:
    """Marca o handler como do pipeline, aplica o formato e o adiciona ao logger raiz."""
    setattr(handler, _HANDLER_MARK, True)
    handler.setFormatter(formatter)
    root.addHandler(handler)


def _remove_pipeline_handlers(root: logging.Logger) -> None:
    """Remove e fecha os handlers instalados por chamadas anteriores de `setup_logging`."""
    for handler in list(root.handlers):
        if getattr(handler, _HANDLER_MARK, False):
            root.removeHandler(handler)
            handler.close()
