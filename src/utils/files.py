"""Hash sha256 e escrita atômica de arquivos.

A escrita atômica grava primeiro em `<destino>.part`, no mesmo diretório do destino, força os dados para o
disco e só então troca o arquivo de lugar com `os.replace` (atômico no mesmo sistema de arquivos). Assim o
caminho final nunca contém um arquivo pela metade; em qualquer erro o `.part` é removido.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
from pathlib import Path
from typing import Any

logger = logging.getLogger(__name__)

PART_SUFFIX: str = ".part"
"""Sufixo do arquivo temporário usado pela escrita atômica."""

_HASH_CHUNK_BYTES: int = 1024 * 1024


class IntegrityError(OSError):
    """O arquivo gravado em disco não tem o sha256 esperado."""


def sha256_bytes(data: bytes) -> str:
    """Calcula o sha256 de um conteúdo em memória.

    Args:
        data: Conteúdo.

    Returns:
        O hash em hexadecimal minúsculo (64 caracteres).
    """
    return hashlib.sha256(data).hexdigest()


def sha256_file(path: Path) -> str:
    """Calcula o sha256 de um arquivo, lendo-o em blocos.

    Args:
        path: Arquivo a ler.

    Returns:
        O hash em hexadecimal minúsculo (64 caracteres).

    Raises:
        OSError: Se o arquivo não puder ser lido.
    """
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(_HASH_CHUNK_BYTES), b""):
            digest.update(chunk)
    return digest.hexdigest()


def display_path(path: Path, root: Path) -> Path:
    """Caminho relativo a `root` quando `path` está dentro dele (para logs sem caminhos absolutos da máquina).

    Args:
        path: Caminho a exibir.
        root: Raiz do projeto.

    Returns:
        `path` relativo a `root`, ou `path` inalterado se estiver fora dele.
    """
    return path.relative_to(root) if path.is_relative_to(root) else path


def part_path(path: Path) -> Path:
    """Devolve o caminho do arquivo temporário (`<nome>.part`) usado para gravar `path`."""
    return path.with_name(path.name + PART_SUFFIX)


def atomic_write_bytes(path: Path, data: bytes) -> str:
    """Grava `data` em `path` de forma atômica e confere o sha256 do que ficou em disco.

    Args:
        path: Caminho final. O diretório pai é criado se faltar.
        data: Bytes a gravar, sem nenhuma alteração.

    Returns:
        O sha256 dos bytes gravados (igual ao de `data`).

    Raises:
        IntegrityError: Se o sha256 lido do `.part` não for o de `data` (o destino não é tocado).
        OSError: Em erro de escrita; o `.part` é removido e o destino fica como estava.
    """
    expected = sha256_bytes(data)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = part_path(path)
    try:
        with temporary.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        written = sha256_file(temporary)
        if written != expected:
            raise IntegrityError(f"sha256 de {temporary} ({written}) difere do conteúdo recebido ({expected})")
        os.replace(temporary, path)
    except BaseException:
        _remove_quietly(temporary)
        raise
    return expected


def atomic_write_json(path: Path, payload: Any) -> None:
    """Grava um objeto como JSON UTF-8 (indentado, chaves na ordem dada) de forma atômica.

    Args:
        path: Caminho final.
        payload: Objeto serializável em JSON.
    """
    text = json.dumps(payload, ensure_ascii=False, indent=2) + "\n"
    atomic_write_bytes(path, text.encode("utf-8"))


def _remove_quietly(path: Path) -> None:
    """Remove `path` se existir, registrando (sem propagar) um erro de remoção."""
    try:
        path.unlink(missing_ok=True)
    except OSError as exc:
        logger.warning("Não foi possível remover o arquivo temporário %s: %s", path.name, exc)
