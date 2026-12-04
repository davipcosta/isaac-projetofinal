"""Checagens estruturais mínimas dos arquivos brutos, feitas na chegada (antes de gravar).

As checagens só leem os bytes; nunca os alteram, nunca executam nada e nunca extraem o zip:

- `sidra_json`: lista JSON cujo primeiro item (cabeçalho do SIDRA) tem a chave `V` e com ao menos uma linha
  de dados depois dele;
- `json`: lista JSON não vazia (API de Localidades);
- `geojson`: objeto JSON com `type` igual a `FeatureCollection` e lista `features` não vazia (API de Malhas);
- `zip`: arquivo zip válido que contém o membro esperado, comparando nomes após normalização Unicode NFC.

Um conteúdo reprovado levanta `StructureError` (subclasse de `ContentCheckError`), que o download trata como
falha transitória sujeita a retry.
"""

from __future__ import annotations

import io
import json
import unicodedata
import zipfile
from collections.abc import Callable
from typing import Any

from src.bronze.plan import DownloadTask
from src.utils.http import ContentCheckError

_ZIP_UTF8_FLAG: int = 0x800


class StructureError(ContentCheckError):
    """Arquivo sem a estrutura mínima esperada para o seu formato."""


def nfc(text: str) -> str:
    """Normaliza um texto para a forma Unicode NFC."""
    return unicodedata.normalize("NFC", text)


def check_sidra_json(content: bytes) -> None:
    """Exige lista JSON com cabeçalho do SIDRA (chave `V`) e ao menos uma linha de dados.

    Raises:
        StructureError: Se o conteúdo não for JSON, não for lista, não tiver cabeçalho ou não tiver dados.
    """
    rows = _load_json(content)
    if not isinstance(rows, list) or not rows:
        raise StructureError("esperava uma lista JSON não vazia do SIDRA")
    if not isinstance(rows[0], dict) or "V" not in rows[0]:
        raise StructureError("o primeiro item não é o cabeçalho do SIDRA (sem a chave 'V')")
    if len(rows) < 2:
        raise StructureError("a resposta do SIDRA tem só o cabeçalho, sem linhas de dados")


def check_json(content: bytes) -> None:
    """Exige uma lista JSON não vazia.

    Raises:
        StructureError: Se o conteúdo não for JSON ou não for uma lista não vazia.
    """
    if not isinstance(rows := _load_json(content), list) or not rows:
        raise StructureError("esperava uma lista JSON não vazia")


def check_geojson(content: bytes) -> None:
    """Exige um GeoJSON `FeatureCollection` com uma lista `features` não vazia.

    Só a estrutura de topo é conferida; tipos de geometria, coordenadas e códigos são validados na Silver.

    Raises:
        StructureError: Se o conteúdo não for JSON, não for uma `FeatureCollection` ou não tiver features.
    """
    document = _load_json(content)
    if not isinstance(document, dict) or document.get("type") != "FeatureCollection":
        raise StructureError("esperava um objeto GeoJSON com type = 'FeatureCollection'")
    features = document.get("features")
    if not isinstance(features, list) or not features:
        raise StructureError("a FeatureCollection não tem uma lista 'features' não vazia")


def check_zip(content: bytes, expected_member: str) -> None:
    """Exige um zip válido contendo `expected_member` (comparação em NFC), sem extrair nada.

    Raises:
        StructureError: Se não for zip ou se o membro esperado não estiver nele (a mensagem nomeia o membro).
    """
    buffer = io.BytesIO(content)
    if not zipfile.is_zipfile(buffer):
        raise StructureError("o conteúdo não é um arquivo zip válido")
    try:
        with zipfile.ZipFile(buffer) as archive:
            names = member_names(archive)
    except (zipfile.BadZipFile, OSError) as exc:
        raise StructureError(f"zip ilegível: {exc}") from exc
    if nfc(expected_member) not in names:
        raise StructureError(f"o zip não contém o membro esperado '{expected_member}'")


def member_names(archive: zipfile.ZipFile) -> dict[str, zipfile.ZipInfo]:
    """Mapeia o nome (decodificado e em NFC) de cada membro do zip para o seu `ZipInfo`.

    Nomes sem a marca UTF-8 do zip são lidos pelo `zipfile` como CP437; se os bytes originais forem UTF-8
    válido, o nome é redecodificado como UTF-8 (caso comum de zips gerados no Windows).

    Args:
        archive: Zip aberto para leitura.

    Returns:
        Dicionário nome NFC → `ZipInfo`.
    """
    return {nfc(_decoded_name(info)): info for info in archive.infolist()}


def _decoded_name(info: zipfile.ZipInfo) -> str:
    """Nome do membro; sem a marca UTF-8, tenta reinterpretar o CP437 do `zipfile` como UTF-8."""
    if info.flag_bits & _ZIP_UTF8_FLAG:
        return info.filename
    try:
        return info.filename.encode("cp437").decode("utf-8")
    except (UnicodeEncodeError, UnicodeDecodeError):
        return info.filename  # não era UTF-8: mantém a leitura CP437


def validate(task: DownloadTask, content: bytes) -> None:
    """Aplica a checagem do formato da tarefa e identifica fonte e arquivo em caso de erro.

    Args:
        task: Tarefa de download (define o formato e o membro esperado).
        content: Bytes recebidos.

    Raises:
        StructureError: Com mensagem `fonte '<id>', arquivo '<nome>': <motivo>`.
    """
    try:
        _checker(task)(content)
    except StructureError as exc:
        raise StructureError(f"fonte '{task.source_id}', arquivo '{task.filename}': {exc}") from exc


def _checker(task: DownloadTask) -> Callable[[bytes], None]:
    """Escolhe a checagem pelo formato da tarefa."""
    if task.format == "sidra_json":
        return check_sidra_json
    if task.format == "json":
        return check_json
    if task.format == "geojson":
        return check_geojson
    if task.format == "zip" and task.expected_member:
        member = task.expected_member
        return lambda content: check_zip(content, member)
    raise StructureError(f"formato sem checagem estrutural: {task.format!r}")


def _load_json(content: bytes) -> Any:
    """Decodifica JSON (UTF-8, com ou sem BOM) ou levanta `StructureError` (inclusive se aninhado demais)."""
    try:
        return json.loads(content.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise StructureError(f"conteúdo não é JSON válido ({exc.__class__.__name__}: {exc})") from exc
    except RecursionError as exc:
        raise StructureError("conteúdo não é JSON válido (aninhamento profundo demais para decodificar)") from exc
