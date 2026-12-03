"""Apoio aos testes da Gold: uma Silver sintética gravada **direto** no DuckDB (sem passar pela Bronze).

A Gold só lê o esquema `silver`; para testar as regras dela com controle total (NV = 0, natureza não mapeada,
sociedade de economia mista que não é a COSANPA, empates exatos na fronteira dos quartis, 144 municípios...), os
testes descrevem cada município com `Mun` e `build_silver` aplica o DDL real da Silver (`src/silver/schema.sql`) e
insere as linhas. As categorias usam os códigos reais do SIDRA (constantes deste arquivo, não lidas do config).
"""

from __future__ import annotations

import copy
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import duckdb

from src.config import Config, load_config
from src.silver.load import apply_schema as apply_silver_schema
from src.utils.db import execute, fetch_all

COSANPA: tuple[str, str | None, str] = ("Companhia de Saneamento do Pará", "COSANPA", "Sociedade de economia mista")
"""(nome, sigla, natureza) da COSANPA."""

AGUA_REDE, AGUA_POCO, AGUA_RIO = 72144, 72154, 72159
"""Formas de abastecimento usadas: só 72144 tem `rede_geral_principal = true`."""

ESG_REDE, ESG_FOSSA_SEPTICA = 72110, 72112
ESG_FOSSA_RUDIMENTAR, ESG_VALA, ESG_RIO, ESG_OUTRA, ESG_SEM_BANHEIRO = 72113, 92858, 72114, 72115, 92861
ESGOTO_PRECARIOS: frozenset[int] = frozenset({ESG_FOSSA_RUDIMENTAR, ESG_VALA, ESG_RIO, ESG_OUTRA, ESG_SEM_BANHEIRO})

FAIXA_PRECOCE, FAIXA_TARDIO, FAIXA_POS = 5923, 5931, 5935
ANOS: tuple[int, int, int] = (2021, 2022, 2023)
NATUREZAS_LOCAIS: frozenset[str] = frozenset({"Município", "Autarquia"})


GEOMETRIA_PADRAO: str = (
    '{"coordinates":[[[-48.5,-1.5],[-48.4,-1.5],[-48.4,-1.4],[-48.5,-1.4],[-48.5,-1.5]]],"type":"Polygon"}'
)
"""Geometria GeoJSON canônica gravada em `silver.municipio_geometria` para todo município sintético."""


@dataclass
class Mun:
    """Um município da Silver sintética.

    `agua`/`esgoto`: domicílios por categoria-folha. `nv`, `precoce`, `tardio`, `pos`: um valor por ano de `ANOS`,
    ou `None` para não gravar nenhuma linha. `prestadores`: (nome, sigla, natureza) de cada vínculo no SINISA.
    """

    cod: str
    nome: str
    agua: dict[int, int] = field(default_factory=lambda: {AGUA_REDE: 700, AGUA_POCO: 200, AGUA_RIO: 100})
    esgoto: dict[int, int] = field(default_factory=lambda: {
        ESG_REDE: 400, ESG_FOSSA_SEPTICA: 290, ESG_FOSSA_RUDIMENTAR: 250, ESG_VALA: 50, ESG_SEM_BANHEIRO: 10})
    nv: tuple[int, ...] | None = (800, 800, 800)
    precoce: tuple[int, ...] | None = (2, 1, 0)
    tardio: tuple[int, ...] | None = (5, 5, 5)
    pos: tuple[int, ...] | None = (3, 2, 1)
    prestadores: tuple[tuple[str, str | None, str], ...] = (COSANPA,)


def cod(i: int) -> str:
    """Código IBGE sintético válido do Pará (`15` + 5 dígitos), crescente em `i`."""
    return f"15{10000 + i:05d}"


def build_silver(path: Path, muns: Sequence[Mun]) -> None:
    """Cria (ou recria) o esquema `silver` em `path` com os municípios dados, aplicando o DDL real da Silver."""
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    try:
        apply_silver_schema(con)
        _dimensions(con)
        naturezas = sorted({nat for m in muns for _, _, nat in m.prestadores})
        for i, natureza in enumerate(naturezas, start=1):
            con.execute("INSERT INTO silver.natureza_juridica VALUES (?, ?)", [i, natureza])
        id_natureza = {n: i for i, n in enumerate(naturezas, start=1)}
        prestadores: dict[tuple[str, str | None], int] = {}
        for m in muns:
            con.execute("INSERT INTO silver.municipio VALUES (?, ?)", [m.cod, m.nome])
            con.execute("INSERT INTO silver.municipio_geometria VALUES (?, ?)", [m.cod, GEOMETRIA_PADRAO])
            for forma, n in m.agua.items():
                con.execute("INSERT INTO silver.censo_domicilio_agua VALUES (?, ?, ?)", [m.cod, forma, n])
            for tipo, n in m.esgoto.items():
                con.execute("INSERT INTO silver.censo_domicilio_esgoto VALUES (?, ?, ?)", [m.cod, tipo, n])
            if m.nv is not None:
                for ano, n in zip(ANOS, m.nv, strict=True):
                    con.execute("INSERT INTO silver.nascido_vivo VALUES (?, ?, ?)", [m.cod, ano, n])
            for faixa, valores in ((FAIXA_PRECOCE, m.precoce), (FAIXA_TARDIO, m.tardio), (FAIXA_POS, m.pos)):
                if valores is not None:
                    for ano, n in zip(ANOS, valores, strict=True):
                        con.execute("INSERT INTO silver.obito_infantil VALUES (?, ?, ?, ?)", [m.cod, ano, faixa, n])
            for nome, sigla, natureza in m.prestadores:
                sede = m.cod if natureza in NATUREZAS_LOCAIS else None
                key = (nome, sede)
                if key not in prestadores:
                    prestadores[key] = len(prestadores) + 1
                    con.execute("INSERT INTO silver.prestador_agua VALUES (?, ?, ?, ?, ?)",
                                [prestadores[key], nome, sigla, id_natureza[natureza], sede])
                con.execute("INSERT INTO silver.municipio_prestador_agua VALUES (?, ?, 2023)", [m.cod, prestadores[key]])
    finally:
        con.close()


def _dimensions(con: duckdb.DuckDBPyConnection) -> None:
    execute(con, f"""
        INSERT INTO silver.forma_abastecimento_agua VALUES
            ({AGUA_REDE}, 'Rede geral como forma principal', true),
            ({AGUA_POCO}, 'Sem rede - poço profundo', false),
            ({AGUA_RIO}, 'Sem rede - rios', false);
        INSERT INTO silver.tipo_esgotamento VALUES
            ({ESG_REDE}, 'Rede geral ou pluvial', false),
            ({ESG_FOSSA_SEPTICA}, 'Fossa séptica não ligada', false),
            ({ESG_FOSSA_RUDIMENTAR}, 'Fossa rudimentar ou buraco', true),
            ({ESG_VALA}, 'Vala', true),
            ({ESG_RIO}, 'Rio, lago, córrego ou mar', true),
            ({ESG_OUTRA}, 'Outra forma', true),
            ({ESG_SEM_BANHEIRO}, 'Não tinham banheiro nem sanitário', true);
        INSERT INTO silver.faixa_idade_obito VALUES
            ({FAIXA_PRECOCE}, 'Menos de 7 dias', 'neonatal_precoce', 0, 6),
            ({FAIXA_TARDIO}, '7 a 27 dias', 'neonatal_tardio', 7, 27),
            ({FAIXA_POS}, '28 a 364 dias', 'pos_neonatal', 28, 364);
    """)


def gold_config(base_config: dict[str, Any], write_config: Callable[[dict[str, Any]], Path], municipios: int,
                **gold_overrides: Any) -> Config:
    """Config de teste (tudo em `tmp_path`) com `silver.municipios_esperados = municipios` e ajustes na seção gold."""
    data = copy.deepcopy(base_config)
    data["silver"]["municipios_esperados"] = municipios
    data["gold"].update(gold_overrides)
    return load_config(write_config(data))


GOLD_TABLES: tuple[str, ...] = ("dim_municipio", "dim_tipo_prestador_agua", "fato_saneamento_mortalidade")


def dump_gold(path: Path) -> dict[str, list[tuple[Any, ...]]]:
    """Conteúdo ordenado das 3 tabelas da Gold (para comparar execuções)."""
    con = duckdb.connect(str(path), read_only=True)
    try:
        return {t: fetch_all(con, f"SELECT * FROM gold.{t} ORDER BY ALL") for t in GOLD_TABLES}
    finally:
        con.close()


def fato(path: Path) -> dict[str, dict[str, Any]]:
    """Linhas do fato por código de município."""
    con = duckdb.connect(str(path), read_only=True)
    try:
        cursor = con.execute("SELECT * FROM gold.fato_saneamento_mortalidade ORDER BY cod_municipio")
        names = [c[0] for c in cursor.description]
        return {row[0]: dict(zip(names, row, strict=True)) for row in cursor.fetchall()}
    finally:
        con.close()


def query(path: Path, sql: str) -> list[tuple[Any, ...]]:
    """Consulta somente leitura."""
    con = duckdb.connect(str(path), read_only=True)
    try:
        return fetch_all(con, sql)
    finally:
        con.close()
