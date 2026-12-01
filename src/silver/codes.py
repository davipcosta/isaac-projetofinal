"""Normalização de códigos e textos comuns às fontes da Silver.

O código IBGE do município é a chave que liga as três fontes. Cada fonte o entrega de um jeito: texto no SIDRA
(`"1500107"`), inteiro na API de Localidades (`1500107`) e inteiro, float ou texto na planilha do SINISA
(`1500107`, `1500107.0`). Aqui ele vira sempre o texto de 7 dígitos. Não há preenchimento com zeros à esquerda:
um código de 6 dígitos (o formato sem dígito verificador usado por outros sistemas) é rejeitado, e não "corrigido".
"""

from __future__ import annotations

import math
import re
import unicodedata
from typing import Any

COD_MUNICIPIO_DIGITS: int = 7
"""Número de dígitos do código IBGE de município."""

_DIGITS_RE = re.compile(r"[0-9]+")
_INTEGRAL_FLOAT_TEXT_RE = re.compile(r"([0-9]+)\.0+")
_SPACES_RE = re.compile(r"\s+")


class CodeError(ValueError):
    """Valor que não pode ser lido como código IBGE de município de 7 dígitos."""


def normalize_cod_municipio(value: Any) -> str:
    """Converte um código de município (int, float integral ou texto) no texto de 7 dígitos.

    Args:
        value: Código como veio da fonte (`1500107`, `1500107.0`, `"1500107"`, `" 1500107.0 "`).

    Returns:
        O código como texto de 7 dígitos (`"1500107"`).

    Raises:
        CodeError: Se o valor for vazio, booleano, não integral, negativo ou não tiver exatamente 7 dígitos.
    """
    text = _integral_text(value)
    if len(text) != COD_MUNICIPIO_DIGITS:
        raise CodeError(f"código de município deve ter {COD_MUNICIPIO_DIGITS} dígitos, recebido: {value!r}")
    return text


def _integral_text(value: Any) -> str:
    """Texto só com dígitos de um valor inteiro (int, float integral ou texto equivalente)."""
    if isinstance(value, bool) or value is None:
        raise CodeError(f"código de município inválido: {value!r}")
    if isinstance(value, int):
        if value < 0:
            raise CodeError(f"código de município negativo: {value!r}")
        return str(value)
    if isinstance(value, float):
        if not math.isfinite(value) or not value.is_integer() or value < 0:
            raise CodeError(f"código de município não inteiro: {value!r}")
        return str(int(value))
    if isinstance(value, str):
        text = value.strip()
        if _DIGITS_RE.fullmatch(text):
            return text
        match = _INTEGRAL_FLOAT_TEXT_RE.fullmatch(text)
        if match:
            return match.group(1)
    raise CodeError(f"código de município inválido: {value!r}")


def normalize_text(value: str) -> str:
    """Normaliza um texto para comparação e chave natural: Unicode NFC, `strip` e espaços internos colapsados.

    Caixa e acentos são preservados.

    Args:
        value: Texto original.

    Returns:
        O texto normalizado.
    """
    return _SPACES_RE.sub(" ", unicodedata.normalize("NFC", value)).strip()
