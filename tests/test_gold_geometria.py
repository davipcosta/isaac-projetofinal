"""Gold: `dim_municipio.geometria_geojson` e o mapa do notebook `03_gold` (change `dashboard-streamlit`), offline.

Cenários da spec `openspec/changes/dashboard-streamlit/specs/camada-gold/spec.md`: "Tabelas da Gold" (16 colunas, a
coluna nova com tipo, NOT NULL e COMMENT), "Reconstrução idempotente" (com a geometria), "Somente Gold" e "Mapa no
notebook" (parte estática: o notebook versionado lê a coluna de `gold.dim_municipio`, desenha a Figura 6 e foi salvo
com a imagem; a coluna consta no mapa coluna → hipótese de `lauda/08`). A execução sobre a Gold real, conferindo os 144
contornos desenhados, está em `tests/integration/test_dashboard_real.py`.
"""

from __future__ import annotations

import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import duckdb
import nbformat
import pytest

import src.gold
from src.gold.load import GoldLoadError, apply_schema
from src.utils.db import fetch_all
from src.utils.run_options import RunOptions
from tests.conftest import PROJECT_ROOT
from tests.gold_support import GEOMETRIA_PADRAO, Mun, build_silver, cod, dump_gold, gold_config, query

NOTEBOOK = PROJECT_ROOT / "notebooks" / "03_gold.ipynb"
LAUDA_08 = PROJECT_ROOT / "lauda" / "08_resultados_gold.md"


@pytest.fixture
def con() -> duckdb.DuckDBPyConnection:
    c = duckdb.connect()
    apply_schema(c)
    yield c
    c.close()


# --- Tabelas da Gold --------------------------------------------------------------------------------------------


def test_camada_gold__tabelas_da_gold__16_colunas_com_geometria(con: duckdb.DuckDBPyConnection) -> None:
    colunas = fetch_all(con, "SELECT table_name, column_name, data_type, is_nullable, comment FROM duckdb_columns() "
                             "WHERE schema_name = 'gold' ORDER BY table_name, column_index")
    assert len(colunas) == 16
    dim = [(c[1], c[2], c[3]) for c in colunas if c[0] == "dim_municipio"]
    assert dim == [("cod_municipio", "VARCHAR", False), ("nome_municipio", "VARCHAR", False),
                   ("geometria_geojson", "VARCHAR", False)]
    comentario = next(c[4] for c in colunas if c[1] == "geometria_geojson")
    assert comentario and "GeoJSON" in comentario and "Polygon" in comentario and "MultiPolygon" in comentario
    assert {c[0] for c in colunas} == {"dim_municipio", "dim_tipo_prestador_agua", "fato_saneamento_mortalidade"}


def test_geometria_null_e_rejeitada_na_gold(con: duckdb.DuckDBPyConnection) -> None:
    with pytest.raises(duckdb.ConstraintException):
        con.execute("INSERT INTO gold.dim_municipio VALUES ('1500107', 'Abaetetuba', NULL)")


@pytest.fixture
def gold_env(base_config: dict[str, Any], write_config: Callable[[dict[str, Any]], Path]):  # type: ignore[no-untyped-def]
    def _make(muns: list[Mun]):  # type: ignore[no-untyped-def]
        config = gold_config(base_config, write_config, len(muns))
        build_silver(config.paths.warehouse, muns)
        return config
    return _make


def _muns(n: int = 8) -> list[Mun]:
    return [Mun(cod(i), f"Município {i}", nv=(100 + i, 100, 100), pos=(i % 3, 1, 0)) for i in range(1, n + 1)]


def _set_geometria(path: Path, codigo: str, texto: str | None) -> None:
    c = duckdb.connect(str(path))
    try:
        if texto is None:
            c.execute("DELETE FROM silver.municipio_geometria WHERE cod_municipio = ?", [codigo])
        else:
            c.execute("UPDATE silver.municipio_geometria SET geometria_geojson = ? WHERE cod_municipio = ?",
                      [texto, codigo])
    finally:
        c.close()


def test_geometria_copiada_da_silver_byte_a_byte(gold_env) -> None:  # type: ignore[no-untyped-def]
    config = gold_env(_muns())
    multi = ('{"coordinates":[[[[-50.0,-3.0],[-49.5,-3.0],[-49.5,-2.5],[-50.0,-3.0]]],'
             '[[[-48.0,-3.0],[-47.5,-3.0],[-47.5,-2.5],[-48.0,-3.0]]]],"type":"MultiPolygon"}')
    _set_geometria(config.paths.warehouse, cod(3), multi)

    src.gold.run(config, RunOptions())

    silver = dict(query(config.paths.warehouse, "SELECT cod_municipio, geometria_geojson FROM silver.municipio_geometria"))
    gold = dict(query(config.paths.warehouse, "SELECT cod_municipio, geometria_geojson FROM gold.dim_municipio"))
    assert gold == silver and len(gold) == 8
    assert gold[cod(3)] == multi and gold[cod(1)] == GEOMETRIA_PADRAO
    nomes = dict(query(config.paths.warehouse, "SELECT cod_municipio, nome_municipio FROM gold.dim_municipio"))
    assert nomes[cod(3)] == "Município 3"  # a geometria fica na linha do próprio município


def test_camada_gold__reconstrucao_idempotente__com_geometria(gold_env) -> None:  # type: ignore[no-untyped-def]
    config = gold_env(_muns())
    src.gold.run(config, RunOptions())
    primeira = dump_gold(config.paths.warehouse)
    src.gold.run(config, RunOptions())
    assert dump_gold(config.paths.warehouse) == primeira


def test_municipio_sem_geometria_na_silver_interrompe_a_gold(gold_env) -> None:  # type: ignore[no-untyped-def]
    """A junção com `silver.municipio_geometria` perderia o município: a carga falha (contagem divergente) e não
    grava o esquema gold."""
    config = gold_env(_muns())
    _set_geometria(config.paths.warehouse, cod(5), None)

    with pytest.raises(GoldLoadError, match="dim_municipio"):
        src.gold.run(config, RunOptions())

    assert query(config.paths.warehouse,
                 "SELECT COUNT(*) FROM duckdb_tables() WHERE schema_name = 'gold'") == [(0,)]


# --- Mapa no notebook (estático) --------------------------------------------------------------------------------


def _nb() -> nbformat.NotebookNode:
    return nbformat.read(NOTEBOOK, as_version=4)


def _celula_do_mapa() -> nbformat.NotebookNode:
    celulas = [c for c in _nb().cells if c.cell_type == "code" and "geometria_geojson" in c.source]
    assert len(celulas) == 1, "esperada uma célula de código que lê geometria_geojson"
    return celulas[0]


def test_camada_gold__mapa_no_notebook__le_a_geometria_so_da_gold() -> None:
    fonte = _celula_do_mapa().source
    consultas = re.findall(r"\b(?:FROM|JOIN)\s+([\w.]+)", fonte)
    assert consultas == ["gold.dim_municipio"]
    assert re.search(r"SELECT\s+cod_municipio,\s*geometria_geojson\s+FROM\s+gold\.dim_municipio", fonte)
    assert "json.loads" in fonte  # GeoJSON decodificado com a biblioteca padrão
    for coluna in ("tx_mort_pos_neonatal", "pct_dom_sem_rede_agua", "pct_dom_esgoto_precario"):
        assert f'"{coluna}"' in fonte  # desfecho e as duas exposições (H1, H2)
    assert re.search(r"for\s+c\s+in\s+fato\[\"cod_municipio\"\]", fonte)  # um contorno por município do fato
    for proibido in ("requests", "urllib", "http://", "https://", "choropleth_map", "mapbox", "geopandas"):
        assert proibido not in fonte, proibido


def test_camada_gold__mapa_no_notebook__salvo_com_a_figura_e_sem_erro() -> None:
    celula = _celula_do_mapa()
    saidas = celula.get("outputs", [])
    assert celula.get("execution_count")
    assert not any(o.get("output_type") == "error" for o in saidas)
    assert any("image/png" in o.get("data", {}) for o in saidas)
    titulo = re.search(r"Figura 6 \(H1, H2\) — \{len\(contornos\)\} municípios", celula.source)
    assert titulo, "o título da figura deveria contar os contornos desenhados"
    texto = "\n".join(c.source for c in _nb().cells if c.cell_type == "markdown")
    assert "Figura 6" in texto and "geometria_geojson" in texto


def test_camada_gold__mapa_no_notebook__coluna_no_mapa_coluna_hipotese_da_lauda_08() -> None:
    texto = LAUDA_08.read_text(encoding="utf-8")
    linhas = [li for li in texto.splitlines() if li.startswith("| `dim_municipio` | `geometria_geojson` |")]
    assert len(linhas) == 1
    celulas = [c.strip() for c in linhas[0].strip("|").split("|")]
    assert "H1" in celulas[2] and "H2" in celulas[2] and "Figura 6" in celulas[3]


def test_notebook_03_gold_continua_so_com_tabelas_gold() -> None:
    codigo = "\n".join(c.source for c in _nb().cells if c.cell_type == "code")
    referencias = re.findall(r"\b(?:FROM|JOIN)\s+([\w.]+)", codigo)
    ctes = set(re.findall(r"\b(\w+)\s+AS\s+\(", codigo))
    tabelas = [r for r in referencias if not r.startswith("duckdb_") and r not in ctes]
    assert tabelas and all(t.startswith("gold.") for t in tabelas), tabelas
    assert "silver." not in codigo


def test_geometria_padrao_dos_testes_e_canonica() -> None:
    """Sanidade do apoio: a geometria sintética da Silver da Gold está na forma canônica do leitor."""
    from src.silver.readers.malha import canonical_json

    assert canonical_json(json.loads(GEOMETRIA_PADRAO)) == GEOMETRIA_PADRAO
