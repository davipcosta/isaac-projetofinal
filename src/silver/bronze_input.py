"""Entrada da Silver: localiza os arquivos da Bronze e confere a integridade de cada um antes de qualquer leitura.

A Silver lê **só** a Bronze local. Antes de abrir qualquer arquivo (e, portanto, antes de tocar no esquema
`silver`), cada arquivo do plano da Bronze precisa existir e ter o sha256 registrado no manifesto. Qualquer
divergência interrompe a camada com um erro que nomeia todos os arquivos com problema.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

from src.bronze.manifest import load_manifest, manifest_path
from src.bronze.plan import plan_downloads
from src.config import Config
from src.utils.files import sha256_file

logger = logging.getLogger(__name__)


class BronzeInputError(RuntimeError):
    """Arquivo da Bronze ausente, sem entrada no manifesto ou com sha256 diferente do manifesto."""


@dataclass(frozen=True)
class BronzeFile:
    """Arquivo da Bronze conferido.

    Attributes:
        source_id: Id da fonte.
        relative_path: Caminho relativo à Bronze (`<fonte>/<arquivo>`), usado nas mensagens.
        path: Caminho absoluto.
        year: Ano do arquivo, nas fontes anuais; `None` nas demais.
        expected_member: Membro esperado do zip (só para o SINISA).
    """

    source_id: str
    relative_path: str
    path: Path
    year: int | None
    expected_member: str | None


def verify_bronze(config: Config) -> list[BronzeFile]:
    """Confere todos os arquivos do plano da Bronze contra o manifesto.

    Args:
        config: Configuração validada.

    Returns:
        Os arquivos conferidos, na ordem do plano (fonte, arquivo).

    Raises:
        BronzeInputError: Se algum arquivo não existir, não tiver entrada no manifesto ou tiver sha256 diferente;
            a mensagem lista todos os arquivos com problema.
    """
    bronze_dir = config.paths.bronze
    manifest = load_manifest(manifest_path(bronze_dir))
    files: list[BronzeFile] = []
    problems: list[str] = []
    for task in plan_downloads(config):
        path = bronze_dir / task.source_id / task.filename
        problem = _problem(path, manifest.get(task.key).sha256 if task.key in manifest else None)
        if problem:
            problems.append(f"{task.relative_path} ({problem})")
            continue
        files.append(BronzeFile(task.source_id, task.relative_path, path, task.year, task.expected_member))
    if problems:
        raise BronzeInputError(
            "Bronze incompleta ou alterada; a Silver não foi alterada. Rode a camada bronze. Arquivos: "
            + "; ".join(problems)
        )
    logger.info("Silver: %d arquivos da Bronze conferidos com o manifesto (sha256)", len(files))
    return files


def _problem(path: Path, expected_sha256: str | None) -> str | None:
    """Descreve o problema do arquivo (ou `None` se ele existe e confere com o manifesto)."""
    if not path.is_file():
        return "arquivo não encontrado"
    if expected_sha256 is None:
        return "sem entrada no manifesto"
    try:
        actual = sha256_file(path)
    except OSError as exc:
        return f"erro de leitura: {exc.strerror or exc}"
    if actual != expected_sha256:
        return f"sha256 {actual[:12]}… difere do manifesto {expected_sha256[:12]}…"
    return None


def files_of(files: list[BronzeFile], source_id: str) -> list[BronzeFile]:
    """Arquivos conferidos de uma fonte, na ordem do plano.

    Args:
        files: Arquivos devolvidos por `verify_bronze`.
        source_id: Id da fonte.

    Returns:
        Os arquivos da fonte (um por ano nas fontes anuais).

    Raises:
        BronzeInputError: Se a fonte não tiver nenhum arquivo.
    """
    selected = [item for item in files if item.source_id == source_id]
    if not selected:
        raise BronzeInputError(f"Nenhum arquivo da fonte '{source_id}' no plano da Bronze")
    return selected
