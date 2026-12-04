"""Bronze da malha municipal (change `dashboard-streamlit`), offline.

Cenários da spec `openspec/changes/dashboard-streamlit/specs/ingestao-bronze/spec.md`:
"Conjunto completo de fontes" (11 arquivos), "GeoJSON da malha válido" e "GeoJSON da malha inválido" (checagem
isolada, via `validate` com fonte e arquivo na mensagem e de ponta a ponta na coleta: rejeitado, repetido no retry,
não gravado e fora do manifesto, sem derrubar os outros arquivos).
"""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.bronze.checks import StructureError, check_geojson, validate
from src.bronze.collect import BronzeCollectionError, CollectSettings, Outcome, collect, raise_for_failures
from src.bronze.manifest import MANIFEST_FILENAME
from src.bronze.plan import DownloadTask, plan_downloads
from src.config import Config, load_config
from tests.bronze_support import FakeResponse, FakeServer, geojson_bytes, no_sleep, serve_plan
from tests.conftest import PROJECT_ROOT

_RING = [[-48.5, -1.5], [-48.4, -1.5], [-48.4, -1.4], [-48.5, -1.4], [-48.5, -1.5]]
_FEATURE = {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [_RING]},
            "properties": {"codarea": "1500107"}}


def _fc(**campos: object) -> bytes:
    return json.dumps({"type": "FeatureCollection", "features": [_FEATURE], **campos}).encode("utf-8")


@pytest.fixture
def config(write_config, base_config) -> Config:  # type: ignore[no-untyped-def]
    """Config de teste com a Bronze vazia."""
    return load_config(write_config(base_config))


def _task(config: Config) -> DownloadTask:
    return next(t for t in plan_downloads(config) if t.source_id == "ibge_malha_municipal")


# --- Conjunto completo de fontes --------------------------------------------------------------------------------


def test_ingestao_bronze__conjunto_completo_de_fontes__11_arquivos_com_a_malha() -> None:
    config = load_config(PROJECT_ROOT / "config.yaml")
    plano = plan_downloads(config)
    caminhos = sorted(t.relative_path for t in plano)

    assert len(plano) == 11 == len(set(caminhos))
    assert caminhos == sorted([
        "ibge_municipios/ibge_municipios.json",
        "ibge_malha_municipal/ibge_malha_municipal.geojson",
        "censo2022_agua/censo2022_agua.json",
        "censo2022_esgoto/censo2022_esgoto.json",
        *(f"rc_obitos/rc_obitos_{a}.json" for a in (2021, 2022, 2023)),
        *(f"rc_nascidos/rc_nascidos_{a}.json" for a in (2021, 2022, 2023)),
        "sinisa2023/SINISA_Resultados_Ref2023.zip",
    ])
    malha = next(t for t in plano if t.source_id == "ibge_malha_municipal")
    assert malha.format == "geojson"
    # URL da API de malhas v3, PA (15), recorte municipal, qualidade intermediária e GeoJSON (decisão 1 do design)
    assert malha.url.startswith("https://servicodados.ibge.gov.br/api/v3/malhas/estados/15?")
    for parametro in ("intrarregiao=municipio", "qualidade=intermediaria", "formato=application/vnd.geo%2Bjson"):
        assert parametro in malha.url


def test_malha_versionada_tem_144_features_e_confere_com_o_manifesto() -> None:
    """A malha coletada (task 1.2) está na Bronze com o sha256 e o tamanho do manifesto e passa na checagem."""
    import hashlib

    bronze = PROJECT_ROOT / "data" / "bronze"
    arquivo = bronze / "ibge_malha_municipal" / "ibge_malha_municipal.geojson"
    if not arquivo.is_file():
        pytest.skip("Bronze versionada sem a malha (rode `make run`)")
    conteudo = arquivo.read_bytes()
    manifesto = json.loads((bronze / MANIFEST_FILENAME).read_text(encoding="utf-8"))
    entradas = manifesto["files"] if isinstance(manifesto, dict) else manifesto
    entrada = next(e for e in entradas if e["source_id"] == "ibge_malha_municipal")

    check_geojson(conteudo)
    assert entrada["sha256"] == hashlib.sha256(conteudo).hexdigest() and entrada["size_bytes"] == len(conteudo)
    assert entrada["format"] == "geojson"
    documento = json.loads(conteudo)
    codigos = [f["properties"]["codarea"] for f in documento["features"]]
    assert len(codigos) == len(set(codigos)) == 144 and all(c.startswith("15") and len(c) == 7 for c in codigos)


# --- GeoJSON da malha válido ------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "conteudo",
    [
        geojson_bytes(),
        _fc(bbox=[-59, -10, -46, 3]),                                    # membros extras de topo são aceitos
        b"\xef\xbb\xbf" + _fc(),                                         # BOM UTF-8
        json.dumps({"type": "FeatureCollection", "features": [_FEATURE] * 144}, indent=2).encode(),
        json.dumps({"type": "FeatureCollection", "features": [{**_FEATURE, "properties": {"nome": "Belém"}}]},
                   ensure_ascii=False).encode("utf-8"),                   # acentos em UTF-8
    ],
    ids=["sintetico", "membro_extra", "bom", "144_features_indentado", "acentos"],
)
def test_ingestao_bronze__geojson_da_malha_valido(conteudo: bytes) -> None:
    original = bytes(conteudo)
    check_geojson(conteudo)  # não levanta
    assert conteudo == original


def test_geojson_valido_e_gravado_byte_a_byte_na_coleta(config: Config) -> None:
    task = _task(config)
    bruto = b"\xef\xbb\xbf" + json.dumps({"type": "FeatureCollection", "features": [_FEATURE]}, indent=1).encode()
    server = FakeServer({task.url: FakeResponse(200, bruto)})

    report = collect([task], config.paths.bronze, CollectSettings.from_http(config.http),
                     session_factory=server.session_factory, sleep=no_sleep()[1])

    assert report.count(Outcome.DOWNLOADED) == 1
    assert (config.paths.bronze / task.relative_path).read_bytes() == bruto


# --- GeoJSON da malha inválido ----------------------------------------------------------------------------------


_INVALIDOS = [
    pytest.param(b"<html>erro 502</html>", "não é JSON válido", id="html"),
    pytest.param(b'{"type": "FeatureCollection", "features": [', "não é JSON válido", id="json_truncado"),
    pytest.param("{\"type\": \"FeatureCollection\"}".encode("utf-16"), "não é JSON válido", id="utf16"),
    pytest.param(b"[]", "FeatureCollection", id="lista"),
    pytest.param(b"null", "FeatureCollection", id="null"),
    pytest.param(json.dumps({"type": "Feature", **_FEATURE}).encode(), "FeatureCollection", id="feature_solta"),
    pytest.param(json.dumps({"type": "featurecollection", "features": [_FEATURE]}).encode(), "FeatureCollection",
                 id="type_minusculo"),
    pytest.param(json.dumps({"features": [_FEATURE]}).encode(), "FeatureCollection", id="sem_type"),
    pytest.param(json.dumps({"type": "FeatureCollection", "features": []}).encode(), "features", id="sem_features"),
    pytest.param(json.dumps({"type": "FeatureCollection"}).encode(), "features", id="features_ausente"),
    pytest.param(json.dumps({"type": "FeatureCollection", "features": {"0": _FEATURE}}).encode(), "features",
                 id="features_objeto"),
    pytest.param(json.dumps({"type": "FeatureCollection", "features": None}).encode(), "features", id="features_null"),
]


@pytest.mark.parametrize("conteudo, motivo", _INVALIDOS)
def test_ingestao_bronze__geojson_da_malha_invalido(conteudo: bytes, motivo: str) -> None:
    task = DownloadTask("ibge_malha_municipal", "ibge_malha_municipal.geojson", "https://fontes.invalid/m", "geojson")

    with pytest.raises(StructureError) as info:
        validate(task, conteudo)

    mensagem = str(info.value)
    assert "fonte 'ibge_malha_municipal', arquivo 'ibge_malha_municipal.geojson'" in mensagem
    assert motivo in mensagem


def test_geojson_invalido_na_coleta_e_repetido_rejeitado_e_nao_gravado(config: Config) -> None:
    """Resposta 200 reprovada na checagem conta como tentativa falha (retry), não é gravada nem entra no manifesto,
    e os outros 10 arquivos são gravados normalmente."""
    server, _ = serve_plan(config)
    task = _task(config)
    server.route(task.url, FakeResponse(200, json.dumps({"type": "FeatureCollection", "features": []}).encode()))

    report = collect(plan_downloads(config), config.paths.bronze, CollectSettings.from_http(config.http),
                     session_factory=server.session_factory, sleep=no_sleep()[1])

    assert report.count(Outcome.FAILED) == 1 and report.count(Outcome.DOWNLOADED) == 10
    assert server.calls_to(task.url) == 1 + config.http.max_retries
    assert not (config.paths.bronze / task.relative_path).exists()
    pasta = config.paths.bronze / task.source_id
    assert (list(pasta.iterdir()) if pasta.exists() else []) == []  # nem temporário (.part) sobra
    manifesto = json.loads((config.paths.bronze / MANIFEST_FILENAME).read_text(encoding="utf-8"))
    entradas = manifesto["files"] if isinstance(manifesto, dict) else manifesto
    assert "ibge_malha_municipal" not in {e["source_id"] for e in entradas} and len(entradas) == 10
    with pytest.raises(BronzeCollectionError) as info:
        raise_for_failures(report)
    assert "ibge_malha_municipal/ibge_malha_municipal.geojson" in str(info.value)
    assert "FeatureCollection" in str(info.value)


def test_geojson_invalido_seguido_de_valido_e_aceito_no_retry(config: Config) -> None:
    task = _task(config)
    valido = geojson_bytes()
    server = FakeServer({task.url: [FakeResponse(200, b"<html>manutencao</html>"), FakeResponse(200, valido)]})

    report = collect([task], config.paths.bronze, CollectSettings.from_http(config.http),
                     session_factory=server.session_factory, sleep=no_sleep()[1])

    assert report.count(Outcome.DOWNLOADED) == 1 and server.calls_to(task.url) == 2
    assert (config.paths.bronze / task.relative_path).read_bytes() == valido


def test_geojson_invalido_nao_substitui_a_versao_anterior_no_refresh(config: Config) -> None:
    task = _task(config)
    anterior = geojson_bytes("0")
    collect([task], config.paths.bronze, CollectSettings.from_http(config.http),
            session_factory=FakeServer({task.url: FakeResponse(200, anterior)}).session_factory, sleep=no_sleep()[1])
    destino: Path = config.paths.bronze / task.relative_path
    assert destino.read_bytes() == anterior

    report = collect([task], config.paths.bronze, CollectSettings.from_http(config.http), refresh=True,
                     session_factory=FakeServer({task.url: FakeResponse(200, b"[]")}).session_factory,
                     sleep=no_sleep()[1])

    assert report.count(Outcome.FAILED) == 1
    assert destino.read_bytes() == anterior


@pytest.mark.parametrize("formato", ["geojson", "sidra_json", "json"])
def test_json_com_aninhamento_profundo_vira_structure_error(formato: str) -> None:
    """Resposta hostil com aninhamento muito profundo (RecursionError no `json`) é rejeitada como erro de estrutura,
    com fonte e arquivo (logo entra no retry), em vez de derrubar a tarefa com uma exceção crua."""
    task = DownloadTask("fonte_x", "arquivo_x.json", "https://fontes.invalid/x", formato)
    profundo = b"[" * 200_000 + b"]" * 200_000

    with pytest.raises(StructureError, match=r"fonte 'fonte_x', arquivo 'arquivo_x\.json'"):
        validate(task, profundo)
