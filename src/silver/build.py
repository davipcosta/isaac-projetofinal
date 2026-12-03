"""Leitura e transformação das fontes da Bronze em memória, antes de qualquer escrita no banco.

`build_input` lê os arquivos já conferidos por `verify_bronze`, aplica os leitores e as transformações e devolve
tudo o que a carga precisa. Como nada aqui toca o DuckDB, qualquer erro nos dados interrompe a camada com o esquema
`silver` anterior intacto.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import pandas as pd

from src.config import Config
from src.silver.bronze_input import BronzeFile, files_of
from src.silver.readers.localidades import read_municipios
from src.silver.readers.malha import read_malha
from src.silver.readers.sidra import read_sidra
from src.silver.readers.sinisa import read_atendimento, read_member
from src.silver.transform import (
    CensoTables,
    GeometriaTables,
    ObitosTables,
    SinisaTables,
    censo_tables,
    geometria_tables,
    nascidos_table,
    obitos_tables,
    sidra_names,
    sinisa_tables,
)

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class SilverInput:
    """Todas as linhas da Silver, prontas para a carga, e as referências usadas só nas validações.

    Attributes:
        municipios: `cod_municipio`, `nome_municipio`.
        agua: Tabelas do Censo (água).
        esgoto: Tabelas do Censo (esgoto).
        obitos: Tabelas de óbitos infantis.
        nascidos: `cod_municipio`, `ano`, `nascidos_vivos`.
        sinisa: Tabelas do SINISA.
        geometria: Geometrias da malha municipal e códigos de todas as features (validação de cobertura).
        nomes_fontes: `fonte`, `cod_municipio`, `nome` — nomes de município como cada fonte escreve (conferência).
        anos_registro_civil: Anos dos arquivos do Registro Civil (para a validação de cobertura).
        bronze: Arquivos da Bronze lidos, com caminho relativo.
    """

    municipios: pd.DataFrame
    agua: CensoTables
    esgoto: CensoTables
    obitos: ObitosTables
    nascidos: pd.DataFrame
    sinisa: SinisaTables
    geometria: GeometriaTables
    nomes_fontes: pd.DataFrame
    anos_registro_civil: tuple[int, ...]
    bronze: tuple[BronzeFile, ...]


def build_input(config: Config, files: list[BronzeFile]) -> SilverInput:
    """Lê e transforma as fontes da Bronze.

    Args:
        config: Configuração validada.
        files: Arquivos conferidos por `verify_bronze`.

    Returns:
        As linhas de todas as tabelas e as referências de validação.

    Raises:
        SidraFormatError, LocalidadesFormatError, SinisaFormatError, MalhaFormatError, SilverDataError: Quando os
            dados contrariam as regras configuradas (a mensagem nomeia arquivo e célula ou município).
    """
    silver = config.silver
    municipios_file = files_of(files, "ibge_municipios")[0]
    municipios = read_municipios(
        municipios_file.path, label=municipios_file.relative_path, uf_codigo=silver.uf_codigo
    )
    known = set(municipios["cod_municipio"])
    logger.info("Silver: %d municípios na API de Localidades", len(municipios))

    agua_raw = _read_single(files, silver.censo_agua.fonte, silver.censo_agua.tabela_sidra, config,
                            silver.censo_agua.campo_categoria, silver.censo_agua.campo_rotulo)
    esgoto_raw = _read_single(files, silver.censo_esgoto.fonte, silver.censo_esgoto.tabela_sidra, config,
                              silver.censo_esgoto.campo_categoria, silver.censo_esgoto.campo_rotulo)
    obitos_raw = _read_annual(files, silver.obitos.fonte, silver.obitos.tabela_sidra, config,
                              silver.obitos.campo_categoria, silver.obitos.campo_rotulo)
    nascidos_raw = _read_annual(files, silver.nascidos.fonte, silver.nascidos.tabela_sidra, config, None, None)

    sinisa_file = files_of(files, silver.sinisa.fonte)[0]
    member = sinisa_file.expected_member or ""
    content = read_member(
        sinisa_file.path, member, label=sinisa_file.relative_path, max_bytes=silver.sinisa.max_bytes_membro
    )
    sinisa_label = f"{sinisa_file.relative_path} › {member.rsplit('/', 1)[-1]} › {silver.sinisa.aba}"
    sinisa_raw = read_atendimento(content, silver.sinisa, uf_sigla=silver.uf_sigla, label=sinisa_label)

    malha_file = files_of(files, silver.geometria.fonte)[0]
    nomes = dict(zip(municipios["cod_municipio"], municipios["nome_municipio"], strict=True))
    malha = read_malha(malha_file.path, label=malha_file.relative_path, regras=silver.geometria, nomes=nomes)
    logger.info("%s: %d features (geometrias validadas e serializadas de forma canônica)",
                malha_file.relative_path, len(malha))

    return SilverInput(
        municipios=municipios,
        agua=censo_tables(agua_raw, silver.censo_agua, label=_label(silver.censo_agua.tabela_sidra,
                          silver.censo_agua.fonte), known=known),
        esgoto=censo_tables(esgoto_raw, silver.censo_esgoto, label=_label(silver.censo_esgoto.tabela_sidra,
                            silver.censo_esgoto.fonte), known=known),
        obitos=obitos_tables(obitos_raw, silver.obitos, label=_label(silver.obitos.tabela_sidra,
                             silver.obitos.fonte), known=known),
        nascidos=nascidos_table(nascidos_raw, label=_label(silver.nascidos.tabela_sidra, silver.nascidos.fonte),
                                known=known),
        sinisa=sinisa_tables(sinisa_raw, silver.sinisa, label=sinisa_label, known=known),
        geometria=geometria_tables(malha, known=known),
        nomes_fontes=_names(agua_raw, sinisa_raw, silver.censo_agua.fonte, silver.sinisa.fonte, silver.uf_sigla),
        anos_registro_civil=tuple(year for year, _ in obitos_raw),
        bronze=tuple(files),
    )


def _label(table: int, source_id: str) -> str:
    """Identificação de uma tabela do SIDRA nas mensagens."""
    return f"SIDRA {table} ({source_id})"


def _read_single(
    files: list[BronzeFile], source_id: str, table: int, config: Config, category: str | None, label_field: str | None
) -> pd.DataFrame:
    """Lê a fonte SIDRA de arquivo único."""
    item = files_of(files, source_id)[0]
    return read_sidra(
        item.path, label=f"SIDRA {table} ({item.relative_path})", campos=config.silver.sidra_campos,
        simbolos=config.silver.sidra_simbolos, campo_categoria=category, campo_rotulo=label_field,
    )


def _read_annual(
    files: list[BronzeFile], source_id: str, table: int, config: Config, category: str | None, label_field: str | None
) -> list[tuple[int, pd.DataFrame]]:
    """Lê os arquivos anuais de uma fonte SIDRA, na ordem dos anos."""
    frames: list[tuple[int, pd.DataFrame]] = []
    for item in sorted(files_of(files, source_id), key=lambda f: f.year or 0):
        frame = read_sidra(
            item.path, label=f"SIDRA {table} ({item.relative_path})", campos=config.silver.sidra_campos,
            simbolos=config.silver.sidra_simbolos, campo_categoria=category, campo_rotulo=label_field,
        )
        frames.append((item.year or 0, frame))
    return frames


def _names(sidra: pd.DataFrame, sinisa: pd.DataFrame, sidra_id: str, sinisa_id: str, uf_sigla: str) -> pd.DataFrame:
    """Nomes de município como o SIDRA (Censo) e o SINISA os escrevem, para conferência com a API de Localidades."""
    sidra_part = sidra_names(sidra, uf_sigla).assign(fonte=sidra_id)
    sinisa_part = sinisa[["cod_municipio", "municipio"]].rename(columns={"municipio": "nome"}).assign(fonte=sinisa_id)
    return pd.concat([sidra_part, sinisa_part], ignore_index=True)[["fonte", "cod_municipio", "nome"]]
