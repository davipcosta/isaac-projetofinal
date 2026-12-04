"""Testes da seção `sources` do config (task 1.1) e do plano de coleta (task 1.2), sem rede."""

from __future__ import annotations

import dataclasses
import unicodedata
import zipfile
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src.bronze.checks import member_names, nfc
from src.bronze.plan import DownloadTask, plan_downloads
from src.config import REQUIRED_SOURCE_IDS, ConfigError, load_config
from tests.conftest import PROJECT_ROOT

REAL_SINISA_MEMBER = "SINISA_Resultados_Ref2023/Água - Base Municipal/SINISA_AGUA_Indicadores_Base Municipal_2023.xlsx"

WriteConfig = Callable[[dict[str, Any]], Path]


# --- 1.1 Configuração das fontes ---------------------------------------------------------------------------


def test_config_do_repositorio_declara_as_7_fontes() -> None:
    config = load_config(PROJECT_ROOT / "config.yaml")

    assert sorted(s.id for s in config.sources) == sorted(REQUIRED_SOURCE_IDS)
    for source in config.sources:
        assert source.url.startswith("https://")
        assert source.agency and source.description and source.license and source.page
        assert source.format in {"sidra_json", "json", "geojson", "zip"}
    anual = {s.id: s.years for s in config.sources if s.years}
    assert anual == {"rc_obitos": (2021, 2022, 2023), "rc_nascidos": (2021, 2022, 2023)}
    assert config.http.user_agent and config.http.backoff_max >= config.http.backoff_base
    assert config.benchmark.repetitions == 3


def test_ingestao_bronze__membro_configurado_confere_com_o_zip_real__valor_do_config() -> None:
    """O membro lido do config.yaml é o caminho completo esperado, comparado em NFC."""
    sinisa = next(s for s in load_config(PROJECT_ROOT / "config.yaml").sources if s.id == "sinisa2023")

    assert sinisa.format == "zip"
    assert sinisa.expected_member is not None
    assert nfc(sinisa.expected_member) == nfc(REAL_SINISA_MEMBER)
    assert unicodedata.is_normalized("NFC", sinisa.expected_member)


@pytest.mark.integration
def test_ingestao_bronze__membro_configurado_confere_com_o_zip_real__zip_coletado() -> None:
    """Com a Bronze real coletada, o membro configurado existe no zip (nomes comparados em NFC)."""
    config = load_config(PROJECT_ROOT / "config.yaml")
    sinisa = next(s for s in config.sources if s.id == "sinisa2023")
    path = config.paths.bronze / sinisa.id / sinisa.filename
    if not path.is_file():
        pytest.skip(f"zip do SINISA ainda não coletado em {path} (rode `make run`)")

    with zipfile.ZipFile(path) as archive:
        names = member_names(archive)

    assert sinisa.expected_member is not None and nfc(sinisa.expected_member) in names


def test_fonte_sem_url_gera_config_error(write_config: WriteConfig, base_config: dict[str, Any]) -> None:
    del base_config["sources"]["censo2022_agua"]["url"]

    with pytest.raises(ConfigError, match=r"'sources\.censo2022_agua\.url'"):
        load_config(write_config(base_config))


@pytest.mark.parametrize("fonte", REQUIRED_SOURCE_IDS)
def test_fonte_obrigatoria_ausente(write_config: WriteConfig, base_config: dict[str, Any], fonte: str) -> None:
    del base_config["sources"][fonte]

    with pytest.raises(ConfigError, match=rf"Fonte obrigatória ausente.*'sources\.{fonte}'"):
        load_config(write_config(base_config))


@pytest.mark.parametrize(
    "fonte, chave, valor, trecho",
    [
        ("censo2022_agua", "url", "ftp://exemplo/arquivo", r"'sources\.censo2022_agua\.url'"),
        ("censo2022_agua", "url", "apisidra.ibge.gov.br/values", r"'sources\.censo2022_agua\.url'"),
        ("censo2022_agua", "format", "csv", r"'sources\.censo2022_agua\.format'"),
        ("censo2022_agua", "filename", "sub/arquivo.json", r"'sources\.censo2022_agua\.filename'"),
        ("censo2022_agua", "filename", "../fora.json", r"'sources\.censo2022_agua\.filename'"),
        ("censo2022_agua", "filename", ".oculto", r"'sources\.censo2022_agua\.filename'"),
        ("censo2022_agua", "page", "não é url", r"'sources\.censo2022_agua\.page'"),
        ("censo2022_agua", "expected_member", "x.xlsx", r"'sources\.censo2022_agua\.expected_member'"),
        ("sinisa2023", "expected_member", None, r"'sources\.sinisa2023\.expected_member'"),
        ("rc_obitos", "years", [], r"'sources\.rc_obitos\.years'"),
        ("rc_obitos", "years", [2021, 2021], r"'sources\.rc_obitos\.years'"),
        ("rc_obitos", "years", ["2021"], r"'sources\.rc_obitos\.years'"),
        ("rc_obitos", "years", [21], r"'sources\.rc_obitos\.years'"),
        ("rc_obitos", "url", "https://fontes.invalid/rc_obitos", r"'sources\.rc_obitos\.url'"),
        ("rc_obitos", "filename", "rc_obitos.json", r"'sources\.rc_obitos\.filename'"),
        ("ibge_municipios", "url", "https://fontes.invalid/{ano}", r"'sources\.ibge_municipios\.url'"),
        ("ibge_municipios", "license", "", r"'sources\.ibge_municipios\.license'"),
    ],
)
def test_fonte_invalida_nomeia_a_chave(
    write_config: WriteConfig, base_config: dict[str, Any], fonte: str, chave: str, valor: Any, trecho: str
) -> None:
    base_config["sources"][fonte][chave] = valor

    with pytest.raises(ConfigError, match=trecho):
        load_config(write_config(base_config))


@pytest.mark.parametrize("source_id", ["Maiusculas", "com-hifen", "com espaço", "../fora"])
def test_id_de_fonte_invalido(write_config: WriteConfig, base_config: dict[str, Any], source_id: str) -> None:
    base_config["sources"][source_id] = base_config["sources"]["ibge_municipios"]

    with pytest.raises(ConfigError, match="id de fonte"):
        load_config(write_config(base_config))


def test_backoff_max_menor_que_base(write_config: WriteConfig, base_config: dict[str, Any]) -> None:
    base_config["http"].update({"backoff_base": 2.0, "backoff_max": 1.0})

    with pytest.raises(ConfigError, match=r"'http\.backoff_max'"):
        load_config(write_config(base_config))


# --- 1.2 Plano de coleta -----------------------------------------------------------------------------------


def test_ingestao_bronze__expansao_por_ano(config_file: Path) -> None:
    tasks = [t for t in plan_downloads(load_config(config_file)) if t.source_id == "rc_obitos"]

    assert [t.filename for t in tasks] == ["rc_obitos_2021.json", "rc_obitos_2022.json", "rc_obitos_2023.json"]
    assert [t.year for t in tasks] == [2021, 2022, 2023]
    assert [t.url for t in tasks] == [f"https://fontes.invalid/rc_obitos/{ano}" for ano in (2021, 2022, 2023)]
    assert len({t.url for t in tasks}) == 3


def test_ingestao_bronze__expansao_por_ano__config_real() -> None:
    tasks = [t for t in plan_downloads(load_config(PROJECT_ROOT / "config.yaml")) if t.source_id == "rc_nascidos"]

    assert len(tasks) == 3
    for task in tasks:
        assert str(task.year) in task.filename
        assert f"/p/{task.year}/" in task.url
        assert "{ano}" not in task.url


def test_ingestao_bronze__conjunto_completo_de_fontes() -> None:
    tasks = plan_downloads(load_config(PROJECT_ROOT / "config.yaml"))

    assert [t.relative_path for t in tasks] == [
        "censo2022_agua/censo2022_agua.json",
        "censo2022_esgoto/censo2022_esgoto.json",
        "ibge_malha_municipal/ibge_malha_municipal.geojson",
        "ibge_municipios/ibge_municipios.json",
        "rc_nascidos/rc_nascidos_2021.json",
        "rc_nascidos/rc_nascidos_2022.json",
        "rc_nascidos/rc_nascidos_2023.json",
        "rc_obitos/rc_obitos_2021.json",
        "rc_obitos/rc_obitos_2022.json",
        "rc_obitos/rc_obitos_2023.json",
        "sinisa2023/SINISA_Resultados_Ref2023.zip",
    ]
    formats = {t.source_id: t.format for t in tasks}
    assert formats["sinisa2023"] == "zip" and formats["ibge_municipios"] == "json"
    assert formats["ibge_malha_municipal"] == "geojson"
    assert [t.expected_member for t in tasks if t.format == "zip"] == [REAL_SINISA_MEMBER]


def test_plano_ordenado_imutavel_e_deterministico(config_file: Path) -> None:
    config = load_config(config_file)
    tasks = plan_downloads(config)

    assert tasks == sorted(tasks, key=lambda t: (t.source_id, t.filename))
    assert tasks == plan_downloads(config)
    assert len({t.key for t in tasks}) == len(tasks)
    with pytest.raises(dataclasses.FrozenInstanceError):
        tasks[0].url = "https://outra"  # type: ignore[misc]


def test_relative_path_usa_barra() -> None:
    task = DownloadTask("rc_obitos", "rc_obitos_2021.json", "https://x.invalid", "sidra_json")

    assert task.relative_path == "rc_obitos/rc_obitos_2021.json"
    assert task.key == ("rc_obitos", "rc_obitos_2021.json")
