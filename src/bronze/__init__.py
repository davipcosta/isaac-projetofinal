"""Camada Bronze: arquivos brutos das fontes oficiais, byte a byte, + manifesto de proveniência.

Ponto de entrada da camada para o orquestrador (`src.pipeline`): `run(config, options)` planeja os arquivos a
partir de `config.sources`, coleta-os em paralelo para `paths.bronze` (pulando os já íntegros, salvo
`options.refresh`) e termina com erro que nomeia os arquivos que falharam, depois de gravar os demais.
"""

from __future__ import annotations

import logging
from pathlib import Path

from src.bronze.collect import CollectSettings, collect, raise_for_failures
from src.bronze.plan import plan_downloads
from src.config import Config
from src.utils.run_options import RunOptions

logger = logging.getLogger(__name__)


def run(config: Config, options: RunOptions) -> None:
    """Executa a camada Bronze.

    Args:
        config: Configuração validada do pipeline.
        options: Opções da execução (`refresh` força a recoleta de todos os arquivos).

    Raises:
        BronzeCollectionError: Se algum arquivo falhar em todas as tentativas (os demais ficam gravados e no
            manifesto).
    """
    tasks = plan_downloads(config)
    settings = CollectSettings.from_http(config.http)
    logger.info(
        "Bronze: %d arquivos planejados de %d fontes; workers=%d; refresh=%s; destino=%s",
        len(tasks), len(config.sources), settings.max_workers, options.refresh, _display_path(config),
    )
    report = collect(tasks, config.paths.bronze, settings, refresh=options.refresh)
    raise_for_failures(report)


def _display_path(config: Config) -> Path:
    """Diretório da Bronze relativo à raiz do projeto quando possível (logs sem caminhos absolutos da máquina)."""
    bronze = config.paths.bronze
    return bronze.relative_to(config.root) if bronze.is_relative_to(config.root) else bronze
