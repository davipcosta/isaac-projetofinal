"""Testes de ponta a ponta da camada Silver sobre a Bronze sintética coerente (`tests/silver_support.py`).

Cenários da spec `openspec/changes/limpeza-silver/specs/modelo-silver/spec.md` cobertos aqui: "Duas execuções
seguidas", "Bronze ausente", "Município desconhecido", "Traço vira zero", "Símbolo inesperado", "Subtotal não é
gravado", "Soma das folhas confere com o total", "Rede geral como forma principal", "Esgotamento precário",
"Componentes somam o total infantil", "Cobertura completa" (versão sintética), "Município com dois prestadores",
"Prestador regional atende vários municípios", "Sede coerente com a natureza", "Indicador não calculado",
"Indicador numérico", "Relatório gravado", "Validação bloqueante falha", "Sem lógica de limpeza duplicada".

Banco, relatório e logs ficam em `tmp_path` (o `config.yaml` de teste resolve os caminhos contra o próprio
diretório). Nada de rede.
"""

from __future__ import annotations

import dataclasses
import json
import re
from collections.abc import Callable
from pathlib import Path
from typing import Any

import nbformat
import pytest
import yaml

import src.silver
from src import pipeline
from src.config import Config, ConfigError, load_config
from src.silver.bronze_input import BronzeInputError
from src.silver.build import SilverInput
from src.utils.db import Connection, DatabaseError, database_exists, fetch_all, register_frame
from src.silver.load import SILVER_TABLES, apply_schema
from src.silver.quality import CHECKS, QualityContext, SilverQualityError
from src.silver.readers.sidra import SidraFormatError
from src.silver.transform import SilverDataError
from src.utils.run_options import RunOptions
from tests.conftest import PROJECT_ROOT
from tests.silver_support import MINI_MUNICIPIOS, populate_silver_bronze, silver_content
from tests.db_support import ConstraintError, abrir, catalogo

BLOQUEANTES: set[str] = {
    "municipios_esperados", "agua_folhas_somam_total", "esgoto_folhas_somam_total",
    "obitos_componentes_somam_menos_1_ano", "cobertura_censo_agua", "cobertura_censo_esgoto",
    "cobertura_obito_infantil", "cobertura_nascido_vivo", "sinisa_municipios_existem", "percentuais_entre_0_e_100",
    "sede_coerente_com_natureza", "geometria_uma_por_municipio",
}
"""Validações bloqueantes do design (decisão 7)."""

ALERTAS: set[str] = {"municipios_sem_prestador_sinisa", "prestadores_regionais_nomes_parecidos",
                     "concordancia_censo_sinisa_agua", "nomes_municipio_entre_fontes"}

CONTAGENS_MINI: dict[str, int] = {
    "municipio": 3, "municipio_geometria": 3, "forma_abastecimento_agua": 15, "censo_domicilio_agua": 3 * 15, "tipo_esgotamento": 8,
    "censo_domicilio_esgoto": 3 * 8, "faixa_idade_obito": 3, "obito_infantil": 3 * 3 * 3, "nascido_vivo": 3 * 3,
    "natureza_juridica": 2, "prestador_agua": 2, "municipio_prestador_agua": 3, "sinisa_atendimento_agua": 2,
}
"""Linhas esperadas na Bronze sintética: 3 municípios; Ariquemes (RO) fora; Breu Branco com 2 prestadores; Marabá
sem prestador."""


# --- Apoio ------------------------------------------------------------------------------------------------------


def _run(config: Config) -> None:
    src.silver.run(config, RunOptions())


def _dump(config: Config) -> dict[str, list[tuple[Any, ...]]]:
    """Conteúdo de todas as tabelas da Silver, ordenado (para comparar execuções)."""
    con = abrir(config.database, read_only=True)
    try:
        return {t: fetch_all(con, f"SELECT * FROM silver.{t} AS t ORDER BY t") for t in SILVER_TABLES}
    finally:
        con.close()


def _query(config: Config, sql: str) -> list[tuple[Any, ...]]:
    con = abrir(config.database, read_only=True)
    try:
        return fetch_all(con, sql)
    finally:
        con.close()


def _report(config: Config) -> dict[str, Any]:
    return json.loads(config.silver_report_file.read_text(encoding="utf-8"))


def _sidra_rows(config: Config, relative: str) -> list[dict[str, str]]:
    return json.loads((config.paths.bronze / relative).read_text(encoding="utf-8"))[1:]


def _relative(config: Config, source_id: str, year: int | None = None) -> str:
    source = config.source(source_id)
    filename = source.filename.replace("{ano}", str(year)) if year else source.filename
    return f"{source_id}/{filename}"


def _rewrite_sidra(config: Config, source_id: str, year: int | None,
                   change: Callable[[list[dict[str, str]]], None]) -> None:
    """Regrava a Bronze sintética com um arquivo SIDRA alterado (manifesto coerente com os novos bytes)."""
    member = config.source(source_id).expected_member
    rows = json.loads(silver_content(config, source_id, year, member))
    change(rows)
    populate_silver_bronze(config, {_relative(config, source_id, year): json.dumps(rows, ensure_ascii=False).encode()})


@pytest.fixture
def config(silver_config_file: Path) -> Config:
    return load_config(silver_config_file)


# --- Execução e contagens --------------------------------------------------------------------------------------


def test_silver_roda_sobre_a_bronze_sintetica_e_grava_as_13_tabelas(config: Config) -> None:
    assert not database_exists(config.database)

    _run(config)

    dump = _dump(config)
    assert {t: len(rows) for t, rows in dump.items()} == CONTAGENS_MINI
    gerado = config.silver_report_file  # em tmp_path, nunca em data/ do projeto
    assert gerado.is_file() and gerado.is_relative_to(config.root) and not gerado.is_relative_to(PROJECT_ROOT)
    assert config.database.dbname.startswith("saneamento_teste_")  # banco temporário, nunca o do projeto


def test_limpeza_silver__duas_execucoes_seguidas(config: Config) -> None:
    _run(config)
    primeira, relatorio1 = _dump(config), _report(config)

    _run(config)
    segunda, relatorio2 = _dump(config), _report(config)

    assert segunda == primeira
    assert {t: len(r) for t, r in segunda.items()} == CONTAGENS_MINI
    for tabela, rows in segunda.items():
        assert len(rows) == len(set(rows)), f"linhas duplicadas em silver.{tabela}"
    for chave in ("gerado_em_utc", "duracao_s"):
        relatorio1.pop(chave), relatorio2.pop(chave)
    assert relatorio2 == relatorio1


def test_duas_execucoes_ids_substitutos_estaveis(config: Config) -> None:
    sql = ("SELECT p.id_prestador, p.nome, p.cod_municipio_sede, n.id_natureza, n.descricao FROM silver.prestador_agua p "
           "JOIN silver.natureza_juridica n USING (id_natureza) ORDER BY 1")
    _run(config)
    antes = _query(config, sql)
    _run(config)

    assert _query(config, sql) == antes
    assert [r[1] for r in antes] == ["Companhia de Saneamento do Pará", "Prefeitura Municipal de Breu Branco"]
    assert [r[0] for r in antes] == [1, 2]  # ROW_NUMBER sobre (nome, sede): ordem alfabética


def test_pks_sem_duplicatas_no_banco(config: Config) -> None:
    from tests.test_silver_schema import PKS

    _run(config)

    for tabela, pk in PKS.items():
        total, distintos = _query(config, f"SELECT COUNT(*), COUNT(DISTINCT ({', '.join(pk)})) FROM silver.{tabela}")[0]
        assert total == distintos, tabela


def test_nenhuma_fk_orfa_nos_dados(config: Config) -> None:
    from tests.test_silver_schema import FKS

    _run(config)

    for tabela, coluna, ref, ref_col in FKS:
        orfas = _query(config, f"SELECT COUNT(*) FROM silver.{tabela} t WHERE t.{coluna} IS NOT NULL AND "
                               f"t.{coluna} NOT IN (SELECT {ref_col} FROM silver.{ref})")[0][0]
        assert orfas == 0, (tabela, coluna)


# --- Bronze ausente ou alterada ---------------------------------------------------------------------------------


def _quebra_ausente(config: Config) -> str:
    rel = _relative(config, "rc_nascidos", 2022)
    (config.paths.bronze / rel).unlink()
    return rel


def _quebra_sha256(config: Config) -> str:
    rel = _relative(config, "censo2022_esgoto")
    path = config.paths.bronze / rel
    path.write_bytes(path.read_bytes().replace(b'"V": "', b'"V":  "', 1))  # mesmo JSON, bytes diferentes
    return rel


def _quebra_manifesto(config: Config) -> str:
    rel = _relative(config, "sinisa2023")
    manifest = config.paths.bronze / "manifest.json"
    data = json.loads(manifest.read_text(encoding="utf-8"))
    entries = data["files"] if isinstance(data, dict) else data
    kept = [e for e in entries if e.get("relative_path", e.get("path")) != rel and e.get("filename") != Path(rel).name]
    if isinstance(data, dict):
        data["files"] = kept
    else:
        data = kept
    manifest.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
    return rel


@pytest.mark.parametrize(
    "quebra, motivo",
    [(_quebra_ausente, "arquivo não encontrado"), (_quebra_sha256, "difere do manifesto"),
     (_quebra_manifesto, "sem entrada no manifesto")],
    ids=["arquivo_ausente", "sha256_divergente", "sem_entrada_no_manifesto"],
)
def test_limpeza_silver__bronze_ausente(config: Config, quebra: Callable[[Config], str], motivo: str) -> None:
    """Falha antes de alterar o esquema, com erro que nomeia o arquivo; o esquema anterior fica intacto e o
    relatório anterior não é reescrito."""
    _run(config)
    antes, relatorio_antes = _dump(config), config.silver_report_file.read_bytes()
    rel = quebra(config)

    with pytest.raises(BronzeInputError) as info:
        _run(config)

    assert rel in str(info.value) and motivo in str(info.value)
    assert _dump(config) == antes
    assert config.silver_report_file.read_bytes() == relatorio_antes


def test_bronze_ausente_na_primeira_execucao_nao_cria_o_banco(config: Config) -> None:
    rel = _quebra_ausente(config)

    with pytest.raises(BronzeInputError, match=re.escape(rel)):
        _run(config)

    assert not database_exists(config.database)
    assert not config.silver_report_file.exists()


def test_bronze_ausente_lista_todos_os_arquivos_com_problema(config: Config) -> None:
    a, b = _quebra_ausente(config), _quebra_sha256(config)

    with pytest.raises(BronzeInputError) as info:
        _run(config)

    assert a in str(info.value) and b in str(info.value)


# --- Dados que contrariam as regras: falha sem tocar no esquema ------------------------------------------------


def test_limpeza_silver__municipio_desconhecido__ponta_a_ponta(config: Config) -> None:
    _run(config)
    antes = _dump(config)

    def adiciona(rows: list[dict[str, str]]) -> None:
        rows.append({**rows[1], "D1C": "1599999", "D1N": "Fictício - PA"})
        rows.append({**rows[1], "D1C": "1500000", "D1N": "Outro - PA"})

    _rewrite_sidra(config, "rc_nascidos", 2023, adiciona)

    with pytest.raises(SilverDataError, match=r"2 código\(s\) de município fora da API de Localidades: \['1500000', '1599999'\]"):
        _run(config)
    assert _dump(config) == antes


@pytest.mark.parametrize("simbolo", ["X", "...", ".."])
def test_limpeza_silver__simbolo_inesperado__ponta_a_ponta(config: Config, simbolo: str) -> None:
    alvo = config.silver.censo_esgoto.categorias[3].codigo

    def troca(rows: list[dict[str, str]]) -> None:
        for row in rows[1:]:
            if row["D1C"] == "1504208" and row["D4C"] == str(alvo):
                row["V"] = simbolo

    _rewrite_sidra(config, "censo2022_esgoto", None, troca)

    with pytest.raises(SidraFormatError) as info:
        _run(config)

    mensagem = str(info.value)
    assert "SIDRA 6805" in mensagem and "censo2022_esgoto" in mensagem
    assert f"município 1504208, categoria {alvo}, ano 2022: símbolo {simbolo!r}" in mensagem
    assert not database_exists(config.database)


def test_limpeza_silver__traco_vira_zero__ponta_a_ponta(config: Config) -> None:
    rel = _relative(config, "censo2022_esgoto")
    folhas = {c.codigo for c in config.silver.censo_esgoto.categorias}
    tracos = {(r["D1C"], int(r["D4C"])) for r in _sidra_rows(config, rel) if r["V"] == "-" and int(r["D4C"]) in folhas}
    assert tracos  # a Bronze sintética escreve os zeros como "-"

    _run(config)

    zeros = set(_query(config, "SELECT cod_municipio, cod_tipo FROM silver.censo_domicilio_esgoto WHERE domicilios = 0"))
    assert zeros == tracos


def test_limpeza_silver__subtotal_nao_e_gravado__no_banco(config: Config) -> None:
    _run(config)

    codigos = {r[0] for r in _query(config, "SELECT DISTINCT cod_tipo FROM silver.censo_domicilio_esgoto")}
    assert 46290 not in codigos and 46292 not in codigos
    assert {72110, 72111} <= codigos
    agua = {r[0] for r in _query(config, "SELECT DISTINCT cod_forma FROM silver.censo_domicilio_agua")}
    assert not agua & {72129, 72145, 72153}


@pytest.mark.parametrize("fonte, total", [("censo2022_agua", 72129), ("censo2022_esgoto", 46292)])
def test_limpeza_silver__soma_das_folhas_confere_com_o_total(config: Config, fonte: str, total: int) -> None:
    """Oráculo: total do SIDRA lido direto do JSON da Bronze; a Silver não grava o total, só as folhas."""
    rows = _sidra_rows(config, _relative(config, fonte))
    esperado = {r["D1C"]: int(r["V"]) for r in rows if r["D4C"] == str(total)}
    tabela, coluna = (("censo_domicilio_agua", "cod_forma") if fonte == "censo2022_agua"
                      else ("censo_domicilio_esgoto", "cod_tipo"))

    _run(config)

    soma = dict(_query(config, f"SELECT cod_municipio, SUM(domicilios) FROM silver.{tabela} GROUP BY 1"))
    assert soma == esperado
    assert _query(config, f"SELECT COUNT(*) FROM silver.{tabela} WHERE {coluna} = {total}") == [(0,)]


def test_limpeza_silver__rede_geral_principal(config: Config) -> None:
    _run(config)

    assert _query(config, "SELECT cod_forma FROM silver.forma_abastecimento_agua WHERE rede_geral_principal") == [(72144,)]
    assert _query(config, "SELECT COUNT(*) FROM silver.forma_abastecimento_agua") == [(15,)]


def test_limpeza_silver__esgotamento_precario(config: Config) -> None:
    _run(config)

    precarios = {r[0] for r in _query(config, "SELECT cod_tipo FROM silver.tipo_esgotamento WHERE precario")}
    assert precarios == {72113, 92858, 72114, 72115, 92861}
    assert _query(config, "SELECT COUNT(*) FROM silver.tipo_esgotamento WHERE NOT precario") == [(3,)]


def test_limpeza_silver__componentes_somam_o_total_infantil(config: Config) -> None:
    esperado = {}
    for ano in (2021, 2022, 2023):
        for r in _sidra_rows(config, _relative(config, "rc_obitos", ano)):
            if r["D7C"] == "5922":
                esperado[(r["D1C"], ano)] = 0 if r["V"] == "-" else int(r["V"])

    _run(config)

    soma = {(c, a): s for c, a, s in _query(config, "SELECT cod_municipio, ano, SUM(obitos) FROM silver.obito_infantil GROUP BY 1, 2")}
    assert soma == esperado
    assert _query(config, "SELECT DISTINCT cod_faixa FROM silver.obito_infantil ORDER BY 1") == [(5923,), (5931,), (5935,)]


def test_limpeza_silver__cobertura_completa__sintetica(config: Config) -> None:
    _run(config)

    n = len(MINI_MUNICIPIOS)
    assert _query(config, "SELECT COUNT(*) FROM silver.obito_infantil") == [(n * 3 * 3,)]
    assert _query(config, "SELECT COUNT(*) FROM silver.nascido_vivo") == [(n * 3,)]
    assert _query(config, "SELECT COUNT(DISTINCT (cod_municipio, ano, cod_faixa)) FROM silver.obito_infantil") == [(n * 9,)]


def test_sinisa_no_banco_prestadores_vinculos_e_indicador(config: Config) -> None:
    """Fixture: Ariquemes (RO) fora; Abaetetuba só COSANPA (18,09); Breu Branco prefeitura + COSANPA ("Não Calc.")."""
    _run(config)

    assert _query(config, """
        SELECT v.cod_municipio, p.nome, n.descricao, p.cod_municipio_sede FROM silver.municipio_prestador_agua v
        JOIN silver.prestador_agua p USING (id_prestador) JOIN silver.natureza_juridica n USING (id_natureza)
        ORDER BY 1, 2
    """) == [
        ("1500107", "Companhia de Saneamento do Pará", "Sociedade de economia mista", None),
        ("1501782", "Companhia de Saneamento do Pará", "Sociedade de economia mista", None),
        ("1501782", "Prefeitura Municipal de Breu Branco", "Município", "1501782"),
    ]
    assert _query(config, "SELECT cod_municipio, ano_referencia, CAST(pct_dom_atendidos AS VARCHAR), status_calculo "
                          "FROM silver.sinisa_atendimento_agua ORDER BY 1") == [
        ("1500107", 2023, "18.09", "calculado"),
        ("1501782", 2023, None, "Não Calc.- Dados Não Inf."),
    ]
    assert _query(config, "SELECT COUNT(*) FROM silver.municipio WHERE cod_municipio = '1100023'") == [(0,)]


def test_nomes_de_municipio_vem_da_api_de_localidades(config: Config) -> None:
    _run(config)

    assert _query(config, "SELECT cod_municipio, nome_municipio FROM silver.municipio ORDER BY 1") == list(MINI_MUNICIPIOS)


# --- Relatório e validações bloqueantes -------------------------------------------------------------------------


def test_limpeza_silver__relatorio_gravado(config: Config) -> None:
    _run(config)

    relatorio = _report(config)
    assert config.silver_report_file == config.paths.reports / "silver_qualidade.json"
    assert relatorio["status"] == "ok" and relatorio["esquema_gravado"] is True
    assert relatorio["bloqueantes_que_falharam"] == []
    assert relatorio["contagens_por_tabela"] == CONTAGENS_MINI
    assert len(relatorio["bronze_lida"]) == 11
    validacoes = {v["nome"]: v for v in relatorio["validacoes"]}
    assert set(validacoes) == BLOQUEANTES | ALERTAS
    for nome, v in validacoes.items():
        assert set(v) >= {"nome", "severidade", "descricao", "status", "detalhe"}
        assert v["severidade"] == ("bloqueante" if nome in BLOQUEANTES else "alerta")
        assert v["status"] in {"ok", "falhou"} and isinstance(v["detalhe"], dict) and v["detalhe"]
        if nome in BLOQUEANTES:
            assert v["status"] == "ok", nome
    assert validacoes["municipios_esperados"]["detalhe"] == {"esperado": 3, "encontrado": 3}
    assert validacoes["cobertura_obito_infantil"]["detalhe"]["esperado"] == 27
    sem = validacoes["municipios_sem_prestador_sinisa"]
    assert sem["status"] == "falhou" and sem["detalhe"]["municipios_sem_prestador"] == 1
    assert sem["detalhe"]["sem_prestador"] == [{"cod_municipio": "1504208", "nome_municipio": "Marabá"}]
    agua = validacoes["agua_folhas_somam_total"]["detalhe"]
    assert agua["municipios_divergentes"] == 0 and agua["total_sidra_uf"] == agua["soma_folhas_uf"] > 0


def _altera_total(fonte: str, campo: str, codigo: int, municipio: str = "1501782", ano: int | None = None):  # type: ignore[no-untyped-def]
    def change(rows: list[dict[str, str]]) -> None:
        for row in rows[1:]:
            if row["D1C"] == municipio and row[campo] == str(codigo):
                row["V"] = str((0 if row["V"] == "-" else int(row["V"])) + 1)
    return fonte, ano, change


@pytest.mark.parametrize(
    "alteracao, validacao",
    [
        (_altera_total("censo2022_agua", "D4C", 72129), "agua_folhas_somam_total"),
        (_altera_total("censo2022_esgoto", "D4C", 46292), "esgoto_folhas_somam_total"),
        (_altera_total("rc_obitos", "D7C", 5922, ano=2022), "obitos_componentes_somam_menos_1_ano"),
    ],
    ids=["agua", "esgoto", "obitos"],
)
def test_limpeza_silver__validacao_bloqueante_falha(config: Config, alteracao: Any, validacao: str) -> None:
    """A Bronze contraria uma regra bloqueante: relatório gravado com a falha, erro que nomeia a validação e
    esquema anterior intacto (transação desfeita)."""
    _run(config)
    antes = _dump(config)
    fonte, ano, change = alteracao
    _rewrite_sidra(config, fonte, ano, change)

    with pytest.raises(SilverQualityError) as info:
        _run(config)

    assert validacao in str(info.value)
    assert "silver_qualidade.json" in str(info.value)
    relatorio = _report(config)
    assert relatorio["status"] == "falhou" and relatorio["esquema_gravado"] is False
    assert relatorio["bloqueantes_que_falharam"] == [validacao]
    v = next(v for v in relatorio["validacoes"] if v["nome"] == validacao)
    assert v["status"] == "falhou" and v["severidade"] == "bloqueante"
    divergencias = v["detalhe"]["divergencias"]
    assert [d["cod_municipio"] for d in divergencias] == ["1501782"]
    assert _dump(config) == antes


def test_validacao_bloqueante_falha_na_primeira_execucao_nao_deixa_esquema(write_config: Callable[[dict[str, Any]], Path],
                                                                           base_config: dict[str, Any]) -> None:
    """Sem execução anterior, a transação desfeita não deixa o esquema `silver` no banco."""
    base_config["silver"]["municipios_esperados"] = 4  # a Bronze sintética tem 3
    cfg = load_config(write_config(base_config))
    populate_silver_bronze(cfg)

    with pytest.raises(SilverQualityError, match="municipios_esperados"):
        _run(cfg)

    assert _query(cfg, catalogo("SELECT COUNT(*) FROM {tabelas} WHERE schema_name = 'silver'")) == [(0,)]
    relatorio = _report(cfg)
    assert relatorio["bloqueantes_que_falharam"] == ["municipios_esperados"]
    assert relatorio["contagens_por_tabela"]["municipio"] == 3  # contagens do que teria sido gravado


def _adultera(monkeypatch: pytest.MonkeyPatch, change: Callable[[SilverInput], SilverInput]) -> None:
    real = src.silver.build_input
    monkeypatch.setattr(src.silver, "build_input", lambda config, files: change(real(config, files)))


def test_limpeza_silver__sede_coerente_com_a_natureza__violacao_interrompe(config: Config,
                                                                           monkeypatch: pytest.MonkeyPatch) -> None:
    """Prestador local (natureza Município) sem sede: o CHECK não alcança outra tabela, a validação bloqueante sim."""
    _run(config)
    antes = _dump(config)

    def sem_sede(data: SilverInput) -> SilverInput:
        prestadores = data.sinisa.prestadores.copy()
        vinculos = data.sinisa.vinculos.copy()
        prestadores["cod_municipio_sede"] = None
        vinculos["cod_municipio_sede"] = None
        return dataclasses.replace(data, sinisa=dataclasses.replace(data.sinisa, prestadores=prestadores, vinculos=vinculos))

    _adultera(monkeypatch, sem_sede)

    with pytest.raises(SilverQualityError, match="sede_coerente_com_natureza"):
        _run(config)
    v = next(v for v in _report(config)["validacoes"] if v["nome"] == "sede_coerente_com_natureza")
    assert [x["nome"] for x in v["detalhe"]["violacoes"]] == ["Prefeitura Municipal de Breu Branco"]
    assert _dump(config) == antes


def test_sede_preenchida_em_regional_tambem_viola(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    def com_sede(data: SilverInput) -> SilverInput:
        prestadores = data.sinisa.prestadores.copy()
        vinculos = data.sinisa.vinculos.copy()
        prestadores["cod_municipio_sede"] = "1500107"
        vinculos["cod_municipio_sede"] = "1500107"
        return dataclasses.replace(data, sinisa=dataclasses.replace(data.sinisa, prestadores=prestadores, vinculos=vinculos))

    _adultera(monkeypatch, com_sede)

    with pytest.raises(SilverQualityError) as info:
        _run(config)
    assert "sede_coerente_com_natureza" in str(info.value)


@pytest.mark.parametrize(
    "tabela, validacao",
    [("nascidos", "cobertura_nascido_vivo"), ("obitos", "cobertura_obito_infantil"),
     ("agua", "cobertura_censo_agua"), ("esgoto", "cobertura_censo_esgoto")],
)
def test_cobertura_incompleta_interrompe(config: Config, monkeypatch: pytest.MonkeyPatch, tabela: str,
                                          validacao: str) -> None:
    def remove_uma_linha(data: SilverInput) -> SilverInput:
        if tabela == "nascidos":
            return dataclasses.replace(data, nascidos=data.nascidos.iloc[1:])
        if tabela == "obitos":
            return dataclasses.replace(data, obitos=dataclasses.replace(data.obitos, obitos=data.obitos.obitos.iloc[1:]))
        censo = getattr(data, tabela)
        return dataclasses.replace(data, **{tabela: dataclasses.replace(censo, domicilios=censo.domicilios.iloc[1:])})

    _adultera(monkeypatch, remove_uma_linha)

    with pytest.raises(SilverQualityError) as info:
        _run(config)
    assert validacao in str(info.value)
    v = next(v for v in _report(config)["validacoes"] if v["nome"] == validacao)
    assert v["detalhe"]["encontrado"] == v["detalhe"]["esperado"] - 1


def test_alerta_nao_interrompe(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    """Nomes regionais parecidos (alerta): status `falhou` no relatório, camada termina com sucesso."""
    def regional_parecido(data: SilverInput) -> SilverInput:
        prestadores = data.sinisa.prestadores.copy()
        extra = prestadores.iloc[[0]].assign(nome="Companhia de Saneamento do Para")
        prestadores = __import__("pandas").concat([prestadores, extra], ignore_index=True)
        return dataclasses.replace(data, sinisa=dataclasses.replace(data.sinisa, prestadores=prestadores))

    _adultera(monkeypatch, regional_parecido)

    _run(config)  # não levanta
    v = next(v for v in _report(config)["validacoes"] if v["nome"] == "prestadores_regionais_nomes_parecidos")
    assert v["status"] == "falhou" and len(v["detalhe"]["pares_parecidos"]) == 1
    assert _report(config)["status"] == "ok"


def test_excecao_no_meio_da_carga_desfaz_a_transacao(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    """Erro depois do DROP SCHEMA e de parte das inserções: o esquema anterior volta intacto."""
    _run(config)
    antes = _dump(config)
    real = src.silver.load_tables

    def carga_que_quebra(con: Connection, data: SilverInput, *, ano_referencia: int) -> dict[str, int]:
        real(con, data, ano_referencia=ano_referencia)
        raise RuntimeError("falha simulada depois da carga")

    monkeypatch.setattr(src.silver, "load_tables", carga_que_quebra)

    def dados_novos(data: SilverInput) -> SilverInput:  # a carga interrompida tem conteúdo diferente do anterior
        return dataclasses.replace(data, nascidos=data.nascidos.assign(nascidos_vivos=data.nascidos["nascidos_vivos"] + 1))

    _adultera(monkeypatch, dados_novos)

    with pytest.raises(RuntimeError, match="falha simulada"):
        _run(config)
    assert _dump(config) == antes


def test_violacao_de_restricao_na_carga_desfaz_a_transacao(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    _run(config)
    antes = _dump(config)

    def negativo(data: SilverInput) -> SilverInput:
        nascidos = data.nascidos.copy()
        nascidos.loc[nascidos.index[-1], "nascidos_vivos"] = -1
        return dataclasses.replace(data, nascidos=nascidos)

    _adultera(monkeypatch, negativo)

    with pytest.raises(DatabaseError) as info:
        _run(config)
    cadeia = [info.value, info.value.__cause__, info.value.__context__]
    assert any(isinstance(e, ConstraintError) and "nascidos_vivos" in str(e) for e in cadeia)
    assert _dump(config) == antes


def test_violacao_de_restricao_na_carga_e_o_erro_levantado(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    """O erro que sai da camada (e vai para a última linha do log) deve ser a violação de restrição, não um erro
    secundário de transação abortada que esconde a causa (falha ruidosa e clara, design "Goals")."""
    def negativo(data: SilverInput) -> SilverInput:
        nascidos = data.nascidos.copy()
        nascidos.loc[nascidos.index[-1], "nascidos_vivos"] = -1
        return dataclasses.replace(data, nascidos=nascidos)

    _adultera(monkeypatch, negativo)

    with pytest.raises(ConstraintError, match="nascidos_vivos"):
        _run(config)


def test_pipeline_cli_termina_com_erro_e_nomeia_a_validacao(config: Config) -> None:
    _rewrite_sidra(config, *_altera_total("censo2022_esgoto", "D4C", 46292)[:2],
                   _altera_total("censo2022_esgoto", "D4C", 46292)[2])
    config_file = config.root / "config.yaml"

    codigo = pipeline.main(["--config", str(config_file), "--camadas", "silver"])

    assert codigo == pipeline.EXIT_FAILURE
    log = config.log_file.read_text(encoding="utf-8")
    assert "esgoto_folhas_somam_total" in log and "Camada silver: falhou" in log


# --- Validações sem caminho de dados até elas (defesa em profundidade): função isolada ----------------------------


def _check(nome: str):  # type: ignore[no-untyped-def]
    return next(c for c in CHECKS if c.nome == nome).funcao


def test_validacao_sinisa_municipios_existem_isolada() -> None:
    import pandas as pd

    con = abrir()
    apply_schema(con)
    con.execute("INSERT INTO silver.municipio VALUES ('1500107', 'A')")
    register_frame(con, "ref_sinisa_municipios", pd.DataFrame({"cod_municipio": ["1500107", "1599999"]}))
    ctx = QualityContext(1, (2021,), ("Município",), 0.85)

    ok, detalhe = _check("sinisa_municipios_existem")(con, ctx)

    assert not ok and detalhe == {"municipios_sinisa": 2, "desconhecidos": ["1599999"]}


def test_validacao_percentuais_isolada_conta_fora_de_faixa() -> None:
    con = abrir()
    apply_schema(con)
    con.execute("INSERT INTO silver.municipio VALUES ('1500107', 'A'), ('1501402', 'B')")
    con.execute("INSERT INTO silver.sinisa_atendimento_agua VALUES ('1500107', 2023, 0, 'calculado'), "
                "('1501402', 2023, NULL, 'Não Calc.- Div/0')")
    ctx = QualityContext(2, (2021,), ("Município",), 0.85)

    ok, detalhe = _check("percentuais_entre_0_e_100")(con, ctx)

    assert ok and detalhe["calculados"] == 1 and detalhe["nulos"] == 1 and detalhe["minimo"] == 0.0


def test_validacao_percentuais_isolada_reprova_fora_de_faixa() -> None:
    """O CHECK do DDL já barra percentual fora de 0–100; a validação é a segunda barreira. Para exercitá-la, a
    tabela é criada aqui sem o CHECK."""
    con = abrir()
    con.execute("CREATE SCHEMA silver; CREATE TABLE silver.sinisa_atendimento_agua (cod_municipio VARCHAR, "
                "ano_referencia SMALLINT, pct_dom_atendidos DECIMAL(6,2), status_calculo VARCHAR)")
    con.execute("INSERT INTO silver.sinisa_atendimento_agua VALUES ('1500107', 2023, 100.5, 'calculado'), "
                "('1501402', 2023, 50, 'calculado')")

    ok, detalhe = _check("percentuais_entre_0_e_100")(con, QualityContext(2, (2021,), ("Município",), 0.85))

    assert not ok and detalhe["fora_de_0_100"] == 1 and detalhe["maximo"] == 100.5


def test_validacao_municipios_esperados_isolada() -> None:
    con = abrir()
    apply_schema(con)
    con.execute("INSERT INTO silver.municipio VALUES ('1500107', 'A')")

    assert _check("municipios_esperados")(con, QualityContext(144, (), (), 0.85)) == (False, {"esperado": 144, "encontrado": 1})
    assert _check("municipios_esperados")(con, QualityContext(1, (), (), 0.85))[0] is True


# --- Configuração da Silver (task 1.1) ---------------------------------------------------------------------------


def test_config_do_repositorio_carrega_a_secao_silver() -> None:
    cfg = load_config(PROJECT_ROOT / "config.yaml")

    assert cfg.silver.municipios_esperados == 144 and cfg.silver.uf_codigo == "15" and cfg.silver.uf_sigla == "PA"
    assert cfg.silver.sidra_simbolos == {"-": 0}
    assert cfg.silver_report_file == cfg.paths.reports / "silver_qualidade.json"
    assert len(cfg.silver.censo_agua.categorias) == 15 and len(cfg.silver.censo_esgoto.categorias) == 8


@pytest.mark.parametrize(
    "altera, trecho",
    [
        (lambda s: s["censo_agua"]["categorias"][72144].pop("rede_geral_principal"), "rede_geral_principal"),
        (lambda s: s["censo_esgoto"]["categorias"][72113].pop("precario"), "precario"),
        (lambda s: s["censo_esgoto"]["categorias"][72113].update(precario="sim"), "precario"),
        (lambda s: s["obitos"]["faixas"][5935].update(componente="infantil"), "componente"),
        (lambda s: s["obitos"]["faixas"][5935].update(idade_min_dias=400), "idade_min_dias"),
        (lambda s: s["censo_esgoto"].update(subtotais_descartados=[72110]), "repete códigos"),
        (lambda s: s["sidra_simbolos"].update({"..": -1}), "sidra_simbolos"),
        (lambda s: s["sidra_simbolos"].update({"5": 0}), "sidra_simbolos"),
        (lambda s: s.update(uf_codigo=15), "uf_codigo"),
        (lambda s: s["sinisa"].update(naturezas_locais=[]), "naturezas_locais"),
        (lambda s: s["sinisa"].update(limiar_nomes_parecidos=1.5), "limiar_nomes_parecidos"),
        (lambda s: s["censo_agua"].update(fonte="rc_obitos"), "censo_agua.fonte"),
    ],
)
def test_config_silver_invalida_gera_config_error(write_config: Callable[[dict[str, Any]], Path],
                                                  base_config: dict[str, Any], altera: Callable[[dict[str, Any]], Any],
                                                  trecho: str) -> None:
    altera(base_config["silver"])

    with pytest.raises(ConfigError, match=trecho):
        load_config(write_config(base_config))


# --- Notebook da Silver (estático) -------------------------------------------------------------------------------


SILVER_NOTEBOOK = PROJECT_ROOT / "notebooks" / "02_silver.ipynb"


def test_limpeza_silver__sem_logica_de_limpeza_duplicada() -> None:
    nb = nbformat.read(SILVER_NOTEBOOK, as_version=4)
    code = "\n".join(c.source for c in nb.cells if c.cell_type == "code")

    for proibido in (r"CREATE\s+TABLE", r"\bINSERT\b", r"\bUPDATE\b", r"\bDELETE\b", r"DROP\s+", r"ALTER\s+TABLE",
                     r"CREATE\s+(OR\s+REPLACE\s+)?(VIEW|SCHEMA|INDEX)"):
        assert not re.search(proibido, code, flags=re.IGNORECASE), proibido
    assert "src.silver.run(" in code
    conexoes = re.findall(r"\bconnect\(.*", code)
    assert conexoes and all("read_only=True" in c for c in conexoes), conexoes  # o notebook só consulta o banco


def test_notebook_da_silver_vem_depois_do_da_bronze() -> None:
    camadas = load_config(PROJECT_ROOT / "config.yaml").notebooks.camadas

    assert SILVER_NOTEBOOK in camadas
    assert camadas.index(SILVER_NOTEBOOK) > camadas.index(PROJECT_ROOT / "notebooks" / "01_bronze.ipynb")


def test_notebook_da_silver_mostra_der_e_hipoteses() -> None:
    nb = nbformat.read(SILVER_NOTEBOOK, as_version=4)
    markdown = "\n".join(c.source for c in nb.cells if c.cell_type == "markdown")

    assert "erDiagram" in markdown
    decisoes_silver = {int(n) for n in re.findall(r"^\| (\d+) \| Silver \|",
                                                  (PROJECT_ROOT / "lauda" / "09_registro_decisoes.md").read_text(encoding="utf-8"),
                                                  flags=re.MULTILINE)}
    citadas = {int(n) for n in re.findall(r"Decis(?:ão|ões) ([\d e,]+)", markdown) for n in re.findall(r"\d+", n)}
    # a numeração é sequencial por change: a Silver tem o bloco 15–33 (`limpeza-silver`) e, depois, as decisões da malha
    # municipal (`dashboard-streamlit`), por isso não é mais um intervalo contínuo até o máximo
    assert min(decisoes_silver) == 15 and set(range(15, 34)) <= decisoes_silver
    assert set(range(15, 32)) <= decisoes_silver  # as 17 hipóteses da implementação original continuam registradas
    faltando = sorted(decisoes_silver - citadas)
    # 30 (paralelismo), 31 (caminho do relatório) e 32 (teto do zip) são decisões de engenharia, sem consulta a dados
    assert set(faltando) <= {30, 31, 32}, faltando


def test_yaml_da_fixture_silver_tem_os_3_municipios(silver_config_file: Path) -> None:
    data = yaml.safe_load(silver_config_file.read_text(encoding="utf-8"))
    assert data["silver"]["municipios_esperados"] == len(MINI_MUNICIPIOS)


# --- Ramos de erro restantes (cobertura dirigida) ------------------------------------------------------------------


def test_juncao_que_perde_vinculos_levanta_silver_load_error(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    """Vínculo cuja chave natural (nome, sede) não existe em `prestador_agua`: a junção perderia a linha em silêncio;
    a conferência de contagem em `_insert` transforma isso em erro (e a transação é desfeita)."""
    from src.silver.load import SilverLoadError

    _run(config)
    antes = _dump(config)

    def vinculo_sem_prestador(data: SilverInput) -> SilverInput:
        vinculos = data.sinisa.vinculos.copy()
        vinculos.loc[vinculos.index[0], "nome"] = "Prestador que não existe"
        return dataclasses.replace(data, sinisa=dataclasses.replace(data.sinisa, vinculos=vinculos))

    _adultera(monkeypatch, vinculo_sem_prestador)

    with pytest.raises(SilverLoadError, match=r"silver\.municipio_prestador_agua: 2 linhas gravadas, 3 preparadas"):
        _run(config)
    assert _dump(config) == antes


def test_erro_de_leitura_ao_conferir_sha256_nomeia_o_arquivo(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    import src.silver.bronze_input as bronze_input

    def sem_permissao(path: Path) -> str:
        raise PermissionError(13, "Permission denied", str(path))

    monkeypatch.setattr(bronze_input, "sha256_file", sem_permissao)

    with pytest.raises(BronzeInputError, match="erro de leitura: Permission denied"):
        _run(config)
    assert not database_exists(config.database)


def test_files_of_fonte_sem_arquivo() -> None:
    from src.silver.bronze_input import files_of

    with pytest.raises(BronzeInputError, match="Nenhum arquivo da fonte 'rc_obitos'"):
        files_of([], "rc_obitos")


def test_rollback_sem_transacao_nao_mascara_o_erro() -> None:
    con = abrir()
    src.silver._rollback_quietly(con)  # sem transação ativa: só registra em DEBUG, não levanta
    con.close()


def test_fetch_frame_do_notebook() -> None:
    from src.utils.db import fetch_frame

    con = abrir()
    frame = fetch_frame(con, "SELECT %s::INTEGER AS a, 2 AS b, 1.50::NUMERIC(5,2) AS c, NULL::NUMERIC AS d", [1])

    assert frame.to_dict("records")[0] | {"d": None} == {"a": 1, "b": 2, "c": 1.5, "d": None}
    assert str(frame["c"].dtype) == "float64" and frame["d"].isna().all()  # DECIMAL → float64, NULL → NaN
