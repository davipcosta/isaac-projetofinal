"""Manifesto da Bronze (`<paths.bronze>/manifest.json`): proveniência de cada arquivo bruto.

O manifesto é uma lista JSON, ordenada por (`source_id`, `filename`), com uma entrada por arquivo presente e
válido na Bronze: fonte, caminho relativo, URL, data/hora UTC da coleta, sha256, tamanho em bytes e formato.
Só a thread principal o grava, de forma atômica, ao fim da camada. Um manifesto ilegível é tratado como vazio
(os arquivos sem entrada são recoletados), com aviso no log. Uma chave (`source_id`, `filename`) repetida torna o
manifesto ambíguo para aquele arquivo: todas as entradas dessa chave são descartadas (nenhuma é confiável) e o
arquivo é recoletado.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Mapping
from dataclasses import asdict, dataclass, fields
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.utils.files import atomic_write_json

logger = logging.getLogger(__name__)

MANIFEST_FILENAME: str = "manifest.json"
"""Nome do manifesto, gravado na raiz de `paths.bronze`."""

ManifestKey = tuple[str, str]


@dataclass(frozen=True)
class ManifestEntry:
    """Proveniência de um arquivo bruto.

    Attributes:
        source_id: Id da fonte.
        filename: Nome do arquivo.
        path: Caminho relativo a `paths.bronze`, com `/`.
        url: URL de onde os bytes vieram.
        collected_at_utc: Data/hora UTC do fim da coleta, ISO 8601 (`2026-12-01T17:03:12Z`).
        sha256: Hash dos bytes gravados.
        size_bytes: Tamanho em bytes.
        format: Formato declarado da fonte.
    """

    source_id: str
    filename: str
    path: str
    url: str
    collected_at_utc: str
    sha256: str
    size_bytes: int
    format: str

    @property
    def key(self) -> ManifestKey:
        """Chave lógica: (`source_id`, `filename`)."""
        return (self.source_id, self.filename)


def manifest_path(bronze_dir: Path) -> Path:
    """Caminho do manifesto dentro do diretório da Bronze."""
    return bronze_dir / MANIFEST_FILENAME


def utc_timestamp(moment: datetime | None = None) -> str:
    """Formata um instante em UTC como ISO 8601 com `Z`, em segundos (padrão: agora)."""
    value = (moment or datetime.now(UTC)).astimezone(UTC)
    return value.strftime("%Y-%m-%dT%H:%M:%SZ")


def load_manifest(path: Path) -> dict[ManifestKey, ManifestEntry]:
    """Lê o manifesto, se existir.

    Args:
        path: Caminho do `manifest.json`.

    Returns:
        Entradas por chave (`source_id`, `filename`). Vazio se o arquivo não existir ou estiver ilegível;
        entradas malformadas são ignoradas com aviso no log; uma chave repetida descarta **todas** as entradas
        dessa chave (manifesto ambíguo), também com aviso, para que o arquivo seja recoletado.
    """
    if not path.is_file():
        return {}
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        logger.warning("Manifesto %s ilegível (%s); tratado como vazio", path.name, exc)
        return {}
    if not isinstance(raw, list):
        logger.warning("Manifesto %s não é uma lista; tratado como vazio", path.name)
        return {}
    entries: dict[ManifestKey, ManifestEntry] = {}
    repeated: set[ManifestKey] = set()
    for item in raw:
        entry = _parse_entry(item)
        if entry is None:
            logger.warning("Entrada malformada ignorada no manifesto: %r", item)
        elif entry.key in entries or entry.key in repeated:
            repeated.add(entry.key)
        else:
            entries[entry.key] = entry
    for key in sorted(repeated):
        logger.warning("Chave repetida no manifesto (%s/%s): entradas descartadas, o arquivo será recoletado", *key)
        entries.pop(key, None)
    return entries


def write_manifest(path: Path, entries: Iterable[ManifestEntry]) -> list[ManifestEntry]:
    """Grava o manifesto de forma atômica, ordenado por (`source_id`, `filename`).

    Args:
        path: Caminho do `manifest.json`.
        entries: Entradas (chaves únicas).

    Returns:
        As entradas na ordem gravada.

    Raises:
        ValueError: Se houver chave repetida.
    """
    ordered = sorted(entries, key=lambda entry: entry.key)
    keys = [entry.key for entry in ordered]
    if len(keys) != len(set(keys)):
        raise ValueError(f"Manifesto com entradas repetidas: {keys}")
    atomic_write_json(path, [asdict(entry) for entry in ordered])
    return ordered


_FIELD_TYPES: dict[str, type] = {
    field.name: (int if field.name == "size_bytes" else str) for field in fields(ManifestEntry)
}


def _parse_entry(item: Any) -> ManifestEntry | None:
    """Converte um item do JSON em `ManifestEntry`, ou `None` se faltar campo ou o tipo estiver errado."""
    if not isinstance(item, Mapping):
        return None
    values: dict[str, Any] = {}
    for name, expected in _FIELD_TYPES.items():
        value = item.get(name)
        if isinstance(value, bool) or not isinstance(value, expected):
            return None
        values[name] = value
    return ManifestEntry(**values)
