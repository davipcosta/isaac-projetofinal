"""Funções de `src/dashboard/data.py` sobre Golds sintéticas (change `dashboard-streamlit`), offline.

Cenários da spec `openspec/changes/dashboard-streamlit/specs/dashboard/spec.md` cobertos aqui (versão sintética; os
números da Gold real estão em `tests/integration/test_dashboard_real.py`): "KPIs do Pará", "Taxas por quartil e por
grupo", "Filtro não altera a Gold" (parte das funções: filtro só escolhe linhas, nada é recalculado, o banco não muda),
"Mapa com os 144 municípios", "Ficha do município", "Download da tabela", "Aviso e análise seguinte" (extração do texto
de `lauda/08`) e, de "Somente Gold"/"Renderização sem erro", a leitura somente leitura com a conexão fechada.

Change `dashboard-apresentacao` (spec `openspec/changes/dashboard-apresentacao/specs/dashboard/spec.md`), na
segunda metade do arquivo: "Arquivos da Bronze listados" (manifesto versionado: 11 arquivos, 7 fontes, 23.219.849
bytes), "Somente leitura do manifesto", "Manifesto ausente ou inválido", "Entrada malformada no manifesto", "Ligação
pelas chaves", "Diagrama fiel ao esquema" (contra os `CREATE TABLE` de `src/silver/schema.sql` e `src/gold/schema.sql`),
"Critério descritivo…", "Critério de H3" e "Critério com filtros" (funções `criterio_*`: atendido, não atendido, empate,
valores não arredondados, quartil/grupo vazio → indisponível), "Como medimos com as categorias da fonte" (lidas do
config), "Conteúdo ausente ou inválido" (`carregar_conteudo`: arquivo ausente, YAML inválido, chave faltando, texto
vazio, marcador desconhecido, `{nome.attr}`, `{nome[0]}`, conversão e formato) e "Textos sem números da Gold
digitados" (todo número do `conteudo.yaml` fora da lista de permitidos; marcadores do conjunto fechado).

Oráculo independente: as somas e taxas esperadas saem das definições `Mun` (frações exatas, arredondamento meio para
cima no fim), não de `src.dashboard`. Quartis e grupos esperados são os **gravados pela Gold** (o dashboard não os
recalcula, por definição).
"""

from __future__ import annotations

import copy
import csv
import dataclasses
import hashlib
import io
import json
import math
import re
import statistics
from collections.abc import Callable, Iterator
from fractions import Fraction
from pathlib import Path
from typing import Any

import pandas as pd
import pytest
import yaml

from src.config import Config, load_config
from src.dashboard import data
from src.gold.fingerprint import fingerprint_of_database
from src.utils.db import APPLICATION_NAME, Connection, DatabaseError, database_exists, fetch_all, fetch_dicts
from tests.conftest import PROJECT_ROOT
from tests.dashboard_support import (
    LAUDA_08,
    DashboardEnv,
    build_dashboard_env,
    half_up,
    muns_144,
    muns_gradiente,
    muns_sinteticos,
    somas,
    taxa,
)
from tests.db_support import abrir, banco_do_teste, copia_do_banco, estado_do_banco

MULT = 1000


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> DashboardEnv:
    return build_dashboard_env(tmp_path_factory.mktemp("dash"), muns_sinteticos())


@pytest.fixture(scope="module")
def gold(env: DashboardEnv) -> data.GoldData:
    return data.load_gold(env.config.database)


@pytest.fixture(scope="module")
def fato_gold(env: DashboardEnv) -> dict[str, dict[str, Any]]:
    """Linhas da Gold lidas direto do banco (fonte da verdade dos quartis e grupos)."""
    con = abrir(env.config.database, read_only=True)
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


def _conexoes_do_app(db: Any) -> int:
    """Conexões abertas no banco pelo projeto (`application_name` de `src.utils.db`)."""
    con = abrir(db, read_only=True)
    try:
        return int(fetch_all(con, "SELECT COUNT(*) FROM pg_stat_activity WHERE datname = %s AND application_name = %s "
                                  "AND pid <> pg_backend_pid()", [db.dbname, APPLICATION_NAME])[0][0])
    finally:
        con.close()


def test_load_gold_nao_altera_o_banco_e_fecha_a_conexao(env: DashboardEnv) -> None:
    banco = env.config.database
    antes = estado_do_banco(banco)

    data.load_gold(banco)

    assert estado_do_banco(banco) == antes
    assert _conexoes_do_app(banco) == 0  # a conexão de `load_gold` foi fechada (nenhuma sessão ficou no servidor)


class _ConexaoEspiao:
    """Embrulha a conexão real do PostgreSQL e registra o `close()` (o coletor de lixo também fecharia a conexão ao sair
    da função, então só o registro explícito prova o fechamento pedido pelo design)."""

    abertas: list[_ConexaoEspiao] = []

    def __init__(self, real: Connection, kwargs: dict[str, Any]) -> None:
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
    banco = env.config.database
    if cenario == "sem_gold":
        banco = banco_do_teste("w")
        abrir(banco).close()
    real_connect = data.connect
    _ConexaoEspiao.abertas.clear()
    monkeypatch.setattr(data, "connect", lambda *a, **k: _ConexaoEspiao(real_connect(*a, **k), k))

    if cenario == "gold_ok":
        data.load_gold(banco)
    else:
        with pytest.raises(data.GoldIndisponivel):
            data.load_gold(banco)

    assert len(_ConexaoEspiao.abertas) == 1
    assert _ConexaoEspiao.abertas[0].fechada and _ConexaoEspiao.abertas[0].kwargs == {"read_only": True}


def test_load_gold_abre_em_somente_leitura(env: DashboardEnv, monkeypatch: pytest.MonkeyPatch) -> None:
    """A sessão de `load_gold` é somente leitura: uma escrita por ela seria recusada pelo servidor."""
    real_connect = data.connect
    sessoes: list[Any] = []

    def espiao(*a: Any, **k: Any) -> Any:
        con = real_connect(*a, **k)
        sessoes.append(fetch_all(con, "SHOW default_transaction_read_only")[0][0])
        with pytest.raises(DatabaseError, match="read-only transaction"):
            con.execute("CREATE TABLE gold.intrusa (x INTEGER)")
        con.rollback()
        return con

    outro = abrir(env.config.database, read_only=True)  # convive com outro leitor aberto
    monkeypatch.setattr(data, "connect", espiao)
    try:
        assert len(data.load_gold(env.config.database).municipios) == 12
    finally:
        outro.close()
    assert sessoes == ["on"]


def test_load_gold_banco_ausente_nao_cria_o_banco(tmp_path: Path) -> None:
    alvo = banco_do_teste("nao_existe")
    with pytest.raises(data.GoldIndisponivel, match="não foi possível conectar.*does not exist"):
        data.load_gold(alvo)
    assert not database_exists(alvo)


def test_load_gold_sem_esquema_gold(tmp_path: Path) -> None:
    banco = banco_do_teste("w")
    con = abrir(banco)
    con.execute("CREATE SCHEMA silver; CREATE TABLE silver.municipio (cod_municipio VARCHAR)")
    con.close()
    antes = estado_do_banco(banco)

    with pytest.raises(data.GoldIndisponivel) as info:
        data.load_gold(banco)

    assert all(t in str(info.value) for t in data.TABELAS_GOLD)
    assert estado_do_banco(banco) == antes


def test_load_gold_esquema_gold_incompleto_ou_antigo(env: DashboardEnv, tmp_path: Path) -> None:
    """Gold de antes da change (sem `geometria_geojson`) → GoldIndisponivel, não KeyError/UndefinedColumn cru."""
    copia = copia_do_banco(env.config.database, "w")
    con = abrir(copia)
    con.execute("ALTER TABLE gold.dim_municipio DROP COLUMN geometria_geojson")
    con.close()
    with pytest.raises(data.GoldIndisponivel, match="formato esperado"):
        data.load_gold(copia)


def test_load_gold_servidor_inacessivel(tmp_path: Path) -> None:
    # porta fechada em loopback: a conexão é recusada e vira GoldIndisponivel (sem stack trace na tela)
    inacessivel = dataclasses.replace(banco_do_teste(), port=9, connect_timeout=2)
    with pytest.raises(data.GoldIndisponivel, match="não foi possível conectar"):
        data.load_gold(inacessivel)
    with pytest.raises(data.GoldIndisponivel, match="não foi possível conectar"):
        data.assinatura_gold(inacessivel)


def test_load_gold_geometria_ilegivel(env: DashboardEnv, tmp_path: Path) -> None:
    copia = copia_do_banco(env.config.database, "w")
    con = abrir(copia)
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
    banco = env.config.database
    antes_sha, antes_fp = estado_do_banco(banco), fingerprint_of_database(banco).hash_global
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
    assert estado_do_banco(banco) == antes_sha and fingerprint_of_database(banco).hash_global == antes_fp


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
    gold = data.load_gold(env_144.config.database)
    con = abrir(env_144.config.database, read_only=True)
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
    assert h["atual"] == fingerprint_of_database(env.config.database).hash_global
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


# =================================================================================================================
# Change `dashboard-apresentacao` (spec `openspec/changes/dashboard-apresentacao/specs/dashboard/spec.md`)
# =================================================================================================================

PROJETO = load_config(PROJECT_ROOT / "config.yaml")
"""Config do projeto (só leitura): fontes, regras da Silver/Gold e o `conteudo.yaml` versionado."""

MANIFESTO_REAL: Path = PROJECT_ROOT / "data" / "bronze" / "manifest.json"
"""Manifesto versionado da Bronze (11 arquivos, 7 fontes)."""


def _sha_mtime(path: Path) -> tuple[str, int]:
    return hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns


def _ptbr(valor: float, casas: int = 2) -> str:
    """Formatação pt-BR escrita aqui (oráculo independente de `data.fmt_num`)."""
    return f"{valor:,.{casas}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _config_com_bronze(env: DashboardEnv, tmp_path: Path, manifesto: Any) -> Config:
    """Config do ambiente com `paths.bronze` numa pasta nova com o manifesto dado (`None` = sem manifesto)."""
    texto = env.config_path.read_text(encoding="utf-8").replace(str(env.config.paths.bronze), str(tmp_path / "b"))
    assert str(tmp_path / "b") in texto
    (tmp_path / "b").mkdir(parents=True)
    if isinstance(manifesto, bytes):
        (tmp_path / "b" / "manifest.json").write_bytes(manifesto)
    elif manifesto is not None:
        (tmp_path / "b" / "manifest.json").write_text(json.dumps(manifesto), encoding="utf-8")
    cfg = tmp_path / "config.yaml"
    cfg.write_text(texto, encoding="utf-8")
    return load_config(cfg)


# --- Arquivos da Bronze listados / Somente leitura do manifesto -------------------------------------------------


def test_dashboard__arquivos_da_bronze_listados__manifesto_versionado() -> None:
    if not MANIFESTO_REAL.is_file():  # ex.: a cópia limpa de test_execucao_pipeline__instalacao_do_zero, sem data/
        pytest.skip(f"{MANIFESTO_REAL} não existe (data/bronze/ é versionado: rode a partir do repositório)")
    documento = json.loads(MANIFESTO_REAL.read_text(encoding="utf-8"))
    antes = _sha_mtime(MANIFESTO_REAL)
    arquivos_antes = {p: _sha_mtime(p) for p in MANIFESTO_REAL.parent.rglob("*") if p.is_file()}

    tabela, avisos = data.arquivos_bronze(PROJETO)

    assert avisos == []
    assert len(tabela) == 11 and tabela["source_id"].nunique() == 7
    assert set(tabela["source_id"]) == {s.id for s in PROJETO.sources}
    assert int(tabela["size_bytes"].sum()) == sum(e["size_bytes"] for e in documento) == 23_219_849
    assert data.fmt_int(int(tabela["size_bytes"].sum())) == "23.219.849"
    assert list(tabela.columns) == list(data.CAMPOS_MANIFESTO)
    pares = list(zip(tabela["source_id"], tabela["filename"]))
    assert pares == sorted(pares)  # ordenado por fonte e arquivo
    por_fonte = tabela.groupby("source_id").size().to_dict()
    assert por_fonte["rc_obitos"] == por_fonte["rc_nascidos"] == 3 and sum(por_fonte.values()) == 11
    # os valores são os do manifesto, sem transformação
    esperado = {(e["source_id"], e["filename"]): {c: e[c] for c in data.CAMPOS_MANIFESTO} for e in documento}
    for linha in tabela.to_dict("records"):
        assert linha == esperado[(linha["source_id"], linha["filename"])]
    # somente leitura: manifesto e arquivos da Bronze intactos (sha256 e mtime)
    assert _sha_mtime(MANIFESTO_REAL) == antes
    assert {p: _sha_mtime(p) for p in MANIFESTO_REAL.parent.rglob("*") if p.is_file()} == arquivos_antes


def test_arquivos_bronze_do_manifesto_sintetico(env: DashboardEnv) -> None:
    tabela, avisos = data.arquivos_bronze(env.config)

    assert avisos == [] and len(tabela) == len(env.manifesto) == 11
    assert int(tabela["size_bytes"].sum()) == sum(e["size_bytes"] for e in env.manifesto) == 66_077


def test_arquivos_bronze_nao_importa_o_coletor() -> None:
    """Leitor próprio (ressalva R10): `data.py` não importa `src.bronze` (que traz o coletor e o `requests`)."""
    import subprocess
    import sys

    codigo = ("import sys, src.dashboard.data; "
              "print(sorted(m for m in sys.modules if m.startswith(('src.bronze', 'requests', 'urllib3'))))")
    saida = subprocess.run([sys.executable, "-c", codigo], cwd=PROJECT_ROOT, capture_output=True, text=True,
                           check=True, timeout=120)
    assert saida.stdout.strip() == "[]", saida.stdout


# --- Manifesto ausente ou inválido ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "manifesto, trecho",
    [(None, "não pôde ser lido"), (b"{ isto nao e json", "não pôde ser lido"), (b"", "não pôde ser lido"),
     (b"\xff\xfe\x00latin", "não pôde ser lido"), ({"files": []}, "não é uma lista"), ("texto", "não é uma lista"),
     (42, "não é uma lista"), (b"null", "não é uma lista")],
    ids=["ausente", "json_invalido", "vazio", "nao_utf8", "objeto", "string", "numero", "null"],
)
def test_dashboard__manifesto_ausente_ou_invalido(env: DashboardEnv, tmp_path: Path, manifesto: Any,
                                                  trecho: str, caplog: pytest.LogCaptureFixture) -> None:
    config = _config_com_bronze(env, tmp_path, manifesto)
    pasta = config.paths.bronze
    antes = {p.name: _sha_mtime(p) for p in pasta.iterdir()}

    tabela, avisos = data.arquivos_bronze(config)

    assert tabela.empty and list(tabela.columns) == list(data.CAMPOS_MANIFESTO)
    assert int(tabela["size_bytes"].sum()) == 0
    assert len(avisos) == 1 and "manifest.json" in avisos[0] and trecho in avisos[0]
    assert any("manifesto da Bronze" in r.getMessage() for r in caplog.records)  # também no log
    assert {p.name: _sha_mtime(p) for p in pasta.iterdir()} == antes  # nada gravado


# --- Entrada malformada no manifesto ----------------------------------------------------------------------------


def _entradas(env: DashboardEnv) -> list[dict[str, Any]]:
    return copy.deepcopy(env.manifesto)


@pytest.mark.parametrize("campo", list(data.CAMPOS_MANIFESTO))
def test_dashboard__entrada_malformada_no_manifesto__campo_ausente(env: DashboardEnv, tmp_path: Path,
                                                                   campo: str) -> None:
    entradas = _entradas(env)
    del entradas[2][campo]
    nome = env.manifesto[2]["filename"]

    tabela, avisos = data.arquivos_bronze(_config_com_bronze(env, tmp_path, entradas))

    assert len(tabela) == 10 and nome not in set(tabela["filename"])
    assert "Fonte 'censo2022_agua' sem arquivo no manifesto da Bronze." in avisos  # fonte de um arquivo só
    omitidas = [a for a in avisos if "omitida" in a]
    assert len(omitidas) == 1 and "entrada nº 3 (índice 2)" in omitidas[0] and campo in omitidas[0]
    if campo != "filename":
        assert f"'{nome}'" in omitidas[0]  # o aviso cita o arquivo quando há filename


@pytest.mark.parametrize("valor", ["1234", 12.5, 1e3, None, True, -1, [10], {"n": 1}],
                         ids=["texto", "decimal", "float_inteiro", "nulo", "booleano", "negativo", "lista", "objeto"])
def test_dashboard__entrada_malformada_no_manifesto__size_bytes_nao_inteiro(env: DashboardEnv, tmp_path: Path,
                                                                            valor: Any) -> None:
    entradas = _entradas(env)
    entradas[0]["size_bytes"] = valor

    tabela, avisos = data.arquivos_bronze(_config_com_bronze(env, tmp_path, entradas))

    assert len(tabela) == 10 and int(tabela["size_bytes"].sum()) == 66_077 - env.manifesto[0]["size_bytes"]
    assert len(avisos) == 2  # a entrada omitida e a fonte (de um arquivo só) que ficou sem arquivo
    assert "entrada nº 1 (índice 0)" in avisos[0] and "size_bytes" in avisos[0] and "omitida" in avisos[0]
    assert f"'{env.manifesto[0]['filename']}'" in avisos[0]
    assert avisos[1] == "Fonte 'ibge_municipios' sem arquivo no manifesto da Bronze."


@pytest.mark.parametrize(
    "entrada, trecho",
    [("texto solto", "não é um objeto"), (None, "não é um objeto"), ([1, 2], "não é um objeto"),
     ({"source_id": ""}, "faltam os campos")],
)
def test_entrada_que_nao_e_objeto_cita_so_a_posicao(env: DashboardEnv, tmp_path: Path, entrada: Any,
                                                    trecho: str) -> None:
    entradas = [*_entradas(env), entrada]

    tabela, avisos = data.arquivos_bronze(_config_com_bronze(env, tmp_path, entradas))

    assert len(tabela) == 11
    assert len(avisos) == 1 and "entrada nº 12 (índice 11)" in avisos[0] and trecho in avisos[0]


@pytest.mark.parametrize("campo", ["source_id", "filename", "format", "collected_at_utc", "sha256", "url"])
@pytest.mark.parametrize("valor", ["", 7, None])
def test_entrada_com_campo_de_texto_vazio_ou_de_outro_tipo(env: DashboardEnv, tmp_path: Path, campo: str,
                                                           valor: Any) -> None:
    entradas = _entradas(env)
    entradas[5][campo] = valor

    tabela, avisos = data.arquivos_bronze(_config_com_bronze(env, tmp_path, entradas))

    assert len(tabela) == 10
    omitidas = [a for a in avisos if "omitida" in a]
    assert len(omitidas) == 1 and "entrada nº 6 (índice 5)" in omitidas[0] and campo in omitidas[0]


def test_dashboard__entrada_malformada_no_manifesto__fonte_sem_arquivo(env: DashboardEnv, tmp_path: Path) -> None:
    entradas = [e for e in _entradas(env) if e["source_id"] not in {"sinisa2023", "rc_nascidos"}]

    tabela, avisos = data.arquivos_bronze(_config_com_bronze(env, tmp_path, entradas))

    assert len(tabela) == 7 and set(tabela["source_id"]) == {s.id for s in env.config.sources} - {"sinisa2023",
                                                                                                    "rc_nascidos"}
    assert sorted(avisos) == sorted(["Fonte 'rc_nascidos' sem arquivo no manifesto da Bronze.",
                                     "Fonte 'sinisa2023' sem arquivo no manifesto da Bronze."])


def test_entrada_de_fonte_fora_do_config_e_omitida(env: DashboardEnv, tmp_path: Path) -> None:
    entradas = _entradas(env)
    entradas.insert(0, {**entradas[0], "source_id": "datasus_sim", "filename": "sim.csv"})

    tabela, avisos = data.arquivos_bronze(_config_com_bronze(env, tmp_path, entradas))

    assert len(tabela) == 11 and "datasus_sim" not in set(tabela["source_id"])
    assert len(avisos) == 1 and "entrada nº 1 (índice 0), 'sim.csv'" in avisos[0] and "datasus_sim" in avisos[0]


def test_varias_entradas_malformadas_e_lista_vazia(env: DashboardEnv, tmp_path: Path) -> None:
    entradas = _entradas(env)
    entradas[1]["size_bytes"] = "x"
    del entradas[4]["url"]
    tabela, avisos = data.arquivos_bronze(_config_com_bronze(env, tmp_path, entradas))
    assert len(tabela) == 9
    assert [a.split(" omitida")[0] for a in avisos if "omitida" in a] == [
        f"Manifesto da Bronze: entrada nº 2 (índice 1), '{entradas[1]['filename']}'",
        f"Manifesto da Bronze: entrada nº 5 (índice 4), '{entradas[4]['filename']}'"]

    vazia, avisos_vazia = data.arquivos_bronze(_config_com_bronze(env, tmp_path / "v", []))
    assert vazia.empty and len(avisos_vazia) == 7  # uma por fonte sem arquivo


# --- Ligação pelas chaves / Diagrama fiel ao esquema --------------------------------------------------------------


def _tabelas_do_esquema() -> set[str]:
    texto = "\n".join((PROJECT_ROOT / "src" / camada / "schema.sql").read_text(encoding="utf-8")
                      for camada in ("silver", "gold"))
    return set(re.findall(r"CREATE TABLE\s+(?:IF NOT EXISTS\s+)?((?:silver|gold)\.\w+)", texto))


def _conteudo_projeto() -> dict[str, Any]:
    conteudo, erro = data.carregar_conteudo(PROJETO.dashboard.conteudo)
    assert erro is None and conteudo is not None
    return conteudo


def test_dashboard__ligacao_pelas_chaves__campo_do_codigo_lido_do_config() -> None:
    campos = data.campos_codigo(PROJETO)

    assert campos == {"ibge_municipios": None, "ibge_malha_municipal": "properties.codarea",
                      "censo2022_agua": "D1C", "censo2022_esgoto": "D1C", "rc_obitos": "D1C", "rc_nascidos": "D1C",
                      "sinisa2023": "Codigo do IBGE"}
    # a API de Localidades não tem o campo no config: vem do conteudo.yaml (fixo no leitor da Silver)
    assert _conteudo_projeto()["dados"]["fontes"]["ibge_municipios"]["campo_codigo"] == "id"
    # lidos do config, não digitados: trocar o config troca o campo
    assert PROJETO.silver.sidra_campos.municipio == "D1C" and PROJETO.silver.geometria.campo_codigo == "codarea"
    assert PROJETO.silver.sinisa.colunas.cod_municipio == "Codigo do IBGE"


def test_campos_codigo_seguem_o_config(base_config: dict[str, Any], write_config: Callable[[dict[str, Any]], Path]
                                       ) -> None:
    base_config["silver"]["sidra_campos"]["municipio"] = "D9C"
    base_config["silver"]["geometria"]["campo_codigo"] = "cod_ibge"
    campos = data.campos_codigo(load_config(write_config(base_config)))
    assert campos["rc_obitos"] == campos["censo2022_esgoto"] == "D9C"
    assert campos["ibge_malha_municipal"] == "properties.cod_ibge"


def test_dashboard__diagrama_fiel_ao_esquema() -> None:
    ligacoes = _conteudo_projeto()["dados"]["ligacoes"]
    esquema = _tabelas_do_esquema()

    dot = data.diagrama_ligacao(PROJETO, ligacoes)

    assert len(esquema) == 16  # 13 da Silver + 3 da Gold
    citadas = set(re.findall(r'"t_((?:silver|gold)\.[^"]+)"', dot))
    assert citadas and citadas <= esquema, citadas - esquema
    declaradas = {t for parte in ("fontes", "silver", "dominios") for k, v in ligacoes.get(parte, {}).items()
                  for t in ([k] if parte != "fontes" else []) + list(v)}
    assert declaradas <= esquema, declaradas - esquema  # toda tabela declarada em conteudo.yaml existe no DDL
    assert {t for t in esquema if t.startswith("gold.")} <= citadas  # as 3 tabelas da Gold aparecem
    fontes = set(re.findall(r'"f_([^"]+)" \[label=', dot))
    assert fontes == {s.id for s in PROJETO.sources} == set(ligacoes["fontes"])  # toda fonte do config aparece
    assert dot.startswith("digraph ligacao {") and dot.rstrip().endswith("}")


def test_dashboard__ligacao_pelas_chaves__arestas_rotuladas_pela_chave() -> None:
    conteudo = _conteudo_projeto()
    ligacoes = conteudo["dados"]["ligacoes"]
    # como o app: campos do config e, na falta (API de Localidades), o `campo_codigo` do conteudo.yaml
    campos = {f: c or conteudo["dados"]["fontes"][f].get("campo_codigo") for f, c in data.campos_codigo(PROJETO).items()}
    assert '"f_ibge_municipios" -> "t_silver.municipio" [label="? → cod_municipio"]' in data.diagrama_ligacao(
        PROJETO, ligacoes)  # sem o campo: "?" (não inventa)
    dot = data.diagrama_ligacao(PROJETO, ligacoes, campos)
    arestas = re.findall(r'^\s*"([ft]_[^"]+)" -> "(t_[^"]+)"(?: \[(.*)\])?;', dot, re.MULTILINE)
    rotulo = {(a, b): attrs for a, b, attrs in arestas}

    for campo, fonte, tabela in [("D1C", "censo2022_agua", "silver.censo_domicilio_agua"),
                                 ("D1C", "rc_obitos", "silver.obito_infantil"),
                                 ("properties.codarea", "ibge_malha_municipal", "silver.municipio_geometria"),
                                 ("Codigo do IBGE", "sinisa2023", "silver.municipio_prestador_agua"),
                                 ("id", "ibge_municipios", "silver.municipio")]:
        assert f'label="{campo} → cod_municipio"' in rotulo[(f"f_{fonte}", f"t_{tabela}")], (fonte, tabela)
    for silver, golds in ligacoes["silver"].items():
        for gold_tab in golds:
            assert 'label="cod_municipio"' in rotulo[(f"t_{silver}", f"t_{gold_tab}")]
    # cada fonte chega a pelo menos uma tabela da Gold por um caminho fonte → Silver → Gold
    for fonte in ligacoes["fontes"]:
        silvers = [b[2:] for a, b in rotulo if a == f"f_{fonte}"]
        assert any(ligacoes["silver"].get(t) for t in silvers), fonte


def test_diagrama_escapa_aspas_e_barras_dos_nomes() -> None:
    ligacoes = {"fontes": {"ibge_municipios": ['silver.a"b\\c']}, "silver": {'silver.a"b\\c': ["gold.x\ny"]}}
    dot = data.diagrama_ligacao(PROJETO, ligacoes, campos={"ibge_municipios": 'cam"po'})
    assert '"t_silver.a\\"b\\\\c"' in dot and '"t_gold.x\\ny"' in dot and 'label="cam\\"po → cod_municipio"' in dot
    assert '"b\\c"' not in dot and "\ny\"" not in dot


def test_diagrama_sem_ligacoes_ainda_mostra_todas_as_fontes() -> None:
    dot = data.diagrama_ligacao(PROJETO, {})
    assert set(re.findall(r'"f_([^"]+)" \[label=', dot)) == {s.id for s in PROJETO.sources}
    assert "->" not in dot


def test_dashboard__diagrama_fiel_ao_esquema__cobertura_calculada_da_gold(env: DashboardEnv,
                                                                          gold: data.GoldData) -> None:
    """Cobertura do SINISA e n "Sem informação" vêm da Gold (aqui, 11 de 12 e 1), não de texto."""
    cobertura = data.cobertura_fontes(gold, env.config)
    assert cobertura == {s.id: (11 if s.id == "sinisa2023" else 12) for s in env.config.sources}
    sem_cosanpa = data.GoldData(municipios=gold.municipios[gold.municipios["id_tipo_prestador"] != 5],
                                grupos=gold.grupos, geometrias=gold.geometrias)
    assert data.cobertura_fontes(sem_cosanpa, env.config)["sinisa2023"] == 11


# --- Critério descritivo (H1/H2): parte descritiva do critério de lauda/01 ---------------------------------------


def _tabela_quartis(nv: list[int], pos: list[int], pre: list[int]) -> pd.DataFrame:
    return pd.DataFrame({"quartil": [1, 2, 3, 4], "municipios": [1 if n else 0 for n in nv], "nascidos_vivos": nv,
                         "obitos_pos_neonatal": pos, "obitos_neonatal_precoce": pre})


@pytest.mark.parametrize(
    "nv, pos, pre, estado, dif_pos, dif_pre",
    [([1000, 1, 1, 1000], [1, 0, 0, 5], [1, 0, 0, 2], data.ATENDIDO, 4.0, 1.0),
     ([1000, 1, 1, 1000], [5, 0, 0, 1], [1, 0, 0, 1], data.NAO_ATENDIDO, -4.0, 0.0),
     ([1000, 1, 1, 1000], [1, 0, 0, 3], [1, 0, 0, 3], data.NAO_ATENDIDO, 2.0, 2.0),
     ([1000, 1, 1, 1000], [1, 0, 0, 3], [1, 0, 0, 4], data.NAO_ATENDIDO, 2.0, 3.0),
     ([1000, 1, 1, 1000], [2, 0, 0, 2], [3, 0, 0, 1], data.NAO_ATENDIDO, 0.0, -2.0),
     ([1_000_000, 1, 1, 1_000_000], [0, 0, 0, 1001], [0, 0, 0, 1000], data.ATENDIDO, 1.0, 1.0)],
    ids=["atendido", "invertido", "empate_com_precoce", "precoce_maior", "pos_zero", "decidido_sem_arredondar"],
)
def test_dashboard__criterio_descritivo__quartis(nv: list[int], pos: list[int], pre: list[int], estado: str,
                                                 dif_pos: float, dif_pre: float) -> None:
    criterio = data.criterio_quartis(_tabela_quartis(nv, pos, pre), MULT)

    assert criterio.estado == estado and criterio.motivo == ""
    assert criterio.valores == {"dif_pos": dif_pos, "dif_precoce": dif_pre}


def test_criterio_quartis_diferencas_das_contagens_sem_arredondar_no_meio() -> None:
    """Q1 = 1/3 e Q4 = 2/3 por mil: diferença exata 333,33 (arredondar as taxas antes daria 333,34)."""
    tabela = _tabela_quartis([3, 1, 1, 3], [1, 0, 0, 2], [0, 0, 0, 0])
    assert data.criterio_quartis(tabela, MULT).valores["dif_pos"] == 333.33
    # como no H1 real: taxas exatas 3,0314 e 2,5560 → −0,48 (com as arredondadas daria −0,47)
    real = _tabela_quartis([121_390, 1, 1, 77_465], [368, 0, 0, 198], [0, 0, 0, 0])
    assert (half_up(Fraction(198 * 1000, 77_465) - Fraction(368 * 1000, 121_390)), real.shape) == (-0.48, (4, 5))
    assert data.criterio_quartis(real, MULT).valores["dif_pos"] == -0.48


@pytest.mark.parametrize("vazio", [0, 3], ids=["Q1", "Q4"])
def test_dashboard__criterio_com_filtros__quartil_vazio_indisponivel(vazio: int) -> None:
    nv = [1000, 1000, 1000, 1000]
    nv[vazio] = 0
    criterio = data.criterio_quartis(_tabela_quartis(nv, [1, 1, 1, 1], [0, 0, 0, 0]), MULT)

    assert criterio.estado == data.INDISPONIVEL and criterio.valores == {}
    assert f"Q{vazio + 1}" in criterio.motivo


def test_criterio_quartis_tabela_vazia_e_os_dois_extremos_vazios() -> None:
    assert data.criterio_quartis(pd.DataFrame(columns=["quartil", "nascidos_vivos"]), MULT).estado == data.INDISPONIVEL
    dois = data.criterio_quartis(_tabela_quartis([0, 5, 5, 0], [0, 1, 1, 0], [0, 0, 0, 0]), MULT)
    assert dois.estado == data.INDISPONIVEL and "Q1 e Q4" in dois.motivo


@pytest.mark.parametrize("quartil, exposicao", [("quartil_sem_rede_agua", "pct_dom_sem_rede_agua"),
                                                ("quartil_esgoto_precario", "pct_dom_esgoto_precario")])
def test_dashboard__criterio_descritivo__gold_sintetica(gold: data.GoldData, fato_gold: dict[str, dict[str, Any]],
                                                        quartil: str, exposicao: str) -> None:
    """Oráculo pelas contagens gravadas na Gold (frações exatas), sem `src.dashboard`."""
    def taxa_exata(q: int, obitos: str) -> Fraction:
        membros = [g for g in fato_gold.values() if g[quartil] == q]
        return Fraction(sum(g[obitos] for g in membros) * MULT, sum(g["nascidos_vivos"] for g in membros))

    dif_pos = taxa_exata(4, "obitos_pos_neonatal") - taxa_exata(1, "obitos_pos_neonatal")
    dif_pre = taxa_exata(4, "obitos_neonatal_precoce") - taxa_exata(1, "obitos_neonatal_precoce")
    tabela = data.taxas_por_quartil(gold.municipios, quartil, exposicao, MULT, 4)

    criterio = data.criterio_quartis(tabela, MULT)

    assert criterio.valores == {"dif_pos": half_up(dif_pos), "dif_precoce": half_up(dif_pre)}
    assert criterio.estado == (data.ATENDIDO if dif_pos > 0 and dif_pos > dif_pre else data.NAO_ATENDIDO)


def test_criterio_atendido_na_gold_com_gradiente(tmp_path_factory: pytest.TempPathFactory) -> None:
    env_g = build_dashboard_env(tmp_path_factory.mktemp("grad"), muns_gradiente())
    g = data.load_gold(env_g.config.database)
    for quartil, exposicao in (("quartil_sem_rede_agua", "pct_dom_sem_rede_agua"),
                               ("quartil_esgoto_precario", "pct_dom_esgoto_precario")):
        criterio = data.criterio_quartis(data.taxas_por_quartil(g.municipios, quartil, exposicao, MULT, 4), MULT)
        assert (criterio.estado, criterio.valores) == (data.ATENDIDO, {"dif_pos": 9.0, "dif_precoce": 0.0})
    ids = data.ids_criterio_prestador(env_g.config)
    h3 = data.criterio_prestador(data.taxas_por_grupo(g.municipios, g.grupos, MULT), ids, MULT)
    assert h3.estado == data.ATENDIDO
    assert h3.valores["grupos"][1] == {"descricao": "Companhia estadual (COSANPA)", "taxa": 10.5, "mediana": 63.0}
    assert (h3.valores["maior_taxa"], h3.valores["maior_taxa_grupo"]) == (6.5, "Empresa privada")
    assert (h3.valores["maior_mediana"], h3.valores["maior_mediana_grupo"]) == (39.0, "Empresa privada")


# --- Critério de H3 ------------------------------------------------------------------------------------------------


def _tabela_grupos(linhas: list[tuple[int, int, int, float | None]]) -> pd.DataFrame:
    """(id, nascidos vivos, óbitos, mediana exata) por grupo; ids 1..5 com as descrições da config."""
    nomes = {1: "Companhia estadual (COSANPA)", 2: "Serviço municipal", 3: "Empresa privada",
             4: "Mais de um prestador", 5: "Sem informação no SINISA 2023"}
    return pd.DataFrame([{"id_tipo_prestador": i, "descricao": nomes[i], "municipios": 1 if nv else 0,
                          "nascidos_vivos": nv, "obitos_pos_neonatal": ob,
                          "tx_pos_neonatal": None, "mediana_pct_sem_rede_agua": None,
                          "mediana_pct_sem_rede_agua_exata": med} for i, nv, ob, med in linhas])


IDS_H3 = (1, 2, 3)


@pytest.mark.parametrize(
    "linhas, estado",
    [([(1, 1000, 5, 70.0), (2, 1000, 3, 40.0), (3, 1000, 4, 60.0)], data.ATENDIDO),
     # COSANPA acima do menor, mas abaixo do maior dos outros dois → não atendido (comparador = máximo)
     ([(1, 1000, 5, 50.0), (2, 1000, 3, 40.0), (3, 1000, 4, 60.0)], data.NAO_ATENDIDO),
     ([(1, 1000, 3, 70.0), (2, 1000, 2, 40.0), (3, 1000, 4, 60.0)], data.NAO_ATENDIDO),
     # empates: mediana igual ao maior / taxa igual à maior → não atendido
     ([(1, 1000, 5, 60.0), (2, 1000, 3, 40.0), (3, 1000, 4, 60.0)], data.NAO_ATENDIDO),
     ([(1, 1000, 4, 70.0), (2, 1000, 3, 40.0), (3, 1000, 4, 60.0)], data.NAO_ATENDIDO),
     ([(1, 2000, 8, 70.0), (2, 1000, 3, 40.0), (3, 1000, 4, 60.0)], data.NAO_ATENDIDO),  # 8/2000 = 4/1000
     # decidido pelos valores não arredondados: 59,014 > 59,006 e 3,0004 > 3,0001 (ambos 59,01 e 3,00 na tela)
     ([(1, 10_000, 30_004, 59.014), (2, 10_000, 30_001, 59.006), (3, 10_000, 20_000, 10.0)], data.ATENDIDO),
     ([(1, 10_000, 30_001, 59.006), (2, 10_000, 30_004, 59.014), (3, 10_000, 20_000, 10.0)], data.NAO_ATENDIDO)],
    ids=["atendido", "abaixo_do_maior_mediana", "abaixo_do_maior_taxa", "empate_mediana", "empate_taxa",
         "empate_taxa_fracao", "exato_atendido", "exato_nao_atendido"],
)
def test_dashboard__criterio_de_h3(linhas: list[tuple[int, int, int, float]], estado: str) -> None:
    criterio = data.criterio_prestador(_tabela_grupos(linhas), IDS_H3, 1)  # multiplicador 1: taxa = óbitos/NV

    assert criterio.estado == estado


def test_criterio_de_h3_valores_exibidos_e_maior_dos_outros() -> None:
    linhas = [(1, 1000, 5, 59.01), (2, 1000, 3, 38.015), (3, 1000, 4, 59.615), (4, 10, 9, 99.0), (5, 0, 0, 1.0)]
    criterio = data.criterio_prestador(_tabela_grupos(linhas), IDS_H3, MULT)

    assert criterio.estado == data.NAO_ATENDIDO
    assert set(criterio.valores["grupos"]) == {1, 2, 3}  # "Mais de um" e "Sem informação" fora do critério
    assert criterio.valores["grupos"][2] == {"descricao": "Serviço municipal", "taxa": 3.0, "mediana": 38.02}
    assert criterio.valores["grupos"][3]["mediana"] == 59.62  # meio para cima
    assert (criterio.valores["maior_mediana"], criterio.valores["maior_mediana_grupo"]) == (59.62, "Empresa privada")
    assert (criterio.valores["maior_taxa"], criterio.valores["maior_taxa_grupo"]) == (4.0, "Empresa privada")


@pytest.mark.parametrize(
    "linhas, nome",
    [([(1, 1000, 5, 70.0), (2, 1000, 3, 40.0)], "grupo 3"),
     ([(1, 1000, 5, 70.0), (2, 1000, 3, 40.0), (3, 0, 0, 60.0)], "Empresa privada"),
     ([(1, 0, 0, 70.0), (2, 1000, 3, 40.0), (3, 1000, 4, 60.0)], "Companhia estadual (COSANPA)")],
    ids=["grupo_ausente", "grupo_sem_nascidos_vivos", "alvo_sem_nascidos_vivos"],
)
def test_dashboard__criterio_com_filtros__grupo_vazio_indisponivel(linhas: list[tuple[int, int, int, float]],
                                                                   nome: str) -> None:
    criterio = data.criterio_prestador(_tabela_grupos(linhas), IDS_H3, MULT)
    assert criterio.estado == data.INDISPONIVEL and nome in criterio.motivo and criterio.valores == {}


def test_criterio_de_h3_na_gold_sintetica(env: DashboardEnv, gold: data.GoldData,
                                          fato_gold: dict[str, dict[str, Any]]) -> None:
    def grupo(i: int) -> tuple[Fraction, Fraction]:
        membros = [g for g in fato_gold.values() if g["id_tipo_prestador"] == i]
        pcts = sorted(Fraction(str(g["pct_dom_sem_rede_agua"])) for g in membros)
        n = len(pcts)
        mediana = pcts[n // 2] if n % 2 else (pcts[n // 2 - 1] + pcts[n // 2]) / 2
        return Fraction(sum(g["obitos_pos_neonatal"] for g in membros) * MULT,
                        sum(g["nascidos_vivos"] for g in membros)), mediana

    (tx1, md1), outros = grupo(1), [grupo(2), grupo(3)]
    esperado = data.ATENDIDO if tx1 > max(t for t, _ in outros) and md1 > max(m for _, m in outros) \
        else data.NAO_ATENDIDO
    ids = data.ids_criterio_prestador(env.config)

    criterio = data.criterio_prestador(data.taxas_por_grupo(gold.municipios, gold.grupos, MULT), ids, MULT)

    assert ids == (1, 2, 3) and criterio.estado == esperado
    for i, (tx, md) in zip((1, 2, 3), (grupo(1), *outros)):
        assert criterio.valores["grupos"][i]["taxa"] == half_up(tx) and criterio.valores["grupos"][i]["mediana"] == \
            half_up(md)


def test_ids_do_criterio_de_h3_vem_do_config(base_config: dict[str, Any],
                                             write_config: Callable[[dict[str, Any]], Path]) -> None:
    assert data.ids_criterio_prestador(PROJETO) == (1, 2, 3)
    grupos = base_config["gold"]["grupos_prestador"]
    grupos[0]["sigla_exigida"] = None
    del grupos[0]["sigla_exigida"]
    grupos[2]["sigla_exigida"] = "APSA"  # a empresa privada vira o grupo da hipótese
    config = load_config(write_config(base_config))
    assert data.ids_criterio_prestador(config) == (3, 1, 2)
    del grupos[2]["sigla_exigida"]
    with pytest.raises(ValueError, match="sigla_exigida"):
        data.ids_criterio_prestador(load_config(write_config(base_config)))


# --- Como medimos com as categorias da fonte (lidas do config) ----------------------------------------------------


def test_dashboard__como_medimos_com_as_categorias_da_fonte() -> None:
    h1 = data.como_medimos(PROJETO, "H1")
    h2 = data.como_medimos(PROJETO, "H2")
    h3 = data.como_medimos(PROJETO, "H3")

    assert (h1["fonte"], h1["tabela_sidra"], h1["total"]) == ("censo2022_agua", 6803, 72129)
    assert h1["categorias"] == [(72144, "Possui ligação à rede geral e a utiliza como forma principal")]
    assert (h2["fonte"], h2["tabela_sidra"], h2["total"]) == ("censo2022_esgoto", 6805, 46292)
    assert [c for c, _ in h2["categorias"]] == [72113, 92858, 72114, 72115, 92861]
    assert 46290 not in [c for c, _ in h2["categorias"]]  # subtotal: nunca somado
    assert (h3["fonte"], h3["coluna_natureza"], h3["separador"]) == ("sinisa2023", "Natureza Jurídica", ";")
    assert [(g["id"], g["regra"]) for g in h3["grupos"]] == [(1, "natureza"), (2, "natureza"), (3, "natureza"),
                                                             (4, "mais_de_um"), (5, "sem_informacao")]
    assert h3["grupos"][1]["naturezas"] == ["Município", "Autarquia"]
    with pytest.raises(KeyError):
        data.como_medimos(PROJETO, "H4")


def test_como_medimos_segue_o_config(base_config: dict[str, Any],
                                     write_config: Callable[[dict[str, Any]], Path]) -> None:
    """Nada digitado: tirar uma categoria precária do config tira a categoria do "Como medimos"."""
    base_config["silver"]["censo_esgoto"]["categorias"][92858]["precario"] = False
    config = load_config(write_config(base_config))
    assert [c for c, _ in data.como_medimos(config, "H2")["categorias"]] == [72113, 72114, 72115, 92861]


def test_desfecho_e_contraste_lidos_do_config() -> None:
    saida = data.desfecho(PROJETO)
    assert (saida["tabela_obitos"], saida["tabela_nascidos"], saida["anos"]) == (2654, 2612, (2021, 2022, 2023))
    assert saida["pos"] == {"codigo": 5935, "descricao": "28 a 364 dias", "idade_min": 28, "idade_max": 364}
    assert saida["precoce"] == {"codigo": 5923, "descricao": "Menos de 7 dias", "idade_min": 0, "idade_max": 6}


def test_municipios_por_quartil(gold: data.GoldData) -> None:
    assert data.municipios_por_quartil(gold.municipios, "quartil_sem_rede_agua", 4) == [3, 3, 3, 3]
    assert data.municipios_por_quartil(data.filtrar(gold.municipios, [1]), "quartil_sem_rede_agua", 4) == [3, 1, 0, 0]


# --- Escala de cores (D8) ------------------------------------------------------------------------------------------


def test_escala_nomeada_recortada_e_lista_usada_inteira() -> None:
    import plotly.express as px

    nomeada = data.escala_cores("Blues", 0.3, 11)
    assert len(nomeada) == 11 and nomeada[0][0] == 0 and nomeada[-1][0] == 1
    assert [c for _, c in nomeada] == px.colors.sample_colorscale("Blues", [0.3 + 0.07 * i for i in range(11)])
    rosa = ("#F7D6E6", "#EFADCE", "#E685B5", "#DE5C9D", "#D63384")
    assert data.escala_cores(rosa, 0.3, 11) == [[0.0, "#F7D6E6"], [0.25, "#EFADCE"], [0.5, "#E685B5"],
                                                [0.75, "#DE5C9D"], [1.0, "#D63384"]]  # recorte não se aplica
    assert data.escala_cores(("#000000", "#FFFFFF"), 0.9, 11) == [[0.0, "#000000"], [1.0, "#FFFFFF"]]


# --- Conteúdo ausente ou inválido (carregar_conteudo) ------------------------------------------------------------


def _conteudo_editado(tmp_path: Path, alterar: Callable[[dict[str, Any]], Any]) -> Path:
    documento = yaml.safe_load(PROJETO.dashboard.conteudo.read_text(encoding="utf-8"))
    alterar(documento)
    alvo = tmp_path / "conteudo.yaml"
    alvo.write_text(yaml.safe_dump(documento, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return alvo


def test_conteudo_do_projeto_carrega_e_nao_e_alterado() -> None:
    antes = _sha_mtime(PROJETO.dashboard.conteudo)
    conteudo, erro = data.carregar_conteudo(PROJETO.dashboard.conteudo)
    assert erro is None and set(conteudo) >= {"introducao", "dados", "hipoteses", "criterio"}
    assert _sha_mtime(PROJETO.dashboard.conteudo) == antes


@pytest.mark.parametrize(
    "conteudo_bruto, trecho",
    [(None, "não pôde ser lido"), (b"introducao: [aberto\n", "não é um YAML válido"),
     (b"a: b: c\n", "não é um YAML válido"), (b"\xff\xfe\x00", "não pôde ser lido"),
     (b"", "a chave 'raiz' deve ser um mapeamento"), (b"- uma\n- lista\n", "a chave 'raiz' deve ser um mapeamento"),
     (b"!!python/object/apply:os.system ['true']\n", "não é um YAML válido")],
    ids=["ausente", "yaml_invalido", "yaml_invalido_2", "nao_utf8", "vazio", "lista", "tag_python"],
)
def test_dashboard__conteudo_ausente_ou_invalido__arquivo(tmp_path: Path, conteudo_bruto: bytes | None,
                                                          trecho: str) -> None:
    alvo = tmp_path / "meus_textos.yaml"
    if conteudo_bruto is not None:
        alvo.write_bytes(conteudo_bruto)

    conteudo, erro = data.carregar_conteudo(alvo)

    assert conteudo is None and erro is not None
    assert erro.startswith("meus_textos.yaml:") and trecho in erro


@pytest.mark.parametrize(
    "chave",
    ["introducao", "introducao.lead", "introducao.contexto", "dados.chave", "dados.regras_ligacao", "dados.fontes",
     "dados.ligacoes", "hipoteses.H1.mecanismo", "hipoteses.H2.leitura", "hipoteses.H3.limitacao", "hipoteses.H3",
     "criterio.nota", "criterio.prestador"],
)
def test_dashboard__conteudo_ausente_ou_invalido__chave_obrigatoria(tmp_path: Path, chave: str) -> None:
    def remover(doc: dict[str, Any]) -> None:
        *caminho, ultima = chave.split(".")
        for parte in caminho:
            doc = doc[parte]
        del doc[ultima]

    conteudo, erro = data.carregar_conteudo(_conteudo_editado(tmp_path, remover))

    assert conteudo is None and erro == f"conteudo.yaml: falta a chave obrigatória '{chave}'"


@pytest.mark.parametrize(
    "chave, valor, trecho",
    [("introducao.lead", "", "texto não vazio"), ("introducao.lead", "   \n", "texto não vazio"),
     ("introducao.lead", ["lista"], "texto não vazio"), ("introducao.lead", 3, "texto não vazio"),
     ("introducao.contexto", [], "lista não vazia"), ("introducao.contexto", ["ok", ""], "lista não vazia"),
     ("introducao.contexto", "texto", "lista não vazia"), ("hipoteses.H2.leitura", [None], "lista não vazia"),
     ("dados.fontes", {}, "mapeamento não vazio"), ("dados.fontes.sinisa2023", "texto", "mapeamento com 'uso'"),
     ("dados.fontes.sinisa2023.uso", "", "texto não vazio"), ("dados.fontes.ibge_municipios.campo_codigo", "",
                                                             "texto não vazio"),
     ("dados.ligacoes.fontes", {}, "mapeamento não vazio"), ("dados.ligacoes.silver", [], "mapeamento não vazio"),
     ("dados.ligacoes.fontes.rc_obitos", "silver.obito_infantil", "lista de nomes"),
     ("dados.ligacoes.silver.silver.municipio", [""], "lista de nomes"),
     ("dados.ligacoes.dominios", ["x"], "mapeamento"), ("hipoteses", "H1", "mapeamento")],
)
def test_dashboard__conteudo_ausente_ou_invalido__texto_vazio_ou_tipo_errado(tmp_path: Path, chave: str, valor: Any,
                                                                             trecho: str) -> None:
    def trocar(doc: dict[str, Any]) -> None:
        partes = chave.split(".")
        if partes[:3] == ["dados", "ligacoes", "silver"] and len(partes) > 3:
            partes = [*partes[:3], ".".join(partes[3:])]  # nome qualificado "silver.municipio"
        for parte in partes[:-1]:
            doc = doc[parte]
        doc[partes[-1]] = valor

    conteudo, erro = data.carregar_conteudo(_conteudo_editado(tmp_path, trocar))

    assert conteudo is None and erro is not None and trecho in erro
    assert erro.startswith("conteudo.yaml: ") and "'" in erro  # nomeia a chave


@pytest.mark.parametrize(
    "texto, marcador",
    [("Temos {municipios_do_brasil} municípios.", "{municipios_do_brasil}"),
     ("O valor {municipios.real} vaza atributo.", "{municipios.real}"),
     ("O valor {municipios[0]} vaza índice.", "{municipios[0]}"),
     ("Conversão {municipios!r}.", "{municipios}"), ("Formato {municipios:>9}.", "{municipios}"),
     ("Posicional {}.", "{}"), ("Posicional {0}.", "{0}"), ("Maiúsculas {Municipios}.", "{Municipios}"),
     ("Dunder {__class__}.", "{__class__}")],
    ids=["desconhecido", "atributo", "indice", "conversao", "formato", "vazio", "numerico", "maiusculas", "dunder"],
)
@pytest.mark.parametrize("onde", ["introducao.lead", "hipoteses.H1.leitura", "dados.fontes.rc_obitos.uso"])
def test_dashboard__conteudo_ausente_ou_invalido__marcador_desconhecido(tmp_path: Path, texto: str, marcador: str,
                                                                        onde: str) -> None:
    def trocar(doc: dict[str, Any]) -> None:
        *caminho, ultima = onde.split(".")
        for parte in caminho:
            doc = doc[parte]
        if isinstance(doc[ultima], list):
            doc[ultima].append(texto)
        else:
            doc[ultima] = texto

    conteudo, erro = data.carregar_conteudo(_conteudo_editado(tmp_path, trocar))

    assert conteudo is None and erro is not None
    assert "marcador desconhecido ou inválido" in erro and f"'{marcador}'" in erro and onde in erro


@pytest.mark.parametrize("texto", ["Chave sem fechar {municipios", "Fechamento solto }", "Aninhado {{municipios}"])
def test_conteudo_com_chaves_malformadas(tmp_path: Path, texto: str) -> None:
    conteudo, erro = data.carregar_conteudo(_conteudo_editado(tmp_path, lambda d: d["dados"].update(lead=texto)))
    assert conteudo is None and "dados.lead" in erro


def test_conteudo_com_chaves_literais_escapadas_e_aceito(tmp_path: Path) -> None:
    alvo = _conteudo_editado(tmp_path, lambda d: d["dados"].update(lead="Conjunto {{a, b}} e {municipios} municípios."))
    conteudo, erro = data.carregar_conteudo(alvo)
    assert erro is None
    assert data.preencher(conteudo["dados"]["lead"], {"municipios": "144"}) == "Conjunto {a, b} e 144 municípios."


def test_carregar_conteudo_nunca_levanta_excecao(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    pasta = tmp_path / "um_diretorio.yaml"
    pasta.mkdir()
    conteudo, erro = data.carregar_conteudo(pasta)
    assert conteudo is None and erro.startswith("um_diretorio.yaml:")
    assert any("conteúdo textual indisponível" in r.getMessage() for r in caplog.records)


# --- Textos sem números da Gold digitados --------------------------------------------------------------------------

NUMEROS_PERMITIDOS: frozenset[str] = frozenset({*(str(a) for a in range(2020, 2034)), "14.026", "99", "90"})
"""Únicos números que o `conteudo.yaml` pode escrever (design D4, RR4): anos 2020–2033, nº da Lei 14.026 e as metas
99 % e 90 % do Marco Legal. Qualquer outro (inclusive 144, 116, 28, 36, 51…) tem de vir de marcador."""


def _textos_do_yaml(valor: Any, caminho: str = "") -> Iterator[tuple[str, str]]:
    if isinstance(valor, dict):
        for chave, item in valor.items():
            if not (caminho == "hipoteses" and re.fullmatch(r"H\d", str(chave))):  # ids das hipóteses
                yield f"{caminho}.<chave>", str(chave)
            yield from _textos_do_yaml(item, f"{caminho}.{chave}" if caminho else str(chave))
    elif isinstance(valor, list):
        for i, item in enumerate(valor):
            yield from _textos_do_yaml(item, f"{caminho}[{i}]")
    else:
        yield caminho, str(valor)


def test_dashboard__textos_sem_numeros_da_gold_digitados() -> None:
    bruto = PROJETO.dashboard.conteudo.read_text(encoding="utf-8")
    documento = yaml.safe_load(bruto)
    textos = list(_textos_do_yaml(documento))

    assert len(textos) > 80
    proibidos = [(onde, n) for onde, texto in textos for n in re.findall(r"\d+(?:[.,]\d+)*", texto)
                 if n not in NUMEROS_PERMITIDOS]
    assert proibidos == []
    # também fora dos valores (texto cru sem comentários), para nada escapar do parse
    sem_comentarios = "\n".join(li for li in bruto.splitlines() if not li.lstrip().startswith("#"))
    soltos = set(re.findall(r"\d+(?:[.,]\d+)*", sem_comentarios)) - NUMEROS_PERMITIDOS - {"1", "2", "3"}
    assert soltos == set()
    assert not re.search(r"\b\d+\s*%", sem_comentarios.replace("99%", "").replace("90%", ""))
    # contagens da Gold por extenso também não
    for extenso in ("cento e quarenta e quatro", "cento e dezesseis", "vinte e oito", "trinta e seis", "cinquenta e um",
                    "quarenta e seis", "dezoito municípios"):
        assert extenso not in bruto.lower(), extenso


def test_dashboard__textos_sem_numeros_da_gold_digitados__marcadores_do_conjunto_fechado() -> None:
    import string as string_mod

    usados = {campo for _, texto in _textos_do_yaml(yaml.safe_load(PROJETO.dashboard.conteudo.read_text("utf-8")))
              for _, campo, _, _ in string_mod.Formatter().parse(texto) if campo is not None}
    assert usados and usados <= set(data.MARCADORES), usados - set(data.MARCADORES)
    assert {"sinisa_cobertos", "sem_informacao", "agua_taxa_quartil_maior_sem_ele",
            "esgoto_taxa_quartil_maior_sem_ele", "municipios"} <= usados
    assert len(set(data.MARCADORES)) == len(data.MARCADORES)


def test_marcadores_da_gold_sintetica(env: DashboardEnv, gold: data.GoldData,
                                      fato_gold: dict[str, dict[str, Any]]) -> None:
    """Valores dos marcadores = oráculo sobre a Gold sem filtro (Bragança, i = 11, é o de mais nascidos vivos)."""
    s = somas(env.muns)

    def taxa_q(quartil: str, q: int, sem: str | None = None) -> str:
        membros = [g for c, g in fato_gold.items() if g[quartil] == q and c != sem]
        return _ptbr(half_up(Fraction(sum(g["obitos_pos_neonatal"] for g in membros) * MULT,
                                      sum(g["nascidos_vivos"] for g in membros))))

    braganca = fato_gold["1510011"]
    qa, qe = braganca["quartil_sem_rede_agua"], braganca["quartil_esgoto_precario"]

    m = data.marcadores(gold, env.config)

    assert set(m) == set(data.MARCADORES) and all(isinstance(v, str) for v in m.values())
    assert (m["municipios"], m["n_quantis"], m["multiplicador"]) == ("12", "4", "1.000")
    assert (m["idade_pos_min"], m["idade_pos_max"], m["idade_precoce_min"], m["idade_precoce_max"]) == (
        "28", "364", "0", "6")
    assert m["nascidos_vivos"] == _ptbr(s["nascidos_vivos"], 0) and m["obitos_pos_neonatal"] == str(
        s["obitos_pos_neonatal"])
    assert m["taxa_pos_para"] == _ptbr(taxa(s["obitos_pos_neonatal"], s["nascidos_vivos"]))
    assert (m["maior_municipio"], m["maior_municipio_nv"]) == ("Bragança", "3.307")
    assert m["maior_municipio_pct_nv"] == _ptbr(half_up(Fraction(3307 * 100, s["nascidos_vivos"]), "0.1"), 1)
    assert (m["agua_quartil_maior"], m["esgoto_quartil_maior"]) == (str(qa), str(qe))
    assert m["agua_taxa_quartil_maior"] == taxa_q("quartil_sem_rede_agua", qa)
    assert m["agua_taxa_quartil_maior_sem_ele"] == taxa_q("quartil_sem_rede_agua", qa, sem="1510011")
    assert m["esgoto_taxa_quartil_maior_sem_ele"] == taxa_q("quartil_esgoto_precario", qe, sem="1510011")
    assert m["agua_taxa_melhor_quartil"] == taxa_q("quartil_sem_rede_agua", 1)
    assert (m["sinisa_cobertos"], m["sem_informacao"], m["mais_de_um"], m["mais_de_um_nomes"]) == (
        "11", "1", "1", "Bragança")
    assert (m["grupo_alvo"], m["grupo_alvo_n"]) == ("Companhia estadual (COSANPA)", "4")
    assert m["grupo_alvo_nv"] == _ptbr(sum(g["nascidos_vivos"] for g in fato_gold.values()
                                           if g["id_tipo_prestador"] == 1), 0)
    assert (m["nv_min"], m["nv_max"], m["nv_alerta"]) == ("0", "3.307", "1.000")
    assert m["municipios_abaixo_alerta"] == str(sum(1 for g in fato_gold.values() if g["nascidos_vivos"] < 1000))
    assert m["municipios_por_quartil"] == "3"
    assert m["quartis_coincidem_melhor"] == str(sum(1 for g in fato_gold.values() if g["quartil_sem_rede_agua"] == 1
                                                    and g["quartil_esgoto_precario"] == 1))


def test_preencher_usa_so_os_marcadores(env: DashboardEnv, gold: data.GoldData) -> None:
    conteudo = _conteudo_projeto()
    m = data.marcadores(gold, env.config)
    texto = data.preencher(conteudo["dados"]["regras_ligacao"][5], m)
    assert "{" not in texto and f"({m['sem_informacao']} municípios)" in texto
    assert f"Cobertura do SINISA: {m['sinisa_cobertos']} de {m['municipios']} municípios" in texto


# --- Utilitários da seção Dados -------------------------------------------------------------------------------------


@pytest.mark.parametrize("sha, esperado", [("ce53dd86b3c9dc3fc524b94ce0bb9a6ff5781368a9b3b581ffdb62b7ed1f2025",
                                            "ce53dd86…ed1f2025"), ("abc", "abc"), ("a" * 17, "a" * 17),
                                           ("a" * 18, "aaaaaaaa…aaaaaaaa")])
def test_sha_abreviado(sha: str, esperado: str) -> None:
    assert data.sha_abreviado(sha) == esperado


@pytest.mark.parametrize("tamanho, esperado", [(23_219_849, "23.219.849 bytes (22,14 MiB)"), (1024, "1.024 bytes (1,00 KiB)"),
                                               (1023, "1.023 bytes"), (0, "0 bytes")])
def test_fmt_bytes(tamanho: int, esperado: str) -> None:
    assert data.fmt_bytes(tamanho) == esperado
