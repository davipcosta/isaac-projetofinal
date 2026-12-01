"""Testes dos leitores da Silver (change `limpeza-silver`): código do município, JSON do SIDRA, API de Localidades e
planilha do SINISA (zip lido em memória).

Cenários da spec `openspec/changes/limpeza-silver/specs/modelo-silver/spec.md` cobertos aqui:
"Código numérico sem zero à esquerda ou como inteiro", "Linhas técnicas abaixo do cabeçalho do SINISA",
"Município fora do PA no SINISA", "Traço vira zero" (leitor), "Símbolo inesperado".
Tudo offline, com arquivos sintéticos gravados em `tmp_path`.
"""

from __future__ import annotations

import io
import json
import unicodedata
import zipfile
from pathlib import Path
from typing import Any

import openpyxl
import pytest

from src.config import load_config
from src.silver.codes import CodeError, normalize_cod_municipio, normalize_text
from src.silver.readers.localidades import LocalidadesFormatError, read_municipios
from src.silver.readers.sidra import SidraFormatError, read_sidra
from src.silver.readers.sinisa import SinisaFormatError, read_atendimento, read_member
from tests.conftest import PROJECT_ROOT, SINISA_MEMBER

CFG = load_config(PROJECT_ROOT / "config.yaml")
SILVER = CFG.silver
LABEL = "SIDRA 6805 (censo2022_esgoto/teste.json)"


# --- Código do município --------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "valor",
    [1500107, 1500107.0, "1500107", " 1500107 ", "1500107.0", " 1500107.00 "],
    ids=["int", "float", "texto", "texto_com_espacos", "texto_float", "texto_float_00"],
)
def test_limpeza_silver__codigo_numerico_sem_zero_a_esquerda_ou_como_inteiro(valor: Any) -> None:
    assert normalize_cod_municipio(valor) == "1500107"


@pytest.mark.parametrize(
    "valor",
    [
        150010,          # 6 dígitos: não é completado com zero (decisão 20)
        "150010",
        15001070,        # 8 dígitos
        "01500107",
        1500107.5,       # float não integral
        float("nan"),
        float("inf"),
        -1500107,
        True,            # bool é int em Python, mas não é código
        None,
        "",
        "15OO107",       # letra O no lugar de zero
        "1500107,0",     # vírgula decimal
        "1.500107e6",
        "cod_IBGE",
    ],
)
def test_codigo_invalido_e_rejeitado_sem_correcao(valor: Any) -> None:
    with pytest.raises(CodeError):
        normalize_cod_municipio(valor)


def test_normalize_text_nfc_espacos_e_caixa_preservada() -> None:
    nfd = unicodedata.normalize("NFD", "  Companhia   de Saneamento\tdo  Pará ")

    resultado = normalize_text(nfd)

    assert resultado == "Companhia de Saneamento do Pará"
    assert unicodedata.is_normalized("NFC", resultado)
    assert normalize_text("SAAE de Água") != normalize_text("saae de agua")  # caixa e acentos preservados


# --- Leitor do SIDRA ------------------------------------------------------------------------------------------


_HEADER = {"NC": "Nível Territorial (Código)", "D1C": "Município (Código)", "D1N": "Município",
           "D3C": "Ano (Código)", "D4C": "Tipo de esgotamento sanitário (Código)",
           "D4N": "Tipo de esgotamento sanitário", "V": "Valor"}


def _linha(cod: str, cat: int, valor: Any, *, ano: str = "2022", nome: str = "Abaetetuba - PA",
           rotulo: str = "Fossa rudimentar ou buraco") -> dict[str, Any]:
    return {"NC": "6", "D1C": cod, "D1N": nome, "D3C": ano, "D4C": str(cat), "D4N": rotulo, "V": valor}


def _sidra(tmp_path: Path, rows: list[dict[str, Any]], *, header: dict[str, str] | None = None,
           bom: bool = False, crlf: bool = False, name: str = "teste.json") -> Path:
    text = json.dumps([header if header is not None else _HEADER, *rows], ensure_ascii=False)
    if crlf:
        text = text.replace("}, {", "},\r\n{")
    data = text.encode("utf-8")
    path = tmp_path / name
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + data)
    return path


def _read(path: Path, **kwargs: Any):  # type: ignore[no-untyped-def]
    return read_sidra(path, label=LABEL, campos=SILVER.sidra_campos, simbolos=SILVER.sidra_simbolos,
                      campo_categoria="D4C", campo_rotulo="D4N", **kwargs)


def test_limpeza_silver__traco_vira_zero__leitor(tmp_path: Path) -> None:
    path = _sidra(tmp_path, [_linha("1500107", 72113, "-"), _linha("1500107", 92858, "37"),
                             _linha("1501402", 72113, " - "), _linha("1501402", 92858, " 12 ")])

    frame = _read(path)

    valores = {(r.cod_municipio, r.categoria): r.valor for r in frame.itertuples()}
    assert valores == {("1500107", 72113): 0, ("1500107", 92858): 37, ("1501402", 72113): 0, ("1501402", 92858): 12}
    assert frame["valor"].dtype.kind == "i"
    assert frame["ano"].tolist() == [2022] * 4
    assert frame["cod_municipio"].map(type).eq(str).all()  # código como texto, não número


def test_leitor_sidra_descarta_a_linha_0_de_cabecalho(tmp_path: Path) -> None:
    """O cabeçalho (linha 0) tem 'Valor' em V; se fosse lido como dado, viraria símbolo inesperado ou linha extra."""
    frame = _read(_sidra(tmp_path, [_linha("1500107", 72113, "5")]))

    assert len(frame) == 1


@pytest.mark.parametrize("simbolo", ["X", "...", "..", "1.234", "1,5", "-5", "", "x", None, 12])
def test_limpeza_silver__simbolo_inesperado(tmp_path: Path, simbolo: Any) -> None:
    """Qualquer valor que não seja inteiro em texto nem `-` interrompe a leitura, identificando tabela, município,
    categoria, ano e o símbolo (inclusive número JSON e nulo: o SIDRA manda tudo como texto)."""
    path = _sidra(tmp_path, [_linha("1500107", 72113, "10"), _linha("1506807", 72114, simbolo)])

    with pytest.raises(SidraFormatError) as info:
        _read(path)

    mensagem = str(info.value)
    assert LABEL in mensagem
    assert "município 1506807" in mensagem and "categoria 72114" in mensagem and "ano 2022" in mensagem
    assert repr(simbolo) in mensagem
    assert "1500107" not in mensagem  # a célula válida não é listada


def test_simbolos_inesperados_sao_todos_listados_e_truncados_em_20(tmp_path: Path) -> None:
    rows = [_linha(f"15{n:05d}", 72113, "X") for n in range(25)]

    with pytest.raises(SidraFormatError, match=r"25 valor\(es\) não numérico\(s\).*\(e mais 5\)"):
        _read(_sidra(tmp_path, rows))


def test_fixture_real_com_bom_acentos_crlf_e_simbolos_falha_nomeando_os_simbolos() -> None:
    """Fixture da Bronze (`tests/fixtures/bronze/sidra_bom_acentos_crlf.json`): BOM, CRLF, acentos e os símbolos
    `-`, `..` e `X`. Sem categoria nem ano no arquivo, o leitor falha no cabeçalho — e não por causa do BOM."""
    path = PROJECT_ROOT / "tests" / "fixtures" / "bronze" / "sidra_bom_acentos_crlf.json"

    with pytest.raises(SidraFormatError, match=r"cabeçalho \(linha 0\) sem os campos \['D3C'"):
        _read(path)


def test_leitor_sidra_aceita_bom_crlf_e_acentos(tmp_path: Path) -> None:
    rows = [_linha("1501402", 72113, "-", nome="Belém - PA"), _linha("1506807", 72113, "7", nome="Santarém - PA")]

    frame = _read(_sidra(tmp_path, rows, bom=True, crlf=True))

    assert frame["nome_bruto"].tolist() == ["Belém - PA", "Santarém - PA"]
    assert frame["valor"].tolist() == [0, 7]


@pytest.mark.parametrize(
    "conteudo, trecho",
    [
        (b"<html>erro</html>", "não é um JSON legível"),
        ("[{\"V\": \"Valor\"}]".encode(), "esperado lista JSON"),         # só cabeçalho
        (b"{}", "esperado lista JSON"),
        (b"[]", "esperado lista JSON"),
        ('[{"V": "Valor"}, "texto"]'.encode(), "esperado lista JSON"),
        (json.dumps([_HEADER, _linha("1500107", 1, "1")]).encode("latin-1"), None),  # ASCII puro: válido
        ('[{"V": "Município"}, {"V": "1"}]'.encode("latin-1"), "não é um JSON legível"),  # Latin-1 com acento
    ],
)
def test_leitor_sidra_rejeita_arquivo_malformado(tmp_path: Path, conteudo: bytes, trecho: str | None) -> None:
    path = tmp_path / "x.json"
    path.write_bytes(conteudo)
    if trecho is None:
        assert len(_read(path)) == 1
        return
    with pytest.raises(SidraFormatError, match=trecho):
        _read(path)


def test_leitor_sidra_cabecalho_sem_campo_usado(tmp_path: Path) -> None:
    header = {k: v for k, v in _HEADER.items() if k != "D4C"}

    with pytest.raises(SidraFormatError, match=r"sem os campos \['D4C'\]"):
        _read(_sidra(tmp_path, [_linha("1500107", 72113, "1")], header=header))


def test_leitor_sidra_linha_sem_campo_nomeia_a_linha(tmp_path: Path) -> None:
    row = _linha("1500107", 72113, "1")
    del row["D3C"]

    with pytest.raises(SidraFormatError, match=r"linha 2: falta o campo 'D3C'"):
        _read(_sidra(tmp_path, [_linha("1500107", 72110, "1"), row]))


@pytest.mark.parametrize("cod", ["150010", "15001070", "abc", ""])
def test_leitor_sidra_codigo_de_municipio_invalido_nomeia_a_linha(tmp_path: Path, cod: str) -> None:
    with pytest.raises(SidraFormatError, match=r"linha 1: código de município"):
        _read(_sidra(tmp_path, [_linha(cod, 72113, "1")]))


@pytest.mark.parametrize("campo, valor", [("D3C", "2022a"), ("D3C", ""), ("D4C", "72.113")])
def test_leitor_sidra_ano_ou_categoria_nao_numericos(tmp_path: Path, campo: str, valor: str) -> None:
    row = _linha("1500107", 72113, "1")
    row[campo] = valor

    with pytest.raises(SidraFormatError, match=rf"campo '{campo}' não é um código numérico"):
        _read(_sidra(tmp_path, [row]))


def test_leitor_sidra_linha_repetida(tmp_path: Path) -> None:
    rows = [_linha("1500107", 72113, "1"), _linha("1500107", 72113, "2")]

    with pytest.raises(SidraFormatError, match="linhas repetidas"):
        _read(_sidra(tmp_path, rows))


def test_leitor_sidra_sem_categoria_nascidos(tmp_path: Path) -> None:
    header = {k: v for k, v in _HEADER.items() if k not in ("D4C", "D4N")}
    rows = [{"NC": "6", "D1C": "1500107", "D1N": "Abaetetuba - PA", "D3C": "2021", "V": "2954"},
            {"NC": "6", "D1C": "1500131", "D1N": "Abel Figueiredo - PA", "D3C": "2021", "V": "-"}]

    frame = read_sidra(_sidra(tmp_path, rows, header=header), label=LABEL, campos=SILVER.sidra_campos,
                       simbolos=SILVER.sidra_simbolos)

    assert frame[["cod_municipio", "valor"]].values.tolist() == [["1500107", 2954], ["1500131", 0]]
    assert frame["categoria"].isna().all()


def test_leitor_sidra_codigo_7_digitos_como_numero_json(tmp_path: Path) -> None:
    """Código de município como número JSON (não texto) também vira o texto de 7 dígitos."""
    frame = _read(_sidra(tmp_path, [_linha(1500107, 72113, "3")]))  # type: ignore[arg-type]

    assert frame["cod_municipio"].tolist() == ["1500107"]


# --- Leitor da API de Localidades -----------------------------------------------------------------------------


def _localidades(tmp_path: Path, items: Any, *, bom: bool = False) -> Path:
    path = tmp_path / "ibge_municipios.json"
    path.write_bytes((b"\xef\xbb\xbf" if bom else b"") + json.dumps(items, ensure_ascii=False).encode("utf-8"))
    return path


def test_localidades_codigo_como_inteiro_texto_ou_float(tmp_path: Path) -> None:
    items = [{"id": 1504208, "nome": "Marabá"}, {"id": "1500107", "nome": "Abaetetuba"},
             {"id": 1501402.0, "nome": unicodedata.normalize("NFD", " Belém  ")}]

    frame = read_municipios(_localidades(tmp_path, items, bom=True), label="loc", uf_codigo="15")

    assert frame.values.tolist() == [["1500107", "Abaetetuba"], ["1501402", "Belém"], ["1504208", "Marabá"]]
    assert unicodedata.is_normalized("NFC", frame.loc[1, "nome_municipio"])


@pytest.mark.parametrize(
    "items, trecho",
    [
        ([{"id": 1600105, "nome": "Amapá"}, {"id": 1500107, "nome": "Abaetetuba"}], r"fora da UF 15: \['1600105'\]"),
        ([{"id": 1500107, "nome": "A"}, {"id": "1500107", "nome": "B"}], r"repetidos: \['1500107'\]"),
        ([{"id": 150010, "nome": "A"}], "item 0: código de município deve ter 7 dígitos"),
        ([{"id": 1500107}], "item 0: esperado objeto com 'id' e 'nome'"),
        ([{"nome": "A"}], "item 0"),
        ([{"id": 1500107, "nome": "   "}], "item 0: nome vazio"),
        ([{"id": 1500107, "nome": 3}], "item 0"),
        (["1500107"], "item 0"),
        ([], "lista JSON não vazia"),
        ({"id": 1500107, "nome": "A"}, "lista JSON não vazia"),
    ],
)
def test_localidades_invalidas(tmp_path: Path, items: Any, trecho: str) -> None:
    with pytest.raises(LocalidadesFormatError, match=trecho):
        read_municipios(_localidades(tmp_path, items), label="loc", uf_codigo="15")


def test_localidades_arquivo_ilegivel(tmp_path: Path) -> None:
    path = tmp_path / "x.json"
    path.write_bytes(b"\xff\xfe nao json")

    with pytest.raises(LocalidadesFormatError, match="não é um JSON legível"):
        read_municipios(path, label="loc", uf_codigo="15")


# --- Leitor do SINISA -----------------------------------------------------------------------------------------


COLS = SILVER.sinisa.colunas
CABECALHO = [COLS.cod_municipio, "Macrorregião", COLS.municipio, COLS.uf, COLS.natureza, COLS.prestador, COLS.sigla,
             COLS.pct_dom_atendidos]


def _xlsx(rows: list[list[Any]], *, tecnicas: list[list[Any]] | None = None, aba: str | None = None,
          cabecalho: list[Any] | None = None) -> bytes:
    """Planilha no layout da aba de atendimento: título até a linha do cabeçalho, cabeçalho, linhas técnicas, dados."""
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = aba or SILVER.sinisa.aba
    for line in range(1, SILVER.sinisa.linha_cabecalho):
        sheet.cell(row=line, column=1, value=f"Título {line}")
    sheet.append(cabecalho or CABECALHO)
    if tecnicas is None:
        tecnicas = [[None] * 7 + ["Percentual"],
                    ["cod_IBGE", "Macro", "Município", "UF", "CAD0002", "CAD0005", "CAD0006", "IAG0004"]]
    for row in tecnicas:
        if any(cell is not None for cell in row):
            sheet.append(row)
        else:
            sheet.append([])  # linha realmente vazia: openpyxl avança a linha sem gravar células
    for row in rows:
        sheet.append(row)
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def _linha_sinisa(cod: Any, nome: str, uf: str = "PA", natureza: str = "Sociedade de economia mista",
                  prestador: str = "Companhia de Saneamento do Pará", sigla: Any = "COSANPA",
                  pct: Any = 50.0) -> list[Any]:
    return [cod, "Norte", nome, uf, natureza, prestador, sigla, pct]


def _atendimento(content: bytes):  # type: ignore[no-untyped-def]
    return read_atendimento(content, SILVER.sinisa, uf_sigla=SILVER.uf_sigla, label="sinisa")


def test_limpeza_silver__linhas_tecnicas_abaixo_do_cabecalho_do_sinisa() -> None:
    """Linha vazia + linha de unidades + linha `cod_IBGE` logo abaixo do cabeçalho: nada disso entra e nenhuma
    vira erro de conversão do código."""
    tecnicas = [[None] * 8, [None] * 7 + ["Percentual"],
                ["cod_IBGE", "Macro", "Município", "UF", "CAD0002", "CAD0005", "CAD0006", "IAG0004"]]
    content = _xlsx([_linha_sinisa(1500107, "Abaetetuba")], tecnicas=tecnicas)

    frame = _atendimento(content)

    assert frame["cod_municipio"].tolist() == ["1500107"]
    assert frame["linha"].tolist() == [SILVER.sinisa.linha_cabecalho + 4]  # cabeçalho, vazia, unidades, rótulos
    assert "cod_IBGE" not in frame.to_string()


def test_linhas_tecnicas_variante_real_unidades_e_rotulos() -> None:
    """Layout real verificado (decisão 19): linha de unidades com "Percentual" (não vazia) e linha de rótulos."""
    frame = _atendimento(_xlsx([_linha_sinisa(1500107, "Abaetetuba"), _linha_sinisa(1501402, "Belém")]))

    assert frame["cod_municipio"].tolist() == ["1500107", "1501402"]
    # `linha` = número da linha na planilha: cabeçalho (8) + unidades (9) + rótulos (10) → dados a partir da 11
    assert frame["linha"].tolist() == [SILVER.sinisa.linha_cabecalho + 3, SILVER.sinisa.linha_cabecalho + 4]


def test_linha_tecnica_com_uf_pa_quebraria_a_conversao() -> None:
    """Prova de que o filtro de UF é o que protege a conversão: um `cod_IBGE` numa linha com UF = PA é erro."""
    tecnicas = [["cod_IBGE", "Macro", "Município", "PA", "CAD0002", "CAD0005", "CAD0006", "IAG0004"]]

    with pytest.raises(SinisaFormatError, match=r"linha 9: código de município inválido: 'cod_IBGE'"):
        _atendimento(_xlsx([_linha_sinisa(1500107, "Abaetetuba")], tecnicas=tecnicas))


def test_limpeza_silver__municipio_fora_do_pa_no_sinisa() -> None:
    rows = [
        _linha_sinisa(1100023, "Ariquemes", uf="RO"),
        _linha_sinisa(1302603, "Manaus", uf="AM"),
        _linha_sinisa(1500107, "Abaetetuba"),
        _linha_sinisa(1600303, "Macapá", uf="AP"),
        _linha_sinisa(1504208, "Marabá", uf=" PA "),  # espaços em volta: ainda é PA
        _linha_sinisa(5300108, "Brasília", uf="DF"),
    ]

    frame = _atendimento(_xlsx(rows))

    assert frame["cod_municipio"].tolist() == ["1500107", "1504208"]
    assert set(frame["municipio"]) == {"Abaetetuba", "Marabá"}


def test_municipio_fora_do_pa_com_codigo_invalido_nao_quebra_a_leitura() -> None:
    """Linhas de outra UF são descartadas antes da conversão (mesmo com código ilegível)."""
    rows = [_linha_sinisa("n/d", "Fulano", uf="RO"), _linha_sinisa(1500107, "Abaetetuba")]

    assert _atendimento(_xlsx(rows))["cod_municipio"].tolist() == ["1500107"]


@pytest.mark.parametrize("cod", [1500107, 1500107.0, "1500107", " 1500107 ", "1500107.0"])
def test_limpeza_silver__codigo_numerico_sem_zero_a_esquerda_ou_como_inteiro__sinisa(cod: Any) -> None:
    frame = _atendimento(_xlsx([_linha_sinisa(cod, "Abaetetuba")]))

    assert frame["cod_municipio"].tolist() == ["1500107"]


@pytest.mark.parametrize("cod", [150010, 1500107.5, None, "cod_IBGE"])
def test_codigo_invalido_numa_linha_do_pa_nomeia_a_linha(cod: Any) -> None:
    with pytest.raises(SinisaFormatError, match=r"sinisa, linha 11: código de município"):
        _atendimento(_xlsx([_linha_sinisa(cod, "Abaetetuba")]))


def test_sinisa_textos_normalizados_e_sigla_vazia_vira_none() -> None:
    nome = unicodedata.normalize("NFD", "  Companhia  de Saneamento do Pará ")
    rows = [_linha_sinisa(1500107, "Abaetetuba", prestador=nome, sigla="   "), _linha_sinisa(1501402, "Belém", sigla=None)]

    frame = _atendimento(_xlsx(rows))

    assert frame["prestador"].tolist() == ["Companhia de Saneamento do Pará"] * 2
    assert frame["sigla"].tolist() == [None, None]


def test_sinisa_sigla_vazia_num_municipio_e_preenchida_noutro_vira_nula_na_transformacao() -> None:
    """Planilha → leitor → transformação: um município sem sigla ao lado de outro com sigla (design, decisão 6:
    "a sigla pode faltar; nesse caso fica NULL"). Reprova se a célula vazia chegar à transformação como `NaN`."""
    from src.silver.transform import sinisa_tables

    rows = [_linha_sinisa(1500107, "Abaetetuba"),
            _linha_sinisa(1501402, "Belém", natureza="Autarquia", prestador="SAAE de Belém", sigla=None)]

    tables = sinisa_tables(_atendimento(_xlsx(rows)), SILVER.sinisa, label="sinisa", known={"1500107", "1501402"})

    siglas = dict(zip(tables.prestadores["nome"], tables.prestadores["sigla"], strict=True))
    assert siglas == {"Companhia de Saneamento do Pará": "COSANPA", "SAAE de Belém": None}


def test_sinisa_natureza_vazia_num_municipio_falha_com_erro_que_nomeia_o_municipio() -> None:
    """Célula de natureza vazia numa linha do PA (com as demais preenchidas) deve virar `SilverDataError` que
    nomeia o município, não uma exceção genérica do Python."""
    from src.silver.transform import SilverDataError, sinisa_tables

    rows = [_linha_sinisa(1500107, "Abaetetuba"), _linha_sinisa(1501402, "Belém", natureza=None)]

    with pytest.raises(SilverDataError, match="município 1501402"):
        sinisa_tables(_atendimento(_xlsx(rows)), SILVER.sinisa, label="sinisa", known={"1500107", "1501402"})


def test_sinisa_pct_bruto_preserva_numero_e_texto() -> None:
    rows = [_linha_sinisa(1500107, "A", pct=85.71), _linha_sinisa(1501402, "B", pct="  Não Calc.- Div/0 "),
            _linha_sinisa(1504208, "C", pct=100)]

    frame = _atendimento(_xlsx(rows))

    assert frame["pct_bruto"].tolist() == [85.71, "Não Calc.- Div/0", 100]


def test_sinisa_municipio_repetido() -> None:
    rows = [_linha_sinisa(1500107, "A"), _linha_sinisa(1500107.0, "A")]

    with pytest.raises(SinisaFormatError, match=r"municípios repetidos na UF PA: \['1500107'\]"):
        _atendimento(_xlsx(rows))


def test_sinisa_coluna_ausente_no_cabecalho() -> None:
    cabecalho = [c if c != COLS.natureza else "Natureza" for c in CABECALHO]

    with pytest.raises(SinisaFormatError, match="colunas ausentes no cabeçalho .*Natureza Jurídica"):
        _atendimento(_xlsx([_linha_sinisa(1500107, "A")], cabecalho=cabecalho))


def test_sinisa_cabecalho_com_nome_em_nfd_e_espacos_e_reconhecido() -> None:
    cabecalho = [unicodedata.normalize("NFD", f" {c} ") for c in CABECALHO]

    assert len(_atendimento(_xlsx([_linha_sinisa(1500107, "A")], cabecalho=cabecalho))) == 1


def test_sinisa_aba_ausente() -> None:
    with pytest.raises(SinisaFormatError, match="aba 'Atendimento' não encontrada"):
        _atendimento(_xlsx([_linha_sinisa(1500107, "A")], aba="Outra"))


def test_sinisa_planilha_ilegivel() -> None:
    with pytest.raises(SinisaFormatError, match="planilha ilegível"):
        _atendimento(b"PK\x03\x04 isto nao e um xlsx")


def _zip(tmp_path: Path, members: dict[str, bytes]) -> Path:
    path = tmp_path / "sinisa.zip"
    with zipfile.ZipFile(path, "w") as archive:
        for name, data in members.items():
            archive.writestr(name, data)
    return path


def test_read_member_le_em_memoria_sem_extrair(tmp_path: Path) -> None:
    path = _zip(tmp_path, {"outro.txt": b"x", SINISA_MEMBER: b"conteudo"})
    antes = sorted(p.name for p in tmp_path.iterdir())

    assert read_member(path, SINISA_MEMBER, label="z") == b"conteudo"
    assert sorted(p.name for p in tmp_path.iterdir()) == antes  # nada extraído


def test_read_member_nome_nfd_no_zip_confere_em_nfc(tmp_path: Path) -> None:
    path = _zip(tmp_path, {unicodedata.normalize("NFD", SINISA_MEMBER): b"nfd"})

    assert read_member(path, SINISA_MEMBER, label="z") == b"nfd"


def test_read_member_ausente_ou_zip_invalido(tmp_path: Path) -> None:
    path = _zip(tmp_path, {"SINISA_Resultados_Ref2023/Agua - Base Municipal/x.xlsx": b"x"})
    with pytest.raises(SinisaFormatError, match="não contém o membro"):
        read_member(path, SINISA_MEMBER, label="z")

    ruim = tmp_path / "ruim.zip"
    ruim.write_bytes(b"<html>")
    with pytest.raises(SinisaFormatError, match="zip ilegível"):
        read_member(ruim, SINISA_MEMBER, label="z")


def test_read_member_teto_de_tamanho_descompactado(tmp_path: Path) -> None:
    """`silver.sinisa.max_bytes_membro`: o tamanho declarado é conferido antes de descompactar (zip bomb)."""
    conteudo = b"x" * 1000
    path = tmp_path / "bomba.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(SINISA_MEMBER, conteudo)

    assert read_member(path, SINISA_MEMBER, label="z", max_bytes=1000) == conteudo
    assert read_member(path, SINISA_MEMBER, label="z", max_bytes=None) == conteudo
    with pytest.raises(SinisaFormatError, match=r"1000 bytes descompactados, acima do teto .*= 999"):
        read_member(path, SINISA_MEMBER, label="z", max_bytes=999)


def test_read_member_tamanho_declarado_mentiroso_nao_passa(tmp_path: Path) -> None:
    """Cabeçalho do zip declarando menos bytes que o real: a leitura não devolve conteúdo truncado como válido."""
    conteudo = b"y" * 5000
    path = tmp_path / "mentiroso.zip"
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        archive.writestr(SINISA_MEMBER, conteudo)
    data = bytearray(path.read_bytes())
    declarado = (5000).to_bytes(4, "little")
    falso = (100).to_bytes(4, "little")
    assert data.count(declarado) == 2  # cabeçalho local e diretório central
    path.write_bytes(bytes(data).replace(declarado, falso))

    with pytest.raises(SinisaFormatError):
        read_member(path, SINISA_MEMBER, label="z", max_bytes=1000)


def test_config_do_repositorio_limita_o_membro_do_sinisa() -> None:
    assert 3_200_000 < SILVER.sinisa.max_bytes_membro <= 100 * 1024 * 1024
