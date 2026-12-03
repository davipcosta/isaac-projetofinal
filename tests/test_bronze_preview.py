"""Testes de `src.bronze.preview` (volume e prévia dos arquivos brutos, usados no notebook da Bronze)."""

from __future__ import annotations

import pytest

from src.bronze.manifest import ManifestEntry, load_manifest, manifest_path
from src.bronze.preview import ZIP_COLUMNS, manifest_frame, preview_file
from src.config import load_config
from src.utils.files import sha256_file
from tests.conftest import SINISA_MEMBER


def test_manifest_frame_e_volumes(config_file) -> None:  # type: ignore[no-untyped-def]
    config = load_config(config_file)
    bronze = config.paths.bronze
    entries = load_manifest(manifest_path(bronze))
    before = {e.path: sha256_file(bronze / e.path) for e in entries.values()}

    frame = manifest_frame(bronze)
    previews = {e.path: preview_file(bronze, e, expected_member=SINISA_MEMBER if e.format == "zip" else None)
                for e in entries.values()}

    assert list(frame["path"]) == [e.path for e in entries.values()] and len(frame) == 11
    sidra = previews["rc_obitos/rc_obitos_2021.json"]
    assert (sidra.rows, sidra.columns) == (2, 3)  # cabeçalho excluído
    assert list(sidra.head.columns) == ["Nível Territorial (Código)", "Município (Código)", "Valor"]
    loc = previews["ibge_municipios/ibge_municipios.json"]
    assert (loc.rows, loc.columns) == (1, 2)
    zipped = previews["sinisa2023/sinisa2023.zip"]
    assert (zipped.rows, zipped.columns) == (2, len(ZIP_COLUMNS))
    assert zipped.head.iloc[0]["membro"] == SINISA_MEMBER and "presente" in zipped.note
    assert {e.path: sha256_file(bronze / e.path) for e in entries.values()} == before  # nada alterado


def test_manifesto_ausente_da_tabela_vazia(tmp_path) -> None:  # type: ignore[no-untyped-def]
    assert manifest_frame(tmp_path).empty


def test_formato_desconhecido(tmp_path) -> None:  # type: ignore[no-untyped-def]
    entry = ManifestEntry("x", "x.csv", "x/x.csv", "https://x.invalid", "2026-01-01T00:00:00Z", "0" * 64, 1, "csv")

    with pytest.raises(ValueError, match="csv"):
        preview_file(tmp_path, entry)
