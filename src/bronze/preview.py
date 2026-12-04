"""Leitura somente para exibição dos arquivos da Bronze (usada pelo notebook `01_bronze.ipynb`).

Nada aqui altera os arquivos nem interpreta valores (tipos, símbolos do SIDRA, textos do SINISA): isso é da
Silver. As funções só medem o volume de cada arquivo bruto e montam uma prévia das primeiras linhas:

- `sidra_json`: linhas de dados (sem o cabeçalho) × campos do cabeçalho; a prévia usa os rótulos do cabeçalho;
- `json` (Localidades): municípios × campos depois de achatar os objetos aninhados;
- `geojson` (Malhas): features × propriedades; a prévia mostra as propriedades, o tipo de geometria e o número de
  vértices de cada feature, **sem** as coordenadas;
- `zip`: membros (arquivos) do zip × (membro, bytes descompactados, bytes compactados), sem extrair nada.
"""

from __future__ import annotations

import json
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pandas as pd

from src.bronze.checks import member_names, nfc
from src.bronze.manifest import ManifestEntry, load_manifest, manifest_path

ZIP_COLUMNS: tuple[str, ...] = ("membro", "bytes_descompactados", "bytes_compactados")

GEOJSON_EXTRA_COLUMNS: tuple[str, ...] = ("tipo_geometria", "vertices")
"""Colunas de conferência acrescentadas à prévia do GeoJSON (não contam como propriedades; coordenadas omitidas)."""


@dataclass(frozen=True)
class RawPreview:
    """Volume e prévia de um arquivo bruto.

    Attributes:
        path: Caminho relativo à Bronze.
        format: Formato do arquivo.
        rows: Linhas de dados (SIDRA: sem o cabeçalho; zip: membros que são arquivos).
        columns: Colunas (SIDRA: campos do cabeçalho; Localidades: campos achatados; GeoJSON: propriedades das
            features; zip: `ZIP_COLUMNS`).
        head: Primeiras linhas, para exibição.
        note: Observação (por exemplo, se o membro esperado do zip está presente).
    """

    path: str
    format: str
    rows: int
    columns: int
    head: pd.DataFrame
    note: str = ""


def manifest_frame(bronze_dir: Path) -> pd.DataFrame:
    """Manifesto da Bronze como tabela (uma linha por arquivo, na ordem do manifesto).

    Args:
        bronze_dir: Diretório da Bronze.

    Returns:
        DataFrame com as colunas do manifesto (vazio se não houver manifesto).
    """
    entries = list(load_manifest(manifest_path(bronze_dir)).values())
    columns = list(ManifestEntry.__dataclass_fields__)
    return pd.DataFrame([vars(entry) for entry in entries], columns=columns)


def preview_file(
    bronze_dir: Path, entry: ManifestEntry, *, expected_member: str | None = None, n_rows: int = 5
) -> RawPreview:
    """Mede o volume e monta a prévia de um arquivo do manifesto.

    Args:
        bronze_dir: Diretório da Bronze.
        entry: Entrada do manifesto do arquivo.
        expected_member: Membro esperado (só para zip), destacado na observação.
        n_rows: Linhas na prévia.

    Returns:
        Volume e prévia do arquivo.

    Raises:
        ValueError: Se o formato não for conhecido.
    """
    path = bronze_dir / entry.path
    if entry.format == "sidra_json":
        rows, columns, head = _sidra(path, n_rows)
        return RawPreview(entry.path, entry.format, rows, columns, head, "linha 0 do JSON = cabeçalho (excluída)")
    if entry.format == "json":
        rows, columns, head = _localidades(path, n_rows)
        return RawPreview(entry.path, entry.format, rows, columns, head, "objetos aninhados achatados")
    if entry.format == "geojson":
        rows, columns, head = _geojson(path, n_rows)
        return RawPreview(entry.path, entry.format, rows, columns, head,
                          "features × propriedades; coordenadas omitidas (só tipo de geometria e nº de vértices)")
    if entry.format == "zip":
        return _zip(path, entry, expected_member, n_rows)
    raise ValueError(f"Formato sem prévia: {entry.format!r}")


def _load_json(path: Path) -> Any:
    """Lê um JSON UTF-8 (com ou sem BOM)."""
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _sidra(path: Path, n_rows: int) -> tuple[int, int, pd.DataFrame]:
    """Volume (dados × campos) e prévia com os rótulos do cabeçalho do SIDRA."""
    header, *data = _load_json(path)
    head = pd.DataFrame(data[:n_rows], columns=list(header)).rename(columns=header)
    return len(data), len(header), head


def _localidades(path: Path, n_rows: int) -> tuple[int, int, pd.DataFrame]:
    """Volume (municípios × campos achatados) e prévia da API de Localidades."""
    frame = pd.json_normalize(_load_json(path))
    return frame.shape[0], frame.shape[1], frame.head(n_rows)


def _geojson(path: Path, n_rows: int) -> tuple[int, int, pd.DataFrame]:
    """Volume (features × propriedades) e prévia de uma FeatureCollection, sem imprimir coordenadas."""
    features = _load_json(path).get("features", [])
    properties = pd.json_normalize([feature.get("properties") or {} for feature in features])
    head = properties.head(n_rows).copy()
    geometries = [feature.get("geometry") or {} for feature in features[:n_rows]]
    head[GEOJSON_EXTRA_COLUMNS[0]] = [geometry.get("type") for geometry in geometries]
    head[GEOJSON_EXTRA_COLUMNS[1]] = [_count_positions(geometry.get("coordinates")) for geometry in geometries]
    return len(features), properties.shape[1], head


def _count_positions(coordinates: Any) -> int:
    """Número de posições (vértices) de uma estrutura de coordenadas GeoJSON aninhada."""
    if not isinstance(coordinates, list) or not coordinates:
        return 0
    if all(isinstance(value, int | float) for value in coordinates):
        return 1
    return sum(_count_positions(item) for item in coordinates)


def _zip(path: Path, entry: ManifestEntry, expected_member: str | None, n_rows: int) -> RawPreview:
    """Lista os membros do zip (sem extrair) e indica se o membro esperado está presente."""
    with zipfile.ZipFile(path) as archive:
        members = [
            (name, info.file_size, info.compress_size)
            for name, info in member_names(archive).items()
            if not info.is_dir()
        ]
    frame = pd.DataFrame(members, columns=list(ZIP_COLUMNS))
    note = ""
    if expected_member is not None:
        is_expected = frame["membro"] == nfc(expected_member)
        note = f"membro esperado {'presente' if is_expected.any() else 'AUSENTE'}: {expected_member}"
        frame = pd.concat([frame[is_expected], frame[~is_expected]])  # membro esperado primeiro na prévia
    head = frame.head(n_rows).reset_index(drop=True)
    return RawPreview(entry.path, entry.format, len(frame), len(ZIP_COLUMNS), head, note)
