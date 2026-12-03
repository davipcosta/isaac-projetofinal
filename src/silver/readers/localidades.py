"""Leitor da API de Localidades do IBGE (lista JSON de municípios da UF)."""

from __future__ import annotations

import json
import logging
from collections.abc import Mapping
from pathlib import Path

import pandas as pd

from src.silver.codes import CodeError, normalize_cod_municipio, normalize_text

logger = logging.getLogger(__name__)


class LocalidadesFormatError(ValueError):
    """Arquivo da API de Localidades com estrutura ou código inesperado."""


def read_municipios(path: Path, *, label: str, uf_codigo: str) -> pd.DataFrame:
    """Lê os municípios (código IBGE e nome) da resposta da API de Localidades.

    Args:
        path: Arquivo da Bronze (`ibge_municipios.json`).
        label: Identificação para mensagens (caminho relativo à Bronze).
        uf_codigo: Prefixo de 2 dígitos que todo código deve ter (UF do recorte).

    Returns:
        DataFrame `cod_municipio` (texto de 7 dígitos) e `nome_municipio` (NFC, sem espaços extras), ordenado pelo
        código.

    Raises:
        LocalidadesFormatError: Se o JSON não for uma lista de objetos com `id` e `nome`, se algum código for
            inválido, de outra UF ou repetido.
    """
    try:
        items = json.loads(path.read_bytes().decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise LocalidadesFormatError(f"{label}: não é um JSON legível ({exc})") from exc
    if not isinstance(items, list) or not items:
        raise LocalidadesFormatError(f"{label}: esperado lista JSON não vazia de municípios")
    records = [_record(item, index, label) for index, item in enumerate(items)]
    frame = pd.DataFrame.from_records(records, columns=["cod_municipio", "nome_municipio"])
    other_uf = sorted(code for code in frame["cod_municipio"] if not code.startswith(uf_codigo))
    if other_uf:
        raise LocalidadesFormatError(f"{label}: códigos fora da UF {uf_codigo}: {other_uf}")
    repeated = sorted(set(frame.loc[frame["cod_municipio"].duplicated(), "cod_municipio"]))
    if repeated:
        raise LocalidadesFormatError(f"{label}: códigos de município repetidos: {repeated}")
    logger.debug("%s: %d municípios lidos", label, len(frame))
    return frame.sort_values("cod_municipio", ignore_index=True)


def _record(item: object, index: int, label: str) -> tuple[str, str]:
    """Converte um item da lista em (código, nome)."""
    if not isinstance(item, Mapping) or "id" not in item or not isinstance(item.get("nome"), str):
        raise LocalidadesFormatError(f"{label}, item {index}: esperado objeto com 'id' e 'nome'")
    try:
        code = normalize_cod_municipio(item["id"])
    except CodeError as exc:
        raise LocalidadesFormatError(f"{label}, item {index}: {exc}") from exc
    name = normalize_text(item["nome"])
    if not name:
        raise LocalidadesFormatError(f"{label}, item {index}: nome vazio")
    return code, name
