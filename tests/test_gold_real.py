"""Gold sobre a Bronze **real** (`data/bronze/`, só leitura) — integração (`make test-all`).

Silver e Gold rodam com um `config.yaml` temporário: regras e fontes do repositório, Bronze apontando para
`data/bronze/` (caminho absoluto) e banco, relatórios e logs em `tmp_path` — o `data/` do projeto nunca é escrito.

**Oráculo independente**: os JSON do SIDRA são relidos com `json` puro e a planilha do SINISA com `openpyxl` direto do
zip (`zipfile`), com os códigos do SIDRA como constantes deste arquivo; nada passa por `src/silver` ou `src/gold`.
Os quartis do oráculo são calculados das frações exatas (`fractions.Fraction`).

Cenários da spec: "Conservação de totais", "Contagem por grupo", "Quartis balanceados e determinísticos",
"Reconstrução idempotente", "Uma linha por município", "Relatório da Gold" e "Execução sem erro" (cópia do notebook).
Também confere os números de `lauda/08_resultados_gold.md` e das decisões 34–45 de `lauda/09` contra o banco.
"""

from __future__ import annotations

import hashlib
import io
import json
import shutil
import statistics
import subprocess
import unicodedata
import zipfile
from collections import defaultdict
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import nbformat
import openpyxl
import pytest
import yaml

import src.gold
import src.silver
from src.config import Config, load_config
from src.utils import notebooks
from src.utils.db import Connection, fetch_all, fetch_dicts
from src.utils.run_options import RunOptions
from tests.conftest import PROJECT_ROOT
from tests.db_support import abrir, banco_compartilhado, estado_do_banco, usando_banco

pytestmark = pytest.mark.integration

BRONZE = PROJECT_ROOT / "data" / "bronze"
LAUDA_08 = PROJECT_ROOT / "lauda" / "08_resultados_gold.md"
LAUDA_09 = PROJECT_ROOT / "lauda" / "09_registro_decisoes.md"
FATO = "gold.fato_saneamento_mortalidade"

# --- Oráculo: códigos do SIDRA (CLAUDE.md) ------------------------------------------------------------------------
NEONATAL_PRECOCE, POS_NEONATAL = "5923", "5935"
AGUA_TOTAL, AGUA_REDE_GERAL = "72129", "72144"
ESGOTO_TOTAL = "46292"
ESGOTO_PRECARIO = {"72113", "92858", "72114", "72115", "92861"}
ANOS = (2021, 2022, 2023)
SINISA_MEMBRO = "SINISA_Resultados_Ref2023/Água - Base Municipal/SINISA_AGUA_Indicadores_Base Municipal_2023.xlsx"
GRUPO_DA_NATUREZA = {"Sociedade de economia mista": 1, "Município": 2, "Autarquia": 2, "Empresa privada": 3}
MAIS_DE_UM, SEM_INFO = 4, 5


def _valor(v: str) -> int:
    if v == "-":
        return 0
    assert v.isdigit(), f"valor inesperado na Bronze: {v!r}"
    return int(v)


def _linhas(relativo: str) -> list[dict[str, str]]:
    return json.loads((BRONZE / relativo).read_bytes().decode("utf-8-sig"))[1:]


def _half_up(x: Fraction) -> Decimal:
    return (Decimal(x.numerator) / Decimal(x.denominator)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _ntile(valores: dict[str, Fraction], k: int = 4) -> dict[str, int]:
    ordem = sorted(valores, key=lambda c: (valores[c], c))
    n = len(ordem)
    return {c: next(q for q in range(1, k + 1) if i < sum(n // k + (1 if j < n % k else 0) for j in range(q)))
            for i, c in enumerate(ordem)}


@pytest.fixture(scope="module")
def oraculo() -> dict[str, Any]:
    """Valores por município recalculados direto da Bronze."""
    if not (BRONZE / "manifest.json").is_file():
        pytest.skip("Bronze real não coletada (rode `make run`)")
    municipios = {str(m["id"]): m["nome"] for m in json.loads(
        (BRONZE / "ibge_municipios" / "ibge_municipios.json").read_bytes().decode("utf-8-sig"))}
    nv: dict[str, int] = defaultdict(int)
    pos: dict[str, int] = defaultdict(int)
    precoce: dict[str, int] = defaultdict(int)
    for ano in ANOS:
        for linha in _linhas(f"rc_nascidos/rc_nascidos_{ano}.json"):
            assert linha["D3C"] == str(ano)
            nv[linha["D1C"]] += _valor(linha["V"])
        for linha in _linhas(f"rc_obitos/rc_obitos_{ano}.json"):
            idade = linha["D7C"]
            if idade == POS_NEONATAL:
                pos[linha["D1C"]] += _valor(linha["V"])
            elif idade == NEONATAL_PRECOCE:
                precoce[linha["D1C"]] += _valor(linha["V"])
    agua = {k: {} for k in municipios}  # type: dict[str, dict[str, int]]
    for linha in _linhas("censo2022_agua/censo2022_agua.json"):
        agua[linha["D1C"]][linha["D4C"]] = _valor(linha["V"])
    esgoto = {k: {} for k in municipios}  # type: dict[str, dict[str, int]]
    for linha in _linhas("censo2022_esgoto/censo2022_esgoto.json"):
        esgoto[linha["D1C"]][linha["D4C"]] = _valor(linha["V"])
    pct_agua = {c: 100 - Fraction(100 * agua[c][AGUA_REDE_GERAL], agua[c][AGUA_TOTAL]) for c in municipios}
    pct_esgoto = {c: Fraction(100 * sum(esgoto[c][k] for k in ESGOTO_PRECARIO), esgoto[c][ESGOTO_TOTAL])
                  for c in municipios}
    return {"municipios": municipios, "nv": dict(nv), "pos": dict(pos), "precoce": dict(precoce),
            "pct_agua": pct_agua, "pct_esgoto": pct_esgoto, "total_dom": {c: agua[c][AGUA_TOTAL] for c in municipios},
            "grupos": _grupos_oraculo(set(municipios))}


def _grupos_oraculo(municipios: set[str]) -> dict[str, Any]:
    with zipfile.ZipFile(BRONZE / "sinisa2023" / "SINISA_Resultados_Ref2023.zip") as arquivo:
        nome = next(n for n in arquivo.namelist()
                    if unicodedata.normalize("NFC", n) == unicodedata.normalize("NFC", SINISA_MEMBRO))
        dados = arquivo.read(nome)
    livro = openpyxl.load_workbook(io.BytesIO(dados), read_only=True, data_only=True)
    linhas = livro["Atendimento"].iter_rows(min_row=8, values_only=True)
    cabecalho = next(linhas)
    col = {h: i for i, h in enumerate(cabecalho) if h}
    prestadores: dict[str, list[tuple[str, str, str | None]]] = defaultdict(list)
    for linha in linhas:
        if linha[col["UF"]] != "PA":
            continue
        codigo = str(int(linha[col["Codigo do IBGE"]]))
        nomes = [p.strip() for p in str(linha[col["Nome do Prestador"]]).split(";")]
        naturezas = [p.strip() for p in str(linha[col["Natureza Jurídica"]]).split(";")]
        siglas = [p.strip() for p in str(linha[col["Sigla"]] or "").split(";")]
        assert len(nomes) == len(naturezas)
        for i, nome in enumerate(nomes):
            prestadores[codigo].append((nome, naturezas[i], siglas[i] if i < len(siglas) else None))
    livro.close()
    assert set(prestadores) <= municipios
    grupo = {}
    for codigo in municipios:
        lista = prestadores.get(codigo, [])
        grupo[codigo] = (SEM_INFO if not lista else MAIS_DE_UM if len({p[0] for p in lista}) > 1
                         else GRUPO_DA_NATUREZA[lista[0][1]])
    mistas = {(n, s) for lista in prestadores.values() for n, nat, s in lista if nat == "Sociedade de economia mista"}
    return {"por_municipio": grupo, "mistas": mistas}


def _soma_total_esgoto() -> dict[str, int]:
    return {linha["D1C"]: _valor(linha["V"]) for linha in _linhas("censo2022_esgoto/censo2022_esgoto.json")
            if linha["D4C"] == ESGOTO_TOTAL}


def _sha256_bronze() -> dict[str, str]:
    return {str(p.relative_to(BRONZE)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(BRONZE.rglob("*")) if p.is_file()}


def _config_temporario(destino: Path) -> Path:
    data = yaml.safe_load((PROJECT_ROOT / "config.yaml").read_text(encoding="utf-8"))
    data["paths"]["bronze"] = str(BRONZE)
    data["database"]["dbname"] = banco_compartilhado().dbname  # banco da fixture de módulo (sobrevive aos testes)
    path = destino / "config.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def _dump(config: Config) -> dict[str, list[tuple[Any, ...]]]:
    con = abrir(config.database, read_only=True)
    try:
        return {t: fetch_all(con, f"SELECT * FROM gold.{t} AS t ORDER BY t")
                for t in ("dim_municipio", "dim_tipo_prestador_agua", "fato_saneamento_mortalidade")}
    finally:
        con.close()


@pytest.fixture(scope="module")
def real(tmp_path_factory: pytest.TempPathFactory) -> dict[str, Any]:
    """Silver + Gold da Bronze real em diretório temporário; a Gold roda duas vezes (idempotência)."""
    if not (BRONZE / "manifest.json").is_file():
        pytest.skip("Bronze real não coletada (rode `make run`)")
    sha_antes = _sha256_bronze()
    destino = tmp_path_factory.mktemp("gold_real")
    caminho = _config_temporario(destino)
    with usando_banco(yaml.safe_load(caminho.read_text(encoding="utf-8"))["database"]["dbname"]):
        config = load_config(caminho)
    src.silver.run(config, RunOptions())
    src.gold.run(config, RunOptions())
    primeira, relatorio1 = _dump(config), json.loads(config.gold_report_file.read_text(encoding="utf-8"))
    src.gold.run(config, RunOptions())
    return {"config": config, "destino": destino, "sha_antes": sha_antes, "primeira": primeira,
            "relatorio1": relatorio1}


@pytest.fixture
def con(real: dict[str, Any]):  # type: ignore[no-untyped-def]
    connection = abrir(real["config"].database, read_only=True)
    yield connection
    connection.close()


@pytest.fixture
def linhas(con: Connection) -> dict[str, dict[str, Any]]:
    return {r["cod_municipio"]: r for r in fetch_dicts(con, f"""
        SELECT f.*, m.nome_municipio FROM {FATO} f JOIN gold.dim_municipio m USING (cod_municipio)
    """)}


# --- Contra o oráculo da Bronze -----------------------------------------------------------------------------------


def test_agregacao_gold__conservacao_de_totais__bronze_real(con: Connection,
                                                           oraculo: dict[str, Any]) -> None:
    gold = fetch_all(con, f"SELECT SUM(obitos_pos_neonatal), SUM(obitos_neonatal_precoce), SUM(nascidos_vivos) "
                          f"FROM {FATO}")[0]
    silver = fetch_all(con, """
        SELECT SUM(o.obitos) FILTER (WHERE f.componente = 'pos_neonatal'),
               SUM(o.obitos) FILTER (WHERE f.componente = 'neonatal_precoce'),
               (SELECT SUM(nascidos_vivos) FROM silver.nascido_vivo)
        FROM silver.obito_infantil o JOIN silver.faixa_idade_obito f USING (cod_faixa)
    """)[0]

    assert gold == silver == (1087, 1472, 371017)
    assert (sum(oraculo["pos"].values()), sum(oraculo["precoce"].values()), sum(oraculo["nv"].values())) == (
        1087, 1472, 371017)


def test_contagens_e_taxas_por_municipio_iguais_ao_oraculo(linhas: dict[str, dict[str, Any]],
                                                          oraculo: dict[str, Any]) -> None:
    assert set(linhas) == set(oraculo["municipios"])
    for c, r in linhas.items():
        nv, pos, pre = oraculo["nv"][c], oraculo["pos"].get(c, 0), oraculo["precoce"].get(c, 0)
        assert (r["nascidos_vivos"], r["obitos_pos_neonatal"], r["obitos_neonatal_precoce"]) == (nv, pos, pre), c
        assert nv > 0
        assert abs(float(r["tx_mort_pos_neonatal"]) - pos * 1000 / nv) <= 0.01, c
        assert abs(float(r["tx_mort_neonatal_precoce"]) - pre * 1000 / nv) <= 0.01, c
        assert r["tx_mort_pos_neonatal"] == _half_up(Fraction(pos * 1000, nv)), c  # arredondamento exato


def test_percentuais_por_municipio_iguais_ao_oraculo(linhas: dict[str, dict[str, Any]],
                                                    oraculo: dict[str, Any]) -> None:
    for c, r in linhas.items():
        assert abs(float(r["pct_dom_sem_rede_agua"]) - float(oraculo["pct_agua"][c])) <= 0.01, c
        assert abs(float(r["pct_dom_esgoto_precario"]) - float(oraculo["pct_esgoto"][c])) <= 0.01, c
        assert r["pct_dom_sem_rede_agua"] == _half_up(oraculo["pct_agua"][c]), c
        assert r["pct_dom_esgoto_precario"] == _half_up(oraculo["pct_esgoto"][c]), c
        assert Decimal(0) <= r["pct_dom_sem_rede_agua"] <= Decimal(100)


def test_agregacao_gold__quartis_balanceados_e_deterministicos__bronze_real(
    real: dict[str, Any], linhas: dict[str, dict[str, Any]], oraculo: dict[str, Any]
) -> None:
    for coluna, valores in (("quartil_sem_rede_agua", oraculo["pct_agua"]),
                            ("quartil_esgoto_precario", oraculo["pct_esgoto"])):
        assert {c: r[coluna] for c, r in linhas.items()} == _ntile(valores), coluna
        assert [sum(1 for r in linhas.values() if r[coluna] == q) for q in (1, 2, 3, 4)] == [36] * 4
    assert _dump(real["config"]) == real["primeira"]  # duas execuções, mesmos quartis


def test_quartis_vigia_e_cumaru_do_norte_pelo_valor_exato(linhas: dict[str, dict[str, Any]],
                                                         oraculo: dict[str, Any]) -> None:
    por_nome = {r["nome_municipio"]: r for r in linhas.values()}
    vigia, cumaru = por_nome["Vigia"], por_nome["Cumaru do Norte"]

    assert vigia["pct_dom_sem_rede_agua"] == cumaru["pct_dom_sem_rede_agua"] == Decimal("54.63")
    assert round(float(oraculo["pct_agua"][vigia["cod_municipio"]]), 4) == 54.6324
    assert round(float(oraculo["pct_agua"][cumaru["cod_municipio"]]), 4) == 54.6332
    assert (vigia["quartil_sem_rede_agua"], cumaru["quartil_sem_rede_agua"]) == (2, 3)
    # pelo valor arredondado (desempate pelo código: Cumaru 1502764 < Vigia 1508209) os dois trocariam
    arredondado = _ntile({c: Fraction(str(_half_up(v))) for c, v in oraculo["pct_agua"].items()})
    assert (arredondado[vigia["cod_municipio"]], arredondado[cumaru["cod_municipio"]]) == (3, 2)


def test_grupos_de_prestador_iguais_ao_oraculo(linhas: dict[str, dict[str, Any]], oraculo: dict[str, Any]) -> None:
    assert {c: r["id_tipo_prestador"] for c, r in linhas.items()} == oraculo["grupos"]["por_municipio"]
    assert oraculo["grupos"]["mistas"] == {("Companhia de Saneamento do Pará", "COSANPA")}


def test_agregacao_gold__contagem_por_grupo(real: dict[str, Any], oraculo: dict[str, Any]) -> None:
    relatorio = json.loads(real["config"].gold_report_file.read_text(encoding="utf-8"))
    por_grupo = {g["descricao"]: g["municipios"] for g in relatorio["municipios_por_grupo"]}
    esperado = {"Companhia estadual (COSANPA)": 51, "Serviço municipal": 46, "Empresa privada": 18,
                "Mais de um prestador": 1, "Sem informação no SINISA 2023": 28}

    assert por_grupo == esperado
    assert sum(por_grupo.values()) == 144
    contagem_oraculo = defaultdict(int)
    for g in oraculo["grupos"]["por_municipio"].values():
        contagem_oraculo[g] += 1
    assert dict(contagem_oraculo) == {1: 51, 2: 46, 3: 18, 4: 1, 5: 28}


def test_agregacao_gold__uma_linha_por_municipio__bronze_real(con: Connection,
                                                             oraculo: dict[str, Any]) -> None:
    dim = dict(fetch_all(con, "SELECT cod_municipio, nome_municipio FROM gold.dim_municipio"))
    fato = [r[0] for r in fetch_all(con, f"SELECT cod_municipio FROM {FATO}")]

    assert dim == oraculo["municipios"]
    assert len(fato) == len(set(fato)) == 144 and set(fato) == set(dim)


def test_agregacao_gold__relatorio_da_gold__bronze_real(real: dict[str, Any]) -> None:
    relatorio = json.loads(real["config"].gold_report_file.read_text(encoding="utf-8"))

    assert relatorio["status"] == "ok" and relatorio["esquema_gravado"] is True
    assert relatorio["contagens_por_tabela"] == {"dim_municipio": 144, "dim_tipo_prestador_agua": 5,
                                                 "fato_saneamento_mortalidade": 144}
    assert len(relatorio["validacoes"]) == 8 and all(v["status"] == "ok" for v in relatorio["validacoes"])
    assert relatorio["resumo_uf"] == {"nascidos_vivos": 371017, "obitos_neonatal_precoce": 1472,
                                      "obitos_pos_neonatal": 1087, "tx_neonatal_precoce_agregada": 3.97,
                                      "tx_pos_neonatal_agregada": 2.93}


def test_agregacao_gold__reconstrucao_idempotente__bronze_real(real: dict[str, Any]) -> None:
    relatorio2 = json.loads(real["config"].gold_report_file.read_text(encoding="utf-8"))
    relatorio1 = dict(real["relatorio1"])
    for r in (relatorio1, relatorio2):
        r.pop("gerado_em_utc")
        r.pop("duracao_s")

    assert _dump(real["config"]) == real["primeira"]
    assert relatorio1 == relatorio2
    assert _sha256_bronze() == real["sha_antes"]
    assert real["config"].database.dbname != load_config(PROJECT_ROOT / "config.yaml").database.dbname


def test_bronze_do_repositorio_sem_alteracoes_no_git(real: dict[str, Any]) -> None:
    if shutil.which("git") is None or not (PROJECT_ROOT / ".git").exists():
        pytest.skip("git ou repositório indisponível")
    saida = subprocess.run(["git", "status", "--porcelain", "--", "data/bronze"], cwd=PROJECT_ROOT,
                           capture_output=True, text=True, check=True).stdout

    assert saida == ""


# --- lauda/08 e decisões 34–45 × banco ------------------------------------------------------------------------------


def _br(valor: float | Decimal | int, casas: int = 2) -> str:
    """Formato pt-BR da lauda: milhar com ponto, decimal com vírgula."""
    if isinstance(valor, int):
        return f"{valor:,}".replace(",", ".")
    texto = f"{float(valor):,.{casas}f}"
    return texto.replace(",", "X").replace(".", ",").replace("X", ".")


def _sinal(valor: float | Fraction) -> str:
    """Sinal tipográfico e 2 casas; uma `Fraction` é arredondada meio para longe do zero (sem passar por float)."""
    if isinstance(valor, Fraction):
        return ("−" if valor < 0 else "+") + _br(_half_up(abs(valor)))
    return ("−" if valor < 0 else "+") + _br(abs(valor))


def _r2(x: float) -> float:
    return float(Decimal(str(x)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP))


def _detalhes_do_relatorio(relatorio: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """Detalhe por coluna das validações de percentuais e de taxas do relatório da Gold."""
    out: dict[str, dict[str, Any]] = {}
    for v in relatorio["validacoes"]:
        if v["nome"] in ("percentuais_entre_0_e_100", "taxas_coerentes"):
            out.update({k: d for k, d in v["detalhe"].items() if isinstance(d, dict)})
    return out


def test_numeros_do_panorama_da_lauda_08_batem_com_o_banco(real: dict[str, Any],
                                                          linhas: dict[str, dict[str, Any]]) -> None:
    texto = LAUDA_08.read_text(encoding="utf-8")
    rs = list(linhas.values())
    nv = sum(r["nascidos_vivos"] for r in rs)
    pos = sum(r["obitos_pos_neonatal"] for r in rs)
    pre = sum(r["obitos_neonatal_precoce"] for r in rs)
    detalhes = _detalhes_do_relatorio(json.loads(real["config"].gold_report_file.read_text(encoding="utf-8")))

    def mediana(coluna: str) -> Decimal:
        # método único da Gold (decisão 48, ressalva D3): média exata dos dois centrais dos valores gravados,
        # apresentada com 2 casas meio para cima (2,595 → 2,60; 76,735 → 76,74); o relatório guarda 3 casas
        exata = statistics.median(r[coluna] for r in rs)  # Decimal exato (média de dois DECIMAL(…,2))
        assert exata == exata.quantize(Decimal("0.001"))
        assert Decimal(str(detalhes[coluna]["mediana"])) == exata, coluna
        return exata.quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    def resumo(coluna: str) -> str:
        valores = [r[coluna] for r in rs]
        minimo = "0" if min(valores) == 0 else _br(min(valores))
        return f"mín. {minimo}, mediana {_br(mediana(coluna))}, máx. {_br(max(valores))}"

    assert (f"| {_br(nv)} ({_br(min(r['nascidos_vivos'] for r in rs))} a {_br(max(r['nascidos_vivos'] for r in rs))} "
            f"por município; {sum(r['nascidos_vivos'] < 1000 for r in rs)} municípios com menos de 1.000) |") in texto
    assert (f"| {_br(pos)} → taxa agregada **{_br(_r2(pos * 1000 / nv))}** por 1.000 NV "
            f"(municipal: {resumo('tx_mort_pos_neonatal')}) |") in texto
    assert (f"| {_br(pre)} → taxa agregada **{_br(_r2(pre * 1000 / nv))}** por 1.000 NV "
            f"(municipal: {resumo('tx_mort_neonatal_precoce')}) |") in texto
    assert (f"| Municípios com 0 óbito pós-neonatal / com menos de 5 | "
            f"{sum(r['obitos_pos_neonatal'] == 0 for r in rs)} / {sum(r['obitos_pos_neonatal'] < 5 for r in rs)} |"
            ) in texto
    for coluna in ("pct_dom_sem_rede_agua", "pct_dom_esgoto_precario"):
        valores = [r[coluna] for r in rs]
        assert (f"| `{coluna}` | mín. {_br(min(valores))} · mediana {_br(mediana(coluna))} · "
                f"máx. {_br(max(valores))} |") in texto
    assert not any(r["tx_mort_pos_neonatal"] is None for r in rs) and "nenhuma taxa é NULL" in texto


def _por_quartil(rs: list[dict[str, Any]], qcol: str, pcol: str) -> dict[int, dict[str, Any]]:
    out = {}
    for q in (1, 2, 3, 4):
        g = [r for r in rs if r[qcol] == q]
        nv = sum(r["nascidos_vivos"] for r in g)
        pos = Fraction(sum(r["obitos_pos_neonatal"] for r in g) * 1000, nv)
        pre = Fraction(sum(r["obitos_neonatal_precoce"] for r in g) * 1000, nv)
        out[q] = {"faixa": f"{_br(min(r[pcol] for r in g))}–{_br(max(r[pcol] for r in g))}", "nv": nv,
                  "pos": _r2(float(pos)), "pre": _r2(float(pre)), "pos_exata": pos, "pre_exata": pre}
    return out


@pytest.mark.parametrize(("qcol", "pcol", "rotulos"), [
    ("quartil_sem_rede_agua", "pct_dom_sem_rede_agua", {1: "1 (melhor acesso)", 4: "4 (pior acesso)"}),
    ("quartil_esgoto_precario", "pct_dom_esgoto_precario", {1: "1 (menos precário)", 4: "4 (mais precário)"}),
])
def test_tabelas_por_quartil_da_lauda_08_batem_com_o_banco(linhas: dict[str, dict[str, Any]], qcol: str, pcol: str,
                                                          rotulos: dict[int, str]) -> None:
    texto = LAUDA_08.read_text(encoding="utf-8")
    tab = _por_quartil(list(linhas.values()), qcol, pcol)

    for q, v in tab.items():
        linha = f"| {rotulos.get(q, str(q))} | {v['faixa']} | {_br(v['nv'])} | {_br(v['pos'])} | {_br(v['pre'])} |"
        assert linha in texto, linha
    # ressalva D2 (decisão 47): Q4 − Q1 é a diferença das taxas exatas (Σ óbitos ÷ Σ NV), arredondada só no fim
    assert f"Q4 − Q1 = {_sinal(tab[4]['pos_exata'] - tab[1]['pos_exata'])}" in texto
    assert f"Q4 − Q1 = {_sinal(tab[4]['pre_exata'] - tab[1]['pre_exata'])}" in texto


def test_belem_e_cruzamento_de_quartis_da_lauda_08(linhas: dict[str, dict[str, Any]]) -> None:
    texto = LAUDA_08.read_text(encoding="utf-8")
    rs = list(linhas.values())
    belem = next(r for r in rs if r["nome_municipio"] == "Belém")
    sem_belem = [r for r in rs if r is not belem]
    q2_agua = _por_quartil(sem_belem, "quartil_sem_rede_agua", "pct_dom_sem_rede_agua")[2]["pos"]
    q1_esg = _por_quartil(sem_belem, "quartil_esgoto_precario", "pct_dom_esgoto_precario")[1]["pos"]
    participacao = round(100 * belem["nascidos_vivos"] / sum(r["nascidos_vivos"] for r in rs))

    assert belem["quartil_sem_rede_agua"] == 2 and belem["quartil_esgoto_precario"] == 1
    assert (f"O quartil 2 contém Belém ({_br(belem['nascidos_vivos'])} NV, {participacao}% do Pará; taxa pós-neonatal "
            f"{_br(belem['tx_mort_pos_neonatal'])})") in texto
    assert f"Sem Belém a taxa do Q2 cai para {_br(q2_agua)}" in texto
    assert f"Belém está no quartil 1 ({_br(belem['pct_dom_esgoto_precario'])}% precário)" in texto
    assert f"sem Belém a taxa do Q1 cai para {_br(q1_esg)}" in texto
    q1 = sum(r["quartil_sem_rede_agua"] == 1 and r["quartil_esgoto_precario"] == 1 for r in rs)
    q4 = sum(r["quartil_sem_rede_agua"] == 4 and r["quartil_esgoto_precario"] == 4 for r in rs)
    assert f"só {q1} municípios estão no Q1 dos dois e {q4} no Q4 dos dois" in texto


def test_tabela_h3_da_lauda_08_bate_com_o_banco(con: Connection) -> None:
    texto = LAUDA_08.read_text(encoding="utf-8")
    grupos = fetch_dicts(con, f"""
        SELECT d.id_tipo_prestador, d.descricao, COUNT(*) AS n, SUM(f.nascidos_vivos) AS nv,
               SUM(f.obitos_pos_neonatal) AS pos, array_agg(CAST(f.pct_dom_sem_rede_agua AS DOUBLE PRECISION)) AS pcts
        FROM {FATO} f JOIN gold.dim_tipo_prestador_agua d USING (id_tipo_prestador) GROUP BY 1 ORDER BY 1
    """)

    for g in grupos:
        mediana = round(statistics.median(g["pcts"]), 2)  # como no notebook (pandas: média dos centrais; round)
        linha = (f"| {g['descricao']} | {g['n']} | {_br(mediana)} | {_br(int(g['nv']))} | {g['pos']} | "
                 f"{_br(_r2(g['pos'] * 1000 / g['nv']))} |")
        assert linha in texto, linha


def test_tabela_1_e_breu_branco_da_lauda_08(linhas: dict[str, dict[str, Any]]) -> None:
    texto = LAUDA_08.read_text(encoding="utf-8")
    rs = list(linhas.values())
    top5 = sorted(rs, key=lambda r: r["tx_mort_pos_neonatal"], reverse=True)[:5]
    breu = next(r for r in rs if r["nome_municipio"] == "Breu Branco")

    assert (f"vêm de municípios com {_br(min(r['nascidos_vivos'] for r in top5))} a "
            f"{_br(max(r['nascidos_vivos'] for r in top5))} nascidos vivos") in texto
    assert breu["id_tipo_prestador"] == MAIS_DE_UM and "Mais de um prestador 1 (Breu Branco)" in texto
    assert sum(r["obitos_pos_neonatal"] < 5 for r in rs) == 85 and "85 municípios têm menos de 5" in texto


def test_numeros_das_decisoes_34_a_45_batem_com_o_banco(con: Connection,
                                                       linhas: dict[str, dict[str, Any]],
                                                       oraculo: dict[str, Any]) -> None:
    texto = LAUDA_09.read_text(encoding="utf-8")
    rs = list(linhas.values())
    totais = oraculo["total_dom"]
    belem = next(c for c, n in oraculo["municipios"].items() if n == "Belém")
    media_pos = statistics.mean(float(r["tx_mort_pos_neonatal"]) for r in rs)
    media_pre = statistics.mean(float(r["tx_mort_neonatal_precoce"]) for r in rs)
    breu = next(r for r in rs if r["nome_municipio"] == "Breu Branco")
    sem = [r for r in rs if r["id_tipo_prestador"] == SEM_INFO]
    naturezas = dict(fetch_all(con, """
        SELECT n.descricao, COUNT(DISTINCT v.cod_municipio) FROM silver.municipio_prestador_agua v
        JOIN silver.prestador_agua p USING (id_prestador) JOIN silver.natureza_juridica n USING (id_natureza)
        WHERE v.cod_municipio IN (SELECT cod_municipio FROM silver.municipio_prestador_agua GROUP BY 1
                                  HAVING COUNT(*) = 1)
        GROUP BY 1
    """))
    privadas = fetch_all(con, """
        SELECT COUNT(*) FROM silver.prestador_agua p JOIN silver.natureza_juridica n USING (id_natureza)
        WHERE n.descricao = 'Empresa privada'
    """)[0][0]

    assert f"menor total {_br(min(totais.values()))} domicílios, maior {_br(totais[belem])} (Belém)" in texto
    assert max(totais.values()) == totais[belem]
    assert f"média simples **{_br(_r2(media_pos))}** (pós-neonatal) e {_br(_r2(media_pre))} (neonatal precoce)" in texto
    assert (f"**1 município** (Breu Branco: prefeitura + COSANPA; {_br(breu['nascidos_vivos'])} NV, "
            f"{breu['obitos_pos_neonatal']} óbito pós-neonatal)") in texto
    assert (f"**{len(sem)} municípios** ({_br(sum(r['nascidos_vivos'] for r in sem))} NV; mediana do % sem rede "
            f"{_br(round(statistics.median(float(r['pct_dom_sem_rede_agua']) for r in sem), 2))}") in texto
    assert (f"{naturezas['Município']} (Município) + {naturezas['Autarquia']} (Autarquia) = "
            f"**{naturezas['Município'] + naturezas['Autarquia']} municípios**") in texto
    assert f"Empresa privada: {naturezas['Empresa privada']} ({privadas} empresas regionais)" in texto
    assert "**51 municípios** no grupo" in texto and naturezas["Sociedade de economia mista"] == 51
    assert "o menor município tem 145 nascidos vivos" in texto and min(r["nascidos_vivos"] for r in rs) == 145
    # decisão 34: mesmo denominador nas duas tabelas do Censo (oráculo: Total 72129 = Total 46292 em todo município)
    esgoto_total = {c: v for c, v in _soma_total_esgoto().items()}
    assert esgoto_total == totais and "**0 divergências**" in texto
    # decisões 36 e 44: faixas e taxas por quartil, com e sem Belém
    agua = _por_quartil(rs, "quartil_sem_rede_agua", "pct_dom_sem_rede_agua")
    esg = _por_quartil(rs, "quartil_esgoto_precario", "pct_dom_esgoto_precario")
    assert ("Faixas: água " + ", ".join(f"Q{q} {agua[q]['faixa']}" for q in (1, 2, 3, 4)) + "; esgoto "
            + ", ".join(f"Q{q} {esg[q]['faixa']}" for q in (1, 2, 3, 4)) + ".") in texto
    assert (f"água Q1 {_br(agua[1]['pos'])} × Q4 {_br(agua[4]['pos'])}; esgoto Q1 {_br(esg[1]['pos'])} × Q4 "
            f"{_br(esg[4]['pos'])} (por 1.000 NV)") in texto
    sem_belem = [r for r in rs if r["nome_municipio"] != "Belém"]
    agua_sb = _por_quartil(sem_belem, "quartil_sem_rede_agua", "pct_dom_sem_rede_agua")
    esg_sb = _por_quartil(sem_belem, "quartil_esgoto_precario", "pct_dom_esgoto_precario")
    assert (f"Sem Belém, água Q2 cai de {_br(agua[2]['pos'])} para {_br(agua_sb[2]['pos'])} e esgoto Q1 de "
            f"{_br(esg[1]['pos'])} para {_br(esg_sb[1]['pos'])}") in texto


# --- Notebook (cenário "Execução sem erro") ------------------------------------------------------------------------


def test_agregacao_gold__execucao_sem_erro__copia_do_notebook(real: dict[str, Any]) -> None:
    """Executa uma cópia de `03_gold.ipynb` no diretório temporário da Gold real (config, banco e relatório lá;
    `src` por link simbólico), sem tocar em `data/` nem no notebook do repositório."""
    destino: Path = real["destino"]
    if not (destino / "src").exists():
        (destino / "src").symlink_to(PROJECT_ROOT / "src", target_is_directory=True)
    original = PROJECT_ROOT / "notebooks" / "03_gold.ipynb"
    copia = destino / original.name
    shutil.copy(original, copia)
    bytes_original = original.read_bytes()
    banco_antes = estado_do_banco(real["config"].database)

    with usando_banco(real["config"].database.dbname):  # o kernel herda o ambiente: lê o banco da config temporária
        notebooks.execute_notebook(copia, timeout=600, cwd=destino)

    nb = nbformat.read(copia, as_version=4)
    celulas = [c for c in nb.cells if c.cell_type == "code"]
    saidas = [o for c in celulas for o in c.get("outputs", [])]
    texto = json.dumps(saidas, ensure_ascii=False)
    assert not any(o.get("output_type") == "error" for o in saidas)
    assert all(c.get("execution_count") for c in celulas)
    assert sum("image/png" in o.get("data", {}) for o in saidas) >= 5
    for termo in ("fato_saneamento_mortalidade", "ix_fato_saneamento_mortalidade_tipo_prestador", "status **ok**",
                  "Companhia estadual (COSANPA)", "Sem informação no SINISA 2023", "sigla_exigida_por_natureza",
                  "2.93", "371017", "1087"):
        assert termo in texto, termo
    assert original.read_bytes() == bytes_original
    # o notebook só lê: o banco não muda
    assert estado_do_banco(real["config"].database) == banco_antes


def test_tabela_2_do_notebook_usa_q4_menos_q1_exato(linhas: dict[str, dict[str, Any]]) -> None:
    # ressalva D2: a Tabela 2 salva no notebook (03_gold) mostra Q4 − Q1 das taxas exatas, como a lauda/08
    nb = nbformat.read(PROJECT_ROOT / "notebooks" / "03_gold.ipynb", as_version=4)
    textos = [o.get("text") or o.get("data", {}).get("text/plain", "")
              for c in nb.cells if c.cell_type == "code" for o in c.get("outputs", [])]
    tabela = next(t for t in textos if "Q4 − Q1 pós-neonatal" in t)
    rs = list(linhas.values())
    esperado = {}
    for medida, chave in (("pós-neonatal", "pos_exata"), ("neonatal precoce", "pre_exata")):
        agua = _por_quartil(rs, "quartil_sem_rede_agua", "pct_dom_sem_rede_agua")
        esg = _por_quartil(rs, "quartil_esgoto_precario", "pct_dom_esgoto_precario")
        esperado[medida] = [float(_half_up(t[4][chave] - t[1][chave])) for t in (agua, esg)]
    for medida, valores in esperado.items():
        linha = next(li for li in tabela.splitlines() if li.startswith(f"Q4 − Q1 {medida}"))
        assert [float(x) for x in linha.split()[-2:]] == valores, linha
    assert esperado["pós-neonatal"][0] == -0.48 and esperado["neonatal precoce"][0] == 0.68
