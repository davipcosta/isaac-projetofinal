"""Executor dos notebooks de camada: `python -m src.utils.notebooks [--config ...]` (alvo `make notebooks`).

Lê a lista ordenada `notebooks.camadas` e o `notebooks.timeout` do `config.yaml` e executa cada notebook com
`nbclient`, com o diretório de trabalho na raiz do projeto, gravando-o (de forma atômica) com as saídas. Para no
primeiro notebook que falhar, sem regravá-lo, e termina com código 1 nomeando-o.

Kernel: o notebook roda num kernel IPython lançado pelo **mesmo interpretador** que executa este módulo (o
Python do `.venv` quando chamado por `make notebooks`). Para isso o gerenciador de kernelspecs é criado sem
diretórios de busca (`kernel_dirs=[]`), o que deixa disponível só o kernel nativo do `ipykernel` instalado no
ambiente atual; nenhum kernelspec global da máquina (por exemplo, em `~/.local/share/jupyter`) é usado e nada
precisa ser registrado.
"""

from __future__ import annotations

import argparse
import logging
import sys
import time
from collections.abc import Sequence
from pathlib import Path

import nbformat
from jupyter_client.kernelspec import NATIVE_KERNEL_NAME, KernelSpecManager
from jupyter_client.manager import KernelManager
from nbclient import NotebookClient
from nbclient.exceptions import CellExecutionError, CellTimeoutError, DeadKernelError

from src.config import Config, ConfigError, load_config
from src.utils.files import atomic_write_bytes
from src.utils.logging_setup import setup_logging

logger = logging.getLogger(__spec__.name if __spec__ is not None else __name__)

DEFAULT_CONFIG: Path = Path(__file__).resolve().parent.parent.parent / "config.yaml"
"""`config.yaml` da raiz do projeto."""

EXIT_OK: int = 0
EXIT_FAILURE: int = 1


class NotebookExecutionError(RuntimeError):
    """Um notebook de camada falhou (célula com erro, timeout, kernel morto ou arquivo ilegível).

    Attributes:
        notebook: Caminho do notebook que falhou.
    """

    def __init__(self, notebook: Path, reason: str) -> None:
        self.notebook = notebook
        super().__init__(f"Notebook {notebook} falhou: {reason}")


def project_kernel_manager() -> KernelManager:
    """Cria o gerenciador de um kernel IPython que usa o interpretador atual (`sys.executable`).

    Returns:
        `KernelManager` do kernel nativo, sem consultar kernelspecs instalados na máquina.
    """
    specs = KernelSpecManager(kernel_dirs=[], ensure_native_kernel=True)
    return KernelManager(kernel_name=NATIVE_KERNEL_NAME, kernel_spec_manager=specs)


def execute_notebook(path: Path, *, timeout: int, cwd: Path) -> None:
    """Executa um notebook e o grava com as saídas.

    Args:
        path: Notebook a executar.
        timeout: Tempo máximo por célula, em segundos.
        cwd: Diretório de trabalho do kernel (raiz do projeto, para que `import src` funcione).

    Raises:
        NotebookExecutionError: Se o notebook não puder ser lido ou se alguma célula falhar; nesse caso o
            arquivo não é regravado.
    """
    try:
        notebook = nbformat.read(path, as_version=4)
    except (OSError, ValueError) as exc:
        raise NotebookExecutionError(path, f"não foi possível ler o notebook ({exc})") from exc
    client = NotebookClient(
        notebook,
        km=project_kernel_manager(),
        timeout=timeout,
        resources={"metadata": {"path": str(cwd)}},
    )
    try:
        client.execute()
    except (CellExecutionError, CellTimeoutError, DeadKernelError) as exc:
        raise NotebookExecutionError(path, _first_line(exc)) from exc
    atomic_write_bytes(path, nbformat.writes(notebook).encode("utf-8"))


def execute_all(config: Config, notebooks: Sequence[Path] | None = None) -> None:
    """Executa os notebooks em ordem, parando no primeiro erro.

    Args:
        config: Configuração validada (lista, timeout e raiz do projeto).
        notebooks: Notebooks a executar; padrão: `config.notebooks.camadas`.

    Raises:
        NotebookExecutionError: No primeiro notebook que falhar (os seguintes não são executados).
    """
    paths = list(notebooks if notebooks is not None else config.notebooks.camadas)
    if not paths:
        logger.warning("Nenhum notebook configurado em 'notebooks.camadas'")
    for index, path in enumerate(paths):
        if not path.is_file():
            raise NotebookExecutionError(path, "arquivo não encontrado")
        logger.info("Notebook %s: início", path.name)
        start = time.perf_counter()
        try:
            execute_notebook(path, timeout=config.notebooks.timeout, cwd=config.root)
        except NotebookExecutionError:
            skipped = [p.name for p in paths[index + 1 :]]
            if skipped:
                logger.error("Notebooks não executados: %s", ", ".join(skipped))
            raise
        logger.info("Notebook %s: fim em %.3f s (salvo com as saídas)", path.name, time.perf_counter() - start)


def _first_line(exc: BaseException) -> str:
    """Resumo do erro: o tipo e a última linha não vazia da mensagem (a do erro, no traceback da célula)."""
    lines = [line.strip() for line in str(exc).splitlines() if line.strip()]
    return f"{type(exc).__name__}: {lines[-1] if lines else 'sem mensagem'}"


def main(argv: Sequence[str] | None = None) -> int:
    """Ponto de entrada da linha de comando.

    Args:
        argv: Argumentos (sem o nome do programa); `None` usa `sys.argv[1:]`.

    Returns:
        0 se todos os notebooks executaram; 1 em configuração inválida ou notebook com erro.
    """
    parser = argparse.ArgumentParser(
        prog="python -m src.utils.notebooks",
        description="Executa os notebooks de camada (notebooks.camadas do config.yaml) e os salva com as saídas.",
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="caminho do config.yaml")
    args = parser.parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        setup_logging("INFO")
        logger.error("Configuração inválida; nenhum notebook foi executado: %s", exc)
        return EXIT_FAILURE
    setup_logging(config.logging.level, config.log_file)
    try:
        execute_all(config)
    except NotebookExecutionError as exc:
        logger.error("%s", exc)
        return EXIT_FAILURE
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
