"""Leitor da malha municipal do IBGE (API de Malhas v3, GeoJSON `FeatureCollection`).

O arquivo é dado não confiável: é lido só com `json` da biblioteca padrão, depois de conferir o tamanho contra o teto
`silver.geometria.max_bytes` (sem decodificar nada acima dele). `NaN`/`Infinity`/`-Infinity` são decodificados como
`float` não finito e rejeitados na validação de posição, com uma mensagem que nomeia a feature e o município (como
`1e400`, que o `json` converte em `inf`); a serialização canônica usa `allow_nan=False`, então nada não finito chega à
Silver. JSON aninhado a ponto de estourar a recursão do decodificador vira `MalhaFormatError`. Cada feature precisa ter o código do município na propriedade configurada (`campo_codigo`), uma geometria de tipo
aceito (`Polygon` ou `MultiPolygon`) e só coordenadas `[lon, lat]` numéricas, finitas e dentro da caixa do Pará.

A geometria é regravada de forma canônica (`json.dumps(..., sort_keys=True, separators=(",", ":"))`), para que a
Silver, a Gold e a impressão digital sejam determinísticas. Cobertura (um código por município de `silver.municipio`,
sem códigos a mais nem repetidos) é validação da camada (`src.silver.quality`), com relatório e rollback.
"""

from __future__ import annotations

import json
import logging
import math
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd

from src.config import CaixaGeografica, GeometriaConfig
from src.silver.codes import CodeError, normalize_cod_municipio

logger = logging.getLogger(__name__)

COLUNAS: tuple[str, ...] = ("cod_municipio", "geometria_geojson")
"""Colunas do DataFrame devolvido por `read_malha`."""

_POSITION_SIZE: int = 2
"""Uma posição da malha é exatamente o par [lon, lat] (coordenadas 2D)."""

_MIN_RING_POSITIONS: int = 4
"""Um anel linear GeoJSON tem ao menos 4 posições (RFC 7946, 3.1.6)."""


class MalhaFormatError(ValueError):
    """Malha municipal acima do teto, com estrutura inesperada ou com geometria inválida."""


def read_malha(
    path: Path, *, label: str, regras: GeometriaConfig, nomes: Mapping[str, str] | None = None
) -> pd.DataFrame:
    """Lê e valida a malha municipal.

    Args:
        path: Arquivo da Bronze (`ibge_malha_municipal.geojson`).
        label: Identificação para mensagens (caminho relativo à Bronze).
        regras: Regras de `silver.geometria` (campo do código, tipos aceitos, caixa e teto de bytes).
        nomes: Nome de cada município por código, só para enriquecer as mensagens de erro.

    Returns:
        DataFrame `cod_municipio`, `geometria_geojson` com uma linha por feature, na ordem do arquivo (códigos
        repetidos ou fora de `silver.municipio` são apontados depois, pela validação da camada).

    Raises:
        MalhaFormatError: Se o arquivo passar do teto (sem decodificar), não for JSON válido (ou for aninhado demais
            para decodificar), não for uma `FeatureCollection` com features, ou se uma feature tiver código inválido,
            tipo de geometria não aceito ou coordenada fora do formato, não finita (`NaN`, `Infinity`, `1e400`) ou fora
            da caixa (a mensagem nomeia a feature e o município).
    """
    document = _load(path, label, regras.max_bytes)
    if not isinstance(document, dict) or document.get("type") != "FeatureCollection":
        raise MalhaFormatError(f"{label}: esperado um GeoJSON com type = 'FeatureCollection'")
    features = document.get("features")
    if not isinstance(features, list) or not features:
        raise MalhaFormatError(f"{label}: a FeatureCollection não tem features")
    records = [_record(feature, index, label, regras, nomes or {}) for index, feature in enumerate(features)]
    logger.debug("%s: %d features lidas", label, len(records))
    return pd.DataFrame.from_records(records, columns=list(COLUNAS))


def canonical_json(value: Any) -> str:
    """Serialização canônica de um objeto JSON (chaves ordenadas, sem espaços).

    Args:
        value: Objeto serializável.

    Returns:
        O texto JSON canônico (o mesmo para o mesmo objeto, em qualquer execução).
    """
    return json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _load(path: Path, label: str, max_bytes: int) -> Any:
    """Confere o tamanho (antes de ler) e decodifica o JSON (`NaN`/`Infinity` viram `float` não finito)."""
    try:
        size = path.stat().st_size
        if size > max_bytes:
            raise MalhaFormatError(
                f"{label}: o arquivo tem {size} bytes, acima do teto silver.geometria.max_bytes ({max_bytes}); "
                "não foi decodificado"
            )
        with path.open("rb") as handle:
            content = handle.read(max_bytes + 1)
    except OSError as exc:
        raise MalhaFormatError(f"{label}: não foi possível ler o arquivo ({exc})") from exc
    if len(content) > max_bytes:  # o arquivo cresceu entre o stat e a leitura
        raise MalhaFormatError(f"{label}: o arquivo passou do teto silver.geometria.max_bytes ({max_bytes})")
    try:
        return json.loads(content.decode("utf-8-sig"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, json.JSONDecodeError, ValueError) as exc:
        raise MalhaFormatError(f"{label}: não é um JSON válido ({exc})") from exc
    except RecursionError as exc:
        raise MalhaFormatError(f"{label}: não é um JSON válido (aninhamento profundo demais para decodificar)") from exc


def _reject_constant(name: str) -> float:
    """`parse_constant` do `json.loads`: decodifica `NaN`, `Infinity` e `-Infinity` como `float` não finito.

    O valor não é aceito: segue até `_position_problem`, que o rejeita como "coordenada não finita" nomeando a feature
    e o município (decisão 54 de `lauda/09_registro_decisoes.md`). Fora das coordenadas, a serialização canônica
    (`allow_nan=False`) o recusa, também nomeando o município.

    Args:
        name: Constante encontrada pelo decodificador (`NaN`, `Infinity` ou `-Infinity`).

    Returns:
        O `float` correspondente (`nan`, `inf` ou `-inf`).
    """
    return float(name)


def _record(
    feature: Any, index: int, label: str, regras: GeometriaConfig, nomes: Mapping[str, str]
) -> tuple[str, str]:
    """Valida uma feature e devolve (código, geometria canônica)."""
    where = f"{label}, feature {index}"
    if not isinstance(feature, dict) or not isinstance(feature.get("properties"), dict):
        raise MalhaFormatError(f"{where}: esperado objeto Feature com 'properties'")
    try:
        code = normalize_cod_municipio(feature["properties"].get(regras.campo_codigo))
    except CodeError as exc:
        raise MalhaFormatError(f"{where}: propriedade '{regras.campo_codigo}' inválida ({exc})") from exc
    municipio = f"município {code}" + (f" ({nomes[code]})" if code in nomes else "")
    geometry = feature.get("geometry")
    if not isinstance(geometry, dict):
        raise MalhaFormatError(f"{where}, {municipio}: feature sem geometria")
    kind = geometry.get("type")
    if kind not in regras.tipos_aceitos:
        raise MalhaFormatError(
            f"{where}, {municipio}: geometria do tipo {kind!r}; aceitos: {list(regras.tipos_aceitos)}"
        )
    problem = _coordinates_problem(kind, geometry.get("coordinates"), regras.bbox)
    if problem:
        raise MalhaFormatError(f"{where}, {municipio}: {problem}")
    try:
        return code, canonical_json(geometry)
    except (ValueError, RecursionError) as exc:  # não finito ou aninhado demais fora das coordenadas
        raise MalhaFormatError(
            f"{where}, {municipio}: geometria não serializável de forma canônica ({exc.__class__.__name__}: {exc})"
        ) from exc


def _coordinates_problem(kind: str, coordinates: Any, bbox: CaixaGeografica) -> str | None:
    """Descreve o primeiro problema das coordenadas de um `Polygon`/`MultiPolygon` (ou `None` se estão válidas)."""
    polygons = [coordinates] if kind == "Polygon" else coordinates
    if not isinstance(polygons, list) or not polygons:
        return f"coordenadas de {kind} vazias ou malformadas"
    for polygon in polygons:
        if not isinstance(polygon, list) or not polygon:
            return f"polígono sem anéis em {kind}"
        for ring in polygon:
            if not isinstance(ring, list) or len(ring) < _MIN_RING_POSITIONS:
                return f"anel com menos de {_MIN_RING_POSITIONS} posições"
            for position in ring:
                problem = _position_problem(position, bbox)
                if problem:
                    return problem
    return None


def _position_problem(position: Any, bbox: CaixaGeografica) -> str | None:
    """Exige o par [lon, lat] numérico, finito e dentro da caixa."""
    if (
        not isinstance(position, list)
        or len(position) != _POSITION_SIZE
        or not all(isinstance(value, int | float) and not isinstance(value, bool) for value in position)
    ):
        return f"posição {position!r} não é um par numérico [lon, lat]"
    lon, lat = float(position[0]), float(position[1])
    if not (math.isfinite(lon) and math.isfinite(lat)):
        return f"coordenada não finita {position!r}"
    if not bbox.contem(lon, lat):
        return (
            f"coordenada {position!r} fora da caixa do Pará (lon {bbox.lon_min} a {bbox.lon_max}, "
            f"lat {bbox.lat_min} a {bbox.lat_max})"
        )
    return None
