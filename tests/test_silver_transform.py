"""Testes das transformações puras da Silver (change `limpeza-silver`, `src/silver/transform.py`).

Cenários da spec cobertos aqui (nível de transformação; a versão no banco está em `test_silver_run.py`):
"Subtotal não é gravado", "Município desconhecido", "Município com dois prestadores", "Partes desalinhadas",
"Prestador regional atende vários municípios", "Autarquias homônimas são prestadores distintos",
"Sede coerente com a natureza", "Normalização do nome", "Indicador não calculado", "Indicador numérico".
Códigos de categoria do SIDRA são constantes do teste (oráculo independente do `config.yaml`).
"""

from __future__ import annotations

import unicodedata
from typing import Any

import pandas as pd
import pytest

from src.config import load_config
from src.silver.readers.sidra import SIDRA_COLUMNS
from src.silver.readers.sinisa import SINISA_COLUMNS
from src.silver.transform import (
    SilverDataError,
    censo_tables,
    nascidos_table,
    obitos_tables,
    sidra_names,
    sinisa_tables,
)
from tests.conftest import PROJECT_ROOT

CFG = load_config(PROJECT_ROOT / "config.yaml")
SILVER = CFG.silver

# Oráculo (CLAUDE.md / design.md): códigos do SIDRA fixados no teste.
AGUA_TOTAL, AGUA_SUBTOTAIS = 72129, (72145, 72153)
AGUA_FOLHAS = (72144, 72146, 72147, 72148, 72149, 72150, 72151, 72152,
               72154, 72155, 72156, 72157, 72158, 72159, 72160)
ESGOTO_TOTAL, ESGOTO_SUBTOTAL = 46292, 46290
ESGOTO_FOLHAS = (72110, 72111, 72112, 72113, 92858, 72114, 72115, 92861)
ESGOTO_PRECARIOS = {72113, 92858, 72114, 72115, 92861}
OBITO_TOTAL = 5922
OBITO_FAIXAS = {5923: "neonatal_precoce", 5931: "neonatal_tardio", 5935: "pos_neonatal"}

KNOWN = {"1500107", "1501402", "1504208"}


def _rotulos(config: Any) -> dict[int, str]:
    return {c.codigo: c.descricao for c in config.categorias}


def _censo_frame(config: Any, municipios: tuple[str, ...] = ("1500107", "1501402"), *,
                 extra: list[tuple[str, int, str, int]] | None = None, sem: set[int] | None = None) -> pd.DataFrame:
    rotulos = _rotulos(config)
    rows = []
    for cod in municipios:
        valores = {codigo: (i * 7) % 5 for i, codigo in enumerate(rotulos)}
        rows.append((cod, "X - PA", 2022, config.total, "Total", sum(valores.values())))
        for sub in config.subtotais_descartados:
            rows.append((cod, "X - PA", 2022, sub, "Subtotal", 999))
        for codigo, valor in valores.items():
            if sem and codigo in sem:
                continue
            rows.append((cod, "X - PA", 2022, codigo, rotulos[codigo], valor))
    for cod, cat, rot, valor in extra or []:
        rows.append((cod, "X - PA", 2022, cat, rot, valor))
    return pd.DataFrame(rows, columns=list(SIDRA_COLUMNS))


# --- Censo ----------------------------------------------------------------------------------------------------


def test_config_do_censo_bate_com_o_oraculo() -> None:
    """As folhas, totais e subtotais configurados são exatamente os da hierarquia do IBGE (design.md)."""
    agua, esgoto = SILVER.censo_agua, SILVER.censo_esgoto

    assert (agua.total, set(agua.subtotais_descartados)) == (AGUA_TOTAL, set(AGUA_SUBTOTAIS))
    assert [c.codigo for c in agua.categorias] == list(AGUA_FOLHAS)
    assert (esgoto.total, esgoto.subtotais_descartados) == (ESGOTO_TOTAL, (ESGOTO_SUBTOTAL,))
    assert set(c.codigo for c in esgoto.categorias) == set(ESGOTO_FOLHAS) and len(esgoto.categorias) == 8
    assert (SILVER.obitos.total, {f.codigo: f.componente for f in SILVER.obitos.faixas}) == (OBITO_TOTAL, OBITO_FAIXAS)


def test_limpeza_silver__subtotal_nao_e_gravado() -> None:
    frame = _censo_frame(SILVER.censo_esgoto)

    tables = censo_tables(frame, SILVER.censo_esgoto, label="SIDRA 6805", known=KNOWN)

    gravados = set(tables.domicilios["codigo"])
    assert ESGOTO_SUBTOTAL not in gravados and ESGOTO_TOTAL not in gravados
    assert {72110, 72111} <= gravados
    assert gravados == set(ESGOTO_FOLHAS)
    assert len(tables.domicilios) == 2 * 8
    assert 999 not in set(tables.domicilios["domicilios"])  # valor do subtotal não vazou
    assert tables.totais.values.tolist() == frame[frame["categoria"] == ESGOTO_TOTAL][["cod_municipio", "valor"]].values.tolist()


def test_subtotais_de_agua_nao_sao_gravados() -> None:
    tables = censo_tables(_censo_frame(SILVER.censo_agua), SILVER.censo_agua, label="SIDRA 6803", known=KNOWN)

    assert set(tables.domicilios["codigo"]) == set(AGUA_FOLHAS)
    assert not set(tables.domicilios["codigo"]) & {AGUA_TOTAL, *AGUA_SUBTOTAIS}


def test_limpeza_silver__rede_geral_principal__categorias_do_config() -> None:
    tables = censo_tables(_censo_frame(SILVER.censo_agua), SILVER.censo_agua, label="SIDRA 6803", known=KNOWN)

    assert tables.categorias.loc[tables.categorias["marcada"], "codigo"].tolist() == [72144]
    assert len(tables.categorias) == 15


def test_limpeza_silver__esgotamento_precario__categorias_do_config() -> None:
    tables = censo_tables(_censo_frame(SILVER.censo_esgoto), SILVER.censo_esgoto, label="SIDRA 6805", known=KNOWN)

    assert set(tables.categorias.loc[tables.categorias["marcada"], "codigo"]) == ESGOTO_PRECARIOS


def test_categoria_nao_prevista_interrompe() -> None:
    frame = _censo_frame(SILVER.censo_esgoto, extra=[("1500107", 99999, "Nova", 1)])

    with pytest.raises(SilverDataError, match=r"categorias não previstas no config \[99999\]"):
        censo_tables(frame, SILVER.censo_esgoto, label="SIDRA 6805", known=KNOWN)


def test_categoria_configurada_ausente_interrompe() -> None:
    frame = _censo_frame(SILVER.censo_esgoto, sem={92861})

    with pytest.raises(SilverDataError, match=r"categorias configuradas ausentes \[92861\]"):
        censo_tables(frame, SILVER.censo_esgoto, label="SIDRA 6805", known=KNOWN)


def test_rotulo_divergente_interrompe_e_rotulo_so_com_espacos_ou_nfd_passa() -> None:
    frame = _censo_frame(SILVER.censo_esgoto)
    alvo = frame["categoria"] == 72113
    frame.loc[alvo, "rotulo"] = unicodedata.normalize("NFD", "  Fossa  rudimentar ou buraco ")
    censo_tables(frame, SILVER.censo_esgoto, label="SIDRA 6805", known=KNOWN)  # passa

    frame.loc[alvo, "rotulo"] = "Fossa séptica"
    with pytest.raises(SilverDataError, match="rótulo de categoria diferente do configurado") as info:
        censo_tables(frame, SILVER.censo_esgoto, label="SIDRA 6805", known=KNOWN)
    assert "72113: arquivo 'Fossa séptica'" in str(info.value)


@pytest.mark.parametrize("desconhecidos", [["1599999"], ["1599999", "1100023"]])
def test_limpeza_silver__municipio_desconhecido__censo(desconhecidos: list[str]) -> None:
    frame = _censo_frame(SILVER.censo_agua, ("1500107", *desconhecidos))

    with pytest.raises(SilverDataError) as info:
        censo_tables(frame, SILVER.censo_agua, label="SIDRA 6803", known=KNOWN)

    assert f"{len(desconhecidos)} código(s) de município fora da API de Localidades: {sorted(desconhecidos)}" in str(info.value)


# --- Registro Civil -------------------------------------------------------------------------------------------


def _obitos_frame(ano: int, municipios: tuple[str, ...] = ("1500107", "1501402"), *, ano_linha: int | None = None,
                  rotulo_errado: bool = False) -> pd.DataFrame:
    rotulos = {f.codigo: f.descricao for f in SILVER.obitos.faixas}
    rows = []
    for i, cod in enumerate(municipios):
        valores = {codigo: (i + j) % 3 for j, codigo in enumerate(rotulos)}
        rows.append((cod, "X", ano_linha or ano, OBITO_TOTAL, "Menos de 1 ano", sum(valores.values())))
        for codigo, valor in valores.items():
            rows.append((cod, "X", ano_linha or ano, codigo, "outro" if rotulo_errado else rotulos[codigo], valor))
    return pd.DataFrame(rows, columns=list(SIDRA_COLUMNS))


def test_obitos_tables_separa_faixas_do_total_menos_de_1_ano() -> None:
    frames = [(ano, _obitos_frame(ano)) for ano in (2021, 2022, 2023)]

    tables = obitos_tables(frames, SILVER.obitos, label="SIDRA 2654", known=KNOWN)

    assert len(tables.obitos) == 2 * 3 * 3 and OBITO_TOTAL not in set(tables.obitos["codigo"])
    assert len(tables.totais) == 2 * 3
    soma = tables.obitos.groupby(["cod_municipio", "ano"])["obitos"].sum()
    total = tables.totais.set_index(["cod_municipio", "ano"])["total"]
    assert soma.sort_index().tolist() == total.sort_index().tolist()
    assert dict(zip(tables.faixas["codigo"], tables.faixas["componente"], strict=True)) == OBITO_FAIXAS
    assert tables.faixas[["idade_min_dias", "idade_max_dias"]].values.tolist() == [[0, 6], [7, 27], [28, 364]]


def test_obitos_ano_da_linha_diferente_do_arquivo() -> None:
    frames = [(2021, _obitos_frame(2021)), (2022, _obitos_frame(2022, ano_linha=2021))]

    with pytest.raises(SilverDataError, match=r"o arquivo de 2022 traz linhas dos anos \[2021\]"):
        obitos_tables(frames, SILVER.obitos, label="SIDRA 2654", known=KNOWN)


def test_obitos_rotulo_divergente_e_municipio_desconhecido() -> None:
    with pytest.raises(SilverDataError, match="rótulo de categoria diferente"):
        obitos_tables([(2021, _obitos_frame(2021, rotulo_errado=True))], SILVER.obitos, label="x", known=KNOWN)
    with pytest.raises(SilverDataError, match=r"fora da API de Localidades: \['1599999'\]"):
        obitos_tables([(2021, _obitos_frame(2021, ("1599999",)))], SILVER.obitos, label="x", known=KNOWN)


def _nascidos_frame(ano: int, codigos: tuple[str, ...]) -> pd.DataFrame:
    return pd.DataFrame([(c, "X", ano, None, None, 100 + i) for i, c in enumerate(codigos)], columns=list(SIDRA_COLUMNS))


def test_limpeza_silver__municipio_desconhecido__nascidos() -> None:
    frames = [(2021, _nascidos_frame(2021, ("1500107", "1599999", "1500000")))]

    with pytest.raises(SilverDataError, match=r"2 código\(s\) de município fora da API de Localidades: \['1500000', '1599999'\]"):
        nascidos_table(frames, label="SIDRA 2612", known=KNOWN)


def test_nascidos_table_concatena_anos_ordenado() -> None:
    frames = [(2022, _nascidos_frame(2022, ("1501402", "1500107"))), (2021, _nascidos_frame(2021, ("1500107",)))]

    table = nascidos_table(frames, label="x", known=KNOWN)

    assert table.values.tolist() == [["1500107", 2021, 100], ["1500107", 2022, 101], ["1501402", 2022, 100]]


def test_sidra_names_remove_sufixo_da_uf() -> None:
    frame = pd.DataFrame([("1500107", "Abaetetuba - PA", 2022, 1, "r", 1), ("1500107", "Abaetetuba - PA", 2022, 2, "r", 1),
                          ("1505551", "Pau D'Arco - PA", 2022, 1, "r", 1)], columns=list(SIDRA_COLUMNS))

    assert sidra_names(frame, "PA").values.tolist() == [["1500107", "Abaetetuba"], ["1505551", "Pau D'Arco"]]


# --- SINISA ---------------------------------------------------------------------------------------------------


def _sinisa(rows: list[tuple[Any, ...]]) -> pd.DataFrame:
    """Linhas no formato de `read_atendimento`: (cod, municipio, natureza, prestador, sigla, pct)."""
    return pd.DataFrame([(11 + i, *row) for i, row in enumerate(rows)], columns=list(SINISA_COLUMNS))


COSANPA = ("Sociedade de economia mista", "Companhia de Saneamento do Pará", "COSANPA")
SAAE = "Serviço Autônomo de Água e Esgoto"


def _tables(rows: list[tuple[Any, ...]], known: set[str] = KNOWN):  # type: ignore[no-untyped-def]
    return sinisa_tables(_sinisa(rows), SILVER.sinisa, label="SINISA", known=known)


def test_limpeza_silver__municipio_com_dois_prestadores() -> None:
    tables = _tables([("1500107", "Breu Branco", "Município;Sociedade de economia mista",
                       "Prefeitura Municipal de Breu Branco; Companhia de Saneamento do Pará", "PMBB; COSANPA", 10.0)])

    vinculos = tables.vinculos[tables.vinculos["cod_municipio"] == "1500107"]
    assert len(vinculos) == 2
    prestadores = tables.prestadores.set_index("nome")
    assert prestadores.loc["Prefeitura Municipal de Breu Branco", ["natureza", "sigla", "cod_municipio_sede"]].tolist() == [
        "Município", "PMBB", "1500107"]
    assert prestadores.loc["Companhia de Saneamento do Pará", ["natureza", "sigla"]].tolist() == [
        "Sociedade de economia mista", "COSANPA"]
    assert prestadores.loc["Companhia de Saneamento do Pará", "cod_municipio_sede"] is None
    assert list(tables.naturezas["descricao"]) == ["Município", "Sociedade de economia mista"]
    assert len(tables.atendimento) == 1  # o indicador continua um por município


@pytest.mark.parametrize(
    "natureza, prestador, sigla",
    [
        ("Município", "Prefeitura A; Companhia B", "PA; CB"),                    # 1 natureza × 2 nomes
        ("Município;Sociedade de economia mista", "Prefeitura A", "PA"),           # 2 naturezas × 1 nome
        ("Município;Autarquia", "Prefeitura A;SAAE;Outro", "A;B;C"),               # 2 × 3
        ("Município;Sociedade de economia mista", "Prefeitura A;Companhia B", "PA;CB;X"),  # sigla com 3 partes
    ],
)
def test_limpeza_silver__partes_desalinhadas(natureza: str, prestador: str, sigla: str) -> None:
    with pytest.raises(SilverDataError) as info:
        _tables([("1504208", "Marabá", natureza, prestador, sigla, 1.0)])

    mensagem = str(info.value)
    assert "município 1504208 (Marabá)" in mensagem and "linha 11" in mensagem
    assert "partes desalinhadas" in mensagem


@pytest.mark.parametrize(
    "natureza, prestador",
    [("Município;;Autarquia", "A;B;C"), ("Município;Autarquia", "A; "), (None, "A"), ("Município", None)],
)
def test_parte_vazia_ou_celula_vazia_interrompe(natureza: Any, prestador: Any) -> None:
    with pytest.raises(SilverDataError, match="município 1504208"):
        _tables([("1504208", "Marabá", natureza, prestador, None, 1.0)])


def test_sigla_ausente_vira_nula_e_sigla_parcial_alinha() -> None:
    """Design, decisão 6: "a sigla pode faltar; nesse caso fica NULL". Com pandas 3, uma coluna de textos com um
    `None` vira `StringDtype` com `NaN` — o mesmo que `read_atendimento` produz (ver o teste da planilha)."""
    tables = _tables([
        ("1500107", "A", "Município;Sociedade de economia mista", "Prefeitura A;Companhia de Saneamento do Pará",
         ";COSANPA", 1.0),
        ("1501402", "B", "Autarquia", "SAAE B", None, 2.0),
    ])

    siglas = dict(zip(tables.prestadores["nome"], tables.prestadores["sigla"], strict=True))
    assert siglas == {"Companhia de Saneamento do Pará": "COSANPA", "Prefeitura A": None, "SAAE B": None}


def test_limpeza_silver__prestador_regional_atende_varios_municipios() -> None:
    tables = _tables([("1500107", "A", *COSANPA, 1.0), ("1501402", "B", *COSANPA, 2.0), ("1504208", "C", *COSANPA, 3.0)])

    assert len(tables.prestadores) == 1
    assert tables.prestadores.iloc[0]["cod_municipio_sede"] is None
    assert sorted(tables.vinculos["cod_municipio"]) == sorted(KNOWN)
    assert tables.vinculos["nome"].nunique() == 1


def test_limpeza_silver__autarquias_homonimas_sao_prestadores_distintos() -> None:
    tables = _tables([("1500107", "Baião", "Autarquia", SAAE, "SAAE", 1.0),
                      ("1501402", "Cametá", "Autarquia", SAAE, "SAAE", 2.0),
                      ("1504208", "Curuçá", "Município", SAAE, "SAAE", 3.0)])

    assert len(tables.prestadores) == 3
    assert sorted(tables.prestadores["cod_municipio_sede"]) == sorted(KNOWN)
    assert set(tables.prestadores["nome"]) == {SAAE}
    pares = set(zip(tables.vinculos["cod_municipio"], tables.vinculos["cod_municipio_sede"], strict=True))
    assert pares == {(c, c) for c in KNOWN}  # cada município ligado à sua própria autarquia


def test_limpeza_silver__sede_coerente_com_a_natureza__transformacao() -> None:
    tables = _tables([("1500107", "A", "Município", "Prefeitura A", "PA", 1.0),
                      ("1501402", "B", "Autarquia", "SAAE B", "SAAE", 2.0),
                      ("1504208", "C", "Empresa privada;Sociedade de economia mista",
                       "Águas de C;Companhia de Saneamento do Pará", "AC;COSANPA", 3.0)])

    locais = set(SILVER.sinisa.naturezas_locais)
    assert locais == {"Município", "Autarquia"}
    for row in tables.prestadores.itertuples():
        assert (row.cod_municipio_sede is not None) == (row.natureza in locais), row


def test_limpeza_silver__normalizacao_do_nome() -> None:
    nfd = unicodedata.normalize("NFD", "Companhia de Saneamento do Pará")
    assert nfd != "Companhia de Saneamento do Pará"
    tables = _tables([("1500107", "A", *COSANPA, 1.0),
                      ("1501402", "B", COSANPA[0], f"  {nfd.replace(' ', '   ')} ", " COSANPA", 2.0),
                      ("1504208", "C", unicodedata.normalize("NFD", COSANPA[0]), nfd, "COSANPA ", 3.0)])

    assert len(tables.prestadores) == 1
    assert tables.prestadores.iloc[0]["nome"] == "Companhia de Saneamento do Pará"
    assert len(tables.naturezas) == 1
    assert len(tables.vinculos) == 3


def test_caixa_diferente_nao_e_unificada() -> None:
    """Normalização preserva caixa (design): grafias com caixa diferente viram prestadores distintos (alerta)."""
    tables = _tables([("1500107", "A", *COSANPA, 1.0),
                      ("1501402", "B", COSANPA[0], "COMPANHIA DE SANEAMENTO DO PARÁ", "COSANPA", 2.0)])

    assert len(tables.prestadores) == 2


@pytest.mark.parametrize("campo", ["natureza", "sigla"])
def test_regional_com_natureza_ou_sigla_conflitante_interrompe(campo: str) -> None:
    outro = ("Empresa privada", COSANPA[1], COSANPA[2]) if campo == "natureza" else (COSANPA[0], COSANPA[1], "CSP")

    with pytest.raises(SilverDataError, match="prestador com natureza ou sigla diferente entre municípios"):
        _tables([("1500107", "A", *COSANPA, 1.0), ("1501402", "B", *outro, 2.0)])


def test_prestador_repetido_no_mesmo_municipio_interrompe() -> None:
    with pytest.raises(SilverDataError, match="prestador repetido no mesmo município"):
        _tables([("1500107", "A", "Município;Município", "Prefeitura A;Prefeitura A", "PA;PA", 1.0)])


def test_limpeza_silver__municipio_desconhecido__sinisa() -> None:
    with pytest.raises(SilverDataError, match=r"SINISA: 1 código\(s\) de município fora da API de Localidades: \['1599999'\]"):
        _tables([("1500107", "A", *COSANPA, 1.0), ("1599999", "Z", *COSANPA, 2.0)])


@pytest.mark.parametrize("texto", ["Não Calc.- Dados Não Inf.", "Não Calc.- Div/0", "Não Calc.- Regra 2 Não Atend."])
def test_limpeza_silver__indicador_nao_calculado(texto: str) -> None:
    tables = _tables([("1500107", "A", *COSANPA, texto)])

    row = tables.atendimento.iloc[0]
    assert row["pct_dom_atendidos"] is None
    assert row["status_calculo"] == texto


@pytest.mark.parametrize("valor, esperado", [(85.71, 85.71), (0, 0.0), (100, 100.0), (18.09, 18.09), (0.01, 0.01)])
def test_limpeza_silver__indicador_numerico(valor: Any, esperado: float) -> None:
    tables = _tables([("1500107", "A", *COSANPA, valor)])

    row = tables.atendimento.iloc[0]
    assert row["pct_dom_atendidos"] == esperado
    assert row["status_calculo"] == "calculado"


@pytest.mark.parametrize(
    "valor, trecho",
    [
        (100.01, "fora de 0–100"),
        (-0.5, "fora de 0–100"),
        (85.715, "mais de 2 casas"),
        (None, "vazio ou não numérico"),
        (True, "vazio ou não numérico"),
        (float("nan"), "vazio ou não numérico"),
        ("85,71", "texto inesperado"),
        ("não calc.- minúsculo", "texto inesperado"),
        ("", "texto inesperado"),
    ],
)
def test_indicador_invalido_interrompe(valor: Any, trecho: str) -> None:
    with pytest.raises(SilverDataError, match=trecho):
        _tables([("1500107", "A", *COSANPA, valor)])


def test_sinisa_tables_deterministico_e_ordenado() -> None:
    rows = [("1504208", "C", *COSANPA, 3.0), ("1500107", "A", "Autarquia", SAAE, "SAAE", 1.0),
            ("1501402", "B", "Autarquia", SAAE, "SAAE", 2.0)]

    a, b = _tables(rows), _tables(list(reversed(rows)))

    for campo in ("naturezas", "prestadores", "vinculos", "atendimento"):
        pd.testing.assert_frame_equal(getattr(a, campo).reset_index(drop=True), getattr(b, campo).reset_index(drop=True))
    assert a.prestadores["nome"].tolist() == ["Companhia de Saneamento do Pará", SAAE, SAAE]
    assert a.prestadores["cod_municipio_sede"].tolist() == [None, "1500107", "1501402"]


def test_sigla_numerica_vira_texto() -> None:
    """Caso real (decisão 28): Santa Cruz do Arari tem como sigla o próprio código, que a planilha pode trazer como
    número; a sigla é gravada como texto."""
    tables = _tables([("1500107", "A", "Município", "Prefeitura A", 1506401, 1.0)])

    assert tables.prestadores["sigla"].tolist() == ["1506401"]
