"""Dashboard, malha e Gold com geometria sobre o banco real (`make run`), marcados `integration`.

Cenários das specs de `openspec/changes/dashboard-streamlit/specs/`:
- `dashboard`: "Renderização sem erro" (AppTest sobre a Gold real), "KPIs do Pará" (371.017 / 1.087 / 2,93 / 3,97 =
  `resumo_uf` de `gold_qualidade.json`), "Taxas por quartil e por grupo" (todas as linhas das tabelas de H1, H2 e H3
  de `lauda/08_resultados_gold.md`), "Filtro não altera a Gold" (banco e impressão digital iguais antes e depois de
  filtrar na tela, e iguais a `lauda/reproducao.json`), "Mapa com os 144 municípios", "Aviso e análise seguinte";
- `modelo-silver`: "Uma geometria por município" (144 linhas, os mesmos códigos de `silver.municipio`) e
  "Serialização canônica" (texto canônico e tipo Polygon/MultiPolygon na Silver real);
- `camada-gold`: "Mapa no notebook" (cópia do `03_gold` executada: 144 contornos desenhados em cada painel).

Change `dashboard-apresentacao` (`openspec/changes/dashboard-apresentacao/specs/dashboard/spec.md`): "Conteúdo da
introdução", "Arquivos da Bronze listados" (11 arquivos, 7 fontes, 23.219.849 bytes), "Critério descritivo"
(H1 −0,48/+0,68 e H2 −1,10/−0,80, "não atendida"), "Critério de H3" (59,01/2,91 · 38,02/2,99 · 59,62/3,13),
"Textos sem números da Gold digitados" (marcadores 3,02/3,04, SINISA 116, sem informação 28), "Figuras renderizadas sem
linhas" e "Somente leitura do manifesto" sobre o manifesto e os arquivos reais da Bronze (sha256 e mtime).

Pulam com motivo claro se o banco do projeto (seção `database`) não tiver a Gold ou se os relatórios não existirem
(rode `make run`).
"""

from __future__ import annotations

import base64
import hashlib
import json
import shutil
from pathlib import Path
from typing import Any

import nbformat
import numpy as np
import pytest
from streamlit.testing.v1 import AppTest

from src.config import load_config
from src.dashboard import data
from src.gold.fingerprint import fingerprint_of_database
from src.silver.readers.malha import canonical_json
from src.utils import notebooks
from src.utils.db import DatabaseError, connect, table_names
from tests.conftest import PROJECT_ROOT

pytestmark = pytest.mark.integration

CONFIG = load_config(PROJECT_ROOT / "config.yaml")
BANCO = CONFIG.database
LAUDA_08 = PROJECT_ROOT / "lauda" / "08_resultados_gold.md"
MULT = CONFIG.gold.multiplicador_taxa


@pytest.fixture(scope="module", autouse=True)
def _exige_banco() -> None:
    try:
        with connect(BANCO, read_only=True) as con:
            if "fato_saneamento_mortalidade" not in table_names(con, "gold"):
                pytest.skip(f"{BANCO.label} sem o esquema gold (rode `make run`)")
    except DatabaseError as exc:
        pytest.skip(f"{BANCO.label} indisponível ({exc}); rode `make run`")
    if not CONFIG.gold_report_file.is_file():
        pytest.skip(f"{CONFIG.gold_report_file} não existe (rode `make run`)")


@pytest.fixture(autouse=True)
def _usa_o_banco_do_projeto(monkeypatch: pytest.MonkeyPatch) -> None:
    """Desfaz, nestes testes, o banco temporário do conftest: o app e os notebooks leem a Gold real."""
    monkeypatch.setenv("PGDATABASE", BANCO.dbname)


@pytest.fixture(scope="module")
def gold() -> data.GoldData:
    return data.load_gold(BANCO)


def _ptbr(texto: str) -> float:
    return float(texto.replace(".", "").replace(",", "."))


def _tabela_lauda(cabecalho_inicio: str) -> list[list[str]]:
    linhas = LAUDA_08.read_text(encoding="utf-8").splitlines()
    i = next(k for k, li in enumerate(linhas) if li.startswith(cabecalho_inicio))
    corpo = []
    for li in linhas[i + 2:]:
        if not li.startswith("|"):
            break
        corpo.append([c.strip() for c in li.strip().strip("|").split("|")])
    return corpo


# --- KPIs do Pará -----------------------------------------------------------------------------------------------


def test_dashboard__kpis_do_para__gold_real(gold: data.GoldData) -> None:
    resumo = json.loads(CONFIG.gold_report_file.read_text(encoding="utf-8"))["resumo_uf"]

    k = data.kpis(gold.municipios, MULT)

    assert (k["municipios"], k["nascidos_vivos"], k["obitos_pos_neonatal"], k["tx_pos_neonatal"],
            k["tx_neonatal_precoce"]) == (144, 371017, 1087, 2.93, 3.97)
    assert (k["nascidos_vivos"], k["obitos_pos_neonatal"], k["obitos_neonatal_precoce"], k["tx_pos_neonatal"],
            k["tx_neonatal_precoce"]) == (resumo["nascidos_vivos"], resumo["obitos_pos_neonatal"],
                                          resumo["obitos_neonatal_precoce"], resumo["tx_pos_neonatal_agregada"],
                                          resumo["tx_neonatal_precoce_agregada"])
    assert (data.fmt_int(k["nascidos_vivos"]), data.fmt_int(k["obitos_pos_neonatal"]),
            data.fmt_num(k["tx_pos_neonatal"]), data.fmt_num(k["tx_neonatal_precoce"])) == (
        "371.017", "1.087", "2,93", "3,97")


# --- Taxas por quartil e por grupo -------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "cabecalho, quartil, exposicao, q1, q4, dif_pos, dif_pre",
    [("| Quartil de `pct_dom_sem_rede_agua`", "quartil_sem_rede_agua", "pct_dom_sem_rede_agua", 3.03, 2.56, -0.48, 0.68),
     ("| Quartil de `pct_dom_esgoto_precario`", "quartil_esgoto_precario", "pct_dom_esgoto_precario", 3.34, 2.24,
      -1.10, -0.80)],
    ids=["H1_agua", "H2_esgoto"],
)
def test_dashboard__taxas_por_quartil_e_por_grupo__quartis_iguais_a_lauda_08(
    gold: data.GoldData, cabecalho: str, quartil: str, exposicao: str, q1: float, q4: float, dif_pos: float,
    dif_pre: float,
) -> None:
    tabela = data.taxas_por_quartil(gold.municipios, quartil, exposicao, MULT, CONFIG.gold.n_quantis)
    lauda = _tabela_lauda(cabecalho)

    assert len(lauda) == 4 and list(tabela["municipios"]) == [36, 36, 36, 36]
    for linha, (rotulo, faixa, nv, pos, pre) in zip(tabela.itertuples(index=False), lauda):
        assert rotulo.startswith(str(linha.quartil))
        assert linha.nascidos_vivos == int(nv.replace(".", ""))
        assert linha.tx_pos_neonatal == _ptbr(pos) and linha.tx_neonatal_precoce == _ptbr(pre)
        assert faixa == f"{data.fmt_num(linha.exposicao_min)}–{data.fmt_num(linha.exposicao_max)}"
    assert (tabela.iloc[0]["tx_pos_neonatal"], tabela.iloc[3]["tx_pos_neonatal"]) == (q1, q4)
    assert data.diferenca_extremos(tabela, "obitos_pos_neonatal", MULT) == dif_pos
    assert data.diferenca_extremos(tabela, "obitos_neonatal_precoce", MULT) == dif_pre


def test_dashboard__taxas_por_quartil_e_por_grupo__grupos_iguais_a_lauda_08(gold: data.GoldData) -> None:
    tabela = data.taxas_por_grupo(gold.municipios, gold.grupos, MULT)
    lauda = _tabela_lauda("| Grupo (`dim_tipo_prestador_agua`)")

    assert len(lauda) == len(tabela) == 5
    for linha, (grupo, n, mediana, nv, obitos, tx) in zip(tabela.itertuples(index=False), lauda):
        assert linha.descricao == grupo
        assert (linha.municipios, linha.nascidos_vivos, linha.obitos_pos_neonatal) == (
            int(n), int(nv.replace(".", "")), int(obitos.replace(".", "")))
        assert linha.tx_pos_neonatal == _ptbr(tx) and linha.mediana_pct_sem_rede_agua == _ptbr(mediana)
    cosanpa = tabela[tabela["descricao"] == "Companhia estadual (COSANPA)"].iloc[0]
    assert (cosanpa["municipios"], cosanpa["tx_pos_neonatal"]) == (51, 2.91)
    assert tabela["municipios"].sum() == 144


# --- Mapa com os 144 municípios e orientação --------------------------------------------------------------------


@pytest.mark.parametrize("coluna", [m.coluna for m in CONFIG.dashboard.metricas])
def test_dashboard__mapa_com_os_144_municipios__gold_real(gold: data.GoldData, coluna: str) -> None:
    colecao = data.feature_collection(gold.municipios, gold.geometrias, coluna)

    assert len(colecao["features"]) == 144
    assert [f["id"] for f in colecao["features"]] == sorted(gold.geometrias)
    valores = dict(zip(gold.municipios["cod_municipio"], gold.municipios[coluna]))
    for feature in colecao["features"]:
        assert feature["properties"][coluna] == valores[feature["id"]] and feature["properties"][coluna] is not None
    json.dumps(colecao, allow_nan=False)


def _area(anel: list[list[float]]) -> float:
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(anel, anel[1:])) / 2


def test_orientacao_d3_na_malha_real_nao_altera_a_gold(gold: data.GoldData) -> None:
    con = connect(BANCO, read_only=True)
    try:
        textos = dict(con.execute("SELECT cod_municipio, geometria_geojson FROM gold.dim_municipio").fetchall())
    finally:
        con.close()
    colecao = data.feature_collection(gold.municipios, gold.geometrias, "tx_mort_pos_neonatal")

    saida = data.orientacao_d3(colecao)

    for f_out in saida["features"]:
        geometria = f_out["geometry"]
        poligonos = [geometria["coordinates"]] if geometria["type"] == "Polygon" else geometria["coordinates"]
        for poligono in poligonos:
            assert _area(poligono[0]) < 0 and all(_area(b) > 0 for b in poligono[1:])
    for codigo, texto in textos.items():  # as geometrias lidas da Gold continuam idênticas ao texto gravado
        assert canonical_json(gold.geometrias[codigo]) == texto
        original = gold.geometrias[codigo]
        poligonos = [original["coordinates"]] if original["type"] == "Polygon" else original["coordinates"]
        assert all(_area(p[0]) > 0 for p in poligonos)  # malha do IBGE: externo anti-horário (RFC 7946)


# --- Silver e Gold com a malha real ------------------------------------------------------------------------------


def test_modelo_silver__uma_geometria_por_municipio__bronze_real() -> None:
    con = connect(BANCO, read_only=True)
    try:
        silver = dict(con.execute("SELECT cod_municipio, geometria_geojson FROM silver.municipio_geometria").fetchall())
        municipios = {r[0] for r in con.execute("SELECT cod_municipio FROM silver.municipio").fetchall()}
        gold_geo = dict(con.execute("SELECT cod_municipio, geometria_geojson FROM gold.dim_municipio").fetchall())
    finally:
        con.close()
    assert len(silver) == 144 and set(silver) == municipios
    assert gold_geo == silver  # a Gold copia a Silver byte a byte
    tipos = {}
    for texto in silver.values():
        objeto = json.loads(texto)
        assert texto == canonical_json(objeto)
        tipos[objeto["type"]] = tipos.get(objeto["type"], 0) + 1
    assert tipos == {"Polygon": 137, "MultiPolygon": 7}  # design: 137 Polygon e 7 MultiPolygon


def test_modelo_silver__serializacao_canonica__malha_real_igual_a_bronze() -> None:
    bronze = PROJECT_ROOT / "data" / "bronze" / "ibge_malha_municipal" / "ibge_malha_municipal.geojson"
    documento = json.loads(bronze.read_bytes())
    esperado = {f["properties"]["codarea"]: json.dumps(f["geometry"], sort_keys=True, separators=(",", ":"))
                for f in documento["features"]}
    con = connect(BANCO, read_only=True)
    try:
        silver = dict(con.execute("SELECT cod_municipio, geometria_geojson FROM silver.municipio_geometria").fetchall())
    finally:
        con.close()
    assert silver == esperado


# --- Tela sobre a Gold real -------------------------------------------------------------------------------------


def _app(config_path: str) -> None:
    from src.dashboard.app import main

    main(config_path)


def _decodifica(valor: Any) -> Any:
    if isinstance(valor, dict):
        if "bdata" in valor and "dtype" in valor:
            return np.frombuffer(base64.b64decode(valor["bdata"]), dtype=np.dtype(valor["dtype"])).tolist()
        return {k: _decodifica(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_decodifica(v) for v in valor]
    return valor


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def test_dashboard__renderizacao_sem_erro__gold_real() -> None:
    referencia = json.loads(CONFIG.reproducao.referencia.read_text(encoding="utf-8"))["hash_global"]
    sha_antes, fp_antes = data.assinatura_gold(BANCO), fingerprint_of_database(BANCO).hash_global

    at = AppTest.from_function(_app, args=(str(PROJECT_ROOT / "config.yaml"),), default_timeout=120)
    at.run()

    assert not at.exception and not at.error
    assert [(m.label, m.value) for m in at.tabs[0].metric] == [
        ("Municípios", "144"), ("Nascidos vivos", "371.017"), ("Óbitos pós-neonatais", "1.087"),
        ("Taxa pós-neonatal", "2,93"), ("Taxa neonatal precoce", "3,97")]
    assert [t.label for t in at.tabs] == ["Introdução", "Dados e ligações", "H1 — Água", "H2 — Esgoto",
                                          "H3 — Prestador de água", "Municípios"]
    figuras = [_decodifica(json.loads(el.proto.spec)) for el in at.get("plotly_chart")]
    mapa = next(f for f in figuras if any(t["type"] == "choropleth" for t in f["data"]))
    assert len([t for t in mapa["data"] if t["type"] == "choropleth"][-1]["geojson"]["features"]) == 144
    configs = [json.loads(el.proto.config) for el in at.get("plotly_chart")]
    assert all(c.get("topojsonURL") == "app/static/" for c, f in zip(configs, figuras)
               if any(t["type"] == "choropleth" for t in f["data"]))
    barras = [f for f in figuras if [t.get("name") for t in f["data"] if t["type"] == "bar"]
              == ["Pós-neonatal (28–364 dias)", "Neonatal precoce (0–6 dias, contraste)"]]
    assert [round(y, 2) for y in barras[0]["data"][0]["y"]] == [3.03, 3.50, 2.52, 2.56]
    assert [round(y, 2) for y in barras[1]["data"][0]["y"]] == [3.34, 2.50, 2.66, 2.24]
    assert ("Q4 − Q1, taxa pós-neonatal", "−0,48") in [(m.label, m.value) for m in at.metric]
    assert ("Q4 − Q1, taxa pós-neonatal", "−1,10") in [(m.label, m.value) for m in at.metric]
    infos = [i.value for i in at.info]
    for h in ("H1", "H2", "H3"):
        assert any(f"Análise seguinte ({h})" in i and len(i) > 120 for i in infos), h
    assert any("sub-registro" in w.value for w in at.warning)
    assert any(referencia in c.value and "idêntica à referência" in c.value for c in at.caption)

    # Filtro não altera a Gold: grupo COSANPA e mínimo de 1.000 nascidos vivos
    at.multiselect(key="filtro_grupos").set_value([1]).run()
    at.slider(key="filtro_nv").set_value(1000).run()

    assert not at.exception
    sel = data.filtrar(data.load_gold(BANCO).municipios, [1], 1000)
    assert (("Municípios selecionados", f"{len(sel)} de 144") in [(m.label, m.value) for m in at.metric])
    assert at.get("download_button")[0].proto.label == f"Baixar CSV ({len(sel)} municípios)"
    assert [(m.label, m.value) for m in at.tabs[0].metric][3] == ("Taxa pós-neonatal", "2,93")  # Pará, sem filtro
    assert data.assinatura_gold(BANCO) == sha_antes
    assert fingerprint_of_database(BANCO).hash_global == fp_antes == referencia


# --- Mapa no notebook (execução) ---------------------------------------------------------------------------------


def test_camada_gold__mapa_no_notebook__144_contornos(tmp_path: Path) -> None:
    """Executa uma cópia do `03_gold` (diretório de trabalho na raiz, banco real em somente leitura) com uma célula a
    mais no fim que confere os contornos desenhados na Figura 6."""
    original = PROJECT_ROOT / "notebooks" / "03_gold.ipynb"
    copia = tmp_path / original.name
    shutil.copy(original, copia)
    nb = nbformat.read(copia, as_version=4)
    nb.cells.append(nbformat.v4.new_code_cell(
        "from matplotlib.collections import PatchCollection as _PC\n"
        "_colecoes = [c for e in eixos for c in e.collections if isinstance(c, _PC)]\n"
        "assert len(_colecoes) == len(MAPAS) == 3, len(_colecoes)\n"
        "assert all(len(c.get_paths()) == 144 for c in _colecoes)\n"
        "assert len(contornos) == 144 and set(contornos) == set(fato['cod_municipio'])\n"
        "assert all(len(c.get_array()) == 144 for c in _colecoes)\n"
        "print('MAPA_OK', len(contornos))\n"))
    nbformat.write(nb, copia)
    sha_antes = data.assinatura_gold(BANCO)

    notebooks.execute_notebook(copia, timeout=600, cwd=PROJECT_ROOT)

    executado = nbformat.read(copia, as_version=4)
    saidas = [o for c in executado.cells if c.cell_type == "code" for o in c.get("outputs", [])]
    assert not any(o.get("output_type") == "error" for o in saidas)
    assert any("MAPA_OK 144" in (o.get("text") or "") for o in saidas)
    mapa = next(c for c in executado.cells if c.cell_type == "code" and "geometria_geojson" in c.source)
    assert any("image/png" in o.get("data", {}) for o in mapa.get("outputs", []))
    assert data.assinatura_gold(BANCO) == sha_antes


# --- Change dashboard-apresentacao: seções da apresentação sobre a Gold e a Bronze reais --------------------------

MANIFESTO_REAL = CONFIG.paths.bronze / "manifest.json"
INTRO, DADOS, H1, H2, H3, MUNICIPIOS = range(6)
PALAVRAS_PROIBIDAS = ("confirmad", "refutad", "significativ")


def _sha_mtime(path: Path) -> tuple[str, int]:
    return _sha(path), path.stat().st_mtime_ns


def _bronze_real() -> dict[str, tuple[str, int]]:
    return {str(p): _sha_mtime(p) for p in sorted(CONFIG.paths.bronze.rglob("*")) if p.is_file()}


def _html(no: Any) -> str:
    return "\n".join(m.value for m in no.markdown)


def _metricas(no: Any) -> dict[str, str]:
    return {m.label: m.value for m in no.metric}


def _figura(no: Any, chave: str) -> dict[str, Any]:
    achadas = [el for el in no.get("plotly_chart") if el.proto.id.endswith(f"-{chave}")]
    assert len(achadas) == 1, chave
    return _decodifica(json.loads(achadas[0].proto.spec))


def _alerta_criterio(no: Any) -> str:
    alertas = [m.value for m in no.markdown if "Parte descritiva do critério de lauda/01_objetivo_e_recorte.md" in m.value]
    assert len(alertas) == 1
    return alertas[0]


@pytest.fixture(scope="module")
def tela_real() -> Any:
    """Uma renderização da Gold real, sem interação; o manifesto e a Bronze reais conferidos antes e depois."""
    if not MANIFESTO_REAL.is_file():
        pytest.skip(f"{MANIFESTO_REAL} não existe (rode `make run`)")
    antes = _bronze_real()
    at = AppTest.from_function(_app, args=(str(PROJECT_ROOT / "config.yaml"),), default_timeout=120)
    at.run()
    assert not at.exception and not at.error
    yield at
    assert _bronze_real() == antes


def test_dashboard__conteudo_da_introducao__gold_real(tela_real: Any) -> None:
    intro = tela_real.tabs[INTRO]
    pagina = _html(intro)
    assert _metricas(intro) == {"Municípios": "144", "Nascidos vivos": "371.017", "Óbitos pós-neonatais": "1.087",
                                "Taxa pós-neonatal": "2,93", "Taxa neonatal precoce": "3,97"}
    assert CONFIG.dashboard.pergunta.split(",")[0] in pagina  # a pergunta central do config.yaml
    for h, apresentador in (("H1", "Ramon Silva de Souza"), ("H2", "Thiago Gomes Beltrão Pamplona"),
                            ("H3", "Davi Pimentel Costa")):
        assert CONFIG.dashboard.hipoteses[h][:40] in pagina.replace("&quot;", '"')
        assert f'<div class="hip-quem">Apresenta: {apresentador}</div>' in pagina
    mapa = [t for t in _figura(intro, "mapa")["data"] if t["type"] == "choropleth"][-1]
    assert len(mapa["geojson"]["features"]) == 144
    assert any("sub-registro" in w.value for w in intro.warning)
    assert "Apresenta: Rafael da Cruz Diniz" in intro.markdown[0].value
    assert "Apresenta: Rafael da Cruz Diniz" in tela_real.tabs[DADOS].markdown[0].value


def test_dashboard__arquivos_da_bronze_listados__na_tela_real(tela_real: Any) -> None:
    manifesto = json.loads(MANIFESTO_REAL.read_text(encoding="utf-8"))
    aba = tela_real.tabs[DADOS]
    metricas = _metricas(aba)

    assert (metricas["Fontes"], metricas["Arquivos brutos"], metricas["Tamanho total (bytes)"]) == (
        "7", "11", "23.219.849")
    assert sum(e["size_bytes"] for e in manifesto) == 23_219_849 and len(manifesto) == 11
    tabelas = [df.value for df in aba.dataframe if "Arquivo" in df.value.columns]
    assert sorted(a for t in tabelas for a in t["Arquivo"]) == sorted(e["filename"] for e in manifesto)
    assert not aba.warning  # manifesto real íntegro: nenhuma entrada omitida
    chave = next(df.value for df in aba.dataframe if "Campo do código IBGE" in df.value.columns)
    cobertos = dict(zip(chave["Fonte"], chave["Municípios cobertos"]))
    assert cobertos["sinisa2023"] == "116 de 144"
    assert {v for f, v in cobertos.items() if f != "sinisa2023"} == {"144 de 144"}
    dot = aba.get("graphviz_chart")[0].proto.spec
    assert 'label="Codigo do IBGE → cod_municipio"' in dot and 'label="D1C → cod_municipio"' in dot


@pytest.mark.parametrize("aba, dif_pos, dif_pre", [(H1, "−0,48", "+0,68"), (H2, "−1,10", "−0,80")],
                         ids=["H1", "H2"])
def test_dashboard__criterio_descritivo__gold_real(tela_real: Any, aba: int, dif_pos: str, dif_pre: str) -> None:
    secao = tela_real.tabs[aba]
    alerta = _alerta_criterio(secao)

    assert 'class="alert alert-secondary"' in alerta
    assert "não atendida — hipótese não sustentada descritivamente" in alerta
    assert f"Q4 − Q1 pós-neonatal: <b>{dif_pos}</b> · Q4 − Q1 neonatal precoce: <b>{dif_pre}</b>" in alerta
    assert "Avaliado sobre os 144 municípios do Pará (sem filtro)." in alerta
    metricas = _metricas(secao)
    assert (metricas["Q4 − Q1, taxa pós-neonatal"], metricas["Q4 − Q1, taxa neonatal precoce"]) == (dif_pos, dif_pre)
    texto = (_html(secao) + "".join(i.value for i in secao.info)).lower()
    assert not any(p in texto for p in PALAVRAS_PROIBIDAS)


def test_dashboard__criterio_de_h3__gold_real(tela_real: Any) -> None:
    secao = tela_real.tabs[H3]
    alerta = _alerta_criterio(secao)

    assert "não atendida — hipótese não sustentada descritivamente" in alerta
    for linha in ("Companhia estadual (COSANPA): mediana <b>59,01</b> % · taxa <b>2,91</b>",
                  "Serviço municipal: mediana <b>38,02</b> % · taxa <b>2,99</b>",
                  "Empresa privada: mediana <b>59,62</b> % · taxa <b>3,13</b>"):
        assert linha in alerta, linha
    metricas = _metricas(secao)
    assert metricas["Taxa pós-neonatal — Companhia estadual (COSANPA)"] == "2,91"
    assert metricas["Maior taxa entre os outros"] == "3,13"  # Empresa privada
    assert metricas["Maior mediana entre os outros"] == "59,62"
    assert not any(p in _html(secao).lower() for p in PALAVRAS_PROIBIDAS)


def test_dashboard__textos_sem_numeros_da_gold_digitados__marcadores_reais(gold: data.GoldData,
                                                                           tela_real: Any) -> None:
    valores = data.marcadores(gold, CONFIG)
    assert (valores["agua_taxa_quartil_maior_sem_ele"], valores["esgoto_taxa_quartil_maior_sem_ele"]) == ("3,02", "3,04")
    assert (valores["maior_municipio"], valores["maior_municipio_taxa_pos"]) == ("Belém", "4,28")
    assert (valores["sinisa_cobertos"], valores["sem_informacao"], valores["mais_de_um"]) == ("116", "28", "1")
    lauda = LAUDA_08.read_text(encoding="utf-8")
    assert "Sem Belém a taxa do Q2 cai para 3,02" in lauda and "sem Belém a taxa do Q1 cai para 3,04" in lauda
    dados = " ".join(_html(tela_real.tabs[DADOS]).split())  # regras de ligação: marcadores preenchidos
    assert "(28 municípios)" in dados and "116 de 144 municípios" in dados and "{" not in dados.replace("{ ", "")


def test_dashboard__figuras_renderizadas_sem_linhas__gold_real(tela_real: Any) -> None:
    figuras = [_decodifica(json.loads(el.proto.spec)) for el in tela_real.get("plotly_chart")]
    assert len(figuras) == 17
    for figura in figuras:
        assert not figura["layout"].get("shapes") and "yaxis2" not in figura["layout"]
        for traco in figura["data"]:
            assert traco.get("type") in {"choropleth", "bar", "scatter", "pie"}
            if traco["type"] == "pie":
                assert traco.get("hole", 0) >= 0.5  # só rosca
            if traco["type"] == "scatter":
                assert traco.get("mode") == "markers"


def test_dashboard__somente_leitura_do_manifesto__real(tela_real: Any) -> None:
    antes = _bronze_real()
    at = AppTest.from_function(_app, args=(str(PROJECT_ROOT / "config.yaml"),), default_timeout=120)
    at.run()
    at.multiselect(key="filtro_grupos").set_value([1, 2]).run()
    assert not at.exception
    assert _bronze_real() == antes and MANIFESTO_REAL.is_file()
