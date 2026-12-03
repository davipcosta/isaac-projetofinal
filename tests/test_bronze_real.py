"""Validações da Bronze **real** coletada em `data/bronze/` (change `ingestao-bronze`), somente leitura.

Todos os testes são `@pytest.mark.integration` e são pulados, com motivo, se a Bronze ainda não foi coletada
(`make run`). Nada aqui grava em `data/bronze/`: o teste de reexecução copia a Bronze para `tmp_path`.
"""

from __future__ import annotations

import json
import re
import shutil
import unicodedata
import zipfile
from collections import Counter
from pathlib import Path
from typing import Any

import pytest

from src.bronze.checks import member_names, nfc, validate
from src.bronze.collect import CollectSettings, Outcome, collect
from src.bronze.manifest import MANIFEST_FILENAME
from src.bronze.plan import DownloadTask, plan_downloads
from src.config import Config, load_config
from src.utils.files import sha256_file
from tests.bronze_support import FakeResponse, FakeServer
from tests.conftest import PROJECT_ROOT

pytestmark = pytest.mark.integration

N_MUNICIPIOS = 144
YEARS = (2021, 2022, 2023)


@pytest.fixture(scope="module")
def real() -> Config:
    config = load_config(PROJECT_ROOT / "config.yaml")
    if not (config.paths.bronze / MANIFEST_FILENAME).is_file():
        pytest.skip(f"Bronze real não coletada em {config.paths.bronze} (rode `make run`)")
    return config


@pytest.fixture(scope="module")
def manifest(real: Config) -> list[dict[str, Any]]:
    data: list[dict[str, Any]] = json.loads((real.paths.bronze / MANIFEST_FILENAME).read_text(encoding="utf-8"))
    return data


def _sidra(real: Config, relative: str) -> tuple[dict[str, str], list[dict[str, str]]]:
    header, *rows = json.loads((real.paths.bronze / relative).read_text(encoding="utf-8-sig"))
    return header, rows


def _municipios(real: Config) -> set[str]:
    data = json.loads((real.paths.bronze / "ibge_municipios/ibge_municipios.json").read_text(encoding="utf-8"))
    return {str(item["id"]) for item in data}


# --- arquivos e manifesto ----------------------------------------------------------------------------------


def test_bronze_real__exatamente_os_11_arquivos_do_plano(real: Config) -> None:
    bronze = real.paths.bronze
    on_disk = sorted(p.relative_to(bronze).as_posix() for p in bronze.rglob("*") if p.is_file())

    assert len(plan_downloads(real)) == 11 and len(on_disk) == 12  # 11 arquivos + manifest.json

    assert on_disk == sorted([t.relative_path for t in plan_downloads(real)] + [MANIFEST_FILENAME])
    assert not [p for p in on_disk if p.endswith(".part")]


def test_bronze_real__manifesto_confere_com_os_arquivos(real: Config, manifest: list[dict[str, Any]]) -> None:
    tasks = plan_downloads(real)

    assert [(e["source_id"], e["filename"]) for e in manifest] == [t.key for t in tasks]
    for entry, task in zip(manifest, tasks, strict=True):
        path = real.paths.bronze / entry["path"]
        assert entry["path"] == task.relative_path
        assert entry["url"] == task.url and entry["format"] == task.format
        assert entry["size_bytes"] == path.stat().st_size > 0
        assert entry["sha256"] == sha256_file(path), entry["path"]
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", entry["collected_at_utc"])
        assert set(entry) == {"source_id", "filename", "path", "url", "collected_at_utc", "sha256", "size_bytes",
                              "format"}


def test_bronze_real__todos_passam_na_checagem_estrutural(real: Config) -> None:
    for task in plan_downloads(real):
        validate(task, (real.paths.bronze / task.relative_path).read_bytes())


# --- conteúdo esperado de cada fonte -----------------------------------------------------------------------


def test_bronze_real__localidades_144_municipios(real: Config) -> None:
    data = json.loads((real.paths.bronze / "ibge_municipios/ibge_municipios.json").read_text(encoding="utf-8"))
    ids = [str(item["id"]) for item in data]

    assert len(data) == len(set(ids)) == N_MUNICIPIOS
    assert all(re.fullmatch(r"15\d{5}", code) for code in ids)
    assert "1501402" in ids  # Belém


@pytest.mark.parametrize(
    "relative, categorias, dimensao",
    [
        ("censo2022_agua/censo2022_agua.json", 18, "D4C"),  # SIDRA 6803, c1821
        ("censo2022_esgoto/censo2022_esgoto.json", 10, "D4C"),  # SIDRA 6805, c11558
    ],
)
def test_bronze_real__censo_144_municipios_por_categoria(
    real: Config, relative: str, categorias: int, dimensao: str
) -> None:
    header, rows = _sidra(real, relative)
    per_muni = Counter(row["D1C"] for row in rows)

    assert header["V"] == "Valor"
    assert len(rows) == N_MUNICIPIOS * categorias
    assert len(per_muni) == N_MUNICIPIOS and set(per_muni.values()) == {categorias}
    assert len({row[dimensao] for row in rows}) == categorias
    assert {row["D3C"] for row in rows} == {"2022"}
    assert set(per_muni) == _municipios(real)  # sem município órfão nem faltante
    assert len({(row["D1C"], row[dimensao]) for row in rows}) == len(rows)  # sem duplicata


def test_bronze_real__censo_categorias_usadas_na_pergunta(real: Config) -> None:
    _, agua = _sidra(real, "censo2022_agua/censo2022_agua.json")
    _, esgoto = _sidra(real, "censo2022_esgoto/censo2022_esgoto.json")

    assert {"72129", "72144"} <= {row["D4C"] for row in agua}
    assert {"46292", "72113", "92858", "72114", "72115", "92861"} <= {row["D4C"] for row in esgoto}


@pytest.mark.parametrize("ano", YEARS)
def test_bronze_real__obitos_por_ano_144_x_4_idades(real: Config, ano: int) -> None:
    header, rows = _sidra(real, f"rc_obitos/rc_obitos_{ano}.json")
    idade = next(key[:-1] + "C" for key, label in header.items() if label.startswith("Idade") and key.endswith("N"))

    assert len(rows) == N_MUNICIPIOS * 4
    assert {row["D3C"] for row in rows} == {str(ano)}
    assert Counter(row[idade] for row in rows) == {c: N_MUNICIPIOS for c in ("5922", "5923", "5931", "5935")}
    assert {row["D1C"] for row in rows} == _municipios(real)
    assert len({(row["D1C"], row[idade]) for row in rows}) == len(rows)


@pytest.mark.parametrize("ano", YEARS)
def test_bronze_real__nascidos_por_ano_144(real: Config, ano: int) -> None:
    _, rows = _sidra(real, f"rc_nascidos/rc_nascidos_{ano}.json")

    assert len(rows) == N_MUNICIPIOS
    assert {row["D3C"] for row in rows} == {str(ano)}
    assert {row["D1C"] for row in rows} == _municipios(real)
    assert {row["D2C"] for row in rows} == {"218"}


def test_bronze_real__simbolos_do_sidra_preservados_como_texto(real: Config) -> None:
    """A Bronze não interpreta valores: `V` continua texto (dígitos ou símbolos do SIDRA), nunca número."""
    for task in plan_downloads(real):
        if task.format != "sidra_json":
            continue
        _, rows = _sidra(real, task.relative_path)
        values = {row["V"] for row in rows}
        assert all(isinstance(v, str) for v in values), task.relative_path
        assert all(re.fullmatch(r"\d+|-|\.\.|\.\.\.|X", v) for v in values), task.relative_path


def test_ingestao_bronze__membro_configurado_confere_com_o_zip_real__membro_legivel(real: Config) -> None:
    sinisa = next(t for t in plan_downloads(real) if t.format == "zip")
    assert sinisa.expected_member is not None

    with zipfile.ZipFile(real.paths.bronze / sinisa.relative_path) as archive:
        names = member_names(archive)
        assert nfc(sinisa.expected_member) in names
        info = names[nfc(sinisa.expected_member)]
        assert unicodedata.is_normalized("NFC", sinisa.expected_member)
        assert info.file_size > 0 and not info.is_dir()
        with archive.open(info) as handle:  # lê só a assinatura, em memória; nada é extraído para o disco
            assert handle.read(4) == b"PK\x03\x04"  # xlsx é um zip (OOXML)


# --- reexecução sobre uma cópia da Bronze real -------------------------------------------------------------


def test_ingestao_bronze__segunda_execucao__bronze_real_em_copia(real: Config, tmp_path: Path) -> None:
    """Copia a Bronze real para `tmp_path` e roda a coleta com um servidor que responde 404 a tudo: os 11 arquivos
    são pulados (sha256 confere), nenhuma requisição é feita e o manifesto continua igual."""
    copy = tmp_path / "bronze"
    shutil.copytree(real.paths.bronze, copy)
    before = (copy / MANIFEST_FILENAME).read_bytes()
    server = FakeServer({t.url: FakeResponse(404) for t in plan_downloads(real)})

    report = collect(plan_downloads(real), copy, CollectSettings.from_http(real.http),
                     session_factory=server.session_factory, sleep=lambda s: None)

    assert report.count(Outcome.SKIPPED) == 11 and server.calls == []
    assert json.loads((copy / MANIFEST_FILENAME).read_bytes()) == json.loads(before)


def _task_by_name(real: Config, filename: str) -> DownloadTask:
    return next(t for t in plan_downloads(real) if t.filename == filename)


def test_ingestao_bronze__recoleta_falha_com_versao_anterior_valida__bronze_real_em_copia(
    real: Config, tmp_path: Path
) -> None:
    """--refresh numa cópia da Bronze real com a rede simulada fora do ar (503): tudo falha, mas os 11 arquivos
    e as 11 entradas do manifesto ficam exatamente como estavam."""
    copy = tmp_path / "bronze"
    shutil.copytree(real.paths.bronze, copy)
    before_manifest = json.loads((copy / MANIFEST_FILENAME).read_bytes())
    before_files = {t.relative_path: sha256_file(copy / t.relative_path) for t in plan_downloads(real)}
    server = FakeServer({t.url: FakeResponse(503) for t in plan_downloads(real)})

    report = collect(plan_downloads(real), copy, CollectSettings.from_http(real.http), refresh=True,
                     session_factory=server.session_factory, sleep=lambda s: None)

    assert report.count(Outcome.FAILED) == 11
    assert json.loads((copy / MANIFEST_FILENAME).read_bytes()) == before_manifest
    assert {path: sha256_file(copy / path) for path in before_files} == before_files
    assert _task_by_name(real, "rc_obitos_2021.json").relative_path in {r.task.relative_path for r in report.failures}
