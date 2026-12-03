"""Silver da malha municipal: `silver.municipio_geometria` (change `dashboard-streamlit`), offline.

Cenários da spec `openspec/changes/dashboard-streamlit/specs/modelo-silver/spec.md`:
"Uma geometria por município" (versão sintética; a real está em `tests/integration/test_dashboard_real.py`),
"Município sem geometria ou código a mais", "Geometria inválida", "Malha acima do teto", "Serialização canônica" e,
de "Catálogo de restrições"/"FK órfã rejeitada"/"PK duplicada rejeitada", a parte da tabela nova (o catálogo com 13
tabelas, 13 PKs e 13 FKs está em `test_silver_schema.py`).

Leitor (`src.silver.readers.malha`) testado isolado com arquivos em `tmp_path`; a camada de ponta a ponta sobre a
Bronze sintética de `tests/silver_support.py` (3 municípios), com banco, relatório e logs em `tmp_path`.
"""

from __future__ import annotations

import dataclasses
import json
import math
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import pytest

import src.silver
from src.config import Config, load_config
from src.silver.load import SILVER_TABLES, apply_schema
from src.silver.quality import SilverQualityError
from src.silver.readers import malha
from src.silver.readers.malha import MalhaFormatError, canonical_json, read_malha
from src.utils.db import fetch_all
from src.utils.run_options import RunOptions
from tests.conftest import PROJECT_ROOT
from tests.silver_support import MINI_MUNICIPIOS, malha_bytes, mini_geometry, populate_silver_bronze

NOMES: dict[str, str] = dict(MINI_MUNICIPIOS)
MARABA: str = "1504208"
REL_MALHA: str = "ibge_malha_municipal/ibge_malha_municipal.geojson"


def _regras(**mudancas: Any):  # type: ignore[no-untyped-def]
    regras = load_config(PROJECT_ROOT / "config.yaml").silver.geometria
    return dataclasses.replace(regras, **mudancas)


def _feature(code: Any, geometry: Any) -> dict[str, Any]:
    return {"type": "Feature", "properties": {"codarea": code}, "geometry": geometry}


def _features() -> list[dict[str, Any]]:
    return [_feature(code, mini_geometry(i)) for i, (code, _) in enumerate(MINI_MUNICIPIOS)]


def _write(tmp_path: Path, content: bytes | str) -> Path:
    path = tmp_path / "malha.geojson"
    path.write_bytes(content.encode("utf-8") if isinstance(content, str) else content)
    return path


def _read(path: Path, **mudancas: Any):  # type: ignore[no-untyped-def]
    return read_malha(path, label=REL_MALHA, regras=_regras(**mudancas), nomes=NOMES)


def _quadrado(lon: float, lat: float, lado: float = 0.5) -> list[list[float]]:
    return [[lon, lat], [lon + lado, lat], [lon + lado, lat + lado], [lon, lat + lado], [lon, lat]]


# --- Leitor: caso válido e serialização canônica ---------------------------------------------------------------


def test_leitor_devolve_uma_linha_por_feature_com_geometria_canonica(tmp_path: Path) -> None:
    frame = _read(_write(tmp_path, malha_bytes()))

    assert list(frame.columns) == ["cod_municipio", "geometria_geojson"]
    assert list(frame["cod_municipio"]) == [c for c, _ in MINI_MUNICIPIOS]
    for i, texto in enumerate(frame["geometria_geojson"]):
        assert texto == json.dumps(mini_geometry(i), sort_keys=True, separators=(",", ":"))
        assert json.loads(texto) == mini_geometry(i)


def test_modelo_silver__serializacao_canonica__independe_da_formatacao_da_fonte(tmp_path: Path) -> None:
    """Mesma geometria com chaves em outra ordem, indentação, espaços, BOM e CRLF → o mesmo texto canônico."""
    geometria = {"coordinates": [_quadrado(-50.0, -3.0)], "type": "Polygon"}
    compacto = json.dumps({"type": "FeatureCollection", "features": [_feature("1500107", geometria)]})
    feio = ("﻿{\r\n  \"features\" : [ {\"geometry\": {\"type\" : \"Polygon\",\r\n \"coordinates\": "
            + json.dumps([_quadrado(-50.0, -3.0)], indent=3) + "}, \"properties\": {\"codarea\": 1500107, "
            "\"nome\": \"Abaetetuba\"}, \"type\": \"Feature\"} ],\r\n \"type\": \"FeatureCollection\"}\r\n")

    a = _read(_write(tmp_path, compacto))["geometria_geojson"].iloc[0]
    b = _read(_write(tmp_path, feio.encode("utf-8")))["geometria_geojson"].iloc[0]

    assert a == b == '{"coordinates":[[[-50.0,-3.0],[-49.5,-3.0],[-49.5,-2.5],[-50.0,-2.5],[-50.0,-3.0]]],"type":"Polygon"}'
    assert " " not in a and "\n" not in a


def test_canonical_json_ordena_chaves_sem_espacos_e_recusa_nan() -> None:
    assert canonical_json({"b": [1, 2.5], "a": {"d": None, "c": "é"}}) == '{"a":{"c":"é","d":null},"b":[1,2.5]}'.replace(
        "é", "\\u00e9")
    with pytest.raises(ValueError):
        canonical_json({"x": math.nan})


@pytest.mark.parametrize("codigo", [1500107, "1500107", " 1500107 ", 1500107.0])
def test_codigo_da_feature_normalizado_para_7_digitos(tmp_path: Path, codigo: Any) -> None:
    frame = _read(_write(tmp_path, json.dumps({"type": "FeatureCollection",
                                                "features": [_feature(codigo, mini_geometry(0))]})))
    assert list(frame["cod_municipio"]) == ["1500107"]


def test_multipolygon_e_poligono_com_buraco_sao_aceitos(tmp_path: Path) -> None:
    externo = _quadrado(-50.0, -3.0, 1.0)
    buraco = _quadrado(-49.8, -2.8, 0.2)[::-1]
    multi = {"type": "MultiPolygon", "coordinates": [[externo, buraco], [_quadrado(-48.0, -3.0)]]}
    frame = _read(_write(tmp_path, json.dumps({"type": "FeatureCollection", "features": [_feature("1500107", multi)]})))
    assert json.loads(frame["geometria_geojson"].iloc[0]) == multi


@pytest.mark.parametrize(
    "lon, lat", [(-59.5, -10.5), (-45.5, 3.0), (-59.5, 3.0), (-45.5, -10.5)], ids=["sw", "ne", "nw", "se"]
)
def test_coordenada_na_borda_da_caixa_e_aceita(tmp_path: Path, lon: float, lat: float) -> None:
    anel = [[-50.0, -3.0], [lon, lat], [-49.0, -2.0], [-50.0, -3.0]]
    frame = _read(_write(tmp_path, json.dumps({"type": "FeatureCollection", "features": [
        _feature("1500107", {"type": "Polygon", "coordinates": [anel]})]})))
    assert len(frame) == 1


def test_leitor_nao_altera_o_arquivo(tmp_path: Path) -> None:
    path = _write(tmp_path, malha_bytes())
    antes = path.read_bytes()
    _read(path)
    assert path.read_bytes() == antes


# --- Geometria inválida (leitor): a mensagem nomeia o município ------------------------------------------------


_TIPOS_INVALIDOS = [
    pytest.param({"type": "Point", "coordinates": [-50.0, -3.0]}, "'Point'", id="point"),
    pytest.param({"type": "LineString", "coordinates": [[-50.0, -3.0], [-49.0, -3.0]]}, "'LineString'", id="linestring"),
    pytest.param({"type": "MultiPoint", "coordinates": [[-50.0, -3.0]]}, "'MultiPoint'", id="multipoint"),
    pytest.param({"type": "GeometryCollection", "geometries": [mini_geometry(2)]}, "'GeometryCollection'",
                 id="geometrycollection"),
    pytest.param({"type": "polygon", "coordinates": [_quadrado(-50.0, -3.0)]}, "'polygon'", id="minusculo"),
    pytest.param({"coordinates": [_quadrado(-50.0, -3.0)]}, "None", id="sem_type"),
    pytest.param(None, "sem geometria", id="geometry_null"),
    pytest.param("POLYGON((-50 -3, -49 -3, -49 -2, -50 -3))", "sem geometria", id="wkt_texto"),
]


@pytest.mark.parametrize("geometria, trecho", _TIPOS_INVALIDOS)
def test_modelo_silver__geometria_invalida__tipo(tmp_path: Path, geometria: Any, trecho: str) -> None:
    features = _features()
    features[2] = _feature(MARABA, geometria)

    with pytest.raises(MalhaFormatError) as info:
        _read(_write(tmp_path, json.dumps({"type": "FeatureCollection", "features": features})))

    mensagem = str(info.value)
    assert f"município {MARABA} (Marabá)" in mensagem and REL_MALHA in mensagem and "feature 2" in mensagem
    assert trecho in mensagem


_COORDENADAS_INVALIDAS = [
    pytest.param([[[-60.0, -3.0], [-49.5, -3.0], [-49.5, -2.5], [-60.0, -3.0]]], "fora da caixa", id="lon_a_oeste"),
    pytest.param([[[-50.0, -3.0], [-45.4, -3.0], [-49.5, -2.5], [-50.0, -3.0]]], "fora da caixa", id="lon_a_leste"),
    pytest.param([[[-50.0, -3.0], [-49.5, 3.01], [-49.5, -2.5], [-50.0, -3.0]]], "fora da caixa", id="lat_ao_norte"),
    pytest.param([[[-50.0, -10.6], [-49.5, -3.0], [-49.5, -2.5], [-50.0, -10.6]]], "fora da caixa", id="lat_ao_sul"),
    pytest.param([[[-3.0, -50.0], [-3.0, -49.5], [-2.5, -49.5], [-3.0, -50.0]]], "fora da caixa", id="lat_lon_trocados"),
    pytest.param([[[50.0, 3.0], [49.5, 3.0], [49.5, 2.5], [50.0, 3.0]]], "fora da caixa", id="sinal_trocado"),
    pytest.param([[[-50.0, -3.0], [-49.5, -3.0], [-49.5, 1e400], [-50.0, -3.0]]], "não finita", id="overflow_inf"),
    pytest.param([[[-50.0, -3.0, 10.0], [-49.5, -3.0, 0], [-49.5, -2.5, 0], [-50.0, -3.0, 10.0]]], "par numérico",
                 id="coordenada_3d"),
    pytest.param([[[-50.0], [-49.5, -3.0], [-49.5, -2.5], [-50.0]]], "par numérico", id="posicao_curta"),
    pytest.param([[["-50.0", "-3.0"], [-49.5, -3.0], [-49.5, -2.5], ["-50.0", "-3.0"]]], "par numérico",
                 id="texto_numerico"),
    pytest.param([[[True, False], [-49.5, -3.0], [-49.5, -2.5], [True, False]]], "par numérico", id="booleanos"),
    pytest.param([[[None, -3.0], [-49.5, -3.0], [-49.5, -2.5], [None, -3.0]]], "par numérico", id="null"),
    pytest.param([[[-50.0, -3.0], [-49.5, -3.0], [-50.0, -3.0]]], "menos de 4 posições", id="anel_com_3_posicoes"),
    pytest.param([], "sem anéis", id="sem_aneis"),
    pytest.param([[]], "menos de 4 posições", id="anel_vazio"),
    pytest.param("[[-50,-3]]", "sem anéis", id="coordenadas_texto"),
    pytest.param(None, "sem anéis", id="coordenadas_null"),
]


@pytest.mark.parametrize("coordenadas, trecho", _COORDENADAS_INVALIDAS)
def test_modelo_silver__geometria_invalida__coordenadas_de_polygon(tmp_path: Path, coordenadas: Any,
                                                                    trecho: str) -> None:
    features = _features()
    features[2] = _feature(MARABA, {"type": "Polygon", "coordinates": coordenadas})
    texto = json.dumps({"type": "FeatureCollection", "features": features}).replace("Infinity", "1e400")

    with pytest.raises(MalhaFormatError) as info:
        _read(_write(tmp_path, texto))

    mensagem = str(info.value)
    assert f"município {MARABA} (Marabá)" in mensagem and trecho in mensagem


def test_geometria_invalida_no_segundo_poligono_de_multipolygon(tmp_path: Path) -> None:
    multi = {"type": "MultiPolygon", "coordinates": [[_quadrado(-50.0, -3.0)], [_quadrado(-44.0, -3.0)]]}
    features = _features()
    features[0] = _feature("1500107", multi)

    with pytest.raises(MalhaFormatError, match=r"município 1500107 \(Abaetetuba\).*fora da caixa"):
        _read(_write(tmp_path, json.dumps({"type": "FeatureCollection", "features": features})))


@pytest.mark.parametrize("multi", [[], [[]], [_quadrado(-50.0, -3.0)]], ids=["vazio", "poligono_vazio", "um_nivel_a_menos"])
def test_multipolygon_malformado_e_rejeitado(tmp_path: Path, multi: Any) -> None:
    features = _features()
    features[1] = _feature("1501782", {"type": "MultiPolygon", "coordinates": multi})

    with pytest.raises(MalhaFormatError, match=r"município 1501782 \(Breu Branco\)"):
        _read(_write(tmp_path, json.dumps({"type": "FeatureCollection", "features": features})))


@pytest.mark.parametrize("literal", ["NaN", "Infinity", "-Infinity"])
@pytest.mark.parametrize("indice", [0, 2], ids=["primeiro_poligono", "ultimo_poligono"])
def test_modelo_silver__geometria_invalida__nan_infinity_nomeia_o_municipio(tmp_path: Path, literal: str,
                                                                              indice: int) -> None:
    """NaN/Infinity (literais aceitos pelo `json` do Python, fora do JSON padrão) numa coordenada: a camada falha
    nomeando a feature e o município (spec "Geometria inválida"; ressalva B2 do reviewer)."""
    codigo, nome = MINI_MUNICIPIOS[indice]
    texto = json.dumps({"type": "FeatureCollection", "features": _features()})
    alvo = json.dumps(mini_geometry(indice)["coordinates"])
    assert alvo in texto
    texto = texto.replace(alvo, alvo.replace("-2.5", literal, 1))
    assert literal in texto

    with pytest.raises(MalhaFormatError) as info:
        _read(_write(tmp_path, texto))

    mensagem = str(info.value)
    assert REL_MALHA in mensagem and f"feature {indice}" in mensagem
    assert f"município {codigo} ({nome})" in mensagem and "não finita" in mensagem


def test_modelo_silver__geometria_invalida__nan_em_multipolygon_nomeia_o_municipio(tmp_path: Path) -> None:
    multi = {"type": "MultiPolygon", "coordinates": [[_quadrado(-50.0, -3.0)], [_quadrado(-48.0, -3.0)]]}
    features = _features()
    features[1] = _feature("1501782", multi)
    texto = json.dumps({"type": "FeatureCollection", "features": features}).replace("-47.5", "NaN", 1)
    assert "NaN" in texto

    with pytest.raises(MalhaFormatError, match=r"feature 1, município 1501782 \(Breu Branco\).*não finita"):
        _read(_write(tmp_path, texto))


def test_malha_com_aninhamento_profundo_vira_erro_de_formato(tmp_path: Path) -> None:
    """JSON hostil com aninhamento muito profundo (RecursionError no `json`) vira MalhaFormatError nomeando o
    arquivo, não uma exceção crua (ressalva do reviewer)."""
    profundo = b'{"type": "FeatureCollection", "features": ' + b"[" * 200_000 + b"]" * 200_000 + b"}"

    with pytest.raises(MalhaFormatError) as info:
        _read(_write(tmp_path, profundo))

    assert REL_MALHA in str(info.value)


@pytest.mark.parametrize(
    "codigo", ["150010", "15001070", "abc", None, True, -1500107, 1500107.5, ""],
    ids=["6_digitos", "8_digitos", "texto", "null", "bool", "negativo", "fracionario", "vazio"],
)
def test_codigo_invalido_na_feature_e_rejeitado_nomeando_a_feature(tmp_path: Path, codigo: Any) -> None:
    features = _features()
    features[1] = _feature(codigo, mini_geometry(1))

    with pytest.raises(MalhaFormatError) as info:
        _read(_write(tmp_path, json.dumps({"type": "FeatureCollection", "features": features})))

    assert "feature 1" in str(info.value) and "'codarea'" in str(info.value)


@pytest.mark.parametrize(
    "feature", [None, [], "Feature", {"type": "Feature", "geometry": mini_geometry(0)},
                {"type": "Feature", "properties": None, "geometry": mini_geometry(0)}],
    ids=["null", "lista", "texto", "sem_properties", "properties_null"],
)
def test_feature_malformada_e_rejeitada(tmp_path: Path, feature: Any) -> None:
    with pytest.raises(MalhaFormatError, match="feature 0: esperado objeto Feature"):
        _read(_write(tmp_path, json.dumps({"type": "FeatureCollection", "features": [feature]})))


@pytest.mark.parametrize(
    "conteudo, trecho",
    [
        (b"", "não é um JSON válido"),
        (b"<html></html>", "não é um JSON válido"),
        ("{\"type\": \"FeatureCollection\"}".encode("utf-16"), "não é um JSON válido"),
        ('{"type": "FeatureCollection", "features": [{"properties": {"nome": "Belém"}}]}'.encode("latin-1"),
         "não é um JSON válido"),
        (b"[]", "FeatureCollection"),
        (b'{"type": "Feature"}', "FeatureCollection"),
        (b'{"type": "FeatureCollection", "features": []}', "não tem features"),
        (b'{"type": "FeatureCollection", "features": {}}', "não tem features"),
    ],
    ids=["vazio", "html", "utf16", "latin1", "lista", "feature", "sem_features", "features_objeto"],
)
def test_estrutura_de_topo_invalida_e_rejeitada(tmp_path: Path, conteudo: bytes, trecho: str) -> None:
    with pytest.raises(MalhaFormatError) as info:
        _read(_write(tmp_path, conteudo))
    assert REL_MALHA in str(info.value) and trecho in str(info.value)


def test_arquivo_ausente_vira_malha_format_error(tmp_path: Path) -> None:
    with pytest.raises(MalhaFormatError, match="não foi possível ler"):
        _read(tmp_path / "nao_existe.geojson")


# --- Malha acima do teto ---------------------------------------------------------------------------------------


def test_modelo_silver__malha_acima_do_teto__sem_decodificar(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    conteudo = malha_bytes()
    path = _write(tmp_path, conteudo)
    regras = _regras(max_bytes=len(conteudo) - 1)
    decodificacoes: list[Any] = []
    leituras: list[Any] = []
    monkeypatch.setattr(malha.json, "loads", lambda *a, **k: decodificacoes.append(a) or {})
    abrir = Path.open
    monkeypatch.setattr(Path, "open", lambda self, *a, **k: leituras.append(self) or abrir(self, *a, **k))

    with pytest.raises(MalhaFormatError) as info:
        read_malha(path, label=REL_MALHA, regras=regras, nomes=NOMES)

    mensagem = str(info.value)
    assert REL_MALHA in mensagem and "silver.geometria.max_bytes" in mensagem and "não foi decodificado" in mensagem
    assert str(len(conteudo)) in mensagem
    assert decodificacoes == [] and leituras == []  # nem abriu o arquivo: só o tamanho (stat)


def test_malha_exatamente_no_teto_e_lida(tmp_path: Path) -> None:
    conteudo = malha_bytes()
    assert len(_read(_write(tmp_path, conteudo), max_bytes=len(conteudo))) == len(MINI_MUNICIPIOS)


def test_teto_do_config_do_repositorio_cobre_a_malha_real_com_folga() -> None:
    regras = _regras()
    real = PROJECT_ROOT / "data" / "bronze" / REL_MALHA
    assert regras.max_bytes == 10 * 1024 * 1024
    if real.is_file():
        assert real.stat().st_size < regras.max_bytes


def test_arquivo_que_cresce_depois_do_stat_tambem_e_barrado(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Defesa contra corrida: o stat diz que cabe, mas a leitura devolve mais que o teto."""
    conteudo = malha_bytes()
    path = _write(tmp_path, conteudo)
    real_stat = Path.stat

    class _Pequeno:
        def __init__(self, st: Any) -> None:
            self._st = st

        def __getattr__(self, nome: str) -> Any:
            return 10 if nome == "st_size" else getattr(self._st, nome)

    monkeypatch.setattr(Path, "stat", lambda self, *a, **k: _Pequeno(real_stat(self, *a, **k)) if self == path
                        else real_stat(self, *a, **k))

    with pytest.raises(MalhaFormatError, match="passou do teto"):
        _read(path, max_bytes=len(conteudo) - 1)


# --- Ponta a ponta na camada Silver ----------------------------------------------------------------------------


@pytest.fixture
def config(silver_config_file: Path) -> Config:
    return load_config(silver_config_file)


def _run(config: Config) -> None:
    src.silver.run(config, RunOptions())


def _q(config: Config, sql: str) -> list[tuple[Any, ...]]:
    con = duckdb.connect(str(config.paths.warehouse), read_only=True)
    try:
        return fetch_all(con, sql)
    finally:
        con.close()


def _dump(config: Config) -> dict[str, list[tuple[Any, ...]]]:
    return {t: _q(config, f"SELECT * FROM silver.{t} ORDER BY ALL") for t in SILVER_TABLES}


def _report(config: Config) -> dict[str, Any]:
    return json.loads(config.silver_report_file.read_text(encoding="utf-8"))


def _malha(config: Config, features: list[dict[str, Any]]) -> None:
    populate_silver_bronze(config, {REL_MALHA: malha_bytes(features)})


def test_modelo_silver__uma_geometria_por_municipio__sintetica(config: Config) -> None:
    _run(config)

    linhas = _q(config, "SELECT cod_municipio, geometria_geojson FROM silver.municipio_geometria ORDER BY 1")
    municipios = [r[0] for r in _q(config, "SELECT cod_municipio FROM silver.municipio ORDER BY 1")]
    assert [r[0] for r in linhas] == municipios == sorted(c for c, _ in MINI_MUNICIPIOS)
    por_codigo = {c: i for i, (c, _) in enumerate(MINI_MUNICIPIOS)}
    for codigo, texto in linhas:
        assert texto == canonical_json(mini_geometry(por_codigo[codigo]))
    v = next(v for v in _report(config)["validacoes"] if v["nome"] == "geometria_uma_por_municipio")
    assert v["status"] == "ok" and v["severidade"] == "bloqueante"
    assert v["detalhe"]["features_na_malha"] == v["detalhe"]["geometrias_gravadas"] == 3
    assert v["detalhe"]["por_tipo"] == [{"tipo": "Polygon", "municipios": 3}]


def test_ordem_das_features_na_fonte_nao_muda_a_silver(config: Config) -> None:
    _run(config)
    antes = _dump(config)

    _malha(config, list(reversed(_features())))
    _run(config)

    assert _dump(config) == antes


@pytest.mark.parametrize(
    "mudanca, chave, codigos",
    [
        (lambda f: f[:2], "sem_geometria", [MARABA]),
        (lambda f: [*f, _feature("1599999", mini_geometry(0))], "codigos_a_mais", ["1599999"]),
        (lambda f: [*f, _feature("1100023", mini_geometry(0))], "codigos_a_mais", ["1100023"]),
        (lambda f: [*f, _feature("1500107", mini_geometry(1))], "codigos_repetidos", ["1500107"]),
        (lambda f: [*f, _feature(1500107, mini_geometry(0))], "codigos_repetidos", ["1500107"]),
        (lambda f: [f[0], _feature("1599998", mini_geometry(1)), _feature("1599997", mini_geometry(2))],
         "sem_geometria", ["1501782", MARABA]),
    ],
    ids=["municipio_sem_geometria", "codigo_a_mais_do_pa", "codigo_de_outra_uf", "codigo_repetido",
         "codigo_repetido_como_inteiro", "dois_trocados"],
)
def test_modelo_silver__municipio_sem_geometria_ou_codigo_a_mais(
    config: Config, mudanca: Callable[[list[dict[str, Any]]], list[dict[str, Any]]], chave: str, codigos: list[str]
) -> None:
    """Falha nomeando os códigos, grava o relatório de qualidade e mantém o esquema anterior."""
    _run(config)
    antes = _dump(config)
    _malha(config, mudanca(_features()))

    with pytest.raises(SilverQualityError) as info:
        _run(config)

    mensagem = str(info.value)
    assert "geometria_uma_por_municipio" in mensagem and "silver_qualidade.json" in mensagem
    assert all(c in mensagem for c in codigos), mensagem
    relatorio = _report(config)
    assert relatorio["status"] == "falhou" and relatorio["esquema_gravado"] is False
    assert relatorio["bloqueantes_que_falharam"] == ["geometria_uma_por_municipio"]
    v = next(v for v in relatorio["validacoes"] if v["nome"] == "geometria_uma_por_municipio")
    assert v["status"] == "falhou" and v["detalhe"][chave] == codigos
    assert _dump(config) == antes


def test_municipio_sem_geometria_na_primeira_execucao_nao_deixa_esquema(config: Config) -> None:
    _malha(config, _features()[1:])

    with pytest.raises(SilverQualityError, match="1500107"):
        _run(config)

    assert _q(config, "SELECT COUNT(*) FROM duckdb_tables() WHERE schema_name = 'silver'") == [(0,)]
    v = next(v for v in _report(config)["validacoes"] if v["nome"] == "geometria_uma_por_municipio")
    assert v["detalhe"]["sem_geometria"] == ["1500107"] and v["detalhe"]["geometrias_gravadas"] == 2


@pytest.mark.parametrize(
    "geometria, trecho",
    [
        ({"type": "Point", "coordinates": [-50.0, -3.0]}, "'Point'"),
        ({"type": "Polygon", "coordinates": [_quadrado(-62.0, -3.0)]}, "fora da caixa do Pará"),
        ({"type": "Polygon", "coordinates": [[[-50.0, -3.0], [-49.5, 1e400], [-49.5, -2.5], [-50.0, -3.0]]]},
         "não finita"),
    ],
    ids=["tipo", "fora_da_caixa", "infinito"],
)
def test_modelo_silver__geometria_invalida__ponta_a_ponta(config: Config, geometria: dict[str, Any],
                                                          trecho: str) -> None:
    _run(config)
    antes = _dump(config)
    features = _features()
    features[2] = _feature(MARABA, geometria)
    populate_silver_bronze(config, {REL_MALHA: json.dumps({"type": "FeatureCollection", "features": features})
                                    .replace("Infinity", "1e400").encode()})

    with pytest.raises(MalhaFormatError) as info:
        _run(config)

    assert f"município {MARABA} (Marabá)" in str(info.value) and trecho in str(info.value)
    assert _dump(config) == antes


def test_modelo_silver__malha_acima_do_teto__ponta_a_ponta(write_config: Callable[[dict[str, Any]], Path],
                                                            base_config: dict[str, Any],
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    from tests.silver_support import mini_silver_config

    base_config = mini_silver_config(base_config)
    base_config["silver"]["geometria"]["max_bytes"] = len(malha_bytes()) - 1
    cfg = load_config(write_config(base_config))
    populate_silver_bronze(cfg)
    decodificacoes: list[Any] = []
    real_loads = malha.json.loads

    def loads(texto: Any, *a: Any, **k: Any) -> Any:
        if "FeatureCollection" in (texto if isinstance(texto, str) else texto.decode("utf-8", "replace")):
            decodificacoes.append(1)
        return real_loads(texto, *a, **k)

    monkeypatch.setattr(malha.json, "loads", loads)

    with pytest.raises(MalhaFormatError) as info:
        _run(cfg)

    assert REL_MALHA in str(info.value) and "max_bytes" in str(info.value)
    assert decodificacoes == []
    assert not cfg.paths.warehouse.exists()


def test_modelo_silver__serializacao_canonica__duas_execucoes(config: Config) -> None:
    _run(config)
    primeira = _q(config, "SELECT cod_municipio, geometria_geojson FROM silver.municipio_geometria ORDER BY 1")
    _run(config)
    segunda = _q(config, "SELECT cod_municipio, geometria_geojson FROM silver.municipio_geometria ORDER BY 1")

    assert [t.encode() for _, t in primeira] == [t.encode() for _, t in segunda]
    for _, texto in segunda:
        objeto = json.loads(texto)
        assert objeto["type"] in {"Polygon", "MultiPolygon"}
        assert texto == json.dumps(objeto, sort_keys=True, separators=(",", ":"))


def test_serializacao_canonica_com_bronze_reformatada(config: Config) -> None:
    """Mesmo conteúdo geométrico com outra formatação na Bronze → Silver byte a byte igual."""
    _run(config)
    antes = _q(config, "SELECT * FROM silver.municipio_geometria ORDER BY 1")
    reformatada = json.dumps({"features": [{"geometry": {"coordinates": g["coordinates"], "type": g["type"]},
                                            "type": "Feature", "properties": {"codarea": c, "extra": "ã"}}
                                           for c, g in ((c, mini_geometry(i)) for i, (c, _) in enumerate(MINI_MUNICIPIOS))],
                              "type": "FeatureCollection"}, indent=4, ensure_ascii=False).encode("utf-8")
    populate_silver_bronze(config, {REL_MALHA: reformatada})

    _run(config)

    assert _q(config, "SELECT * FROM silver.municipio_geometria ORDER BY 1") == antes


# --- Restrições da tabela nova ---------------------------------------------------------------------------------


@pytest.fixture
def con() -> duckdb.DuckDBPyConnection:
    c = duckdb.connect()
    apply_schema(c)
    c.execute("INSERT INTO silver.municipio VALUES ('1500107', 'Abaetetuba')")
    yield c
    c.close()


def test_geometria_fk_orfa_rejeitada(con: duckdb.DuckDBPyConnection) -> None:
    with pytest.raises(duckdb.ConstraintException, match="1599999"):
        con.execute("INSERT INTO silver.municipio_geometria VALUES ('1599999', '{}')")
    con.execute("INSERT INTO silver.municipio_geometria VALUES ('1500107', '{}')")  # controle: FK válida entra


def test_geometria_pk_duplicada_rejeitada(con: duckdb.DuckDBPyConnection) -> None:
    con.execute("INSERT INTO silver.municipio_geometria VALUES ('1500107', '{}')")
    with pytest.raises(duckdb.ConstraintException):
        con.execute("INSERT INTO silver.municipio_geometria VALUES ('1500107', '{\"type\":\"Polygon\"}')")


@pytest.mark.parametrize("valores", [("1500107", None), (None, "{}")], ids=["geometria_null", "codigo_null"])
def test_geometria_not_null(con: duckdb.DuckDBPyConnection, valores: tuple[Any, Any]) -> None:
    with pytest.raises(duckdb.ConstraintException):
        con.execute("INSERT INTO silver.municipio_geometria VALUES (?, ?)", list(valores))


def test_catalogo_municipio_geometria_pk_fk_indice_e_tipos(con: duckdb.DuckDBPyConnection) -> None:
    restricoes = fetch_all(con, """
        SELECT constraint_type, constraint_column_names, referenced_table, referenced_column_names
        FROM duckdb_constraints() WHERE schema_name = 'silver' AND table_name = 'municipio_geometria'
          AND constraint_type IN ('PRIMARY KEY', 'FOREIGN KEY') ORDER BY 1
    """)
    assert restricoes == [("FOREIGN KEY", ["cod_municipio"], "municipio", ["cod_municipio"]),
                          ("PRIMARY KEY", ["cod_municipio"], None, [])]
    indices = fetch_all(con, "SELECT expressions FROM duckdb_indexes() WHERE schema_name = 'silver' "
                             "AND table_name = 'municipio_geometria'")
    assert indices == [("[cod_municipio]",)]
    tipos = fetch_all(con, "SELECT column_name, data_type, is_nullable FROM duckdb_columns() WHERE schema_name = "
                           "'silver' AND table_name = 'municipio_geometria' ORDER BY column_index")
    assert tipos == [("cod_municipio", "VARCHAR", False), ("geometria_geojson", "VARCHAR", False)]
    assert len(SILVER_TABLES) == 13 and "municipio_geometria" in SILVER_TABLES
    assert SILVER_TABLES.index("municipio") < SILVER_TABLES.index("municipio_geometria")


# --- Não finito fora das coordenadas (correção B2 do coder) ----------------------------------------------------


def test_nao_finito_fora_das_coordenadas_da_geometria_nomeia_o_municipio(tmp_path: Path) -> None:
    """NaN num membro da geometria que não é coordenada (ex.: `bbox`) não pode chegar à Silver: a serialização
    canônica (`allow_nan=False`) o recusa nomeando feature e município."""
    features = _features()
    features[2]["geometry"] = {**mini_geometry(2), "bbox": [-50.0, -3.0, -49.5, 0.0]}
    texto = json.dumps({"type": "FeatureCollection", "features": features}).replace("0.0]", "NaN]", 1)
    assert "NaN" in texto

    with pytest.raises(MalhaFormatError) as info:
        _read(_write(tmp_path, texto))

    assert f"feature 2, município {MARABA} (Marabá)" in str(info.value) and "canônica" in str(info.value)


def test_nao_finito_nas_propriedades_nao_vai_para_a_silver(tmp_path: Path) -> None:
    """Propriedades da feature (fora `codarea`) não são gravadas: um NaN ali não contamina a geometria."""
    features = _features()
    features[0]["properties"]["area_km2"] = 1.5
    texto = json.dumps({"type": "FeatureCollection", "features": features}).replace("1.5", "NaN", 1)

    frame = _read(_write(tmp_path, texto))

    assert "NaN" not in "".join(frame["geometria_geojson"]) and "nan" not in "".join(frame["geometria_geojson"])
    assert frame["geometria_geojson"].iloc[0] == canonical_json(mini_geometry(0))


@pytest.mark.parametrize("literal", ["NaN", "Infinity"])
def test_codigo_nao_finito_e_rejeitado(tmp_path: Path, literal: str) -> None:
    features = _features()
    features[1]["properties"]["codarea"] = 0.5
    texto = json.dumps({"type": "FeatureCollection", "features": features}).replace("0.5", literal, 1)
    with pytest.raises(MalhaFormatError, match=r"feature 1: propriedade 'codarea' inválida"):
        _read(_write(tmp_path, texto))


def test_nan_na_malha_interrompe_a_camada_nomeando_o_municipio(config: Config) -> None:
    _run(config)
    antes = _dump(config)
    texto = malha_bytes().decode().replace("-2.5", "NaN", 1)
    populate_silver_bronze(config, {REL_MALHA: texto.encode()})

    with pytest.raises(MalhaFormatError, match=r"município 1500107 \(Abaetetuba\): coordenada não finita"):
        _run(config)
    assert _dump(config) == antes
