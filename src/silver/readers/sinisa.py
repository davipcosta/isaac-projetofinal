"""Leitor da planilha de indicadores de água por município do SINISA, direto do zip da Bronze.

O zip **não** é extraído: o membro esperado (`sources.<fonte>.expected_member`, nome comparado em Unicode NFC) é lido
para a memória com `zipfile` e aberto com `openpyxl` em modo somente leitura e `data_only=True` (valores, nunca
fórmulas ou macros; nada do arquivo é executado).

Layout da aba `Atendimento` (verificado em 2026-12-01): título nas linhas 1–7, nomes das colunas na linha 8
(`silver.sinisa.linha_cabecalho`), uma linha de unidades (`Percentual`, com o código vazio) e uma linha de rótulos
técnicos (`cod_IBGE`, `CAD0002`, `IAG0004`…) antes dos dados. Essas linhas e as de outras UFs são descartadas pelo
filtro de UF; o código do município é normalizado **só depois** do filtro, de modo que os rótulos técnicos nunca
chegam à conversão.
"""

from __future__ import annotations

import io
import logging
import zipfile
from pathlib import Path
from typing import Any

import openpyxl
import pandas as pd

from src.bronze.checks import member_names, nfc
from src.config import SinisaConfig
from src.silver.codes import CodeError, normalize_cod_municipio, normalize_text

logger = logging.getLogger(__name__)

SINISA_COLUMNS: tuple[str, ...] = ("linha", "cod_municipio", "municipio", "natureza", "prestador", "sigla", "pct_bruto")
"""Colunas do DataFrame devolvido por `read_atendimento` (`linha` = número da linha na planilha)."""


class SinisaFormatError(ValueError):
    """Zip, membro, aba, cabeçalho ou célula do SINISA fora do esperado."""


def read_member(zip_path: Path, member: str, *, label: str, max_bytes: int | None = None) -> bytes:
    """Lê para a memória os bytes de um membro do zip, sem extrair nada para o disco.

    Args:
        zip_path: Zip da Bronze.
        member: Caminho completo do membro (comparado em NFC).
        label: Identificação para mensagens.
        max_bytes: Teto do tamanho descompactado declarado do membro (`silver.sinisa.max_bytes_membro`); `None`
            não limita. O tamanho é conferido **antes** de descompactar, e a leitura também é interrompida se os
            bytes descompactados passarem do teto (cabeçalho do zip mentindo).

    Returns:
        Os bytes descompactados do membro.

    Raises:
        SinisaFormatError: Se o zip for inválido, não contiver o membro ou o membro passar do teto.
    """
    try:
        with zipfile.ZipFile(zip_path) as archive:
            info = member_names(archive).get(nfc(member))
            if info is None:
                raise SinisaFormatError(f"{label}: o zip não contém o membro {member!r}")
            if max_bytes is None:
                return archive.read(info)
            if info.file_size > max_bytes:
                raise SinisaFormatError(
                    f"{label}: o membro {member!r} tem {info.file_size} bytes descompactados, acima do teto "
                    f"silver.sinisa.max_bytes_membro = {max_bytes}"
                )
            with archive.open(info) as handle:
                content = handle.read(max_bytes + 1)
            # Defesa em profundidade, inalcançável com o `zipfile` da stdlib: o `ZipExtFile` nunca devolve mais que o
            # `file_size` declarado (já conferido acima) e acusa CRC/`BadZipFile` se o cabeçalho mentir. Só outra
            # implementação de zip chegaria aqui; por isso o ramo fica fora da cobertura (ressalva O1 da Silver).
            if len(content) > max_bytes:  # pragma: no cover
                raise SinisaFormatError(
                    f"{label}: o membro {member!r} passou do teto silver.sinisa.max_bytes_membro = {max_bytes} "
                    "ao ser descompactado"
                )
            return content
    except (zipfile.BadZipFile, OSError) as exc:
        raise SinisaFormatError(f"{label}: zip ilegível ({exc})") from exc


def read_atendimento(content: bytes, config: SinisaConfig, *, uf_sigla: str, label: str) -> pd.DataFrame:
    """Lê as linhas da UF do recorte na aba de atendimento da planilha.

    Args:
        content: Bytes do `.xlsx` (membro do zip).
        config: Regras do SINISA (aba, linha do cabeçalho, nomes das colunas).
        uf_sigla: Sigla da UF mantida (as demais linhas são descartadas).
        label: Identificação para mensagens.

    Returns:
        DataFrame com `SINISA_COLUMNS`, uma linha por município da UF, na ordem da planilha. Textos em NFC e sem
        espaços extras (a sigla vazia vira `None`); `pct_bruto` mantém o valor da célula (número ou texto).

    Raises:
        SinisaFormatError: Se faltar a aba ou uma coluna, se um código da UF for inválido ou repetido.
    """
    try:
        workbook = openpyxl.load_workbook(io.BytesIO(content), read_only=True, data_only=True)
    except Exception as exc:  # openpyxl levanta vários tipos (zip, XML, chave ausente) para arquivo inválido
        raise SinisaFormatError(f"{label}: planilha ilegível ({type(exc).__name__}: {exc})") from exc
    try:
        if config.aba not in workbook.sheetnames:
            raise SinisaFormatError(f"{label}: aba {config.aba!r} não encontrada (abas: {workbook.sheetnames})")
        rows = workbook[config.aba].iter_rows(min_row=config.linha_cabecalho, values_only=True)
        header = next(rows, None)
        positions = _column_positions(header, config, label)
        records = [
            _record(row, positions, config.linha_cabecalho + offset, label)
            for offset, row in enumerate(rows, start=1)
            if _cell_text(_cell(row, positions["uf"])) == uf_sigla
        ]
    finally:
        workbook.close()
    # dtype=object: no pandas 3 as colunas de texto viriam como StringDtype(na_value=nan) e a célula vazia (None)
    # viraria nan (float); com object, o vazio continua None e as regras de "sigla vazia → NULL" se aplicam.
    frame = pd.DataFrame(records, columns=list(SINISA_COLUMNS), dtype=object)
    repeated = sorted(set(frame.loc[frame["cod_municipio"].duplicated(), "cod_municipio"]))
    if repeated:
        raise SinisaFormatError(f"{label}: municípios repetidos na UF {uf_sigla}: {repeated}")
    logger.debug("%s: %d linhas da UF %s", label, len(frame), uf_sigla)
    return frame


def _column_positions(header: tuple[Any, ...] | None, config: SinisaConfig, label: str) -> dict[str, int]:
    """Posição de cada coluna configurada no cabeçalho (nomes comparados normalizados)."""
    names = [normalize_text(str(cell)) if cell is not None else "" for cell in (header or ())]
    positions: dict[str, int] = {}
    missing: list[str] = []
    for role, wanted in config.colunas.__dict__.items():
        target = normalize_text(wanted)
        if target in names:
            positions[role] = names.index(target)
        else:
            missing.append(wanted)
    if missing:
        raise SinisaFormatError(
            f"{label}: colunas ausentes no cabeçalho (linha {config.linha_cabecalho}) da aba {config.aba!r}: {missing}"
        )
    return positions


def _cell(row: tuple[Any, ...], position: int) -> Any:
    """Valor da célula (linhas curtas do modo somente leitura contam como vazias)."""
    return row[position] if position < len(row) else None


def _cell_text(value: Any) -> str | None:
    """Texto normalizado de uma célula, ou `None` se vazia."""
    if value is None:
        return None
    text = normalize_text(str(value))
    return text or None


def _record(row: tuple[Any, ...], positions: dict[str, int], line: int, label: str) -> tuple[Any, ...]:
    """Converte uma linha da UF no registro de `SINISA_COLUMNS`."""
    try:
        code = normalize_cod_municipio(_cell(row, positions["cod_municipio"]))
    except CodeError as exc:
        raise SinisaFormatError(f"{label}, linha {line}: {exc}") from exc
    raw_pct = _cell(row, positions["pct_dom_atendidos"])
    return (
        line,
        code,
        _cell_text(_cell(row, positions["municipio"])),
        _cell_text(_cell(row, positions["natureza"])),
        _cell_text(_cell(row, positions["prestador"])),
        _cell_text(_cell(row, positions["sigla"])),
        raw_pct.strip() if isinstance(raw_pct, str) else raw_pct,
    )
