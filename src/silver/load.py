"""Carga do esquema `silver`: DDL versionado (`schema.sql`) e inserção das linhas em ordem de dependência.

Tudo roda na transação aberta pelo chamador (`src.silver.run`): o DDL começa com
`DROP SCHEMA IF EXISTS silver CASCADE`, então cada execução reconstrói o esquema do zero e, se algo falhar, o
`ROLLBACK` devolve o esquema anterior intacto (o DDL do PostgreSQL é transacional). As linhas são inseridas a partir de
DataFrames expostos como tabelas temporárias (`src.utils.db.register_frame`), ordenadas pela chave primária; os ids
substitutos (`id_natureza`, `id_prestador`) saem de `ROW_NUMBER()` sobre a chave natural ordenada com collation `C`
(byte a byte, independente do idioma do servidor), logo são os mesmos em toda execução.
"""

from __future__ import annotations

import logging
from pathlib import Path

import pandas as pd

from src.silver.build import SilverInput
from src.utils.db import Connection, execute, register_frame, scalar, unregister_frame

logger = logging.getLogger(__name__)

SCHEMA_FILE: Path = Path(__file__).resolve().with_name("schema.sql")
"""DDL versionado do esquema `silver` (código do projeto, não dado)."""

SILVER_TABLES: tuple[str, ...] = (
    "municipio",
    "municipio_geometria",
    "forma_abastecimento_agua",
    "censo_domicilio_agua",
    "tipo_esgotamento",
    "censo_domicilio_esgoto",
    "faixa_idade_obito",
    "obito_infantil",
    "nascido_vivo",
    "natureza_juridica",
    "prestador_agua",
    "municipio_prestador_agua",
    "sinisa_atendimento_agua",
)
"""As 13 tabelas da Silver, em ordem de dependência (referenciadas antes de quem as referencia)."""


class SilverLoadError(RuntimeError):
    """Uma inserção gravou um número de linhas diferente do esperado (junção por chave natural perdeu linhas)."""


def apply_schema(con: Connection) -> None:
    """Executa o DDL do esquema `silver` (apaga e recria o esquema).

    Args:
        con: Conexão com transação aberta.
    """
    execute(con, SCHEMA_FILE.read_text(encoding="utf-8"))


def load_tables(con: Connection, data: SilverInput, *, ano_referencia: int) -> dict[str, int]:
    """Insere as linhas de todas as tabelas, em ordem de dependência.

    Args:
        con: Conexão com transação aberta e esquema recém-criado.
        data: Linhas produzidas por `build_input`.
        ano_referencia: Ano de referência do SINISA gravado nos vínculos e no indicador.

    Returns:
        Linhas inseridas por tabela.

    Raises:
        SilverLoadError: Se alguma inserção gravar menos ou mais linhas do que as preparadas.
        DatabaseError: Se uma restrição (PK, FK, CHECK, NOT NULL) for violada.
    """
    sinisa = data.sinisa
    atendimento = data.sinisa.atendimento.assign(
        pct_dom_atendidos=pd.array(data.sinisa.atendimento["pct_dom_atendidos"].to_list(), dtype="Float64")
    )
    steps: list[tuple[str, pd.DataFrame, str]] = [
        ("municipio", data.municipios,
         "SELECT cod_municipio, nome_municipio FROM src ORDER BY cod_municipio"),
        ("municipio_geometria", data.geometria.geometrias,
         "SELECT cod_municipio, geometria_geojson FROM src ORDER BY cod_municipio"),
        ("forma_abastecimento_agua", data.agua.categorias,
         "SELECT codigo, descricao, marcada FROM src ORDER BY codigo"),
        ("censo_domicilio_agua", data.agua.domicilios,
         "SELECT cod_municipio, codigo, domicilios FROM src ORDER BY cod_municipio, codigo"),
        ("tipo_esgotamento", data.esgoto.categorias,
         "SELECT codigo, descricao, marcada FROM src ORDER BY codigo"),
        ("censo_domicilio_esgoto", data.esgoto.domicilios,
         "SELECT cod_municipio, codigo, domicilios FROM src ORDER BY cod_municipio, codigo"),
        ("faixa_idade_obito", data.obitos.faixas,
         "SELECT codigo, descricao, componente, idade_min_dias, idade_max_dias FROM src ORDER BY codigo"),
        ("obito_infantil", data.obitos.obitos,
         "SELECT cod_municipio, ano, codigo, obitos FROM src ORDER BY cod_municipio, ano, codigo"),
        ("nascido_vivo", data.nascidos,
         "SELECT cod_municipio, ano, nascidos_vivos FROM src ORDER BY cod_municipio, ano"),
        ("natureza_juridica", sinisa.naturezas,
         'SELECT ROW_NUMBER() OVER (ORDER BY descricao COLLATE "C"), descricao FROM src ORDER BY descricao COLLATE "C"'),
        ("prestador_agua", sinisa.prestadores,
         'SELECT ROW_NUMBER() OVER (ORDER BY p.nome COLLATE "C", COALESCE(p.cod_municipio_sede, \'\')), p.nome, p.sigla, '
         "n.id_natureza, p.cod_municipio_sede FROM src AS p "
         "JOIN silver.natureza_juridica AS n ON n.descricao = p.natureza "
         "ORDER BY p.nome COLLATE \"C\", COALESCE(p.cod_municipio_sede, '')"),
        ("municipio_prestador_agua", sinisa.vinculos,
         f"SELECT v.cod_municipio, p.id_prestador, {int(ano_referencia)} FROM src AS v "
         "JOIN silver.prestador_agua AS p ON p.nome = v.nome "
         "AND p.cod_municipio_sede IS NOT DISTINCT FROM v.cod_municipio_sede "
         "ORDER BY v.cod_municipio, p.id_prestador"),
        ("sinisa_atendimento_agua", atendimento,
         f"SELECT cod_municipio, {int(ano_referencia)}, CAST(pct_dom_atendidos AS DECIMAL(5,2)), status_calculo "
         "FROM src ORDER BY cod_municipio"),
    ]
    counts: dict[str, int] = {}
    for table, frame, select in steps:
        counts[table] = _insert(con, table, frame, select)
    return counts


def _insert(con: Connection, table: str, frame: pd.DataFrame, select: str) -> int:
    """Insere `select` (sobre a tabela temporária `src` = `frame`) em `silver.<table>` e confere o número de linhas."""
    register_frame(con, "src", frame)
    # Sem `finally`: se o INSERT violar uma restrição, a transação fica abortada e o DROP levantaria
    # InFailedSqlTransaction, escondendo a causa. A tabela temporária some com a conexão, que o chamador fecha.
    execute(con, f"INSERT INTO silver.{table} {select}")
    unregister_frame(con, "src")
    inserted = scalar(con, f"SELECT COUNT(*) FROM silver.{table}")
    if inserted != len(frame):
        raise SilverLoadError(f"silver.{table}: {inserted} linhas gravadas, {len(frame)} preparadas")
    logger.info("silver.%s: %d linhas", table, inserted)
    return int(inserted)
