"""Funções de `src/dashboard/data.py` sobre Golds sintéticas (change `dashboard-streamlit`), offline.

Cenários da spec `openspec/changes/dashboard-streamlit/specs/dashboard/spec.md` cobertos aqui (versão sintética; os
números da Gold real estão em `tests/integration/test_dashboard_real.py`): "KPIs do Pará", "Taxas por quartil e por
grupo", "Filtro não altera a Gold" (parte das funções: filtro só escolhe linhas, nada é recalculado, o banco não muda),
"Mapa com os 144 municípios", "Ficha do município", "Download da tabela", "Aviso e análise seguinte" (extração do texto
de `lauda/08`) e, de "Somente Gold"/"Renderização sem erro", a leitura somente leitura com a conexão fechada.

Oráculo independente: as somas e taxas esperadas saem das definições `Mun` (frações exatas, arredondamento meio para
cima no fim), não de `src.dashboard`. Quartis e grupos esperados são os **gravados pela Gold** (o dashboard não os
recalcula, por definição).
"""

from __future__ import annotations

import copy
import csv
import hashlib
import io
import json
import math
import statistics
from fractions import Fraction
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd
import pytest

from src.dashboard import data
from src.gold.fingerprint import fingerprint_of_warehouse
from src.utils.db import fetch_dicts
from tests.dashboard_support import (
    LAUDA_08,
    DashboardEnv,
    build_dashboard_env,
    half_up,
    muns_144,
    muns_sinteticos,
    somas,
    taxa,
)

MULT = 1000


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> DashboardEnv:
    return build_dashboard_env(tmp_path_factory.mktemp("dash"), muns_sinteticos())


@pytest.fixture(scope="module")
def gold(env: DashboardEnv) -> data.GoldData:
    return data.load_gold(env.config.paths.warehouse)


@pytest.fixture(scope="module")
def fato_gold(env: DashboardEnv) -> dict[str, dict[str, Any]]:
    """Linhas da Gold lidas direto do banco (fonte da verdade dos quartis e grupos)."""
    con = duckdb.connect(str(env.config.paths.warehouse), read_only=True)
    try:
        linhas = fetch_dicts(con, """
            SELECT f.*, m.nome_municipio, m.geometria_geojson, d.descricao AS grupo
            FROM gold.fato_saneamento_mortalidade f JOIN gold.dim_municipio m USING (cod_municipio)
            JOIN gold.dim_tipo_prestador_agua d USING (id_tipo_prestador)
        """)
    finally:
        con.close()
    return {li["cod_municipio"]: li for li in linhas}


def _igual(obtido: Any, esperado: float | None) -> bool:
    """Igualdade exata, com ausente = `None` ou `NaN` (o pandas guarda `None` de coluna numérica como `NaN`)."""
    return pd.isna(obtido) if esperado is None else obtido == esperado


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


# --- Leitura somente leitura ------------------------------------------------------------------------------------


def test_load_gold_le_as_tres_tabelas(gold: data.GoldData, fato_gold: dict[str, dict[str, Any]]) -> None:
    assert len(gold.municipios) == 12 and list(gold.municipios["cod_municipio"]) == sorted(fato_gold)
    assert "geometria_geojson" not in gold.municipios.columns
    assert list(gold.grupos["id_tipo_prestador"]) == [1, 2, 3, 4, 5]
    assert set(gold.geometrias) == set(fato_gold)
    for codigo, linha in fato_gold.items():
        assert gold.geometrias[codigo] == json.loads(linha["geometria_geojson"])
    for linha in gold.municipios.itertuples(index=False):
        g = fato_gold[linha.cod_municipio]
        assert (linha.nome_municipio, linha.grupo_prestador, linha.quartil_sem_rede_agua,
                linha.quartil_esgoto_precario, linha.nascidos_vivos, linha.obitos_pos_neonatal) == (
            g["nome_municipio"], g["grupo"], g["quartil_sem_rede_agua"], g["quartil_esgoto_precario"],
            g["nascidos_vivos"], g["obitos_pos_neonatal"])
        assert linha.pct_dom_sem_rede_agua == float(g["pct_dom_sem_rede_agua"])
        esperado = g["tx_mort_pos_neonatal"]
        assert (math.isnan(linha.tx_mort_pos_neonatal) if esperado is None
                else linha.tx_mort_pos_neonatal == float(esperado))


def test_load_gold_nao_altera_o_banco_e_fecha_a_conexao(env: DashboardEnv) -> None:
    banco = env.config.paths.warehouse
    antes, mtime = _sha(banco), banco.stat().st_mtime_ns

    data.load_gold(banco)

    assert _sha(banco) == antes and banco.stat().st_mtime_ns == mtime
    # conexão fechada: no mesmo processo, o DuckDB recusa abrir o arquivo com outra configuração enquanto houver uma
    # conexão aberta; abrir para escrita aqui só funciona se `load_gold` fechou a dela
    escrita = duckdb.connect(str(banco))
    escrita.close()
    assert _sha(banco) == antes


class _ConexaoEspiao:
    """Embrulha a conexão real do DuckDB e registra o `close()` (o coletor de lixo também fecharia a conexão ao sair
    da função, então só o registro explícito prova o fechamento pedido pelo design)."""

    abertas: list[_ConexaoEspiao] = []

    def __init__(self, real: duckdb.DuckDBPyConnection, kwargs: dict[str, Any]) -> None:
        self._real, self.kwargs, self.fechada = real, kwargs, False
        _ConexaoEspiao.abertas.append(self)

    def close(self) -> None:
        self.fechada = True
        self._real.close()

    def __getattr__(self, nome: str) -> Any:
        return getattr(self._real, nome)


@pytest.mark.parametrize("cenario", ["gold_ok", "sem_gold"])
def test_load_gold_fecha_a_conexao_explicitamente(env: DashboardEnv, tmp_path: Path, monkeypatch: pytest.MonkeyPatch,
                                                  cenario: str) -> None:
    banco = env.config.paths.warehouse
    if cenario == "sem_gold":
        banco = tmp_path / "w.duckdb"
        duckdb.connect(str(banco)).close()
    real_connect = duckdb.connect
    _ConexaoEspiao.abertas.clear()
    monkeypatch.setattr(data.duckdb, "connect", lambda *a, **k: _ConexaoEspiao(real_connect(*a, **k), k))

    if cenario == "gold_ok":
        data.load_gold(banco)
    else:
        with pytest.raises(data.GoldIndisponivel):
            data.load_gold(banco)

    assert len(_ConexaoEspiao.abertas) == 1
    assert _ConexaoEspiao.abertas[0].fechada and _ConexaoEspiao.abertas[0].kwargs == {"read_only": True}


def test_load_gold_abre_em_somente_leitura(env: DashboardEnv) -> None:
    """Com outro leitor `read_only` aberto, só uma abertura também `read_only` é aceita pelo DuckDB."""
    outro = duckdb.connect(str(env.config.paths.warehouse), read_only=True)
    try:
        assert len(data.load_gold(env.config.paths.warehouse).municipios) == 12
    finally:
        outro.close()


def test_load_gold_banco_ausente_nao_cria_arquivo(tmp_path: Path) -> None:
    alvo = tmp_path / "nao_existe.duckdb"
    with pytest.raises(data.GoldIndisponivel, match="não existe"):
        data.load_gold(alvo)
    assert not alvo.exists()


def test_load_gold_sem_esquema_gold(tmp_path: Path) -> None:
    banco = tmp_path / "w.duckdb"
    con = duckdb.connect(str(banco))
    con.execute("CREATE SCHEMA silver; CREATE TABLE silver.municipio (cod_municipio VARCHAR)")
    con.close()
    antes = _sha(banco)

    with pytest.raises(data.GoldIndisponivel) as info:
        data.load_gold(banco)

    assert all(t in str(info.value) for t in data.TABELAS_GOLD)
    assert _sha(banco) == antes


def test_load_gold_esquema_gold_incompleto_ou_antigo(env: DashboardEnv, tmp_path: Path) -> None:
    """Gold de antes da change (sem `geometria_geojson`) → GoldIndisponivel, não KeyError/BinderException cru."""
    copia = tmp_path / "w.duckdb"
    con = duckdb.connect(str(copia))
    con.execute(f"ATTACH '{env.config.paths.warehouse}' AS orig (READ_ONLY)")
    con.execute("CREATE SCHEMA gold")
    con.execute("CREATE TABLE gold.dim_municipio AS SELECT * EXCLUDE (geometria_geojson) FROM orig.gold.dim_municipio")
    for tabela in ("dim_tipo_prestador_agua", "fato_saneamento_mortalidade"):
        con.execute(f"CREATE TABLE gold.{tabela} AS SELECT * FROM orig.gold.{tabela}")
    con.close()
    with pytest.raises(data.GoldIndisponivel, match="formato esperado"):
        data.load_gold(copia)


def test_load_gold_arquivo_que_nao_e_duckdb(tmp_path: Path) -> None:
    lixo = tmp_path / "w.duckdb"
    lixo.write_bytes(b"isto nao e um banco duckdb" * 100)
    with pytest.raises(data.GoldIndisponivel):
        data.load_gold(lixo)


def test_load_gold_geometria_ilegivel(env: DashboardEnv, tmp_path: Path) -> None:
    copia = tmp_path / "w.duckdb"
    copia.write_bytes(env.config.paths.warehouse.read_bytes())
    con = duckdb.connect(str(copia))
    con.execute("UPDATE gold.dim_municipio SET geometria_geojson = '{quebrado' WHERE cod_municipio = '1510003'")
    con.close()
    with pytest.raises(data.GoldIndisponivel, match="geometria_geojson"):
        data.load_gold(copia)


# --- KPIs do Pará -----------------------------------------------------------------------------------------------


def test_dashboard__kpis_do_para__sintetico(env: DashboardEnv, gold: data.GoldData) -> None:
    s = somas(env.muns)

    k = data.kpis(gold.municipios, MULT)

    assert k == {
        "municipios": 12, **s,
        "tx_pos_neonatal": taxa(s["obitos_pos_neonatal"], s["nascidos_vivos"]),
        "tx_neonatal_precoce": taxa(s["obitos_neonatal_precoce"], s["nascidos_vivos"]),
    }
    # taxa agregada ≠ média das taxas municipais (o município sem NV não entra no denominador, mas os óbitos sim)
    media = statistics.mean(x for x in gold.municipios["tx_mort_pos_neonatal"] if not math.isnan(x))
    assert abs(k["tx_pos_neonatal"] - media) > 0.1


def test_kpis_conjunto_vazio_tem_taxa_none() -> None:
    vazio = pd.DataFrame({"nascidos_vivos": [], "obitos_pos_neonatal": [], "obitos_neonatal_precoce": []})
    assert data.kpis(vazio, MULT) == {"municipios": 0, "nascidos_vivos": 0, "obitos_pos_neonatal": 0,
                                      "obitos_neonatal_precoce": 0, "tx_pos_neonatal": None,
                                      "tx_neonatal_precoce": None}


@pytest.mark.parametrize(
    "obitos, nascidos, esperado",
    [(1087, 371017, 2.93), (1472, 371017, 3.97), (1, 3, 333.33), (2, 3, 666.67), (2595, 1_000_000, 2.60),
     (1, 400, 2.50), (1, 800, 1.25), (1, 8000, 0.13), (2675, 1_000_000, 2.68), (5, 0, None), (0, 10, 0.0)],
)
def test_taxa_agregada_arredonda_so_no_fim_meio_para_cima(obitos: int, nascidos: int, esperado: float | None) -> None:
    assert data.taxa_agregada(obitos, nascidos, MULT) == esperado


@pytest.mark.parametrize(
    "valor, casas, esperado",
    [(2.345, 2, 2.35), (2.5949999999, 2, 2.60), (-0.475, 2, -0.48), (0.125, 2, 0.13), (1.005, 2, 1.01),
     (76.735, 2, 76.74), (2.5, 0, 3.0), (3.5, 0, 4.0)],
)
def test_arredondar_meio_para_cima(valor: float, casas: int, esperado: float) -> None:
    assert data.arredondar(valor, casas) == esperado


@pytest.mark.parametrize(
    "valor, casas, esperado",
    [(2.93, 2, "2,93"), (371017, 0, "371.017"), (1234567.891, 2, "1.234.567,89"), (-0.48, 2, "-0,48"), (0, 2, "0,00"),
     (None, 2, "—"), (float("nan"), 2, "—"), (2.345, 2, "2,35"), (16.05, 1, "16,1")],
)
def test_formatacao_pt_br(valor: Any, casas: int, esperado: str) -> None:
    assert data.fmt_num(valor, casas) == esperado


def test_fmt_int() -> None:
    assert (data.fmt_int(1087), data.fmt_int(371017), data.fmt_int(None)) == ("1.087", "371.017", "—")


# --- Taxas por quartil e por grupo ------------------------------------------------------------------------------


@pytest.mark.parametrize("quartil, exposicao", [("quartil_sem_rede_agua", "pct_dom_sem_rede_agua"),
                                                ("quartil_esgoto_precario", "pct_dom_esgoto_precario")])
def test_dashboard__taxas_por_quartil_e_por_grupo__quartis(gold: data.GoldData, fato_gold: dict[str, dict[str, Any]],
                                                           quartil: str, exposicao: str) -> None:
    tabela = data.taxas_por_quartil(gold.municipios, quartil, exposicao, MULT, 4)

    assert list(tabela["quartil"]) == [1, 2, 3, 4]
    for linha in tabela.itertuples(index=False):
        membros = [g for g in fato_gold.values() if g[quartil] == linha.quartil]
        nv = sum(g["nascidos_vivos"] for g in membros)
        pos = sum(g["obitos_pos_neonatal"] for g in membros)
        pre = sum(g["obitos_neonatal_precoce"] for g in membros)
        assert (linha.municipios, linha.nascidos_vivos, linha.obitos_pos_neonatal, linha.obitos_neonatal_precoce) == (
            len(membros), nv, pos, pre)
        assert _igual(linha.tx_pos_neonatal, taxa(pos, nv)) and _igual(linha.tx_neonatal_precoce, taxa(pre, nv))
        assert linha.exposicao_min == float(min(g[exposicao] for g in membros))
        assert linha.exposicao_max == float(max(g[exposicao] for g in membros))
    assert tabela["municipios"].sum() == 12


def test_dashboard__taxas_por_quartil_e_por_grupo__grupos(env: DashboardEnv, gold: data.GoldData,
                                                         fato_gold: dict[str, dict[str, Any]]) -> None:
    tabela = data.taxas_por_grupo(gold.municipios, gold.grupos, MULT)

    assert list(tabela["id_tipo_prestador"]) == [1, 2, 3, 4, 5]
    assert list(tabela["municipios"]) == [4, 4, 2, 1, 1]  # COSANPA, municipal (3 PM + SAAE), privada, 2 prest., sem
    for linha in tabela.itertuples(index=False):
        membros = [g for g in fato_gold.values() if g["id_tipo_prestador"] == linha.id_tipo_prestador]
        nv = sum(g["nascidos_vivos"] for g in membros)
        pos = sum(g["obitos_pos_neonatal"] for g in membros)
        assert linha.descricao == membros[0]["grupo"]
        assert (linha.nascidos_vivos, linha.obitos_pos_neonatal) == (nv, pos)
        assert _igual(linha.tx_pos_neonatal, taxa(pos, nv))
        pcts = sorted(Fraction(str(g["pct_dom_sem_rede_agua"])) for g in membros)
        n = len(pcts)
        mediana = pcts[n // 2] if n % 2 else (pcts[n // 2 - 1] + pcts[n // 2]) / 2
        assert linha.mediana_pct_sem_rede_agua == half_up(mediana)
    sem_nv = tabela[tabela["id_tipo_prestador"] == 5].iloc[0]
    assert sem_nv["nascidos_vivos"] == 0 and pd.isna(sem_nv["tx_pos_neonatal"])


def test_mediana_par_e_media_dos_centrais_meio_para_cima() -> None:
    municipios = pd.DataFrame({"id_tipo_prestador": [1, 1], "nascidos_vivos": [10, 10], "obitos_pos_neonatal": [0, 1],
                               "pct_dom_sem_rede_agua": [10.00, 10.01]})
    grupos = pd.DataFrame({"id_tipo_prestador": [1, 2], "descricao": ["A", "B"]})

    tabela = data.taxas_por_grupo(municipios, grupos, MULT)

    assert tabela["mediana_pct_sem_rede_agua"].tolist()[0] == 10.01  # 10,005 → 10,01 (meio para cima)
    assert tabela.iloc[1]["municipios"] == 0 and pd.isna(tabela.iloc[1]["mediana_pct_sem_rede_agua"])


def test_diferenca_extremos_sobre_taxas_exatas() -> None:
    """Q4 − Q1 com Q1 = 1/3 e Q4 = 2/3 por mil: exata 333,33…; arredondar antes daria 666,67 − 333,33 = 333,34."""
    tabela = pd.DataFrame({"quartil": [1, 2, 3, 4], "nascidos_vivos": [3, 1, 1, 3],
                           "obitos_pos_neonatal": [1, 0, 0, 2], "obitos_neonatal_precoce": [2, 0, 0, 1]})
    assert data.diferenca_extremos(tabela, "obitos_pos_neonatal", MULT) == 333.33
    assert data.diferenca_extremos(tabela, "obitos_neonatal_precoce", MULT) == -333.33
    vazio = tabela.assign(nascidos_vivos=[0, 1, 1, 3])
    assert data.diferenca_extremos(vazio, "obitos_pos_neonatal", MULT) is None


# --- Filtros: só escolhem municípios, nada é recalculado ---------------------------------------------------------


def test_dashboard__filtro_nao_altera_a_gold__quartis_e_grupos_da_gold(env: DashboardEnv, gold: data.GoldData) -> None:
    banco = env.config.paths.warehouse
    antes_sha, antes_fp = _sha(banco), fingerprint_of_warehouse(banco).hash_global
    original = gold.municipios.copy(deep=True)

    sel = data.filtrar(gold.municipios, grupos=[1, 2], nv_minimo=1000)

    assert sorted(sel["cod_municipio"]) == ["1510004", "1510005", "1510006", "1510007", "1510008"]
    # mesmas linhas da Gold, sem nenhum valor recalculado (quartis 2,2,3,3 e 1,2,3,4 continuam os gravados)
    pd.testing.assert_frame_equal(sel.reset_index(drop=True),
                                  original[original["cod_municipio"].isin(sel["cod_municipio"])].reset_index(drop=True))
    tabela = data.taxas_por_quartil(sel, "quartil_sem_rede_agua", "pct_dom_sem_rede_agua", MULT, 4)
    assert list(tabela["quartil"]) == [1, 2, 3, 4]  # todos os quartis aparecem, mesmo vazios
    assert list(tabela["municipios"]) == [0, 3, 2, 0]
    assert pd.isna(tabela.iloc[0]["tx_pos_neonatal"]) and pd.isna(tabela.iloc[0]["exposicao_min"])
    sel.loc[:, "quartil_sem_rede_agua"] = 99  # a seleção é cópia: mexer nela não muda os dados lidos
    pd.testing.assert_frame_equal(gold.municipios, original)
    assert _sha(banco) == antes_sha and fingerprint_of_warehouse(banco).hash_global == antes_fp


def test_taxas_por_quartil_usa_o_quartil_gravado_mesmo_que_incoerente() -> None:
    """Se a Gold dissesse que o maior percentual é Q1, o dashboard mostraria Q1: ele nunca recalcula quartis."""
    municipios = pd.DataFrame({"quartil_sem_rede_agua": [1, 4], "pct_dom_sem_rede_agua": [90.0, 10.0],
                               "nascidos_vivos": [100, 100], "obitos_pos_neonatal": [1, 3],
                               "obitos_neonatal_precoce": [0, 0]})
    tabela = data.taxas_por_quartil(municipios, "quartil_sem_rede_agua", "pct_dom_sem_rede_agua", MULT, 4)
    assert tabela.iloc[0]["exposicao_min"] == 90.0 and tabela.iloc[0]["tx_pos_neonatal"] == 10.0
    assert tabela.iloc[3]["exposicao_max"] == 10.0 and tabela.iloc[3]["tx_pos_neonatal"] == 30.0


@pytest.mark.parametrize(
    "grupos, nv_minimo, esperados",
    [(None, 0, 12), ([], 0, 0), ([5], 0, 1), ([5], 1, 0), (None, 2107, 5), (None, 2108, 4), ([3, 4], 3007, 2)],
    ids=["tudo", "nenhum_grupo", "sem_info", "sem_info_sem_nv", "limite_inclusivo", "acima_do_limite", "combinado"],
)
def test_filtrar(gold: data.GoldData, grupos: list[int] | None, nv_minimo: int, esperados: int) -> None:
    sel = data.filtrar(gold.municipios, grupos, nv_minimo)
    assert len(sel) == esperados
    assert (sel["nascidos_vivos"] >= nv_minimo).all()
    if grupos is not None:
        assert set(sel["id_tipo_prestador"]) <= set(grupos)


@pytest.mark.parametrize("texto, nomes", [("belem", ["Belém"]), ("  MARABÁ ", ["Marabá"]), ("obidos", ["Óbidos"]),
                                          ("sao felix", ["São Félix do Xingu"]), ("", None), ("zzz", [])])
def test_busca_sem_acento_e_sem_caixa(gold: data.GoldData, texto: str, nomes: list[str] | None) -> None:
    achados = data.buscar(gold.municipios, texto)
    assert list(achados["nome_municipio"]) == (list(gold.municipios["nome_municipio"]) if nomes is None else nomes)


# --- Ranking ----------------------------------------------------------------------------------------------------


def test_ranking_desempata_pelo_codigo_e_poe_ausentes_por_ultimo() -> None:
    municipios = pd.DataFrame({"cod_municipio": ["1500300", "1500100", "1500200", "1500050", "1500400"],
                               "nome_municipio": list("CABZD"), "tx": [2.0, 2.0, 5.0, float("nan"), 2.0]})

    maiores = data.ranking(municipios, "tx", 5)
    menores = data.ranking(municipios, "tx", 5, crescente=True)

    assert list(maiores["cod_municipio"]) == ["1500200", "1500100", "1500300", "1500400", "1500050"]
    assert list(menores["cod_municipio"]) == ["1500100", "1500300", "1500400", "1500200", "1500050"]
    assert list(maiores["posicao"]) == [1, 2, 3, 4, 5] and list(maiores.columns) == ["posicao", *municipios.columns]
    assert list(data.ranking(municipios, "tx", 2)["cod_municipio"]) == ["1500200", "1500100"]


def test_ranking_independe_da_ordem_de_entrada(gold: data.GoldData) -> None:
    embaralhado = gold.municipios.sample(frac=1, random_state=7)
    for coluna in ("tx_mort_pos_neonatal", "nascidos_vivos", "quartil_sem_rede_agua"):
        a = data.ranking(gold.municipios, coluna, 12)
        b = data.ranking(embaralhado, coluna, 12)
        assert list(a["cod_municipio"]) == list(b["cod_municipio"])
    topo = data.ranking(gold.municipios, "tx_mort_pos_neonatal", 3)
    assert list(topo["nome_municipio"]) == ["Belém", "Marabá", "Óbidos"]  # 13,03 · 6,59 · 4,41
    assert data.ranking(gold.municipios, "tx_mort_pos_neonatal", 12).iloc[-1]["nome_municipio"] == "Ourém"  # NULL


def test_municipio_padrao_e_o_de_mais_nascidos(gold: data.GoldData) -> None:
    assert data.municipio_padrao(gold.municipios) == "1510011"  # Bragança, 3.307
    empate = pd.DataFrame({"cod_municipio": ["1500200", "1500100"], "nascidos_vivos": [5, 5]})
    assert data.municipio_padrao(empate) == "1500100"


# --- Ficha do município -----------------------------------------------------------------------------------------


def test_dashboard__ficha_do_municipio(gold: data.GoldData, fato_gold: dict[str, dict[str, Any]]) -> None:
    for codigo, g in fato_gold.items():
        f = data.ficha(gold.municipios, codigo)
        assert f["nome_municipio"] == g["nome_municipio"] and f["grupo_prestador"] == g["grupo"]
        for coluna in ("quartil_sem_rede_agua", "quartil_esgoto_precario", "nascidos_vivos", "obitos_pos_neonatal",
                       "obitos_neonatal_precoce"):
            assert f[coluna] == g[coluna], (codigo, coluna)
        for coluna in ("pct_dom_sem_rede_agua", "pct_dom_esgoto_precario", "tx_mort_pos_neonatal",
                       "tx_mort_neonatal_precoce"):
            assert f[coluna] == (None if g[coluna] is None else float(g[coluna])), (codigo, coluna)
    ourem = data.ficha(gold.municipios, "1510012")
    assert ourem["tx_mort_pos_neonatal"] is None and ourem["nascidos_vivos"] == 0


def test_ficha_de_codigo_inexistente(gold: data.GoldData) -> None:
    with pytest.raises(KeyError):
        data.ficha(gold.municipios, "1599999")
    with pytest.raises(KeyError):
        data.ficha(gold.municipios, "510001")  # sem o prefixo/zero: não casa por aproximação


# --- Mapa: FeatureCollection e orientação -----------------------------------------------------------------------


@pytest.fixture(scope="module")
def env_144(tmp_path_factory: pytest.TempPathFactory) -> DashboardEnv:
    return build_dashboard_env(tmp_path_factory.mktemp("dash144"), muns_144())


@pytest.mark.parametrize("coluna", ["tx_mort_pos_neonatal", "tx_mort_neonatal_precoce", "pct_dom_sem_rede_agua",
                                    "pct_dom_esgoto_precario"])
def test_dashboard__mapa_com_os_144_municipios(env_144: DashboardEnv, coluna: str) -> None:
    gold = data.load_gold(env_144.config.paths.warehouse)
    con = duckdb.connect(str(env_144.config.paths.warehouse), read_only=True)
    try:
        esperado = dict(con.execute(f"SELECT cod_municipio, {coluna} FROM gold.fato_saneamento_mortalidade").fetchall())
    finally:
        con.close()

    colecao = data.feature_collection(gold.municipios, gold.geometrias, coluna)

    assert colecao["type"] == "FeatureCollection" and len(colecao["features"]) == 144
    ids = [f["id"] for f in colecao["features"]]
    assert ids == sorted(esperado) and len(set(ids)) == 144
    for feature in colecao["features"]:
        assert feature["type"] == "Feature" and feature["properties"]["cod_municipio"] == feature["id"]
        valor = esperado[feature["id"]]
        assert feature["properties"][coluna] == (None if valor is None else float(valor))
        assert feature["geometry"] == gold.geometrias[feature["id"]]
    json.dumps(colecao, allow_nan=False)  # serializável em JSON padrão (o Plotly a envia ao navegador)


def test_feature_collection_com_taxa_nula_vira_null(gold: data.GoldData) -> None:
    colecao = data.feature_collection(gold.municipios, gold.geometrias, "tx_mort_pos_neonatal")
    ourem = next(f for f in colecao["features"] if f["id"] == "1510012")
    assert ourem["properties"]["tx_mort_pos_neonatal"] is None
    json.dumps(colecao, allow_nan=False)


def test_feature_collection_de_um_filtro_e_municipio_sem_geometria(gold: data.GoldData) -> None:
    sel = data.filtrar(gold.municipios, [3])
    colecao = data.feature_collection(sel, gold.geometrias, "pct_dom_esgoto_precario")
    assert [f["id"] for f in colecao["features"]] == list(sel["cod_municipio"])
    with pytest.raises(KeyError):
        data.feature_collection(sel, {}, "pct_dom_esgoto_precario")


def _area(anel: list[list[float]]) -> float:
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(anel, anel[1:])) / 2


def _q(lon: float, lat: float, lado: float, horario: bool = False) -> list[list[float]]:
    anel = [[lon, lat], [lon + lado, lat], [lon + lado, lat + lado], [lon, lat + lado], [lon, lat]]
    return anel[::-1] if horario else anel


def _fc(*geometrias: dict[str, Any]) -> dict[str, Any]:
    return {"type": "FeatureCollection",
            "features": [{"type": "Feature", "id": str(i), "properties": {"x": i}, "geometry": g}
                         for i, g in enumerate(geometrias)]}


def test_orientacao_d3_externo_horario_buracos_anti_horarios() -> None:
    poligono = {"type": "Polygon", "coordinates": [_q(-50, -3, 1), _q(-49.8, -2.8, 0.2, horario=True)]}  # RFC 7946
    multi = {"type": "MultiPolygon", "coordinates": [[_q(-48, -3, 1, horario=True)],               # já horário
                                                     [_q(-46, -3, 1), _q(-45.9, -2.9, 0.1)]]}       # buraco anti-h.
    colecao = _fc(poligono, multi)
    copia = copy.deepcopy(colecao)

    saida = data.orientacao_d3(colecao)

    assert colecao == copia  # a entrada (e portanto a Gold) não é alterada
    aneis = [saida["features"][0]["geometry"]["coordinates"], *saida["features"][1]["geometry"]["coordinates"]]
    for poly in aneis:
        assert _area(poly[0]) < 0  # externo horário
        assert all(_area(buraco) > 0 for buraco in poly[1:])  # buracos anti-horários
    # só a ordem dos vértices muda: mesmo conjunto de pontos, mesmo fechamento, mesmas propriedades e ids
    for f_in, f_out in zip(colecao["features"], saida["features"]):
        assert {k: v for k, v in f_in.items() if k != "geometry"} == {k: v for k, v in f_out.items() if k != "geometry"}
        assert f_in["geometry"]["type"] == f_out["geometry"]["type"]
    entrada_aneis = [poligono["coordinates"], *multi["coordinates"]]
    for antes, depois in zip(entrada_aneis, aneis):
        for a, d in zip(antes, depois):
            assert sorted(map(tuple, a)) == sorted(map(tuple, d)) and d[0] == d[-1]
    assert saida["features"][1]["geometry"]["coordinates"][0] == multi["coordinates"][0]  # já certo: intocado
    assert data.orientacao_d3(saida) == saida  # idempotente


def test_orientacao_d3_nao_altera_as_geometrias_lidas_da_gold(gold: data.GoldData,
                                                              fato_gold: dict[str, dict[str, Any]]) -> None:
    colecao = data.feature_collection(gold.municipios, gold.geometrias, "tx_mort_pos_neonatal")
    saida = data.orientacao_d3(colecao)

    assert all(_area(f["geometry"]["coordinates"][0]) < 0 for f in saida["features"])
    for codigo, linha in fato_gold.items():  # GoldData.geometrias continua igual ao texto da Gold
        assert json.dumps(gold.geometrias[codigo], sort_keys=True, separators=(",", ":")) == linha["geometria_geojson"]
        assert _area(gold.geometrias[codigo]["coordinates"][0]) > 0  # anti-horário, como na malha (RFC 7946)


# --- Download da tabela -----------------------------------------------------------------------------------------


def test_dashboard__download_da_tabela(gold: data.GoldData) -> None:
    sel = data.filtrar(gold.municipios, [1, 2, 5], nv_minimo=0)
    tabela = data.tabela_municipios(sel)

    conteudo = data.csv_bytes(tabela)

    linhas = list(csv.DictReader(io.StringIO(conteudo.decode("utf-8"))))
    assert list(linhas[0].keys()) == list(data.COLUNAS_TABELA) == list(tabela.columns)
    assert not any("geometria" in c for c in linhas[0])
    assert len(linhas) == len(sel) == 9
    assert sorted(li["cod_municipio"] for li in linhas) == sorted(sel["cod_municipio"])
    assert [li["nome_municipio"] for li in linhas] == sorted(li["nome_municipio"] for li in linhas)
    belem = next(li for li in linhas if li["cod_municipio"] == "1510001")
    g = data.ficha(gold.municipios, "1510001")
    assert belem["nome_municipio"] == "Belém"  # UTF-8, acento preservado
    assert (int(belem["nascidos_vivos"]), float(belem["tx_mort_pos_neonatal"]),
            int(belem["quartil_sem_rede_agua"])) == (g["nascidos_vivos"], g["tx_mort_pos_neonatal"],
                                                    g["quartil_sem_rede_agua"])
    ourem = next(li for li in linhas if li["cod_municipio"] == "1510012")
    assert ourem["tx_mort_pos_neonatal"] == ""  # taxa NULL na Gold vira célula vazia
    assert b"\r\n" not in conteudo and not conteudo.startswith(b"\xef\xbb\xbf")


def test_csv_de_selecao_vazia_tem_so_o_cabecalho(gold: data.GoldData) -> None:
    conteudo = data.csv_bytes(data.tabela_municipios(data.filtrar(gold.municipios, [])))
    assert conteudo.decode("utf-8").strip() == ",".join(data.COLUNAS_TABELA)


# --- Aviso e análise seguinte (extração do texto de lauda/08) ----------------------------------------------------


def test_dashboard__aviso_e_analise_seguinte__extraida_da_lauda_08() -> None:
    analises = data.analise_seguinte(LAUDA_08)

    assert set(analises) == {"H1", "H2", "H3"}
    assert all(len(t) > 40 for t in analises.values()), analises
    assert analises["H1"].startswith("correlação de Spearman entre `pct_dom_sem_rede_agua`")
    assert analises["H2"].startswith("a mesma de H1")
    assert analises["H3"].startswith("Kruskal-Wallis")
    for texto in analises.values():
        assert "\n" not in texto and "  " not in texto and "**Análise seguinte" not in texto and "##" not in texto
    # o texto é o do parágrafo inteiro da lauda (até a linha em branco), sem cortar no meio
    bruto = " ".join(LAUDA_08.read_text(encoding="utf-8").split())
    assert all(t in bruto for t in analises.values())


def test_analise_seguinte_paragrafo_multilinha_e_fim_de_arquivo(tmp_path: Path) -> None:
    md = tmp_path / "08.md"
    md.write_text("# Título\n\n**Análise seguinte (H1):** linha um\ncontinua aqui.\n\n## Outra seção\n\n"
                  "**Análise seguinte (H2):**   só uma linha.\n   \n texto que não entra\n\n"
                  "**Análise seguinte (H3):** última, sem linha em branco no fim", encoding="utf-8")
    assert data.analise_seguinte(md) == {"H1": "linha um continua aqui.", "H2": "só uma linha.",
                                         "H3": "última, sem linha em branco no fim"}


def test_analise_seguinte_arquivo_ausente_ou_invalido(tmp_path: Path) -> None:
    assert data.analise_seguinte(tmp_path / "nao_existe.md") == {}
    ruim = tmp_path / "latin1.md"
    ruim.write_bytes("**Análise seguinte (H1):** são".encode("latin-1"))
    assert data.analise_seguinte(ruim) == {}


# --- Proveniência (rodapé) --------------------------------------------------------------------------------------


def test_hashes_atual_e_referencia(env: DashboardEnv, tmp_path: Path) -> None:
    h = data.hashes(env.config)
    assert h["atual"] == fingerprint_of_warehouse(env.config.paths.warehouse).hash_global
    assert h["referencia"] is None  # a config sintética não tem lauda/reproducao.json no diretório dela


def test_fontes_vem_do_config(env: DashboardEnv) -> None:
    fontes = data.fontes(env.config)
    assert [f["id"] for f in fontes] == [s.id for s in env.config.sources]
    assert all(set(f) == {"id", "orgao", "descricao", "pagina"} for f in fontes)


# --- Funções movidas do app para data.py (ressalva R3 do reviewer) ----------------------------------------------


def test_municipios_por_grupo(gold: data.GoldData) -> None:
    assert data.municipios_por_grupo(gold.municipios) == {1: 4, 2: 4, 3: 2, 4: 1, 5: 1}
    assert data.municipios_por_grupo(data.filtrar(gold.municipios, [3])) == {3: 2}  # grupo vazio não aparece
    contagem = data.municipios_por_grupo(gold.municipios)
    assert all(type(k) is int and type(v) is int for k, v in contagem.items())  # chaves comparáveis aos ids da Gold


@pytest.mark.parametrize(
    "grupos, coluna, esperado",
    [(None, "tx_mort_pos_neonatal", (0.74, 13.03)), (None, "pct_dom_sem_rede_agua", (17.0, 94.0)),
     ([5], "tx_mort_pos_neonatal", (0.0, 1.0)), ([], "pct_dom_esgoto_precario", (0.0, 1.0)),
     ([3], "pct_dom_esgoto_precario", (26.3, 40.0))],
    ids=["taxa_ignora_null", "agua", "so_null", "vazio", "um_grupo"],
)
def test_faixa_metrica(gold: data.GoldData, grupos: list[int] | None, coluna: str,
                       esperado: tuple[float, float]) -> None:
    assert data.faixa_metrica(data.filtrar(gold.municipios, grupos), coluna) == esperado


@pytest.mark.parametrize(
    "valor, referencia, esperado",
    [(4.28, 2.93, 1.35), (2.93, 2.93, 0.0), (0.0, 3.97, -3.97), (2.935, 2.93, 0.01), (1.005, 0.0, 1.01),
     (None, 2.93, None), (float("nan"), 2.93, None), (2.0, None, None), (2.0, float("nan"), None)],
)
def test_diferenca_para(valor: float | None, referencia: float | None, esperado: float | None) -> None:
    assert data.diferenca_para(valor, referencia) == esperado
