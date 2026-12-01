"""Camada Silver: tabelas limpas em 3FN no schema silver do DuckDB.

Ponto de entrada da camada para o orquestrador (`src.pipeline`). Nesta fase ainda não há etapas; elas são
acrescentadas pela change `limpeza-silver`.
"""

from __future__ import annotations

import logging

from src.config import Config
from src.utils.run_options import RunOptions

logger = logging.getLogger(__name__)


def run(config: Config, options: RunOptions) -> None:
    """Executa a camada Silver.

    Args:
        config: Configuração validada do pipeline.
        options: Opções da execução (por exemplo, `refresh`).
    """
    logger.info("Camada silver ainda não tem etapas (serão acrescentadas pela change limpeza-silver)")
