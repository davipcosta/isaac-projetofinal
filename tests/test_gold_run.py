"""Camada Gold de ponta a ponta sobre uma Silver sintética (`tests/gold_support.py`), offline.

Cenários da spec `openspec/changes/agregacao-gold/specs/camada-gold/spec.md` cobertos aqui: "Reconstrução
idempotente", "Uma linha por município", "Percentual de água", "Percentual de esgoto", "Quartis balanceados e
determinísticos", "Taxa pós-neonatal", "Arredondamento de taxa não exata", "Sem nascidos vivos", "Conservação de
totais", "Município sem SINISA", "Município com dois prestadores", "Sociedade de economia mista que não é a COSANPA",
"Contagem por grupo" (versão sintética; a real está em `test_gold_real.py`), "Natureza jurídica não mapeada",
"Relatório da Gold". Mais: rollback quando uma validação falha, validações isoladas, config `gold` inválida.

Banco, relatório e logs ficam em `tmp_path`. Os valores esperados são calculados aqui (frações exatas e
arredondamento "meio para longe do zero"), não lidos do código da Gold.
"""

from __future__ import annotations

import copy
import json
from collections.abc import Callable, Sequence
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import duckdb
import pytest

import src.gold
from src import pipeline
from src.config import Config, ConfigError, load_config
from src.gold import quality
from src.gold.load import GoldDataError, GoldInputError
from src.gold.quality import GoldCheck, GoldContext, GoldQualityError
from src.utils.db import execute
from src.utils.run_options import RunOptions
from tests.conftest import PROJECT_ROOT
from tests.gold_support import (
    AGUA_POCO,
    AGUA_REDE,
    AGUA_RIO,
    COSANPA,
    ESG_FOSSA_RUDIMENTAR,
    ESG_FOSSA_SEPTICA,
    ESG_OUTRA,
    ESG_REDE,
    ESG_RIO,
    ESG_SEM_BANHEIRO,
    ESG_VALA,
    ESGOTO_PRECARIOS,
    Mun,
    build_silver,
    cod,
    dump_gold,
    fato,
    gold_config,
    query,
)

GRUPO_COSANPA, GRUPO_MUNICIPAL, GRUPO_PRIVADA, GRUPO_MAIS_DE_UM, GRUPO_SEM_INFO = 1, 2, 3, 4, 5
GRUPOS_ESPERADOS = [
    (1, "Companhia estadual (COSANPA)"), (2, "Serviço municipal"), (3, "Empresa privada"),
    (4, "Mais de um prestador"), (5, "Sem informação no SINISA 2023"),
]
VALIDACOES = [
    "uma_linha_por_municipio", "conservacao_de_totais", "percentuais_entre_0_e_100", "quantis_balanceados_e_ordenados",
    "taxas_coerentes", "sem_fk_orfa", "sigla_exigida_por_natureza", "municipios_por_grupo_somam_esperado",
]
PREFEITURA = ("Prefeitura Municipal", "PM", "Município")
SAAE = ("Serviço Autônomo de Água e Esgoto", "SAAE", "Autarquia")
PRIVADA = ("Águas do Pará S.A.", "APSA", "Empresa privada")

Factory = Callable[..., Config]


def _half_up(value: Fraction, places: str = "0.01") -> Decimal:
    """Oráculo do arredondamento: meio para longe do zero, a partir da fração exata."""
    return (Decimal(value.numerator) / Decimal(value.denominator)).quantize(Decimal(places), rounding=ROUND_HALF_UP)


@pytest.fixture
def gold_env(base_config: dict[str, Any], write_config: Callable[[dict[str, Any]], Path]) -> Factory:
    """Fábrica: grava a Silver sintética dos municípios dados e devolve a config (tudo em `tmp_path`)."""

    def _make(muns: Sequence[Mun], *, esperados: int | None = None, **gold: Any) -> Config:
        config = gold_config(base_config, write_config, esperados if esperados is not None else len(muns), **gold)
        build_silver(config.paths.warehouse, muns)
        return config

    return _make


def _run(config: Config) -> None:
    src.gold.run(config, RunOptions())


def _report(config: Config) -> dict[str, Any]:
    return json.loads(config.gold_report_file.read_text(encoding="utf-8"))


def _gold_exists(config: Config) -> bool:
    return query(config.paths.warehouse, "SELECT COUNT(*) FROM duckdb_schemas() WHERE schema_name = 'gold'")[0][0] == 1


def _mini() -> list[Mun]:
    """6 municípios com um exemplo de cada grupo (e um com dois prestadores)."""
    return [
        Mun(cod(1), "Alfa"),                                                    # COSANPA
        Mun(cod(2), "Beta", prestadores=(PREFEITURA,)),                          # serviço municipal (Município)
        Mun(cod(3), "Gama", prestadores=(SAAE,)),                                # serviço municipal (Autarquia)
        Mun(cod(4), "Delta", prestadores=(PRIVADA,)),                            # empresa privada
        Mun(cod(5), "Épsilon", prestadores=(PREFEITURA, COSANPA)),               # mais de um prestador
        Mun(cod(6), "Zeta", prestadores=()),                                     # sem SINISA
    ]


# --- Exposições ------------------------------------------------------------------------------------------------


def test_agregacao_gold__percentual_de_agua(gold_env: Factory) -> None:
    config = gold_env([Mun(cod(1), "A", agua={AGUA_REDE: 700, AGUA_POCO: 200, AGUA_RIO: 100})])
    _run(config)

    assert fato(config.paths.warehouse)[cod(1)]["pct_dom_sem_rede_agua"] == Decimal("30.00")


def test_agregacao_gold__percentual_de_esgoto(gold_env: Factory) -> None:
    esgoto = {ESG_REDE: 400, ESG_FOSSA_SEPTICA: 290, ESG_FOSSA_RUDIMENTAR: 250, ESG_VALA: 50, ESG_SEM_BANHEIRO: 10}
    config = gold_env([Mun(cod(1), "A", esgoto=esgoto)])
    _run(config)

    assert fato(config.paths.warehouse)[cod(1)]["pct_dom_esgoto_precario"] == Decimal("31.00")


def test_esgoto_precario_soma_os_cinco_tipos_e_nenhum_outro(gold_env: Factory) -> None:
    # 1 domicílio em cada um dos 5 precários + 95 não precários = 5%
    esgoto = {ESG_REDE: 60, ESG_FOSSA_SEPTICA: 35, **{t: 1 for t in ESGOTO_PRECARIOS}}
    config = gold_env([Mun(cod(1), "A", esgoto=esgoto)])
    _run(config)

    assert fato(config.paths.warehouse)[cod(1)]["pct_dom_esgoto_precario"] == Decimal("5.00")


@pytest.mark.parametrize(("agua", "esperado"), [
    ({AGUA_REDE: 1000, AGUA_POCO: 0}, Decimal("0.00")),
    ({AGUA_POCO: 600, AGUA_RIO: 400}, Decimal("100.00")),
    ({AGUA_REDE: 799, AGUA_POCO: 1}, Decimal("0.13")),            # 0,125 exato → meio para longe do zero
    ({AGUA_REDE: 2, AGUA_POCO: 1}, Decimal("33.33")),
    ({AGUA_REDE: 1, AGUA_POCO: 2}, Decimal("66.67")),
    ({AGUA_REDE: 999_999, AGUA_POCO: 1}, Decimal("0.00")),       # 0,0001 %
])
def test_percentual_de_agua_bordas_e_arredondamento(gold_env: Factory, agua: dict[int, int], esperado: Decimal) -> None:
    config = gold_env([Mun(cod(1), "A", agua=agua)])
    _run(config)

    assert fato(config.paths.warehouse)[cod(1)]["pct_dom_sem_rede_agua"] == esperado


def test_percentual_de_esgoto_zero_e_cem(gold_env: Factory) -> None:
    # como na Silver real (cobertura completa), as categorias sem domicílio vêm com 0 (o "-" do SIDRA)
    config = gold_env([Mun(cod(1), "A", esgoto={ESG_REDE: 10, ESG_FOSSA_SEPTICA: 5, **{t: 0 for t in ESGOTO_PRECARIOS}}),
                       Mun(cod(2), "B", esgoto={ESG_RIO: 3, ESG_OUTRA: 2, ESG_REDE: 0, ESG_FOSSA_SEPTICA: 0})])
    _run(config)
    linhas = fato(config.paths.warehouse)

    assert linhas[cod(1)]["pct_dom_esgoto_precario"] == Decimal("0.00")
    assert linhas[cod(2)]["pct_dom_esgoto_precario"] == Decimal("100.00")


@pytest.mark.parametrize("tabela", ["agua", "esgoto"])
def test_percentual_zero_sem_linhas_das_categorias_contadas(gold_env: Factory, tabela: str) -> None:
    mun = (Mun(cod(1), "A", agua={AGUA_REDE: 10}) if tabela == "agua"
           else Mun(cod(1), "A", esgoto={ESG_REDE: 10, ESG_FOSSA_SEPTICA: 5}))
    config = gold_env([mun])
    _run(config)

    coluna = "pct_dom_sem_rede_agua" if tabela == "agua" else "pct_dom_esgoto_precario"
    assert fato(config.paths.warehouse)[cod(1)][coluna] == Decimal("0.00")


@pytest.mark.parametrize("tabela", ["agua", "esgoto"])
def test_municipio_sem_domicilios_interrompe_nomeando_o_municipio(gold_env: Factory, tabela: str) -> None:
    zerado = {AGUA_REDE: 0, AGUA_POCO: 0} if tabela == "agua" else {ESG_REDE: 0, ESG_VALA: 0}
    mun = Mun(cod(2), "Município Vazio", **{tabela: zerado})
    config = gold_env([Mun(cod(1), "A"), mun])

    with pytest.raises(GoldDataError, match=rf"{cod(2)} Município Vazio") as erro:
        _run(config)
    assert f"censo_domicilio_{tabela}" in str(erro.value)
    assert not _gold_exists(config)
    assert not config.gold_report_file.exists()


def test_municipio_ausente_do_censo_interrompe(gold_env: Factory) -> None:
    config = gold_env([Mun(cod(1), "A"), Mun(cod(2), "Sem Censo", agua={})])

    with pytest.raises(GoldDataError, match=rf"censo_domicilio_agua.*{cod(2)} Sem Censo"):
        _run(config)


# --- Contagens e taxas ------------------------------------------------------------------------------------------


def test_agregacao_gold__taxa_pos_neonatal(gold_env: Factory) -> None:
    config = gold_env([Mun(cod(1), "A", nv=(800, 800, 800), pos=(1, 2, 3), precoce=(0, 0, 0))])
    _run(config)
    linha = fato(config.paths.warehouse)[cod(1)]

    assert (linha["obitos_pos_neonatal"], linha["nascidos_vivos"]) == (6, 2400)
    assert linha["tx_mort_pos_neonatal"] == Decimal("2.50")
    assert linha["tx_mort_neonatal_precoce"] == Decimal("0.00")


def test_agregacao_gold__arredondamento_de_taxa_nao_exata(gold_env: Factory) -> None:
    config = gold_env([Mun(cod(1), "A", nv=(1, 1, 1), pos=(1, 0, 0), precoce=(1, 1, 0))])
    _run(config)
    linha = fato(config.paths.warehouse)[cod(1)]

    assert linha["tx_mort_pos_neonatal"] == Decimal("333.33")
    assert linha["tx_mort_neonatal_precoce"] == Decimal("666.67")  # 2/3 × 1.000: arredonda para cima


def test_taxa_com_meio_exato_arredonda_para_longe_do_zero(gold_env: Factory) -> None:
    # 1 óbito / 8.000 NV × 1.000 = 0,125 exato (representável em binário) → 0,13; truncar daria 0,12
    config = gold_env([Mun(cod(1), "A", nv=(8000, 0, 0), pos=(1, 0, 0), precoce=(0, 0, 3))])
    _run(config)
    linha = fato(config.paths.warehouse)[cod(1)]

    assert linha["tx_mort_pos_neonatal"] == Decimal("0.13")
    assert linha["tx_mort_neonatal_precoce"] == Decimal("0.38")  # 0,375 → 0,38


def test_agregacao_gold__sem_nascidos_vivos(gold_env: Factory) -> None:
    config = gold_env([
        Mun(cod(1), "A"),
        Mun(cod(2), "Zero NV", nv=(0, 0, 0), pos=(1, 0, 2), precoce=(0, 4, 0)),
        Mun(cod(3), "Sem linhas de NV", nv=None, pos=(0, 0, 0), precoce=(0, 0, 0)),
    ])
    _run(config)
    linhas = fato(config.paths.warehouse)

    for codigo, pos, precoce in ((cod(2), 3, 4), (cod(3), 0, 0)):
        assert linhas[codigo]["tx_mort_pos_neonatal"] is None
        assert linhas[codigo]["tx_mort_neonatal_precoce"] is None
        assert (linhas[codigo]["nascidos_vivos"], linhas[codigo]["obitos_pos_neonatal"],
                linhas[codigo]["obitos_neonatal_precoce"]) == (0, pos, precoce)
    assert linhas[cod(1)]["tx_mort_pos_neonatal"] is not None
    assert _report(config)["status"] == "ok"
    taxas = next(v for v in _report(config)["validacoes"] if v["nome"] == "taxas_coerentes")["detalhe"]
    assert taxas["tx_mort_pos_neonatal"]["sem_nascidos"] == 2
    assert taxas["tx_mort_pos_neonatal"]["nulas"] == 2


def test_municipio_sem_linhas_de_obito_tem_contagens_zero(gold_env: Factory) -> None:
    config = gold_env([Mun(cod(1), "A"), Mun(cod(2), "Sem óbitos", precoce=None, tardio=None, pos=None)])
    _run(config)
    linha = fato(config.paths.warehouse)[cod(2)]

    assert (linha["obitos_pos_neonatal"], linha["obitos_neonatal_precoce"]) == (0, 0)
    assert linha["tx_mort_pos_neonatal"] == Decimal("0.00")


def test_agregacao_gold__conservacao_de_totais(gold_env: Factory) -> None:
    muns = [Mun(cod(i), f"M{i}", nv=(100 + i, 200 + 2 * i, 300 + 3 * i), precoce=(i % 3, i % 2, 1),
                tardio=(7, 7, 7), pos=(i % 4, 0, i % 5)) for i in range(1, 9)]
    config = gold_env(muns)
    _run(config)
    linhas = fato(config.paths.warehouse)

    assert sum(r["nascidos_vivos"] for r in linhas.values()) == sum(sum(m.nv) for m in muns)  # type: ignore[arg-type]
    assert sum(r["obitos_pos_neonatal"] for r in linhas.values()) == sum(sum(m.pos) for m in muns)  # type: ignore[arg-type]
    assert sum(r["obitos_neonatal_precoce"] for r in linhas.values()) == sum(sum(m.precoce) for m in muns)  # type: ignore[arg-type]
    for m in muns:  # por município, e o neonatal tardio (7 por ano) não entra em nenhuma coluna
        assert linhas[m.cod]["obitos_pos_neonatal"] == sum(m.pos)  # type: ignore[arg-type]
        assert linhas[m.cod]["obitos_neonatal_precoce"] == sum(m.precoce)  # type: ignore[arg-type]
        assert linhas[m.cod]["nascidos_vivos"] == sum(m.nv)  # type: ignore[arg-type]
    conservacao = next(v for v in _report(config)["validacoes"] if v["nome"] == "conservacao_de_totais")
    assert conservacao["status"] == "ok"
    assert conservacao["detalhe"]["anos_somados"] == [2021, 2022, 2023]
    assert conservacao["detalhe"]["totais"]["obitos_pos_neonatal"] == {
        "silver": sum(sum(m.pos) for m in muns), "gold": sum(sum(m.pos) for m in muns)}  # type: ignore[arg-type]


def test_taxa_que_estoura_decimal_7_2_interrompe_sem_gravar(gold_env: Factory) -> None:
    config = gold_env([Mun(cod(1), "A", nv=(1, 0, 0), pos=(100, 0, 0))])  # 100.000 por mil > 99.999,99

    with pytest.raises(duckdb.Error):
        _run(config)
    assert not _gold_exists(config)


# --- Grupo de prestador -----------------------------------------------------------------------------------------


def test_dimensao_de_grupos_com_ids_fixos(gold_env: Factory) -> None:
    config = gold_env(_mini())
    _run(config)

    assert query(config.paths.warehouse, "SELECT * FROM gold.dim_tipo_prestador_agua ORDER BY 1") == GRUPOS_ESPERADOS


def test_grupos_de_cada_regra(gold_env: Factory) -> None:
    config = gold_env(_mini())
    _run(config)
    grupos = {c: r["id_tipo_prestador"] for c, r in fato(config.paths.warehouse).items()}

    assert grupos == {cod(1): GRUPO_COSANPA, cod(2): GRUPO_MUNICIPAL, cod(3): GRUPO_MUNICIPAL,
                      cod(4): GRUPO_PRIVADA, cod(5): GRUPO_MAIS_DE_UM, cod(6): GRUPO_SEM_INFO}


def test_agregacao_gold__municipio_sem_sinisa(gold_env: Factory) -> None:
    config = gold_env([Mun(cod(1), "A"), Mun(cod(2), "Sem SINISA", prestadores=())])
    _run(config)

    assert query(config.paths.warehouse, f"""
        SELECT d.descricao FROM gold.fato_saneamento_mortalidade f JOIN gold.dim_tipo_prestador_agua d
        USING (id_tipo_prestador) WHERE f.cod_municipio = '{cod(2)}'
    """) == [("Sem informação no SINISA 2023",)]


def test_agregacao_gold__municipio_com_dois_prestadores(gold_env: Factory) -> None:
    config = gold_env([Mun(cod(1), "A"), Mun(cod(2), "Dois", prestadores=(PREFEITURA, COSANPA)),
                       Mun(cod(3), "Três", prestadores=(PREFEITURA, PRIVADA, COSANPA))])
    _run(config)

    assert query(config.paths.warehouse, """
        SELECT f.cod_municipio, d.descricao FROM gold.fato_saneamento_mortalidade f
        JOIN gold.dim_tipo_prestador_agua d USING (id_tipo_prestador) ORDER BY 1
    """) == [(cod(1), "Companhia estadual (COSANPA)"), (cod(2), "Mais de um prestador"),
             (cod(3), "Mais de um prestador")]


def test_dois_prestadores_da_mesma_natureza_sao_mais_de_um(gold_env: Factory) -> None:
    # conta prestadores, não naturezas: duas empresas privadas no mesmo município → "Mais de um prestador"
    outra_privada = ("Saneamento Norte Ltda.", "SN", "Empresa privada")
    config = gold_env([Mun(cod(1), "A", prestadores=(PRIVADA, outra_privada)), Mun(cod(2), "B", prestadores=(PRIVADA,))])
    _run(config)
    linhas = fato(config.paths.warehouse)

    assert (linhas[cod(1)]["id_tipo_prestador"], linhas[cod(2)]["id_tipo_prestador"]) == (GRUPO_MAIS_DE_UM, GRUPO_PRIVADA)


def test_dois_prestadores_com_natureza_nao_mapeada_nao_interrompe(gold_env: Factory) -> None:
    # a regra de natureza só vale para prestador único; com dois, o grupo é "Mais de um prestador"
    consorcio = ("Consórcio Intermunicipal", "CI", "Consórcio público")
    config = gold_env([Mun(cod(1), "A", prestadores=(consorcio, COSANPA))])
    _run(config)

    assert fato(config.paths.warehouse)[cod(1)]["id_tipo_prestador"] == GRUPO_MAIS_DE_UM


def test_agregacao_gold__natureza_juridica_nao_mapeada(gold_env: Factory) -> None:
    consorcio = ("Consórcio Intermunicipal", "CI", "Consórcio público")
    config = gold_env([Mun(cod(1), "A"), Mun(cod(2), "Município do Consórcio", prestadores=(consorcio,))])

    with pytest.raises(GoldDataError, match=rf"{cod(2)} Município do Consórcio: natureza 'Consórcio público'"):
        _run(config)
    assert not _gold_exists(config)  # falha antes de criar o esquema
    assert not config.gold_report_file.exists()


def test_agregacao_gold__natureza_juridica_nao_mapeada__erro_nomeia_municipio_e_natureza(
    gold_env: Factory, base_config: dict[str, Any], write_config: Callable[[dict[str, Any]], Path]
) -> None:
    config = gold_env([Mun(cod(1), "A"), Mun(cod(2), "B")])
    _run(config)
    antes, relatorio_antes = dump_gold(config.paths.warehouse), config.gold_report_file.read_bytes()
    consorcio = ("Consórcio Intermunicipal", "CI", "Consórcio público")
    build_silver(config.paths.warehouse, [Mun(cod(1), "A"), Mun(cod(2), "Município do Consórcio",
                                                              prestadores=(consorcio,))])

    with pytest.raises(GoldDataError) as erro:
        _run(config)

    mensagem = str(erro.value)
    assert f"{cod(2)} Município do Consórcio" in mensagem
    assert "natureza 'Consórcio público'" in mensagem
    assert cod(1) not in mensagem
    assert dump_gold(config.paths.warehouse) == antes            # nada alterado
    assert config.gold_report_file.read_bytes() == relatorio_antes


def test_natureza_com_caixa_diferente_nao_e_mapeada(gold_env: Factory) -> None:
    config = gold_env([Mun(cod(1), "A", prestadores=(("Águas", "AG", "empresa privada"),))])

    with pytest.raises(GoldDataError, match="natureza 'empresa privada'"):
        _run(config)


def test_agregacao_gold__sociedade_de_economia_mista_que_nao_e_a_cosanpa(gold_env: Factory) -> None:
    config = gold_env([Mun(cod(1), "A"), Mun(cod(2), "B")])
    _run(config)
    antes = dump_gold(config.paths.warehouse)
    outra = ("Companhia de Águas do Amazonas", "COSAMA", "Sociedade de economia mista")
    build_silver(config.paths.warehouse, [Mun(cod(1), "A"), Mun(cod(2), "B", prestadores=(outra,))])

    with pytest.raises(GoldQualityError, match="sigla_exigida_por_natureza") as erro:
        _run(config)

    assert "Companhia de Águas do Amazonas" in str(erro.value)
    assert "COSAMA" in str(erro.value)
    relatorio = _report(config)
    assert relatorio["status"] == "falhou"
    assert relatorio["esquema_gravado"] is False
    assert relatorio["bloqueantes_que_falharam"] == ["sigla_exigida_por_natureza"]
    sigla = next(v for v in relatorio["validacoes"] if v["nome"] == "sigla_exigida_por_natureza")["detalhe"]
    assert [v["nome"] for v in sigla["violacoes"]] == ["Companhia de Águas do Amazonas"]
    assert dump_gold(config.paths.warehouse) == antes             # rollback: esquema anterior intacto


@pytest.mark.parametrize("sigla", [None, "cosanpa", "COSANPA ", "Cosanpa"])
def test_sociedade_de_economia_mista_com_sigla_ausente_ou_diferente_falha(gold_env: Factory, sigla: str | None) -> None:
    config = gold_env([Mun(cod(1), "A", prestadores=(("Companhia de Saneamento do Pará", sigla,
                                                       "Sociedade de economia mista"),))])

    with pytest.raises(GoldQualityError, match="Companhia de Saneamento do Pará"):
        _run(config)
    assert not _gold_exists(config)  # primeira execução que falha não deixa esquema


def test_sociedade_de_economia_mista_sem_municipio_tambem_e_conferida(gold_env: Factory) -> None:
    config = gold_env([Mun(cod(1), "A")])
    con = duckdb.connect(str(config.paths.warehouse))
    con.execute("INSERT INTO silver.prestador_agua VALUES (99, 'Outra Mista', 'OM', "
                "(SELECT id_natureza FROM silver.natureza_juridica WHERE descricao = 'Sociedade de economia mista'), "
                "NULL)")
    con.close()

    with pytest.raises(GoldQualityError, match="Outra Mista"):
        _run(config)


def test_agregacao_gold__contagem_por_grupo__sintetica(gold_env: Factory) -> None:
    config = gold_env(_mini())
    _run(config)
    relatorio = _report(config)

    assert [(g["id_tipo_prestador"], g["descricao"], g["municipios"]) for g in relatorio["municipios_por_grupo"]] == [
        (1, "Companhia estadual (COSANPA)", 1), (2, "Serviço municipal", 2), (3, "Empresa privada", 1),
        (4, "Mais de um prestador", 1), (5, "Sem informação no SINISA 2023", 1)]
    soma = next(v for v in relatorio["validacoes"] if v["nome"] == "municipios_por_grupo_somam_esperado")
    assert soma["status"] == "ok" and soma["detalhe"]["soma"] == 6 == soma["detalhe"]["esperado"]


def test_grupo_vazio_aparece_com_zero_no_relatorio(gold_env: Factory) -> None:
    config = gold_env([Mun(cod(1), "A"), Mun(cod(2), "B")])
    _run(config)

    por_grupo = {g["id_tipo_prestador"]: g["municipios"] for g in _report(config)["municipios_por_grupo"]}
    assert por_grupo == {1: 2, 2: 0, 3: 0, 4: 0, 5: 0}


# --- Grão, quartis ------------------------------------------------------------------------------------------------


def test_agregacao_gold__uma_linha_por_municipio(gold_env: Factory) -> None:
    config = gold_env(_mini())
    _run(config)

    linhas = query(config.paths.warehouse, "SELECT cod_municipio FROM gold.fato_saneamento_mortalidade ORDER BY 1")
    dim = query(config.paths.warehouse, "SELECT cod_municipio, nome_municipio FROM gold.dim_municipio ORDER BY 1")
    assert [r[0] for r in linhas] == [m.cod for m in _mini()]
    assert dim == [(m.cod, m.nome) for m in _mini()]  # nomes com acento preservados


def _quartil_oraculo(valores: dict[str, Fraction], k: int = 4) -> dict[str, int]:
    """NTILE(k) pelo valor exato e, no empate, pelo código (semântica do NTILE do SQL)."""
    ordem = sorted(valores, key=lambda c: (valores[c], c))
    n = len(ordem)
    tamanhos = [n // k + (1 if i < n % k else 0) for i in range(k)]
    resultado, pos = {}, 0
    for q, tamanho in enumerate(tamanhos, start=1):
        for c in ordem[pos:pos + tamanho]:
            resultado[c] = q
        pos += tamanho
    return resultado


def _par_quase_empatado(rank: dict[int, int], menor: int, maior: int) -> dict[str, str]:
    """Garante que quem recebe o rank `menor` (menor valor exato do par) tenha o código MAIOR; devolve o par."""
    quem = {r: i for i, r in rank.items()}
    if quem[menor] < quem[maior]:
        rank[quem[menor]], rank[quem[maior]] = maior, menor
    return {"vigia": cod(max(quem[menor], quem[maior])), "cumaru": cod(min(quem[menor], quem[maior]))}


def _cenario_144() -> tuple[list[Mun], dict[str, Fraction], dict[str, Fraction], dict[str, dict[str, str]]]:
    """144 municípios com a ordem do percentual diferente da ordem do código; um empate exato na fronteira Q1/Q2 da
    água e na Q3/Q4 do esgoto; e um par "Vigia × Cumaru do Norte" em cada exposição (fronteira Q2/Q3 da água e Q1/Q2
    do esgoto): valores exatos diferentes (43,8324% e 43,8332%; 27,6324% e 27,6332%) que viram o mesmo valor depois
    de arredondados, com o menor valor exato no código maior — ordenar pelo valor arredondado trocaria os dois de
    quartil."""
    total = 1_000_000
    pct_agua = [Fraction(6, 10) * r + 1 for r in range(144)]           # 1,0% … 86,8%, passo 0,6
    pct_agua[35] = pct_agua[36]                                          # empate exato na fronteira Q1/Q2
    pct_agua[71], pct_agua[72] = Fraction(438324, 10000), Fraction(438332, 10000)
    pct_esg = [Fraction(5, 10) * r + 10 for r in range(144)]             # 10,0% … 81,5%, passo 0,5
    pct_esg[107] = pct_esg[108]                                          # empate exato na fronteira Q3/Q4
    pct_esg[35], pct_esg[36] = Fraction(276324, 10000), Fraction(276332, 10000)
    rank_agua = {i: (i * 53) % 144 for i in range(144)}                  # permutações (53 e 29 são primos com 144)
    rank_esg = {i: (i * 29 + 7) % 144 for i in range(144)}
    pares = {"agua": _par_quase_empatado(rank_agua, 71, 72), "esgoto": _par_quase_empatado(rank_esg, 35, 36)}
    muns, agua, esg = [], {}, {}
    for i in range(144):
        c = cod(i)
        pa, pe = pct_agua[rank_agua[i]], pct_esg[rank_esg[i]]
        sem_rede, precario = int(pa * total / 100), int(pe * total / 100)
        assert Fraction(sem_rede * 100, total) == pa and Fraction(precario * 100, total) == pe
        agua[c], esg[c] = pa, pe
        muns.append(Mun(c, f"Município {i}", agua={AGUA_REDE: total - sem_rede, AGUA_POCO: sem_rede},
                        esgoto={ESG_REDE: total - precario, ESG_FOSSA_RUDIMENTAR: precario}))
    return muns, agua, esg, pares


def test_agregacao_gold__quartis_balanceados_e_deterministicos(gold_env: Factory) -> None:
    muns, agua, esg, _ = _cenario_144()
    config = gold_env(muns)
    _run(config)
    primeira = fato(config.paths.warehouse)
    _run(config)
    segunda = fato(config.paths.warehouse)

    for coluna_pct, coluna_q in (("pct_dom_sem_rede_agua", "quartil_sem_rede_agua"),
                                 ("pct_dom_esgoto_precario", "quartil_esgoto_precario")):
        tamanhos = [sum(1 for r in primeira.values() if r[coluna_q] == q) for q in (1, 2, 3, 4)]
        assert tamanhos == [36, 36, 36, 36]
        for q in (1, 2, 3):  # todo município do quartil q+1 tem percentual >= ao de qualquer um do quartil q
            maximo = max(r[coluna_pct] for r in primeira.values() if r[coluna_q] == q)
            minimo = min(r[coluna_pct] for r in primeira.values() if r[coluna_q] == q + 1)
            assert minimo >= maximo, (coluna_q, q)
    assert {c: r["quartil_sem_rede_agua"] for c, r in primeira.items()} == _quartil_oraculo(agua)
    assert {c: r["quartil_esgoto_precario"] for c, r in primeira.items()} == _quartil_oraculo(esg)
    assert {c: (r["quartil_sem_rede_agua"], r["quartil_esgoto_precario"]) for c, r in segunda.items()} == {
        c: (r["quartil_sem_rede_agua"], r["quartil_esgoto_precario"]) for c, r in primeira.items()}
    quantis = next(v for v in _report(config)["validacoes"] if v["nome"] == "quantis_balanceados_e_ordenados")
    assert quantis["status"] == "ok"
    assert [q["municipios"] for q in quantis["detalhe"]["quartil_sem_rede_agua"]["por_quantil"]] == [36] * 4


@pytest.mark.parametrize(("exposicao", "pct", "quartil", "arredondado", "quartis"), [
    ("agua", "pct_dom_sem_rede_agua", "quartil_sem_rede_agua", Decimal("43.83"), (2, 3)),
    ("esgoto", "pct_dom_esgoto_precario", "quartil_esgoto_precario", Decimal("27.63"), (1, 2)),
])
def test_quartil_usa_o_valor_exato_e_nao_o_arredondado__caso_vigia_cumaru(
    gold_env: Factory, exposicao: str, pct: str, quartil: str, arredondado: Decimal, quartis: tuple[int, int]
) -> None:
    muns, agua, esg, pares = _cenario_144()
    valores, par = (agua if exposicao == "agua" else esg), pares[exposicao]
    config = gold_env(muns)
    _run(config)
    linhas = fato(config.paths.warehouse)
    vigia, cumaru = linhas[par["vigia"]], linhas[par["cumaru"]]

    assert vigia[pct] == cumaru[pct] == arredondado
    assert valores[par["vigia"]] < valores[par["cumaru"]] and par["vigia"] > par["cumaru"]
    assert (vigia[quartil], cumaru[quartil]) == quartis
    # pelo valor arredondado (com desempate pelo código) os dois trocariam: é o que o teste protege
    pelo_arredondado = _quartil_oraculo({c: Fraction(str(_half_up(v))) for c, v in valores.items()})
    assert (pelo_arredondado[par["vigia"]], pelo_arredondado[par["cumaru"]]) == quartis[::-1]


def test_empate_exato_desempata_pelo_codigo(gold_env: Factory) -> None:
    muns, agua, esg, _ = _cenario_144()
    config = gold_env(muns)
    _run(config)
    linhas = fato(config.paths.warehouse)

    for valores, coluna, fronteira in ((agua, "quartil_sem_rede_agua", (1, 2)),
                                       (esg, "quartil_esgoto_precario", (3, 4))):
        repetidos = [v for v in set(valores.values()) if list(valores.values()).count(v) == 2]
        assert len(repetidos) == 1
        menor, maior = sorted(c for c, v in valores.items() if v == repetidos[0])
        assert (linhas[menor][coluna], linhas[maior][coluna]) == fronteira


def test_quartis_com_numero_de_municipios_nao_multiplo_de_4(gold_env: Factory) -> None:
    muns = [Mun(cod(i), f"M{i}", agua={AGUA_REDE: 100 - 10 * i, AGUA_POCO: 10 * i}) for i in range(1, 7)]
    config = gold_env(muns)
    _run(config)

    quartis = [r["quartil_sem_rede_agua"] for r in fato(config.paths.warehouse).values()]
    assert quartis == [1, 1, 2, 2, 3, 4]  # NTILE(4) em 6: 2, 2, 1, 1
    assert _report(config)["status"] == "ok"


@pytest.mark.parametrize("n_quantis", [3, 5, 10])
def test_n_quantis_diferente_do_ddl_e_recusado_no_load_config(
    base_config: dict[str, Any], write_config: Callable[[dict[str, Any]], Path], n_quantis: int,
) -> None:
    # ressalva C3: o DDL restringe os quartis a 1–4; n_quantis ≠ 4 para em load_config (ConfigError que nomeia a
    # chave e o valor), antes de qualquer carga, em vez de violar o CHECK no meio da transação
    base_config["gold"]["n_quantis"] = n_quantis

    with pytest.raises(ConfigError, match=rf"'gold\.n_quantis'.*recebido: {n_quantis}\b"):
        load_config(write_config(base_config))


def test_n_quantis_diferente_do_ddl_via_pipeline_nao_cria_banco(
    base_config: dict[str, Any], write_config: Callable[[dict[str, Any]], Path], tmp_path: Path,
) -> None:
    base_config["gold"]["n_quantis"] = 5

    assert pipeline.main(["--camadas", "gold", "--config", str(write_config(base_config))]) == 1
    assert not (tmp_path / "data" / "warehouse.duckdb").exists()


@pytest.mark.parametrize(("indice", "novo_id"), [(4, 6), (0, 99)])
def test_id_de_grupo_acima_do_ddl_e_recusado_no_load_config(
    base_config: dict[str, Any], write_config: Callable[[dict[str, Any]], Path], indice: int, novo_id: int,
) -> None:
    # ressalva C3: o DDL restringe id_tipo_prestador a 1–5
    _grupos(base_config)[indice]["id"] = novo_id

    with pytest.raises(ConfigError, match=rf"'gold\.grupos_prestador\[\d\]\.id'.*1 e 5.*recebido: {novo_id}\b"):
        load_config(write_config(base_config))


def test_id_de_grupo_no_limite_do_ddl_e_aceito(
    base_config: dict[str, Any], write_config: Callable[[dict[str, Any]], Path],
) -> None:
    # 1 e 5 são os extremos aceitos pelo CHECK; trocar os ids de lugar continua válido
    grupos = _grupos(base_config)
    grupos[0]["id"], grupos[4]["id"] = 5, 1

    ids = {g.descricao: g.id for g in load_config(write_config(base_config)).gold.grupos_prestador}
    assert ids["Companhia estadual (COSANPA)"] == 5 and ids["Sem informação no SINISA 2023"] == 1


def test_limites_do_config_espelham_os_checks_do_ddl_da_gold() -> None:
    # as constantes de src/config.py (C3) precisam acompanhar o CHECK do schema.sql; se um mudar sozinho, falha aqui
    import re

    from src.config import ID_GRUPO_MAX_DDL_GOLD, N_QUANTIS_DDL_GOLD

    ddl = (PROJECT_ROOT / "src" / "gold" / "schema.sql").read_text(encoding="utf-8")
    quartis = re.findall(r"CHECK \(quartil_\w+ BETWEEN 1 AND (\d+)\)", ddl)
    grupo = re.findall(r"CHECK \(id_tipo_prestador BETWEEN 1 AND (\d+)\)", ddl)

    assert quartis == [str(N_QUANTIS_DDL_GOLD)] * 2
    assert grupo == [str(ID_GRUPO_MAX_DDL_GOLD)]


# --- Idempotência, relatório, rollback -------------------------------------------------------------------------


def _dump_silver(config: Config) -> dict[str, list[tuple[Any, ...]]]:
    tabelas = [r[0] for r in query(config.paths.warehouse,
                                   "SELECT table_name FROM duckdb_tables() WHERE schema_name = 'silver' ORDER BY 1")]
    return {t: query(config.paths.warehouse, f"SELECT * FROM silver.{t} ORDER BY ALL") for t in tabelas}


def test_agregacao_gold__reconstrucao_idempotente(gold_env: Factory) -> None:
    config = gold_env(_mini())
    silver_antes = _dump_silver(config)
    _run(config)
    primeira, relatorio1 = dump_gold(config.paths.warehouse), _report(config)
    _run(config)
    segunda, relatorio2 = dump_gold(config.paths.warehouse), _report(config)

    assert primeira == segunda
    assert {t: len(v) for t, v in segunda.items()} == {"dim_municipio": 6, "dim_tipo_prestador_agua": 5,
                                                       "fato_saneamento_mortalidade": 6}
    for r in (relatorio1, relatorio2):
        r.pop("gerado_em_utc")
        r.pop("duracao_s")
    assert relatorio1 == relatorio2
    assert _dump_silver(config) == silver_antes  # a Gold só lê a Silver


def test_agregacao_gold__relatorio_da_gold(gold_env: Factory) -> None:
    config = gold_env(_mini())
    _run(config)
    relatorio = _report(config)

    assert config.gold_report_file == config.paths.reports / "gold_qualidade.json"
    assert relatorio["camada"] == "gold" and relatorio["status"] == "ok" and relatorio["esquema_gravado"] is True
    assert relatorio["bloqueantes_que_falharam"] == []
    assert relatorio["contagens_por_tabela"] == {"dim_municipio": 6, "dim_tipo_prestador_agua": 5,
                                                 "fato_saneamento_mortalidade": 6}
    assert relatorio["parametros"] == {"multiplicador_taxa": 1000, "n_quantis": 4}
    assert [v["nome"] for v in relatorio["validacoes"]] == VALIDACOES
    for v in relatorio["validacoes"]:
        assert v["status"] == "ok" and v["severidade"] == "bloqueante" and v["descricao"], v
        assert isinstance(v["detalhe"], dict) and v["detalhe"], v
    detalhe = {v["nome"]: v["detalhe"] for v in relatorio["validacoes"]}
    assert detalhe["uma_linha_por_municipio"]["linhas_fato"] == 6
    assert detalhe["percentuais_entre_0_e_100"]["pct_dom_sem_rede_agua"]["fora_de_0_100"] == 0
    assert detalhe["sem_fk_orfa"] == {"orfaos_dim_municipio": 0, "orfaos_dim_tipo_prestador_agua": 0}
    assert detalhe["sigla_exigida_por_natureza"]["grupos"][0]["prestadores"] == 1
    nv = sum(sum(m.nv) for m in _mini())  # type: ignore[arg-type]
    pos = sum(sum(m.pos) for m in _mini())  # type: ignore[arg-type]
    assert relatorio["resumo_uf"]["nascidos_vivos"] == nv
    assert relatorio["resumo_uf"]["obitos_pos_neonatal"] == pos
    assert relatorio["resumo_uf"]["tx_pos_neonatal_agregada"] == float(_half_up(Fraction(pos * 1000, nv)))


def test_relatorio_e_log_ficam_nos_caminhos_da_config(silver_config_file: Path) -> None:
    assert pipeline.main(["--config", str(silver_config_file), "--camadas", "silver", "gold"]) == 0
    config = load_config(silver_config_file)

    assert config.gold_report_file.is_file()
    assert str(config.gold_report_file).startswith(str(silver_config_file.parent))
    log = config.log_file.read_text(encoding="utf-8")
    assert "Validação sigla_exigida_por_natureza (bloqueante): ok" in log
    assert "Gold: 3 tabelas, 11 linhas" in log  # 3 municípios + 5 grupos + 3 linhas do fato


def test_pipeline_de_ponta_a_ponta_com_a_bronze_sintetica(silver_config_file: Path) -> None:
    """Bronze sintética de `tests/silver_support.py`: Abaetetuba (COSANPA), Breu Branco (prefeitura + COSANPA) e
    Marabá (sem SINISA)."""
    assert pipeline.main(["--config", str(silver_config_file)]) == 0
    config = load_config(silver_config_file)

    assert query(config.paths.warehouse, """
        SELECT m.nome_municipio, d.descricao FROM gold.fato_saneamento_mortalidade f
        JOIN gold.dim_municipio m USING (cod_municipio) JOIN gold.dim_tipo_prestador_agua d USING (id_tipo_prestador)
        ORDER BY 1
    """) == [("Abaetetuba", "Companhia estadual (COSANPA)"), ("Breu Branco", "Mais de um prestador"),
             ("Marabá", "Sem informação no SINISA 2023")]
    silver = query(config.paths.warehouse, """
        SELECT SUM(o.obitos) FILTER (WHERE f.componente = 'pos_neonatal'),
               SUM(o.obitos) FILTER (WHERE f.componente = 'neonatal_precoce'),
               (SELECT SUM(nascidos_vivos) FROM silver.nascido_vivo)
        FROM silver.obito_infantil o JOIN silver.faixa_idade_obito f USING (cod_faixa)
    """)[0]
    gold = query(config.paths.warehouse, "SELECT SUM(obitos_pos_neonatal), SUM(obitos_neonatal_precoce), "
                                         "SUM(nascidos_vivos) FROM gold.fato_saneamento_mortalidade")[0]
    assert gold == silver


def test_validacao_que_falha_desfaz_tudo_e_mantem_o_esquema_anterior(
    gold_env: Factory, monkeypatch: pytest.MonkeyPatch
) -> None:
    config = gold_env(_mini())
    _run(config)
    antes = dump_gold(config.paths.warehouse)
    build_silver(config.paths.warehouse, [Mun(m.cod, m.nome + " novo", nv=(5, 5, 5), prestadores=())
                                          for m in _mini()])
    falha = GoldCheck("validacao_forcada", "sempre falha", lambda con, ctx: (False, {"resumo": "motivo X"}))
    monkeypatch.setattr(quality, "CHECKS", (*quality.CHECKS, falha))

    with pytest.raises(GoldQualityError, match=r"validacao_forcada \(motivo X\)"):
        _run(config)

    assert dump_gold(config.paths.warehouse) == antes
    relatorio = _report(config)
    assert relatorio["status"] == "falhou" and relatorio["bloqueantes_que_falharam"] == ["validacao_forcada"]
    assert relatorio["esquema_gravado"] is False


def test_municipios_esperados_diferente_falha_e_nomeia_as_validacoes(gold_env: Factory) -> None:
    config = gold_env(_mini(), esperados=144)

    with pytest.raises(GoldQualityError) as erro:
        _run(config)

    assert "uma_linha_por_municipio" in str(erro.value)
    assert "municipios_por_grupo_somam_esperado" in str(erro.value)
    assert _report(config)["bloqueantes_que_falharam"] == ["uma_linha_por_municipio",
                                                           "municipios_por_grupo_somam_esperado"]
    assert not _gold_exists(config)


def test_excecao_no_meio_da_carga_desfaz_a_transacao(gold_env: Factory, monkeypatch: pytest.MonkeyPatch) -> None:
    config = gold_env(_mini())
    _run(config)
    antes, relatorio_antes = dump_gold(config.paths.warehouse), config.gold_report_file.read_bytes()
    build_silver(config.paths.warehouse, [Mun(m.cod, m.nome, nv=(9, 9, 9)) for m in _mini()])

    def explode(con: duckdb.DuckDBPyConnection, context: GoldContext) -> list[Any]:
        raise RuntimeError("falha simulada depois da carga")

    monkeypatch.setattr(src.gold, "run_checks", explode)
    with pytest.raises(RuntimeError, match="falha simulada"):
        _run(config)

    assert dump_gold(config.paths.warehouse) == antes
    assert config.gold_report_file.read_bytes() == relatorio_antes


def test_contagem_de_insercao_divergente_levanta_gold_load_error() -> None:
    from src.gold.load import GoldLoadError, _insert, apply_schema

    con = duckdb.connect()
    try:
        apply_schema(con)
        with pytest.raises(GoldLoadError, match=r"gold\.dim_municipio: 1 linhas gravadas, 2 esperadas"):
            _insert(con, "dim_municipio", 2, "INSERT INTO gold.dim_municipio VALUES ('1500107', 'Abaetetuba', '{}')")
    finally:
        con.close()


def test_gold_sem_banco_falha_com_mensagem_clara(gold_env: Factory) -> None:
    config = gold_env(_mini())
    config.paths.warehouse.unlink()

    with pytest.raises(GoldInputError, match="execute a camada silver antes da gold"):
        _run(config)
    assert not config.paths.warehouse.exists()


@pytest.mark.parametrize("tabela", ["nascido_vivo", "municipio_prestador_agua", "obito_infantil",
                                    "censo_domicilio_esgoto"])
def test_silver_incompleta_falha_nomeando_a_tabela(gold_env: Factory, tabela: str) -> None:
    config = gold_env(_mini())
    con = duckdb.connect(str(config.paths.warehouse))
    execute(con, f"DROP TABLE silver.{tabela} CASCADE")
    con.close()

    with pytest.raises(GoldInputError, match=rf"silver\.{tabela}"):
        _run(config)
    assert not _gold_exists(config)


@pytest.mark.parametrize("componente", ["pos_neonatal", "neonatal_precoce"])
def test_componente_ausente_na_silver_interrompe(gold_env: Factory, componente: str) -> None:
    config = gold_env(_mini())
    con = duckdb.connect(str(config.paths.warehouse))
    faixa = con.execute("SELECT cod_faixa FROM silver.faixa_idade_obito WHERE componente = ?", [componente]).fetchone()
    execute(con, f"DELETE FROM silver.obito_infantil WHERE cod_faixa = {faixa[0]}")  # type: ignore[index]
    execute(con, f"DELETE FROM silver.faixa_idade_obito WHERE cod_faixa = {faixa[0]}")  # type: ignore[index]
    con.close()

    with pytest.raises(GoldDataError, match=componente):
        _run(config)


# --- Validações isoladas (cada uma precisa reprovar o defeito que vigia) ----------------------------------------


def _checks_apos(config: Config, sql: str, *, sem_restricoes: bool = False, esperados: int | None = None) -> dict[str, str]:
    """Roda a Gold, altera o banco com `sql` e devolve o status de cada validação."""
    _run(config)
    con = duckdb.connect(str(config.paths.warehouse))
    try:
        if sem_restricoes:  # cópia do fato sem PK/FK/CHECK, para simular o que as restrições impediriam
            execute(con, """
                CREATE TABLE gold.copia AS SELECT * FROM gold.fato_saneamento_mortalidade;
                DROP TABLE gold.fato_saneamento_mortalidade;
                ALTER TABLE gold.copia RENAME TO fato_saneamento_mortalidade;
            """)
        execute(con, sql)
        context = GoldContext(municipios_esperados=esperados or config.silver.municipios_esperados, gold=config.gold)
        return {r.nome: r.status for r in quality.run_checks(con, context)}
    finally:
        con.close()


def _falhas(status: dict[str, str]) -> set[str]:
    return {nome for nome, s in status.items() if s != "ok"}


def test_validacoes_passam_sem_alteracao(gold_env: Factory) -> None:
    assert _falhas(_checks_apos(gold_env(_mini()), "SELECT 1")) == set()


@pytest.mark.parametrize(("descricao", "sql", "esperadas"), [
    ("obito a mais com taxa recalculada", f"""
        UPDATE gold.fato_saneamento_mortalidade SET obitos_pos_neonatal = obitos_pos_neonatal + 1,
            tx_mort_pos_neonatal = CAST(ROUND((obitos_pos_neonatal + 1) * 1000.0 / nascidos_vivos, 2) AS DECIMAL(7,2))
        WHERE cod_municipio = '{cod(1)}'""", {"conservacao_de_totais"}),
    ("troca de óbitos entre municípios (total igual)", f"""
        UPDATE gold.fato_saneamento_mortalidade SET obitos_neonatal_precoce = obitos_neonatal_precoce + 1,
            tx_mort_neonatal_precoce = CAST(ROUND((obitos_neonatal_precoce + 1) * 1000.0 / nascidos_vivos, 2) AS DECIMAL(7,2))
        WHERE cod_municipio = '{cod(1)}';
        UPDATE gold.fato_saneamento_mortalidade SET obitos_neonatal_precoce = obitos_neonatal_precoce - 1,
            tx_mort_neonatal_precoce = CAST(ROUND((obitos_neonatal_precoce - 1) * 1000.0 / nascidos_vivos, 2) AS DECIMAL(7,2))
        WHERE cod_municipio = '{cod(2)}'""", {"conservacao_de_totais"}),
    ("nascidos alterados", f"UPDATE gold.fato_saneamento_mortalidade SET nascidos_vivos = nascidos_vivos * 2, "
                           f"tx_mort_pos_neonatal = tx_mort_pos_neonatal / 2, "
                           f"tx_mort_neonatal_precoce = tx_mort_neonatal_precoce / 2 WHERE cod_municipio = '{cod(3)}'",
     {"conservacao_de_totais"}),
    ("taxa divergente em 0,01", f"UPDATE gold.fato_saneamento_mortalidade SET tx_mort_pos_neonatal = "
                                f"tx_mort_pos_neonatal + 0.01 WHERE cod_municipio = '{cod(1)}'", {"taxas_coerentes"}),
    ("taxa nula com nascidos", f"UPDATE gold.fato_saneamento_mortalidade SET tx_mort_neonatal_precoce = NULL "
                               f"WHERE cod_municipio = '{cod(2)}'", {"taxas_coerentes"}),
    ("quartis trocados (balanceados, fora de ordem)", f"""
        UPDATE gold.fato_saneamento_mortalidade SET quartil_sem_rede_agua = 4 WHERE cod_municipio = '{cod(1)}';
        UPDATE gold.fato_saneamento_mortalidade SET quartil_sem_rede_agua = 1 WHERE cod_municipio = '{cod(6)}'""",
     {"quantis_balanceados_e_ordenados"}),
    ("quartil desbalanceado", "UPDATE gold.fato_saneamento_mortalidade SET quartil_esgoto_precario = 1",
     {"quantis_balanceados_e_ordenados"}),
])
def test_validacao_isolada_reprova_o_defeito(gold_env: Factory, descricao: str, sql: str, esperadas: set[str]) -> None:
    # percentuais distintos para que os quartis tenham ordem definida
    muns = [Mun(m.cod, m.nome, agua={AGUA_REDE: 100 - 10 * i, AGUA_POCO: 10 * i},
                esgoto={ESG_REDE: 100 - 7 * i, ESG_VALA: 7 * i}, prestadores=m.prestadores)
            for i, m in enumerate(_mini(), start=1)]
    assert _falhas(_checks_apos(gold_env(muns), sql)) == esperadas, descricao


@pytest.mark.parametrize(("descricao", "sql", "esperadas"), [
    ("percentual acima de 100", f"UPDATE gold.fato_saneamento_mortalidade SET pct_dom_esgoto_precario = 100.01 "
                                f"WHERE cod_municipio = '{cod(1)}'", {"percentuais_entre_0_e_100"}),
    ("percentual negativo", f"UPDATE gold.fato_saneamento_mortalidade SET pct_dom_sem_rede_agua = -0.01 "
                            f"WHERE cod_municipio = '{cod(1)}'", {"percentuais_entre_0_e_100"}),
    ("percentual nulo", f"UPDATE gold.fato_saneamento_mortalidade SET pct_dom_sem_rede_agua = NULL "
                        f"WHERE cod_municipio = '{cod(1)}'", {"percentuais_entre_0_e_100"}),
    # NTILE(4) em 6: Q1 = {1, 2}, Q2 = {3, 4}, Q3 = {5}, Q4 = {6}; tirar o município 1 do Q1 deixa os tamanhos
    # 1, 2, 1, 1 (ainda "balanceados" e ordenados): só a checagem de domínio reprova
    ("quartil 5 fora do domínio", f"UPDATE gold.fato_saneamento_mortalidade SET quartil_sem_rede_agua = 5 "
                                  f"WHERE cod_municipio = '{cod(1)}'", {"quantis_balanceados_e_ordenados"}),
    ("quartil 0 fora do domínio", f"UPDATE gold.fato_saneamento_mortalidade SET quartil_esgoto_precario = 0 "
                                  f"WHERE cod_municipio = '{cod(1)}'", {"quantis_balanceados_e_ordenados"}),
    ("FK órfã de grupo", f"UPDATE gold.fato_saneamento_mortalidade SET id_tipo_prestador = 9 "
                         f"WHERE cod_municipio = '{cod(1)}'", {"sem_fk_orfa", "municipios_por_grupo_somam_esperado"}),
    ("FK órfã de município", f"UPDATE gold.fato_saneamento_mortalidade SET cod_municipio = '1599999' "
                             f"WHERE cod_municipio = '{cod(1)}'",
     {"sem_fk_orfa", "uma_linha_por_municipio", "conservacao_de_totais"}),
    # (a conservação compara por município num dicionário e não vê a duplicata: quem a pega é uma_linha_por_municipio)
    ("linha repetida", f"INSERT INTO gold.fato_saneamento_mortalidade SELECT * FROM gold.fato_saneamento_mortalidade "
                       f"WHERE cod_municipio = '{cod(2)}'",
     {"uma_linha_por_municipio", "municipios_por_grupo_somam_esperado", "quantis_balanceados_e_ordenados"}),
    ("município ausente", f"DELETE FROM gold.fato_saneamento_mortalidade WHERE cod_municipio = '{cod(6)}'",
     {"uma_linha_por_municipio", "municipios_por_grupo_somam_esperado", "conservacao_de_totais",
      "quantis_balanceados_e_ordenados"}),
])
def test_validacao_isolada_sem_restricoes_do_banco(gold_env: Factory, descricao: str, sql: str,
                                                   esperadas: set[str]) -> None:
    muns = [Mun(m.cod, m.nome, agua={AGUA_REDE: 100 - 10 * i, AGUA_POCO: 10 * i},
                esgoto={ESG_REDE: 100 - 7 * i, ESG_VALA: 7 * i}, prestadores=m.prestadores)
            for i, m in enumerate(_mini(), start=1)]
    falhas = _falhas(_checks_apos(gold_env(muns), sql, sem_restricoes=True))
    assert esperadas <= falhas, descricao
    assert "sem_fk_orfa" in falhas or "sem_fk_orfa" not in esperadas


def test_quantis_aceitam_tamanhos_que_diferem_em_um_e_reprovam_diferenca_de_dois(gold_env: Factory) -> None:
    muns = [Mun(cod(i), f"M{i}", agua={AGUA_REDE: 100 - 10 * i, AGUA_POCO: 10 * i},
                esgoto={ESG_REDE: 100 - 7 * i, ESG_VALA: 7 * i}) for i in range(1, 7)]
    # NTILE: 2,2,1,1 → move o 3.º para o quartil 1 (3,1,1,1: diferença de 2, mas ainda ordenado)
    status = _checks_apos(gold_env(muns), f"UPDATE gold.fato_saneamento_mortalidade SET quartil_sem_rede_agua = 1 "
                                          f"WHERE cod_municipio = '{cod(3)}'")

    assert _falhas(status) == {"quantis_balanceados_e_ordenados"}


# --- Configuração da seção gold (task 1.1) ------------------------------------------------------------------------


def test_config_do_repositorio_carrega_a_secao_gold() -> None:
    gold = load_config(PROJECT_ROOT / "config.yaml").gold

    assert (gold.relatorio_qualidade, gold.multiplicador_taxa, gold.n_quantis) == ("gold_qualidade.json", 1000, 4)
    assert [(g.id, g.descricao, g.regra, g.naturezas, g.sigla_exigida) for g in gold.grupos_prestador] == [
        (1, "Companhia estadual (COSANPA)", "natureza", ("Sociedade de economia mista",), "COSANPA"),
        (2, "Serviço municipal", "natureza", ("Município", "Autarquia"), None),
        (3, "Empresa privada", "natureza", ("Empresa privada",), None),
        (4, "Mais de um prestador", "mais_de_um", (), None),
        (5, "Sem informação no SINISA 2023", "sem_informacao", (), None),
    ]


def test_grupos_sao_ordenados_por_id(base_config: dict[str, Any], write_config: Callable[[dict[str, Any]], Path]) -> None:
    base_config["gold"]["grupos_prestador"].reverse()

    assert [g.id for g in load_config(write_config(base_config)).gold.grupos_prestador] == [1, 2, 3, 4, 5]


def _grupos(data: dict[str, Any]) -> list[dict[str, Any]]:
    return data["gold"]["grupos_prestador"]


CONFIG_INVALIDA: list[tuple[str, Callable[[dict[str, Any]], None]]] = [
    ("grupo sem id", lambda d: _grupos(d)[0].pop("id")),
    ("id duplicado", lambda d: _grupos(d)[1].update(id=1)),
    ("id zero", lambda d: _grupos(d)[0].update(id=0)),
    ("id booleano", lambda d: _grupos(d)[0].update(id=True)),
    ("id texto", lambda d: _grupos(d)[0].update(id="1")),
    ("descrição duplicada", lambda d: _grupos(d)[1].update(descricao="Companhia estadual (COSANPA)")),
    ("descrição vazia", lambda d: _grupos(d)[1].update(descricao="  ")),
    ("natureza em dois grupos", lambda d: _grupos(d)[2]["naturezas"].append("Autarquia")),
    ("natureza repetida no grupo", lambda d: _grupos(d)[1]["naturezas"].append("Município")),
    ("regra desconhecida", lambda d: _grupos(d)[0].update(regra="sigla")),
    ("natureza sem lista", lambda d: _grupos(d)[0].pop("naturezas")),
    ("lista de naturezas vazia", lambda d: _grupos(d)[0].update(naturezas=[])),
    ("natureza vazia", lambda d: _grupos(d)[0].update(naturezas=[""])),
    ("naturezas em mais_de_um", lambda d: _grupos(d)[3].update(naturezas=["Consórcio"])),
    ("sigla_exigida em sem_informacao", lambda d: _grupos(d)[4].update(sigla_exigida="X")),
    ("sem grupo sem_informacao", lambda d: _grupos(d).pop(4)),
    ("dois grupos mais_de_um", lambda d: _grupos(d)[4].update(regra="mais_de_um")),
    ("sem grupo de natureza", lambda d: d["gold"].update(grupos_prestador=_grupos(d)[3:])),
    ("lista vazia", lambda d: d["gold"].update(grupos_prestador=[])),
    ("grupos não é lista", lambda d: d["gold"].update(grupos_prestador={"id": 1})),
    ("grupo não é mapeamento", lambda d: _grupos(d).append("Outro")),
    ("multiplicador zero", lambda d: d["gold"].update(multiplicador_taxa=0)),
    ("multiplicador booleano", lambda d: d["gold"].update(multiplicador_taxa=True)),
    ("multiplicador decimal", lambda d: d["gold"].update(multiplicador_taxa=1.5)),
    ("multiplicador texto", lambda d: d["gold"].update(multiplicador_taxa="1000")),
    ("n_quantis 1", lambda d: d["gold"].update(n_quantis=1)),
    ("n_quantis ausente", lambda d: d["gold"].pop("n_quantis")),
    ("relatório com diretório", lambda d: d["gold"].update(relatorio_qualidade="sub/gold.json")),
    ("relatório com ..", lambda d: d["gold"].update(relatorio_qualidade="../gold.json")),
    ("relatório oculto", lambda d: d["gold"].update(relatorio_qualidade=".gold.json")),
    ("seção gold ausente", lambda d: d.pop("gold")),
    ("seção gold não é mapeamento", lambda d: d.update(gold=["x"])),
]


@pytest.mark.parametrize(("descricao", "mutacao"), CONFIG_INVALIDA, ids=[c[0] for c in CONFIG_INVALIDA])
def test_config_gold_invalida_gera_config_error(
    base_config: dict[str, Any], write_config: Callable[[dict[str, Any]], Path], descricao: str,
    mutacao: Callable[[dict[str, Any]], None],
) -> None:
    data = copy.deepcopy(base_config)
    mutacao(data)

    with pytest.raises(ConfigError, match="gold"):
        load_config(write_config(data))
