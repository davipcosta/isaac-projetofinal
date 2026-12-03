"""Conservação de totais Bronze → Silver → Gold e contagens por camada, sobre o banco de `make run` (integration).

Spec `reprodutibilidade`, requisito "Conservação de totais de ponta a ponta": cenários "Óbitos e nascidos
conservados", "Contagens e taxas por município", "Domicílios conservados", "Exposições recalculadas da fonte" e
"Contagens por camada". A Bronze é relida por `oraculo_bronze` (biblioteca padrão, códigos SIDRA como constantes); a
Silver e a Gold são lidas de `data/warehouse.duckdb` em modo somente leitura, só com `duckdb` (sem importar `src`).
"""

from __future__ import annotations

from collections.abc import Iterator
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from typing import Any

import duckdb
import pytest

from tests.integration import oraculo_bronze as ob

pytestmark = pytest.mark.integration

FATO = "gold.fato_saneamento_mortalidade"


@pytest.fixture(scope="module")
def oraculo() -> ob.Oraculo:
    if not (ob.BRONZE / "manifest.json").is_file():
        pytest.skip("Bronze não encontrada em data/bronze/ (o clone do repositório já a traz; ou rode `make run`)")
    return ob.carregar()


@pytest.fixture(scope="module")
def con() -> Iterator[duckdb.DuckDBPyConnection]:
    if not ob.WAREHOUSE.is_file():
        pytest.skip("data/warehouse.duckdb não existe: rode `make run` antes de `pytest tests/integration`")
    conexao = duckdb.connect(str(ob.WAREHOUSE), read_only=True)
    yield conexao
    conexao.close()


def _um(con: duckdb.DuckDBPyConnection, sql: str) -> tuple[Any, ...]:
    linha = con.execute(sql).fetchone()
    assert linha is not None
    return linha


def _por_municipio(con: duckdb.DuckDBPyConnection, sql: str) -> dict[str, Any]:
    return {str(c): v for c, v in con.execute(sql).fetchall()}


def _fato(con: duckdb.DuckDBPyConnection) -> dict[str, dict[str, Any]]:
    cursor = con.execute(f"SELECT * FROM {FATO}")
    nomes = [d[0] for d in cursor.description]
    return {r[0]: dict(zip(nomes, r, strict=True)) for r in cursor.fetchall()}


def _meio_para_cima(x: Fraction) -> Decimal:
    return (Decimal(x.numerator) / Decimal(x.denominator)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


# --- Óbitos e nascidos ------------------------------------------------------------------------------------------


def test_reprodutibilidade__obitos_e_nascidos_conservados(oraculo: ob.Oraculo, con: duckdb.DuckDBPyConnection) -> None:
    bronze = (sum(oraculo.pos_neonatal.values()), sum(oraculo.neonatal_precoce.values()), sum(oraculo.nascidos.values()))
    silver = _um(con, f"""
        SELECT (SELECT SUM(obitos) FROM silver.obito_infantil WHERE cod_faixa = {ob.POS_NEONATAL}),
               (SELECT SUM(obitos) FROM silver.obito_infantil WHERE cod_faixa = {ob.NEONATAL_PRECOCE}),
               (SELECT SUM(nascidos_vivos) FROM silver.nascido_vivo)
    """)
    gold = _um(con, f"SELECT SUM(obitos_pos_neonatal), SUM(obitos_neonatal_precoce), SUM(nascidos_vivos) FROM {FATO}")

    assert bronze == tuple(int(v) for v in silver) == tuple(int(v) for v in gold) == (1087, 1472, 371017)


def test_silver_por_componente_igual_ao_codigo_sidra(con: duckdb.DuckDBPyConnection) -> None:
    # a marcação `componente` da Silver aponta para os códigos SIDRA certos (o fato soma por componente)
    assert dict(con.execute("SELECT componente, cod_faixa FROM silver.faixa_idade_obito").fetchall()) == {
        "neonatal_precoce": int(ob.NEONATAL_PRECOCE), "neonatal_tardio": int(ob.NEONATAL_TARDIO),
        "pos_neonatal": int(ob.POS_NEONATAL)}


def test_obitos_menos_de_1_ano_conservados_por_municipio_e_ano(oraculo: ob.Oraculo,
                                                               con: duckdb.DuckDBPyConnection) -> None:
    # a Silver guarda só as três faixas; a soma delas é o "menos de 1 ano" da Bronze em cada município e ano
    silver = {(str(c), int(a)): int(v) for c, a, v in con.execute(
        "SELECT cod_municipio, ano, SUM(obitos) FROM silver.obito_infantil GROUP BY ALL").fetchall()}
    bronze = {(linha["D1C"], ano): ob.valor(linha["V"]) for ano in ob.ANOS for linha in ob.linhas_obitos(ano)
              if linha["D7C"] == ob.OBITO_MENOS_1_ANO}

    assert len(bronze) == 144 * 3
    assert silver == bronze


def test_reprodutibilidade__contagens_e_taxas_por_municipio(oraculo: ob.Oraculo,
                                                           con: duckdb.DuckDBPyConnection) -> None:
    fato = _fato(con)
    silver_nv = _por_municipio(con, "SELECT cod_municipio, SUM(nascidos_vivos) FROM silver.nascido_vivo GROUP BY 1")
    silver_pos = _por_municipio(con, f"SELECT cod_municipio, SUM(obitos) FROM silver.obito_infantil "
                                     f"WHERE cod_faixa = {ob.POS_NEONATAL} GROUP BY 1")

    assert set(fato) == set(oraculo.municipios) and len(fato) == 144
    for c, linha in fato.items():
        nv, pos, pre = oraculo.nascidos[c], oraculo.pos_neonatal.get(c, 0), oraculo.neonatal_precoce.get(c, 0)
        assert (linha["nascidos_vivos"], linha["obitos_pos_neonatal"], linha["obitos_neonatal_precoce"]) == (
            nv, pos, pre), c
        assert (silver_nv[c], silver_pos[c]) == (nv, pos), c
        assert nv > 0, c
        assert abs(float(linha["tx_mort_pos_neonatal"]) - pos * 1000 / nv) <= 0.01, c
        assert abs(float(linha["tx_mort_neonatal_precoce"]) - pre * 1000 / nv) <= 0.01, c
        assert linha["tx_mort_pos_neonatal"] == _meio_para_cima(Fraction(pos * 1000, nv)), c


# --- Domicílios e exposições --------------------------------------------------------------------------------------


@pytest.mark.parametrize(("tabela", "total", "atributo"), [
    ("censo_domicilio_agua", ob.AGUA_TOTAL, "agua"),
    ("censo_domicilio_esgoto", ob.ESGOTO_TOTAL, "esgoto"),
], ids=["agua", "esgoto"])
def test_reprodutibilidade__domicilios_conservados(oraculo: ob.Oraculo, con: duckdb.DuckDBPyConnection, tabela: str,
                                                  total: str, atributo: str) -> None:
    categorias: dict[str, dict[str, int]] = getattr(oraculo, atributo)
    bronze = {c: cats[total] for c, cats in categorias.items()}
    silver = _por_municipio(con, f"SELECT cod_municipio, SUM(domicilios) FROM silver.{tabela} GROUP BY 1")

    assert sum(bronze.values()) == sum(int(v) for v in silver.values())  # estado
    assert {c: int(v) for c, v in silver.items()} == bronze  # e município a município
    assert sum(bronze.values()) > 2_000_000  # domicílios particulares permanentes ocupados do PA (Censo 2022)


def test_total_de_domicilios_igual_nas_duas_tabelas_do_censo(oraculo: ob.Oraculo) -> None:
    assert {c: v[ob.AGUA_TOTAL] for c, v in oraculo.agua.items()} == {
        c: v[ob.ESGOTO_TOTAL] for c, v in oraculo.esgoto.items()}


def test_reprodutibilidade__exposicoes_recalculadas_da_fonte(oraculo: ob.Oraculo,
                                                            con: duckdb.DuckDBPyConnection) -> None:
    fato = _fato(con)
    for c, linha in fato.items():
        agua, esgoto = oraculo.pct_sem_rede_agua(c), oraculo.pct_esgoto_precario(c)
        assert abs(float(linha["pct_dom_sem_rede_agua"]) - float(agua)) <= 0.01, c
        assert abs(float(linha["pct_dom_esgoto_precario"]) - float(esgoto)) <= 0.01, c
        assert linha["pct_dom_sem_rede_agua"] == _meio_para_cima(agua), c  # arredondamento exato da fração
        assert linha["pct_dom_esgoto_precario"] == _meio_para_cima(esgoto), c


def test_quartis_recalculados_da_fonte(oraculo: ob.Oraculo, con: duckdb.DuckDBPyConnection) -> None:
    fato = _fato(con)
    for coluna, medida in (("quartil_sem_rede_agua", oraculo.pct_sem_rede_agua),
                           ("quartil_esgoto_precario", oraculo.pct_esgoto_precario)):
        ordem = sorted(fato, key=lambda c: (medida(c), c))  # valor exato, desempate pelo código
        esperado = {c: 1 + i // 36 for i, c in enumerate(ordem)}  # 144 = 4 × 36
        assert {c: r[coluna] for c, r in fato.items()} == esperado, coluna


# --- Contagens por camada ----------------------------------------------------------------------------------------


SILVER_ESPERADO = {
    "municipio": 144, "municipio_geometria": 144, "obito_infantil": 1296, "nascido_vivo": 432, "prestador_agua": 56,
    "municipio_prestador_agua": 117, "sinisa_atendimento_agua": 116,
    "censo_domicilio_agua": 2160, "censo_domicilio_esgoto": 1152, "forma_abastecimento_agua": 15,
    "tipo_esgotamento": 8, "faixa_idade_obito": 3, "natureza_juridica": 4,
}
GOLD_ESPERADO = {"dim_municipio": 144, "dim_tipo_prestador_agua": 5, "fato_saneamento_mortalidade": 144}


def _contagens(con: duckdb.DuckDBPyConnection, esquema: str) -> dict[str, int]:
    tabelas = [r[0] for r in con.execute(
        "SELECT table_name FROM duckdb_tables() WHERE schema_name = ? ORDER BY 1", [esquema]).fetchall()]
    return {t: int(_um(con, f"SELECT COUNT(*) FROM {esquema}.{t}")[0]) for t in tabelas}


def test_reprodutibilidade__contagens_por_camada(oraculo: ob.Oraculo, con: duckdb.DuckDBPyConnection) -> None:
    assert _contagens(con, "silver") == SILVER_ESPERADO
    assert _contagens(con, "gold") == GOLD_ESPERADO
    # Bronze (linhas de dados, sem o cabeçalho) → Silver
    linhas = oraculo.linhas_por_arquivo
    assert [linhas[f"rc_obitos/rc_obitos_{a}.json"] for a in ob.ANOS] == [144 * 4] * 3  # 3 faixas + "<1 ano"
    assert [linhas[f"rc_nascidos/rc_nascidos_{a}.json"] for a in ob.ANOS] == [144] * 3
    assert linhas["censo2022_agua/censo2022_agua.json"] == 144 * (15 + 1 + 2)  # folhas + total + 2 subtotais
    assert linhas["censo2022_esgoto/censo2022_esgoto.json"] == 144 * (8 + 1 + 1)  # folhas + total + 46290
    assert sum(linhas[f"rc_obitos/rc_obitos_{a}.json"] for a in ob.ANOS) * 3 // 4 == SILVER_ESPERADO["obito_infantil"]
    assert sum(linhas[f"rc_nascidos/rc_nascidos_{a}.json"] for a in ob.ANOS) == SILVER_ESPERADO["nascido_vivo"]
    agua_folhas = sum(1 for cats in oraculo.agua.values() for k in cats
                      if k != ob.AGUA_TOTAL and k not in ob.AGUA_SUBTOTAIS)
    esgoto_folhas = sum(1 for cats in oraculo.esgoto.values() for k in cats
                        if k not in (ob.ESGOTO_TOTAL, ob.ESGOTO_SUBTOTAL))
    assert (agua_folhas, esgoto_folhas) == (SILVER_ESPERADO["censo_domicilio_agua"],
                                           SILVER_ESPERADO["censo_domicilio_esgoto"])
    assert len(oraculo.municipios) == SILVER_ESPERADO["municipio"] == GOLD_ESPERADO["dim_municipio"]


def test_uma_linha_por_municipio_no_fato_e_na_dimensao(oraculo: ob.Oraculo, con: duckdb.DuckDBPyConnection) -> None:
    dim = dict(con.execute("SELECT cod_municipio, nome_municipio FROM gold.dim_municipio").fetchall())
    fato = [r[0] for r in con.execute(f"SELECT cod_municipio FROM {FATO}").fetchall()]

    assert dim == oraculo.municipios
    assert sorted(fato) == sorted(dim) and len(set(fato)) == 144
    assert all(c.startswith(ob.UF_PA) and len(c) == 7 for c in dim)
