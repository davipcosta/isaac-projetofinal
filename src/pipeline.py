"""Orquestrador do pipeline: `python -m src.pipeline [--camadas ...] [--config ...] [--refresh]`.

Carrega e valida a configuração, configura o logging e executa as camadas pedidas sempre na ordem canônica
Bronze → Silver → Gold. Cada camada é um módulo `src.<camada>` com `run(config, options) -> None`. Uma
exceção em qualquer camada interrompe as seguintes e o processo termina com código de saída 1; argumentos
inválidos terminam com o código 2 do `argparse`.
"""

from __future__ import annotations

import argparse
import importlib
import logging
import sys
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from src.config import Config, ConfigError, load_config
from src.utils.logging_setup import setup_logging
from src.utils.run_options import RunOptions

# Sob `python -m src.pipeline`, `__name__` é "__main__"; `__spec__.name` mantém "src.pipeline" no log.
logger = logging.getLogger(__spec__.name if __spec__ is not None else __name__)

LAYERS: tuple[str, ...] = ("bronze", "silver", "gold")
"""Ordem canônica de execução das camadas."""

DEFAULT_CONFIG: Path = Path(__file__).resolve().parent.parent / "config.yaml"
"""`config.yaml` da raiz do projeto, usado quando `--config` não é informado."""

EXIT_OK: int = 0
EXIT_FAILURE: int = 1

LayerRunner = Callable[[Config, RunOptions], None]


def build_parser() -> argparse.ArgumentParser:
    """Cria o parser de argumentos da linha de comando.

    Returns:
        Parser com `--camadas`, `--config` e `--refresh`.
    """
    parser = argparse.ArgumentParser(
        prog="python -m src.pipeline",
        description="Executa o pipeline Bronze → Silver → Gold (saneamento × mortalidade pós-neonatal, Pará).",
    )
    parser.add_argument(
        "--camadas",
        nargs="+",
        choices=LAYERS,
        default=list(LAYERS),
        metavar="CAMADA",
        help=f"camadas a executar, entre {', '.join(LAYERS)} (padrão: todas; sempre na ordem canônica)",
    )
    parser.add_argument(
        "--config",
        type=Path,
        default=DEFAULT_CONFIG,
        help="caminho do config.yaml (padrão: o da raiz do projeto)",
    )
    parser.add_argument(
        "--refresh",
        action="store_true",
        help="força a recoleta dos arquivos brutos na camada Bronze",
    )
    return parser


def canonical_order(requested: Sequence[str]) -> list[str]:
    """Ordena as camadas pedidas segundo a ordem canônica, sem repetições.

    Args:
        requested: Nomes de camadas informados pelo usuário (qualquer ordem, possivelmente repetidos).

    Returns:
        As camadas pedidas, na ordem de `LAYERS`.
    """
    wanted = set(requested)
    return [layer for layer in LAYERS if layer in wanted]


def resolve_layer(name: str) -> LayerRunner:
    """Devolve a função `run` do módulo da camada.

    Args:
        name: Nome da camada (um item de `LAYERS`).

    Returns:
        A função `run(config, options)` de `src.<name>`.
    """
    module = importlib.import_module(f"src.{name}")
    return module.run


def run_layers(config: Config, layers: Sequence[str], options: RunOptions) -> bool:
    """Executa as camadas em sequência, registrando início, fim e tempo de cada uma.

    Args:
        config: Configuração validada.
        layers: Camadas a executar, já na ordem canônica.
        options: Opções repassadas a cada camada.

    Returns:
        `True` se todas terminaram sem erro; `False` na primeira falha (as seguintes não são executadas).
    """
    for index, layer in enumerate(layers):
        logger.info("Camada %s: início", layer)
        start = time.perf_counter()
        try:
            resolve_layer(layer)(config, options)
        except Exception:
            elapsed = time.perf_counter() - start
            logger.exception("Camada %s: falhou após %.3f s", layer, elapsed)
            skipped = layers[index + 1 :]
            if skipped:
                logger.error("Pipeline interrompido; camadas não executadas: %s", ", ".join(skipped))
            return False
        logger.info("Camada %s: fim em %.3f s", layer, time.perf_counter() - start)
    return True


def main(argv: Sequence[str] | None = None) -> int:
    """Ponto de entrada da linha de comando.

    Args:
        argv: Argumentos (sem o nome do programa); `None` usa `sys.argv[1:]`.

    Returns:
        Código de saída: 0 em sucesso, 1 em configuração inválida ou falha de camada.

    Raises:
        SystemExit: Com código 2, quando os argumentos são inválidos (por exemplo, camada inexistente).
    """
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        setup_logging("INFO")
        logger.error("Configuração inválida; nenhuma camada foi executada: %s", exc)
        return EXIT_FAILURE

    setup_logging(config.logging.level, config.log_file)
    layers = canonical_order(args.camadas)
    options = RunOptions(refresh=args.refresh)
    logger.info("Pipeline iniciado: camadas=%s, refresh=%s, config=%s", layers, options.refresh, args.config)

    start = time.perf_counter()
    ok = run_layers(config, layers, options)
    elapsed = time.perf_counter() - start
    if not ok:
        logger.error("Pipeline terminou com erro em %.3f s", elapsed)
        return EXIT_FAILURE
    logger.info("Pipeline concluído em %.3f s", elapsed)
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
