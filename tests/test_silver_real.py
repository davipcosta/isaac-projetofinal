"""Silver sobre a Bronze **real** (`data/bronze/`, só leitura) — integração (`make test-all`).

A camada roda com um `config.yaml` temporário: as regras e as fontes são as do repositório, a Bronze aponta para
`data/bronze/` do projeto (caminho absoluto) e banco, relatório e logs vão para `tmp_path` — o `data/` do projeto
nunca é escrito. Os números esperados vêm de um **oráculo independente**: os JSON do SIDRA são relidos aqui com
`json` puro, com os códigos de categoria como constantes deste arquivo, e a planilha do SINISA é lida com
`pandas.read_excel` direto do zip (sem os leitores de `src/silver`).

Cenários da spec: "Cobertura completa" (1.296 / 432), "Soma das folhas confere com o total", "Componentes somam o
total infantil", "Duas execuções seguidas" (Bronze real), "Prestador regional atende vários municípios",
"Autarquias homônimas são prestadores distintos", "Município com dois prestadores", "Indicador não calculado",
"Notebook da Silver executa".
"""

from __future__ import annotations

import dataclasses
import hashlib
import io
import json
import shutil
import subprocess
import zipfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import nbformat
import pandas as pd
import pytest
import yaml

import src.silver
from src.config import Config, load_config
from src.utils.db import Connection, database_exists, fetch_all
from src.silver.load import SILVER_TABLES
from src.utils import notebooks
from src.utils.run_options import RunOptions
from tests.conftest import PROJECT_ROOT
from tests.db_support import abrir, banco_compartilhado, banco_do_teste, usando_banco

pytestmark = pytest.mark.integration

BRONZE = PROJECT_ROOT / "data" / "bronze"

# --- Oráculo: códigos do SIDRA (CLAUDE.md) e números verificados (lauda/09, decisões 1–3, 16–18, 21–25) ----------
OBITO_MENOS_1_ANO, NEONATAL_PRECOCE, NEONATAL_TARDIO, POS_NEONATAL = "5922", "5923", "5931", "5935"
AGUA_TOTAL, AGUA_REDE_GERAL = "72129", "72144"
AGUA_FOLHAS = {"72144", "72146", "72147", "72148", "72149", "72150", "72151", "72152",
               "72154", "72155", "72156", "72157", "72158", "72159", "72160"}
ESGOTO_TOTAL = "46292"
ESGOTO_FOLHAS = {"72110", "72111", "72112", "72113", "92858", "72114", "72115", "92861"}
ESGOTO_PRECARIO = {"72113", "92858", "72114", "72115", "92861"}
ANOS = (2021, 2022, 2023)
SINISA_MEMBRO = "SINISA_Resultados_Ref2023/Água - Base Municipal/SINISA_AGUA_Indicadores_Base Municipal_2023.xlsx"
SINISA_INDICADOR = "Atendimento dos domicílios totais com rede de abastecimento de água"


def _valor(v: str) -> int:
    """Oráculo do valor SIDRA: só dígitos ou `-` (= 0); qualquer outra coisa reprova o teste."""
    if v == "-":
        return 0
    assert v.isdigit(), f"valor inesperado na Bronze: {v!r}"
    return int(v)


def _linhas(relativo: str) -> list[dict[str, str]]:
    return json.loads((BRONZE / relativo).read_bytes().decode("utf-8-sig"))[1:]


def _sha256_bronze() -> dict[str, str]:
    return {str(p.relative_to(BRONZE)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(BRONZE.rglob("*")) if p.is_file()}


def _config_temporario(destino: Path) -> Path:
    """`config.yaml` do repositório com a Bronze real (absoluta) e todo o resto dentro de `destino`."""
    data = yaml.safe_load((PROJECT_ROOT / "config.yaml").read_text(encoding="utf-8"))
    data["paths"]["bronze"] = str(BRONZE)
    data["database"]["dbname"] = banco_compartilhado().dbname  # banco da fixture de módulo (sobrevive aos testes)
    path = destino / "config.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return path


def _dump(con: Connection) -> dict[str, list[tuple[Any, ...]]]:
    return {t: fetch_all(con, f"SELECT * FROM silver.{t} AS t ORDER BY t") for t in SILVER_TABLES}


@pytest.fixture(scope="module")
def real(tmp_path_factory: pytest.TempPathFactory) -> tuple[Config, dict[str, str]]:
    if not (BRONZE / "manifest.json").is_file():
        pytest.skip("Bronze real não coletada (rode `make run`)")
    sha_antes = _sha256_bronze()
    caminho = _config_temporario(tmp_path_factory.mktemp("silver_real"))
    with usando_banco(yaml.safe_load(caminho.read_text(encoding="utf-8"))["database"]["dbname"]):
        config = load_config(caminho)
    src.silver.run(config, RunOptions())
    return config, sha_antes


@pytest.fixture
def con(real: tuple[Config, dict[str, str]]):  # type: ignore[no-untyped-def]
    connection = abrir(real[0].database, read_only=True)
    yield connection
    connection.close()


def _q(con: Connection, sql: str) -> list[tuple[Any, ...]]:
    return fetch_all(con, sql)


# --- Contagens Bronze → Silver ------------------------------------------------------------------------------------


def test_limpeza_silver__cobertura_completa(con: Connection) -> None:
    contagens = {t: _q(con, f"SELECT COUNT(*) FROM silver.{t}")[0][0] for t in SILVER_TABLES}

    assert contagens == {
        "municipio": 144, "municipio_geometria": 144, "forma_abastecimento_agua": 15, "censo_domicilio_agua": 144 * 15,
        "tipo_esgotamento": 8,
        "censo_domicilio_esgoto": 144 * 8, "faixa_idade_obito": 3, "obito_infantil": 144 * 3 * 3,
        "nascido_vivo": 144 * 3, "natureza_juridica": 4, "prestador_agua": 56, "municipio_prestador_agua": 117,
        "sinisa_atendimento_agua": 116,
    }
    assert contagens["obito_infantil"] == 1296 and contagens["nascido_vivo"] == 432


def test_municipios_iguais_aos_da_api_de_localidades(con: Connection) -> None:
    api = json.loads((BRONZE / "ibge_municipios" / "ibge_municipios.json").read_bytes().decode("utf-8-sig"))
    esperado = {str(item["id"]) for item in api}

    assert len(esperado) == 144
    assert {r[0] for r in _q(con, "SELECT cod_municipio FROM silver.municipio")} == esperado
    for tabela in ("censo_domicilio_agua", "censo_domicilio_esgoto", "obito_infantil", "nascido_vivo"):
        assert {r[0] for r in _q(con, f"SELECT DISTINCT cod_municipio FROM silver.{tabela}")} == esperado, tabela


def test_obitos_municipio_a_municipio_iguais_a_bronze(con: Connection) -> None:
    esperado: dict[tuple[str, int, int], int] = {}
    for ano in ANOS:
        for r in _linhas(f"rc_obitos/rc_obitos_{ano}.json"):
            if r["D7C"] in (NEONATAL_PRECOCE, NEONATAL_TARDIO, POS_NEONATAL):
                esperado[(r["D1C"], ano, int(r["D7C"]))] = _valor(r["V"])

    banco = {(c, a, f): o for c, a, f, o in _q(con, "SELECT cod_municipio, ano, cod_faixa, obitos FROM silver.obito_infantil")}

    assert len(esperado) == 1296
    assert banco == esperado


def test_totais_do_trienio_conservados(con: Connection) -> None:
    """Soma na Silver = soma na fonte, por componente e ano; triênio pós-neonatal 1.087, neonatal precoce 1.472."""
    fonte: dict[tuple[str, int], int] = defaultdict(int)
    for ano in ANOS:
        for r in _linhas(f"rc_obitos/rc_obitos_{ano}.json"):
            fonte[(r["D7C"], ano)] += _valor(r["V"])
    silver = {(str(f), a): s for f, a, s in _q(con, "SELECT cod_faixa, ano, SUM(obitos) FROM silver.obito_infantil GROUP BY 1, 2")}

    assert {k: v for k, v in fonte.items() if k[0] != OBITO_MENOS_1_ANO} == silver
    trienio = {faixa: sum(fonte[(faixa, ano)] for ano in ANOS) for faixa in (NEONATAL_PRECOCE, NEONATAL_TARDIO, POS_NEONATAL, OBITO_MENOS_1_ANO)}
    assert trienio == {NEONATAL_PRECOCE: 1472, NEONATAL_TARDIO: 457, POS_NEONATAL: 1087, OBITO_MENOS_1_ANO: 3016}
    assert [fonte[(POS_NEONATAL, ano)] for ano in ANOS] == [354, 362, 371]
    assert _q(con, "SELECT SUM(o.obitos) FROM silver.obito_infantil o JOIN silver.faixa_idade_obito f USING (cod_faixa) "
                   "WHERE f.componente = 'pos_neonatal'") == [(1087,)]
    assert _q(con, "SELECT SUM(o.obitos) FROM silver.obito_infantil o JOIN silver.faixa_idade_obito f USING (cod_faixa) "
                   "WHERE f.componente = 'neonatal_precoce'") == [(1472,)]


def test_limpeza_silver__componentes_somam_o_total_infantil__bronze_real(con: Connection) -> None:
    menos_1_ano = {(r["D1C"], ano): _valor(r["V"]) for ano in ANOS for r in _linhas(f"rc_obitos/rc_obitos_{ano}.json")
                   if r["D7C"] == OBITO_MENOS_1_ANO}

    soma = {(c, a): s for c, a, s in _q(con, "SELECT cod_municipio, ano, SUM(obitos) FROM silver.obito_infantil GROUP BY 1, 2")}

    assert len(menos_1_ano) == 432 and soma == menos_1_ano


def test_nascidos_iguais_a_bronze(con: Connection) -> None:
    esperado = {(r["D1C"], ano): _valor(r["V"]) for ano in ANOS for r in _linhas(f"rc_nascidos/rc_nascidos_{ano}.json")}
    banco = {(c, a): n for c, a, n in _q(con, "SELECT cod_municipio, ano, nascidos_vivos FROM silver.nascido_vivo")}

    assert banco == esperado
    por_ano = dict(_q(con, "SELECT ano, SUM(nascidos_vivos) FROM silver.nascido_vivo GROUP BY 1"))
    assert por_ano == {2021: 126664, 2022: 122205, 2023: 122148}
    assert sum(por_ano.values()) == 371017


@pytest.mark.parametrize(
    "arquivo, total, folhas, tabela, coluna",
    [("censo2022_agua/censo2022_agua.json", AGUA_TOTAL, AGUA_FOLHAS, "censo_domicilio_agua", "cod_forma"),
     ("censo2022_esgoto/censo2022_esgoto.json", ESGOTO_TOTAL, ESGOTO_FOLHAS, "censo_domicilio_esgoto", "cod_tipo")],
    ids=["agua", "esgoto"],
)
def test_limpeza_silver__soma_das_folhas_confere_com_o_total__bronze_real(
    con: Connection, arquivo: str, total: str, folhas: set[str], tabela: str, coluna: str
) -> None:
    linhas = _linhas(arquivo)
    totais = {r["D1C"]: _valor(r["V"]) for r in linhas if r["D4C"] == total}
    folhas_fonte = {(r["D1C"], int(r["D4C"])): _valor(r["V"]) for r in linhas if r["D4C"] in folhas}
    soma_fonte: dict[str, int] = defaultdict(int)
    for (cod, _), v in folhas_fonte.items():
        soma_fonte[cod] += v

    banco = {(c, k): d for c, k, d in _q(con, f"SELECT cod_municipio, {coluna}, domicilios FROM silver.{tabela}")}
    soma_banco = dict(_q(con, f"SELECT cod_municipio, SUM(domicilios) FROM silver.{tabela} GROUP BY 1"))

    assert banco == folhas_fonte
    assert dict(soma_fonte) == totais == soma_banco
    assert sum(totais.values()) == 2_444_319


def test_marcacoes_de_h1_e_h2_somam_o_registrado(con: Connection) -> None:
    rede = _q(con, "SELECT SUM(a.domicilios) FROM silver.censo_domicilio_agua a JOIN silver.forma_abastecimento_agua f "
                   "USING (cod_forma) WHERE f.rede_geral_principal")
    precario = _q(con, "SELECT SUM(e.domicilios) FROM silver.censo_domicilio_esgoto e JOIN silver.tipo_esgotamento t "
                       "USING (cod_tipo) WHERE t.precario")
    fonte_rede = sum(_valor(r["V"]) for r in _linhas("censo2022_agua/censo2022_agua.json") if r["D4C"] == AGUA_REDE_GERAL)
    fonte_precario = sum(_valor(r["V"]) for r in _linhas("censo2022_esgoto/censo2022_esgoto.json")
                         if r["D4C"] in ESGOTO_PRECARIO)

    assert rede == [(fonte_rede,)] and fonte_rede == 1_195_348
    assert precario == [(fonte_precario,)] and fonte_precario == 1_292_566


def test_tracos_da_bronze_viram_zeros(con: Connection) -> None:
    """Decisão 15: `-` nas categorias gravadas = zeros na Silver (414 água, 15 esgoto, 533 óbitos, 0 nascidos)."""
    agua = sum(1 for r in _linhas("censo2022_agua/censo2022_agua.json") if r["D4C"] in AGUA_FOLHAS and r["V"] == "-")
    esgoto = sum(1 for r in _linhas("censo2022_esgoto/censo2022_esgoto.json") if r["D4C"] in ESGOTO_FOLHAS and r["V"] == "-")
    obitos = sum(1 for ano in ANOS for r in _linhas(f"rc_obitos/rc_obitos_{ano}.json")
                 if r["D7C"] != OBITO_MENOS_1_ANO and r["V"] == "-")

    zeros = [_q(con, f"SELECT COUNT(*) FROM silver.{t} WHERE {c} = 0")[0][0] for t, c in
             (("censo_domicilio_agua", "domicilios"), ("censo_domicilio_esgoto", "domicilios"),
              ("obito_infantil", "obitos"), ("nascido_vivo", "nascidos_vivos"))]

    assert zeros == [agua, esgoto, obitos, 0] == [414, 15, 533, 0]


# --- SINISA ------------------------------------------------------------------------------------------------------


@pytest.fixture(scope="module")
def sinisa_pa() -> pd.DataFrame:
    """Oráculo do SINISA: `pandas.read_excel` (header=7) sobre o membro lido do zip em memória, filtro UF = PA."""
    with zipfile.ZipFile(BRONZE / "sinisa2023" / "SINISA_Resultados_Ref2023.zip") as archive:
        nome = next(n for n in archive.namelist() if n == SINISA_MEMBRO or
                    n.encode("cp437", errors="ignore").decode("utf-8", errors="ignore") == SINISA_MEMBRO)
        conteudo = archive.read(nome)
    planilha = pd.read_excel(io.BytesIO(conteudo), sheet_name="Atendimento", header=7, dtype=object)
    return planilha[planilha["UF"] == "PA"].reset_index(drop=True)


def test_sinisa_indicador_municipio_a_municipio(con: Connection, sinisa_pa: pd.DataFrame) -> None:
    esperado = {}
    for _, r in sinisa_pa.iterrows():
        v = r[SINISA_INDICADOR]
        esperado[str(int(r["Codigo do IBGE"]))] = (None, v) if isinstance(v, str) else (f"{float(v):.2f}", "calculado")

    banco = {c: (p, s) for c, p, s in _q(con, "SELECT cod_municipio, CAST(pct_dom_atendidos AS VARCHAR), status_calculo "
                                              "FROM silver.sinisa_atendimento_agua")}

    assert len(sinisa_pa) == 116
    assert banco == esperado


def test_limpeza_silver__indicador_nao_calculado__bronze_real(con: Connection) -> None:
    rows = _q(con, "SELECT m.nome_municipio, s.status_calculo FROM silver.sinisa_atendimento_agua s "
                   "JOIN silver.municipio m USING (cod_municipio) WHERE s.pct_dom_atendidos IS NULL ORDER BY 1")

    assert rows == [(n, "Não Calc.- Regra 2 Não Atend.") for n in ("Ipixuna do Pará", "Juruti", "Sapucaia", "Ulianópolis")]


def test_limpeza_silver__municipio_com_dois_prestadores__bronze_real(con: Connection) -> None:
    rows = _q(con, """
        SELECT m.nome_municipio, p.nome, n.descricao, p.sigla FROM silver.municipio_prestador_agua v
        JOIN silver.municipio m USING (cod_municipio) JOIN silver.prestador_agua p USING (id_prestador)
        JOIN silver.natureza_juridica n USING (id_natureza)
        WHERE v.cod_municipio IN (SELECT cod_municipio FROM silver.municipio_prestador_agua GROUP BY 1 HAVING COUNT(*) > 1)
        ORDER BY 2
    """)

    assert rows == [("Breu Branco", "Companhia de Saneamento do Pará", "Sociedade de economia mista", "COSANPA"),
                    ("Breu Branco", "Prefeitura Municipal de Breu Branco", "Município", "PMBB")]


def test_limpeza_silver__prestador_regional_atende_varios_municipios__bronze_real(con: Connection,
                                                                                    sinisa_pa: pd.DataFrame) -> None:
    oraculo = sum(1 for v in sinisa_pa["Nome do Prestador"] if "Companhia de Saneamento do Pará" in str(v))
    rows = _q(con, """
        SELECT p.id_prestador, p.cod_municipio_sede, COUNT(v.cod_municipio) FROM silver.prestador_agua p
        JOIN silver.municipio_prestador_agua v USING (id_prestador)
        WHERE p.nome = 'Companhia de Saneamento do Pará' GROUP BY 1, 2
    """)

    assert len(rows) == 1 and rows[0][1] is None
    assert rows[0][2] == oraculo == 52
    tipos = dict(_q(con, "SELECT cod_municipio_sede IS NULL, COUNT(*) FROM silver.prestador_agua GROUP BY 1"))
    assert tipos == {False: 47, True: 9}


def test_limpeza_silver__autarquias_homonimas_sao_prestadores_distintos__bronze_real(con: Connection) -> None:
    rows = _q(con, """
        SELECT m.nome_municipio FROM silver.prestador_agua p JOIN silver.municipio m ON m.cod_municipio = p.cod_municipio_sede
        WHERE p.nome = 'Serviço Autônomo de Água e Esgoto' ORDER BY 1
    """)

    assert [r[0] for r in rows] == ["Baião", "Cametá", "Canaã dos Carajás", "Curuçá", "Gurupá", "Primavera"]


def test_sede_coerente_com_natureza__bronze_real(con: Connection) -> None:
    assert _q(con, """
        SELECT COUNT(*) FROM silver.prestador_agua p JOIN silver.natureza_juridica n USING (id_natureza)
        WHERE (n.descricao IN ('Município', 'Autarquia')) <> (p.cod_municipio_sede IS NOT NULL)
    """) == [(0,)]
    # todo prestador local atende o próprio município-sede
    assert _q(con, """
        SELECT COUNT(*) FROM silver.prestador_agua p WHERE p.cod_municipio_sede IS NOT NULL AND NOT EXISTS (
            SELECT 1 FROM silver.municipio_prestador_agua v
            WHERE v.id_prestador = p.id_prestador AND v.cod_municipio = p.cod_municipio_sede)
    """) == [(0,)]


def test_municipios_sem_sinisa(con: Connection, real: tuple[Config, dict[str, str]]) -> None:
    sem = _q(con, "SELECT COUNT(*) FROM silver.municipio WHERE cod_municipio NOT IN "
                  "(SELECT cod_municipio FROM silver.municipio_prestador_agua)")
    relatorio = json.loads(real[0].silver_report_file.read_text(encoding="utf-8"))
    alerta = next(v for v in relatorio["validacoes"] if v["nome"] == "municipios_sem_prestador_sinisa")

    assert sem == [(28,)] and alerta["detalhe"]["municipios_sem_prestador"] == 28
    assert relatorio["status"] == "ok" and relatorio["bloqueantes_que_falharam"] == []


# --- Idempotência e Bronze intocada -------------------------------------------------------------------------------


def test_limpeza_silver__duas_execucoes_seguidas__bronze_real(real: tuple[Config, dict[str, str]]) -> None:
    config, sha_antes = real
    with abrir(config.database, read_only=True) as c:
        primeira = _dump(c)

    src.silver.run(config, RunOptions())

    with abrir(config.database, read_only=True) as c:
        segunda = _dump(c)
    assert segunda == primeira
    assert all(len(rows) == len(set(rows)) for rows in segunda.values())
    assert _sha256_bronze() == sha_antes
    assert config.database.dbname != load_config(PROJECT_ROOT / "config.yaml").database.dbname  # não é o do projeto


def test_bronze_do_repositorio_sem_alteracoes_no_git(real: tuple[Config, dict[str, str]]) -> None:
    if shutil.which("git") is None:
        pytest.skip("git não encontrado no PATH")
    saida = subprocess.run(["git", "-C", str(PROJECT_ROOT), "status", "--porcelain", "--", "data/bronze"],
                           capture_output=True, text=True, check=False)
    if saida.returncode != 0:
        pytest.skip(f"git status indisponível: {saida.stderr.strip()}")

    assert saida.stdout == ""
    assert _sha256_bronze() == real[1]


# --- Notebook ------------------------------------------------------------------------------------------------------


def test_limpeza_silver__notebook_da_silver_executa(tmp_path: Path) -> None:
    """Executa uma cópia de `02_silver.ipynb` num diretório de trabalho temporário (config com a Bronze real, banco e
    relatório em `tmp_path`; `src` por link simbólico), sem tocar em `data/` nem no notebook do repositório."""
    if not (BRONZE / "manifest.json").is_file():
        pytest.skip("Bronze real não coletada (rode `make run`)")
    nome = yaml.safe_load(_config_temporario(tmp_path).read_text(encoding="utf-8"))["database"]["dbname"]
    (tmp_path / "src").symlink_to(PROJECT_ROOT / "src", target_is_directory=True)
    original = PROJECT_ROOT / "notebooks" / "02_silver.ipynb"
    copia = tmp_path / original.name
    shutil.copy(original, copia)
    bytes_original = original.read_bytes()

    with usando_banco(nome):  # o kernel herda o ambiente: lê o banco da config temporária
        notebooks.execute_notebook(copia, timeout=600, cwd=tmp_path)

    nb = nbformat.read(copia, as_version=4)
    saidas = [o for c in nb.cells if c.cell_type == "code" for o in c.get("outputs", [])]
    texto = json.dumps(saidas, ensure_ascii=False)
    assert not any(o.get("output_type") == "error" for o in saidas)
    assert all(c.get("execution_count") for c in nb.cells if c.cell_type == "code")
    for termo in ("obito_infantil", "1296", "nascido_vivo", "432", "agua_folhas_somam_total", "status **ok**"):
        assert termo in texto, termo
    assert database_exists(dataclasses.replace(banco_do_teste(), dbname=nome))
    assert (tmp_path / "data" / "reports" / "silver_qualidade.json").is_file()
    assert original.read_bytes() == bytes_original
