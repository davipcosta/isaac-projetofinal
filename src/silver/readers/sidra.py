"""Leitor genérico do JSON da API SIDRA (`/values`): cabeçalho, símbolos e tipos.

Formato: lista JSON em que o item 0 é o cabeçalho (rótulo de cada campo) e os demais são as linhas de dados, com
todos os valores como texto. Regras (seção `silver` do `config.yaml`):

- o item 0 é descartado depois de conferir que tem os campos usados;
- o código do município vira texto de 7 dígitos (`src.silver.codes`);
- o valor numérico vira inteiro; um símbolo listado em `silver.sidra_simbolos` (`-` = zero absoluto) vira o valor
  configurado; **qualquer outro** valor (`..`, `...`, `X`, número com vírgula, negativo) interrompe a leitura com um
  erro que lista tabela, arquivo, município, categoria e símbolo de cada célula.
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Mapping
from pathlib import Path
from typing import Any

import pandas as pd

from src.config import SidraCampos
from src.silver.codes import CodeError, normalize_cod_municipio

logger = logging.getLogger(__name__)

SIDRA_COLUMNS: tuple[str, ...] = ("cod_municipio", "nome_bruto", "ano", "categoria", "rotulo", "valor")
"""Colunas do DataFrame devolvido por `read_sidra`."""

_COUNT_RE = re.compile(r"[0-9]+")
_MAX_LISTED: int = 20


class SidraFormatError(ValueError):
    """Arquivo do SIDRA com estrutura, código ou valor inesperado."""


def read_sidra(
    path: Path,
    *,
    label: str,
    campos: SidraCampos,
    simbolos: Mapping[str, int],
    campo_categoria: str | None = None,
    campo_rotulo: str | None = None,
) -> pd.DataFrame:
    """Lê um JSON do SIDRA em formato longo, já tipado.

    Args:
        path: Arquivo da Bronze.
        label: Identificação para mensagens (ex.: `SIDRA 6805 (censo2022_esgoto/censo2022_esgoto.json)`).
        campos: Campos de município, ano e valor.
        simbolos: Símbolos não numéricos aceitos e o valor em que viram.
        campo_categoria: Campo do código da categoria (ex.: `D4C`); `None` quando a tabela não tem categoria.
        campo_rotulo: Campo do rótulo da categoria (ex.: `D4N`).

    Returns:
        DataFrame com `SIDRA_COLUMNS`: `cod_municipio` (texto de 7 dígitos), `nome_bruto` (nome do município como
        veio, só para conferência), `ano` (int), `categoria` (int ou
        `None`), `rotulo` (texto ou `None`) e `valor` (int).

    Raises:
        SidraFormatError: Se o JSON não tiver o formato do SIDRA, faltar campo, um código for inválido, houver
            linha repetida (município, ano, categoria) ou algum valor não for numérico nem símbolo aceito.
    """
    rows = _load_rows(path, label)
    fields = [campos.municipio, campos.nome_municipio, campos.ano, campos.valor, *(f for f in (campo_categoria, campo_rotulo) if f)]
    _check_header(rows[0], fields, label)
    records: list[tuple[str, str, int, int | None, str | None, int]] = []
    bad_values: list[str] = []
    for index, row in enumerate(rows[1:], start=1):
        record, bad = _parse_row(row, index, label, campos, simbolos, campo_categoria, campo_rotulo)
        if bad:
            bad_values.append(bad)
        else:
            records.append(record)
    if bad_values:
        listed = "; ".join(bad_values[:_MAX_LISTED])
        more = f" (e mais {len(bad_values) - _MAX_LISTED})" if len(bad_values) > _MAX_LISTED else ""
        raise SidraFormatError(f"{label}: {len(bad_values)} valor(es) não numérico(s) não previsto(s): {listed}{more}")
    frame = pd.DataFrame.from_records(records, columns=list(SIDRA_COLUMNS))
    _check_duplicates(frame, label)
    logger.debug("%s: %d linhas de dados lidas", label, len(frame))
    return frame


def _load_rows(path: Path, label: str) -> list[Mapping[str, Any]]:
    """Lê o JSON e exige lista de objetos com cabeçalho e ao menos uma linha de dados."""
    try:
        rows = json.loads(path.read_bytes().decode("utf-8-sig"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise SidraFormatError(f"{label}: não é um JSON legível ({exc})") from exc
    if not isinstance(rows, list) or len(rows) < 2 or not all(isinstance(row, Mapping) for row in rows):
        raise SidraFormatError(f"{label}: esperado lista JSON de objetos com cabeçalho e linhas de dados")
    return rows


def _check_header(header: Mapping[str, Any], fields: list[str], label: str) -> None:
    """Exige que o cabeçalho (item 0) declare todos os campos usados."""
    missing = [field for field in fields if field not in header]
    if missing:
        raise SidraFormatError(f"{label}: cabeçalho (linha 0) sem os campos {missing}")


def _parse_row(
    row: Mapping[str, Any],
    index: int,
    label: str,
    campos: SidraCampos,
    simbolos: Mapping[str, int],
    campo_categoria: str | None,
    campo_rotulo: str | None,
) -> tuple[tuple[str, str, int, int | None, str | None, int], str | None]:
    """Converte uma linha de dados; devolve (registro, descrição do valor inválido ou `None`)."""
    try:
        cod = normalize_cod_municipio(_field(row, campos.municipio, index, label))
        ano = int(_digits(_field(row, campos.ano, index, label), campos.ano, index, label))
        categoria = (
            int(_digits(_field(row, campo_categoria, index, label), campo_categoria, index, label))
            if campo_categoria else None
        )
    except CodeError as exc:
        raise SidraFormatError(f"{label}, linha {index}: {exc}") from exc
    rotulo = str(_field(row, campo_rotulo, index, label)) if campo_rotulo else None
    nome = str(_field(row, campos.nome_municipio, index, label))
    raw = _field(row, campos.valor, index, label)
    text = raw.strip() if isinstance(raw, str) else raw
    if isinstance(text, str) and _COUNT_RE.fullmatch(text):
        return (cod, nome, ano, categoria, rotulo, int(text)), None
    if isinstance(text, str) and text in simbolos:
        return (cod, nome, ano, categoria, rotulo, simbolos[text]), None
    where = f"município {cod}" + (f", categoria {categoria}" if categoria is not None else "") + f", ano {ano}"
    return (cod, nome, ano, categoria, rotulo, 0), f"{where}: símbolo {raw!r}"


def _field(row: Mapping[str, Any], name: str, index: int, label: str) -> Any:
    """Valor de um campo da linha, ou erro que identifica a linha."""
    if name not in row:
        raise SidraFormatError(f"{label}, linha {index}: falta o campo '{name}'")
    return row[name]


def _digits(value: Any, name: str, index: int, label: str) -> str:
    """Exige um código numérico (texto só com dígitos)."""
    text = str(value).strip()
    if not _COUNT_RE.fullmatch(text):
        raise SidraFormatError(f"{label}, linha {index}: campo '{name}' não é um código numérico: {value!r}")
    return text


def _check_duplicates(frame: pd.DataFrame, label: str) -> None:
    """Exige uma única linha por (município, ano, categoria)."""
    keys = ["cod_municipio", "ano", "categoria"]
    repeated = frame[frame.duplicated(keys, keep=False)]
    if not repeated.empty:
        sample = repeated[keys].drop_duplicates().head(_MAX_LISTED).to_dict("records")
        raise SidraFormatError(f"{label}: linhas repetidas para (município, ano, categoria): {sample}")
