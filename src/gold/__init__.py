"""Camada Gold: tabelas analíticas no schema gold do DuckDB.

Ponto de entrada da camada para o orquestrador (`src.pipeline`). Nesta fase ainda não há etapas; elas são
acrescentadas pela change `agregacao-gold`.
"""

from __future__ import annotations

import logging

from src.config import Config
from src.utils.run_options import RunOptions

logger = logging.getLogger(__name__)


def run(config: Config, options: RunOptions) -> None:
    """Executa a camada Gold.

    Args:
        config: Configuração validada do pipeline.
        options: Opções da execução (por exemplo, `refresh`).
    """
    logger.info("Camada gold ainda não tem etapas (serão acrescentadas pela change agregacao-gold)")
