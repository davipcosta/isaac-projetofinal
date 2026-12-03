"""Tela do dashboard (`src/dashboard/app.py`) com `streamlit.testing.v1.AppTest` e inspeção estática, offline.

Cenários da spec `openspec/changes/dashboard-streamlit/specs/dashboard/spec.md` cobertos aqui sobre um warehouse
**sintético** (`tests/dashboard_support.py`; a Gold real está em `tests/integration/test_dashboard_real.py`):
"Renderização sem erro", "Somente Gold" (estático e dinâmico: sem rede pela guarda `_bloqueia_rede` do conftest,
`read_only=True`, conexão fechada, sem escrita, mapa sem `choropleth_map`/`mapbox`, `.streamlit/config.toml`),
"Banco ausente", "KPIs do Pará", "Filtro não altera a Gold", "Mapa com os 144 municípios" (na tela), "Contraste
neonatal precoce em H1 e H2", "Ficha do município", "Download da tabela", "Sem inferência" e "Aviso e análise
seguinte". Mais: a topologia-base do mapa vem do próprio app (`topojsonURL` local, decisão 62), não da CDN do Plotly.
"""

from __future__ import annotations

import ast
import base64
import hashlib
import json
import math
import re
import tomllib
from collections.abc import Iterator
from fractions import Fraction
from pathlib import Path
from typing import Any

import duckdb
import numpy as np
import pytest
from streamlit.runtime.memory_media_file_storage import MemoryMediaFileStorage
from streamlit.testing.v1 import AppTest

from src.dashboard import CONFIG_ENV_VAR, data
from src.gold.fingerprint import fingerprint_of_warehouse
from tests.conftest import PROJECT_ROOT
from tests.dashboard_support import DashboardEnv, build_dashboard_env, half_up, muns_144, muns_sinteticos, somas

DASHBOARD_DIR = PROJECT_ROOT / "src" / "dashboard"
FONTES_PY = sorted(DASHBOARD_DIR.glob("*.py"))
STREAMLIT_TOML = PROJECT_ROOT / ".streamlit" / "config.toml"
TIMEOUT = 60


def _app(config_path: str) -> None:
    """Script do AppTest (precisa ser autocontido: o Streamlit executa só o corpo desta função)."""
    from src.dashboard.app import main

    main(config_path)


def _rodar(config_path: Path) -> AppTest:
    at = AppTest.from_function(_app, args=(str(config_path),), default_timeout=TIMEOUT)
    at.run()
    return at


def _ptbr(valor: float, casas: int = 2) -> str:
    """Formatação pt-BR escrita aqui (oráculo independente de `data.fmt_num`)."""
    return f"{valor:,.{casas}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _metricas(at: AppTest) -> list[tuple[str, str]]:
    return [(m.label, m.value) for m in at.metric]


def _decodifica(valor: Any) -> Any:
    """Desfaz a codificação binária do Plotly 6+ (`{"dtype": "f8", "bdata": <base64>}`) em listas Python."""
    if isinstance(valor, dict):
        if "bdata" in valor and "dtype" in valor:
            matriz = np.frombuffer(base64.b64decode(valor["bdata"]), dtype=np.dtype(valor["dtype"]))
            if "shape" in valor:
                matriz = matriz.reshape([int(x) for x in str(valor["shape"]).split(",")])
            return [None if isinstance(x, float) and math.isnan(x) else x for x in matriz.tolist()]
        return {k: _decodifica(v) for k, v in valor.items()}
    if isinstance(valor, list):
        return [_decodifica(v) for v in valor]
    return valor


def _figuras(at: AppTest) -> list[dict[str, Any]]:
    return [_decodifica(json.loads(el.proto.spec)) for el in at.get("plotly_chart")]


def _configs_plotly(at: AppTest) -> list[dict[str, Any]]:
    return [json.loads(el.proto.config) for el in at.get("plotly_chart")]


def _mapas(at: AppTest) -> list[dict[str, Any]]:
    return [f for f in _figuras(at) if any(t.get("type") == "choropleth" for t in f["data"])]


def _textos(at: AppTest) -> str:
    partes = [m.value for m in at.markdown] + [c.value for c in at.caption] + [w.value for w in at.warning]
    partes += [i.value for i in at.info] + [e.value for e in at.error] + [t.value for t in at.title]
    return "\n".join(str(p) for p in partes)


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> DashboardEnv:
    return build_dashboard_env(tmp_path_factory.mktemp("app"), muns_sinteticos(), titulo="Painel sintético de teste")


@pytest.fixture(scope="module")
def gold(env: DashboardEnv) -> data.GoldData:
    return data.load_gold(env.config.paths.warehouse)


@pytest.fixture
def at(env: DashboardEnv) -> AppTest:
    return _rodar(env.config_path)


# --- Renderização sem erro --------------------------------------------------------------------------------------


def test_dashboard__renderizacao_sem_erro__gold_sintetica(at: AppTest, env: DashboardEnv) -> None:
    assert not at.exception, at.exception
    assert not at.error
    assert [t.value for t in at.title] == ["Painel sintético de teste"]  # o config.yaml passado a main() é o usado
    rotulos = [t.label for t in at.tabs]
    assert [r.split(" ·")[0] for r in rotulos[:3]] == ["H1", "H2", "H3"]
    assert any("Tabela de municípios" in r for r in rotulos) and any("Ficha" in r for r in rotulos)
    assert len(_mapas(at)) >= 1  # mapa principal (e o da ficha)
    assert len(at.dataframe) >= 1 and len(at.get("download_button")) == 1
    labels = [m[0] for m in _metricas(at)]
    for kpi in ("Nascidos vivos", "Óbitos pós-neonatais", "Taxa pós-neonatal", "Taxa neonatal precoce"):
        assert kpi in labels


def test_dashboard__kpis_do_para__na_tela(at: AppTest, env: DashboardEnv) -> None:
    s = somas(env.muns)
    tx_pos = half_up(Fraction(s["obitos_pos_neonatal"] * 1000, s["nascidos_vivos"]))
    tx_pre = half_up(Fraction(s["obitos_neonatal_precoce"] * 1000, s["nascidos_vivos"]))

    topo = _metricas(at)[:5]

    assert topo == [("Municípios", "12"), ("Nascidos vivos", _ptbr(s["nascidos_vivos"], 0)),
                    ("Óbitos pós-neonatais", _ptbr(s["obitos_pos_neonatal"], 0)),
                    ("Taxa pós-neonatal", _ptbr(tx_pos)), ("Taxa neonatal precoce", _ptbr(tx_pre))]


def test_dashboard__mapa_na_tela_com_todos_os_municipios(at: AppTest, gold: data.GoldData) -> None:
    mapa = _mapas(at)[0]
    traces = [t for t in mapa["data"] if t["type"] == "choropleth"]
    locais = [loc for t in traces for loc in t["locations"]]
    assert sorted(locais) == sorted(gold.municipios["cod_municipio"])  # cada município uma vez
    principal = traces[-1]
    assert len(principal["geojson"]["features"]) == 12
    assert [f["id"] for f in principal["geojson"]["features"]] == principal["locations"]
    valores = dict(zip(gold.municipios["cod_municipio"], gold.municipios["tx_mort_pos_neonatal"]))
    for codigo, z in zip(principal["locations"], principal["z"]):
        assert (z is None and math.isnan(valores[codigo])) or z == valores[codigo]
    assert "geo" in mapa["layout"] and "mapbox" not in mapa["layout"] and "map" not in mapa["layout"]


def test_dashboard__mapa_com_os_144_municipios__na_tela(tmp_path: Path) -> None:
    env144 = build_dashboard_env(tmp_path, muns_144())
    at = _rodar(env144.config_path)

    assert not at.exception
    principal = [t for t in _mapas(at)[0]["data"] if t["type"] == "choropleth"][-1]
    assert len(principal["geojson"]["features"]) == len(set(principal["locations"])) == 144


@pytest.mark.parametrize("coluna", ["tx_mort_neonatal_precoce", "pct_dom_sem_rede_agua", "pct_dom_esgoto_precario"])
def test_metrica_do_mapa_selecionavel(at: AppTest, gold: data.GoldData, coluna: str) -> None:
    radio = next(r for r in at.radio if r.label.startswith("Métrica do mapa"))
    assert radio.options and len(radio.options) == 4

    radio.set_value(coluna).run()

    assert not at.exception
    principal = [t for t in _mapas(at)[0]["data"] if t["type"] == "choropleth"][-1]
    esperado = dict(zip(gold.municipios["cod_municipio"], gold.municipios[coluna]))
    assert [None if math.isnan(esperado[c]) else esperado[c] for c in principal["locations"]] == principal["z"]


# --- A topologia-base do mapa é local (decisão 62) --------------------------------------------------------------


def test_mapa_usa_a_topologia_local_e_nao_a_cdn(at: AppTest, env: DashboardEnv) -> None:
    configs = [c for c, f in zip(_configs_plotly(at), _figuras(at)) if any(t.get("type") == "choropleth"
                                                                           for t in f["data"])]
    assert configs, "nenhum mapa renderizado"
    for config in configs:
        assert config["topojsonURL"] == env.config.dashboard.topojson_url == "app/static/"
        assert "cdn" not in json.dumps(config) and not config["topojsonURL"].startswith(("http:", "https:", "//"))
    for mapa in _mapas(at):
        geo = mapa["layout"]["geo"]
        # o plotly.js busca <topojsonURL><scope>_<resolution>m.json (padrão: world e 110)
        nome = f"{geo.get('scope', 'world').replace(' ', '-')}_{geo.get('resolution', 110)}m.json"
        arquivo = DASHBOARD_DIR / "static" / nome
        assert arquivo.is_file(), f"topologia {nome} não está em src/dashboard/static/"
        topologia = json.loads(arquivo.read_text(encoding="utf-8"))
        assert topologia["type"] == "Topology" and topologia["arcs"] == [] and topologia["objects"] == {}
        assert geo.get("visible") is False and geo.get("fitbounds") == "locations"


def test_streamlit_serve_a_pasta_static_do_app() -> None:
    """`server.enableStaticServing` publica `<pasta do script>/static/` em `app/static/` — a pasta do script de
    `make dashboard` é `src/dashboard/`, onde está a topologia."""
    toml = tomllib.loads(STREAMLIT_TOML.read_text(encoding="utf-8"))
    assert toml["server"]["enableStaticServing"] is True
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")
    assert re.search(r"^dashboard:\n\t\$\(STREAMLIT\) run src/dashboard/app\.py$", makefile, re.MULTILINE)
    assert (DASHBOARD_DIR / "static" / "world_110m.json").is_file()


def test_versao_do_plotly_js_do_streamlit_aceita_topojsonurl() -> None:
    """O plotly.js empacotado pelo Streamlit lê `topojsonURL` da config e monta `<url>/<scope>_<res>m.json`; o padrão
    seria a CDN (`cdn.plot.ly`), que o dashboard substitui."""
    import streamlit

    bundles = list((Path(streamlit.__file__).parent / "static").rglob("PlotlyChart*.js"))
    assert bundles
    js = "\n".join(b.read_text(encoding="utf-8", errors="replace") for b in bundles)
    assert "topojsonURL:e._context.topojsonURL" in js
    assert "getTopojsonName=function(e){return[e.scope.replace(/ /g,`-`),`_`,e.resolution.toString(),`m`]" in js
    assert "cdn.plot.ly" in js  # o padrão que precisa ser trocado


# --- Filtros ----------------------------------------------------------------------------------------------------


def test_dashboard__filtro_nao_altera_a_gold__na_tela(at: AppTest, env: DashboardEnv, gold: data.GoldData) -> None:
    banco = env.config.paths.warehouse
    sha, fp = _sha(banco), fingerprint_of_warehouse(banco).hash_global
    kpis_antes = _metricas(at)[:5]

    at.multiselect(key="filtro_grupos").set_value([1, 3]).run()
    at.slider(key="filtro_nv").set_value(700).run()

    assert not at.exception
    selecionados = gold.municipios[gold.municipios["id_tipo_prestador"].isin([1, 3])
                                   & (gold.municipios["nascidos_vivos"] >= 700)]
    assert sorted(selecionados["cod_municipio"]) == ["1510003", "1510004", "1510009", "1510010"]  # Marabá: 607 NV
    assert ("Municípios selecionados", "4 de 12") in _metricas(at)
    assert _metricas(at)[:5] == kpis_antes  # KPIs do topo continuam os do Pará inteiro
    traces = [t for t in _mapas(at)[0]["data"] if t["type"] == "choropleth"]
    assert sorted(traces[-1]["locations"]) == sorted(selecionados["cod_municipio"])  # escala só nos selecionados
    assert len(traces) == 2 and len(traces[0]["locations"]) == 8  # os demais desenhados em cinza
    assert len(set(traces[0]["z"])) == 1
    assert at.get("download_button")[0].proto.label == "Baixar CSV (4 municípios)"
    # quartis de H1 continuam os da Gold (n por quartil = contagem dos quartis gravados entre os selecionados)
    contagens = selecionados["quartil_sem_rede_agua"].value_counts().to_dict()
    texto = json.dumps(_figuras(at), ensure_ascii=False)
    for q in (1, 2, 3, 4):
        n = contagens.get(q, 0)
        assert (f"n = {n}" in texto) if n else (f"<b>Q{q}</b><br>sem municípios" in texto)
    assert _sha(banco) == sha and fingerprint_of_warehouse(banco).hash_global == fp


def test_filtro_que_esvazia_a_selecao_nao_quebra(at: AppTest) -> None:
    at.multiselect(key="filtro_grupos").set_value([]).run()

    assert not at.exception
    assert ("Municípios selecionados", "0 de 12") in _metricas(at)
    assert any("Nenhum município" in i.value for i in at.info)
    assert at.get("download_button")[0].proto.label == "Baixar CSV (0 municípios)"


# --- Contraste neonatal precoce em H1 e H2 -----------------------------------------------------------------------


def test_dashboard__contraste_neonatal_precoce_em_h1_e_h2(at: AppTest, env: DashboardEnv) -> None:
    con = duckdb.connect(str(env.config.paths.warehouse), read_only=True)
    try:
        linhas = con.execute("SELECT quartil_sem_rede_agua, quartil_esgoto_precario, nascidos_vivos, "
                             "obitos_pos_neonatal, obitos_neonatal_precoce FROM gold.fato_saneamento_mortalidade").fetchall()
    finally:
        con.close()
    barras = [f for f in _figuras(at)
              if [t.get("name") for t in f["data"] if t["type"] == "bar"] == [
                  "Pós-neonatal (28–364 dias)", "Neonatal precoce (0–6 dias, contraste)"]]

    assert len(barras) == 2  # H1 e H2
    for figura, indice in zip(barras, (0, 1)):
        assert figura["layout"]["barmode"] == "group"  # lado a lado
        pos, pre = figura["data"][0], figura["data"][1]
        for q in range(1, 5):
            grupo = [li for li in linhas if li[indice] == q]
            nv = sum(li[2] for li in grupo)
            assert pos["y"][q - 1] == half_up(Fraction(sum(li[3] for li in grupo) * 1000, nv))
            assert pre["y"][q - 1] == half_up(Fraction(sum(li[4] for li in grupo) * 1000, nv))
    assert sum(1 for m in _metricas(at) if m[0].startswith("Q4 − Q1, taxa neonatal precoce")) == 2


def test_h3_mostra_o_n_de_cada_grupo(at: AppTest) -> None:
    texto = json.dumps(_figuras(at), ensure_ascii=False)
    for n in (4, 2, 1):
        assert f"<b>n = {n}</b>" in texto


# --- Ficha do município -----------------------------------------------------------------------------------------


def test_dashboard__ficha_do_municipio__na_tela(at: AppTest, gold: data.GoldData) -> None:
    caixa = at.selectbox(key="ficha_municipio")
    assert caixa.value == "1510011" and len(caixa.options) == 12  # padrão: mais nascidos vivos (Bragança)

    caixa.set_value("1510001").run()

    assert not at.exception
    assert any(m.value == "### Belém" for m in at.markdown)
    f = data.ficha(gold.municipios, "1510001")
    metricas = dict(_metricas(at)[-8:])
    assert metricas["Nascidos vivos"] == _ptbr(f["nascidos_vivos"], 0)
    assert metricas["Óbitos pós-neonatais"] == _ptbr(f["obitos_pos_neonatal"], 0)
    assert metricas["Taxa pós-neonatal"] == _ptbr(f["tx_mort_pos_neonatal"])
    assert metricas["Taxa neonatal precoce"] == _ptbr(f["tx_mort_neonatal_precoce"])
    assert metricas["Sem rede de água"] == f"{_ptbr(f['pct_dom_sem_rede_agua'])}%"
    assert metricas["Esgoto precário"] == f"{_ptbr(f['pct_dom_esgoto_precario'])}%"
    assert metricas["Quartis água · esgoto"] == f"Q{f['quartil_sem_rede_agua']} · Q{f['quartil_esgoto_precario']}"
    assert any(f["grupo_prestador"] in c.value for c in at.caption)
    assert any("taxa instável" in w.value for w in at.warning)  # 307 nascidos vivos < 1.000


def test_ficha_de_municipio_sem_nascidos_vivos(at: AppTest) -> None:
    at.selectbox(key="ficha_municipio").set_value("1510012").run()

    assert not at.exception
    metricas = dict(_metricas(at)[-8:])
    assert metricas["Taxa pós-neonatal"] == "—" and metricas["Nascidos vivos"] == "0"


# --- Download da tabela -----------------------------------------------------------------------------------------


@pytest.fixture
def arquivos_baixaveis(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[bytes, str, str | None]]]:
    """Captura os bytes que o app entrega ao Streamlit para download (o armazenamento de mídia do AppTest)."""
    capturados: list[tuple[bytes, str, str | None]] = []
    real = MemoryMediaFileStorage.load_and_get_id

    def capturar(self, path_or_data, mimetype, kind, filename=None):  # type: ignore[no-untyped-def]
        if isinstance(path_or_data, bytes) and mimetype == "text/csv":
            capturados.append((path_or_data, mimetype, filename))
        return real(self, path_or_data, mimetype, kind, filename)

    monkeypatch.setattr(MemoryMediaFileStorage, "load_and_get_id", capturar)
    yield capturados


def test_dashboard__download_da_tabela__na_tela(env: DashboardEnv, gold: data.GoldData,
                                                arquivos_baixaveis: list[tuple[bytes, str, str | None]]) -> None:
    at = _rodar(env.config_path)
    at.multiselect(key="filtro_grupos").set_value([2, 3]).run()

    assert not at.exception
    conteudo, mime, nome = arquivos_baixaveis[-1]
    linhas = conteudo.decode("utf-8").splitlines()
    cabecalho = linhas[0].split(",")
    assert cabecalho == list(data.COLUNAS_TABELA) and not any("geometria" in c for c in cabecalho)
    esperados = gold.municipios[gold.municipios["id_tipo_prestador"].isin([2, 3])]
    assert len(linhas) - 1 == len(esperados) == 6
    assert sorted(li.split(",")[0] for li in linhas[1:]) == sorted(esperados["cod_municipio"])
    assert nome and nome.endswith(".csv") and mime == "text/csv"
    exibida = at.dataframe[-1].value
    assert list(exibida.columns) == cabecalho and len(exibida) == 6


def test_busca_na_tabela_filtra_o_csv(env: DashboardEnv,
                                      arquivos_baixaveis: list[tuple[bytes, str, str | None]]) -> None:
    at = _rodar(env.config_path)
    at.text_input(key="busca_tabela").input("belem").run()

    linhas = arquivos_baixaveis[-1][0].decode("utf-8").splitlines()
    assert len(linhas) == 2 and linhas[1].startswith("1510001,Belém,")
    assert at.get("download_button")[0].proto.label == "Baixar CSV (1 municípios)"


# --- Aviso e análise seguinte -----------------------------------------------------------------------------------


def test_dashboard__aviso_e_analise_seguinte__na_tela(at: AppTest, env: DashboardEnv) -> None:
    avisos = [w.value for w in at.warning]
    assert env.config.dashboard.aviso in avisos
    assert any("sub-registro" in a and "Taxas registradas" in a for a in avisos)
    analises = data.analise_seguinte(env.config.dashboard.resultados_gold)
    infos = [i.value for i in at.info]
    for h in ("H1", "H2", "H3"):
        texto = next((i for i in infos if f"Análise seguinte ({h})" in i), None)
        assert texto is not None, h
        assert analises[h] and analises[h] in texto
    assert not any("não encontrado em lauda/08" in w for w in avisos)


def test_analise_seguinte_ausente_vira_aviso_e_nao_erro(env: DashboardEnv, tmp_path: Path) -> None:
    md = tmp_path / "08.md"
    md.write_text("**Análise seguinte (H1):** só H1.\n", encoding="utf-8")
    texto = env.config_path.read_text(encoding="utf-8").replace(
        str(env.config.dashboard.resultados_gold), str(md))
    assert str(md) in texto
    cfg = tmp_path / "config.yaml"
    cfg.write_text(texto.replace("data/warehouse.duckdb", str(env.config.paths.warehouse)), encoding="utf-8")

    at = _rodar(cfg)

    assert not at.exception
    assert any("Análise seguinte (H1)" in i.value and "só H1." in i.value for i in at.info)
    faltando = [w.value for w in at.warning if "não encontrado" in w.value]
    assert len(faltando) == 2 and "(H2)" in faltando[0] and "(H3)" in faltando[1]


def test_rodape_mostra_o_hash_atual(at: AppTest, env: DashboardEnv) -> None:
    hash_atual = fingerprint_of_warehouse(env.config.paths.warehouse).hash_global
    assert any(hash_atual in c.value for c in at.caption)


# --- Banco ausente ----------------------------------------------------------------------------------------------


def _config_com_banco(env: DashboardEnv, destino: Path, banco: Path) -> Path:
    texto = env.config_path.read_text(encoding="utf-8").replace("data/warehouse.duckdb", str(banco))
    assert str(banco) in texto
    cfg = destino / "config.yaml"
    cfg.write_text(texto, encoding="utf-8")
    return cfg


def _assert_orienta_make_run(at: AppTest) -> None:
    assert not at.exception, at.exception
    erros = [e.value for e in at.error]
    assert len(erros) == 1 and "make run" in erros[0]
    texto = _textos(at)
    assert "Traceback" not in texto and 'File "' not in texto
    assert not at.metric and not at.tabs and not at.get("plotly_chart")


def test_dashboard__banco_ausente(env: DashboardEnv, tmp_path: Path) -> None:
    banco = tmp_path / "nao_existe" / "warehouse.duckdb"
    at = _rodar(_config_com_banco(env, tmp_path, banco))

    _assert_orienta_make_run(at)
    assert not banco.exists() and not banco.parent.exists()


@pytest.mark.parametrize("conteudo", ["sem_gold", "gold_vazio", "lixo"])
def test_dashboard__banco_ausente__sem_esquema_gold(env: DashboardEnv, tmp_path: Path, conteudo: str) -> None:
    banco = tmp_path / "w.duckdb"
    if conteudo == "lixo":
        banco.write_bytes(b"nao sou um banco" * 64)
    else:
        con = duckdb.connect(str(banco))
        con.execute("CREATE SCHEMA silver; CREATE TABLE silver.municipio (cod_municipio VARCHAR)")
        if conteudo == "gold_vazio":
            con.execute("CREATE SCHEMA gold")
        con.close()
    antes = _sha(banco)

    at = _rodar(_config_com_banco(env, tmp_path, banco))

    _assert_orienta_make_run(at)
    assert _sha(banco) == antes


def test_banco_bloqueado_por_escrita_em_outro_processo_vira_mensagem(env: DashboardEnv, tmp_path: Path) -> None:
    """Um `make run` em andamento (outro processo com o banco aberto para escrita) não vira stack trace."""
    import subprocess
    import sys
    import time

    banco = tmp_path / "w.duckdb"
    banco.write_bytes(env.config.paths.warehouse.read_bytes())
    pronto = tmp_path / "pronto"
    escritor = subprocess.Popen([sys.executable, "-c", (
        "import duckdb, pathlib, time, sys\n"
        f"con = duckdb.connect({str(banco)!r})\n"
        f"pathlib.Path({str(pronto)!r}).write_text('ok')\n"
        "time.sleep(60)\n")])
    try:
        for _ in range(200):
            if pronto.exists():
                break
            time.sleep(0.05)
        assert pronto.exists()
        at = _rodar(_config_com_banco(env, tmp_path, banco))
        _assert_orienta_make_run(at)
    finally:
        escritor.kill()
        escritor.wait()


def test_config_invalida_vira_mensagem(tmp_path: Path) -> None:
    cfg = tmp_path / "config.yaml"
    cfg.write_text("paths: [isto, nao, e, um, objeto]\n", encoding="utf-8")
    at = _rodar(cfg)
    assert not at.exception and len(at.error) == 1 and "Configuração inválida" in at.error[0].value


def test_variavel_de_ambiente_troca_o_config(env: DashboardEnv, monkeypatch: pytest.MonkeyPatch) -> None:
    """`streamlit run src/dashboard/app.py` (o `__main__`) lê o caminho de `CONFIG_ENV_VAR`."""
    monkeypatch.setenv(CONFIG_ENV_VAR, str(env.config_path))
    at = AppTest.from_file(str(DASHBOARD_DIR / "app.py"), default_timeout=TIMEOUT)
    at.run()
    assert not at.exception and [t.value for t in at.title] == ["Painel sintético de teste"]


# --- Inspeção estática: Somente Gold e Sem inferência -----------------------------------------------------------


def _codigo() -> str:
    return "\n".join(p.read_text(encoding="utf-8") for p in FONTES_PY)


def _strings_sql(fonte: str) -> list[str]:
    arvore = ast.parse(fonte)
    return [n.value for n in ast.walk(arvore) if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and re.search(r"\bSELECT\b", n.value)]


def test_dashboard__somente_gold__sql_so_referencia_gold() -> None:
    consultas = [s for p in FONTES_PY for s in _strings_sql(p.read_text(encoding="utf-8"))]
    assert len(consultas) >= 4
    tabelas = [t for s in consultas for t in re.findall(r"\b(?:FROM|JOIN)\s+([\w.()]+)", s)]
    assert set(tabelas) == {"gold.fato_saneamento_mortalidade", "gold.dim_municipio", "gold.dim_tipo_prestador_agua",
                            "duckdb_tables()"}
    assert all("schema_name = 'gold'" in s for s in consultas if "duckdb_tables()" in s)
    assert "silver." not in _codigo()


def test_dashboard__somente_gold__conexao_read_only_e_fechada() -> None:
    chamadas = []
    for p in FONTES_PY:
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr == "connect":
                chamadas.append((p.name, n))
    assert [nome for nome, _ in chamadas] == ["data.py"]
    for _, chamada in chamadas:
        kw = {k.arg: k.value for k in chamada.keywords}
        assert isinstance(kw.get("read_only"), ast.Constant) and kw["read_only"].value is True
    fonte = (DASHBOARD_DIR / "data.py").read_text(encoding="utf-8")
    assert re.search(r"finally:\s*\n\s*con\.close\(\)", fonte)


_REDE = ("requests", "urllib", "http.client", "httpx", "aiohttp", "socket", "websocket", "urllib3", "ftplib", "smtplib")


def test_dashboard__somente_gold__sem_rede_e_sem_escrita() -> None:
    for p in FONTES_PY:
        arvore = ast.parse(p.read_text(encoding="utf-8"))
        importados = {a.name for n in ast.walk(arvore) if isinstance(n, ast.Import) for a in n.names}
        importados |= {n.module or "" for n in ast.walk(arvore) if isinstance(n, ast.ImportFrom)}
        assert not {m for m in importados if m.split(".")[0] in {r.split(".")[0] for r in _REDE}}, (p.name, importados)
        for n in ast.walk(arvore):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                assert n.func.attr not in {"write_text", "write_bytes", "mkdir", "unlink", "replace_file",
                                           "to_parquet", "to_excel", "rmtree", "touch"}, (p.name, n.func.attr)
                if n.func.attr == "to_csv":
                    assert not n.args and "path_or_buf" not in {k.arg for k in n.keywords}  # só para bytes
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open":
                pytest.fail(f"{p.name}: open() no dashboard")
    sql = " ".join(s for p in FONTES_PY for s in _strings_sql(p.read_text(encoding="utf-8")))
    for comando in ("INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER", "COPY", "ATTACH", "EXPORT"):
        assert not re.search(rf"\b{comando}\b", sql), comando
    assert not re.search(r"https?://", _codigo())


def test_dashboard__somente_gold__mapa_sem_tiles() -> None:
    codigo = _codigo()
    for proibido in ("choropleth_map", "choropleth_mapbox", "mapbox", "Choroplethmap", "scattermap", "tile",
                     "open-street-map", "map_style"):
        assert proibido.lower() not in codigo.lower(), proibido
    assert "go.Choropleth(" in codigo and 'fitbounds="locations"' in codigo


def test_dashboard__somente_gold__streamlit_sem_telemetria_e_so_localhost() -> None:
    toml = tomllib.loads(STREAMLIT_TOML.read_text(encoding="utf-8"))
    assert toml["browser"]["gatherUsageStats"] is False
    assert toml["server"]["address"] == "localhost"
    assert toml["server"]["headless"] is True
    assert "port" not in toml["server"] or isinstance(toml["server"]["port"], int)
    texto = STREAMLIT_TOML.read_text(encoding="utf-8")
    assert "0.0.0.0" not in texto and "serverAddress" not in texto


_INFERENCIA = [r"scipy", r"statsmodels", r"sklearn", r"\.corr\(", r"corrcoef", r"polyfit", r"\bqcut\b", r"\bcut\(",
               r"\bNTILE\b", r"trendline", r"linregress", r"lowess", r"ols\(", r"\.rank\(", r"quantile\(",
               r"percent_rank", r"spearman", r"pearson", r"kruskal"]


@pytest.mark.parametrize("padrao", _INFERENCIA)
def test_dashboard__sem_inferencia(padrao: str) -> None:
    for p in FONTES_PY:
        assert not re.search(padrao, p.read_text(encoding="utf-8"), re.IGNORECASE), (p.name, padrao)


def test_sem_inferencia_nas_figuras_renderizadas(at: AppTest) -> None:
    for figura in _figuras(at):
        for trace in figura["data"]:
            assert trace["type"] in {"choropleth", "bar", "scatter"}
            if trace["type"] == "scatter":
                assert trace.get("mode") == "markers"  # pontos, sem linha ligando nem ajustada
    assert "trendline" not in json.dumps(_figuras(at))


def test_app_nao_calcula_taxas_por_conta_propria() -> None:
    """Design: nenhum cálculo no app.py — somas/razões das contagens ficam em data.py."""
    fonte = (DASHBOARD_DIR / "app.py").read_text(encoding="utf-8")
    assert not re.search(r"\.sum\(\)\s*[*/]|/\s*\w+\[\"nascidos_vivos\"\]", fonte)
    assert "multiplicador_taxa" not in fonte.replace("config.gold.multiplicador_taxa", "")


# --- Ressalvas R3/R4 do reviewer: rótulos do filtro, escala recortada e delta da ficha ----------------------------


def test_filtro_de_grupos_mostra_o_n_de_cada_grupo(at: AppTest) -> None:
    filtro = at.multiselect(key="filtro_grupos")
    assert filtro.value == [1, 2, 3, 4, 5]
    assert list(filtro.options) == ["Companhia estadual (COSANPA) (4)", "Serviço municipal (4)", "Empresa privada (2)",
                                    "Mais de um prestador (1)", "Sem informação no SINISA 2023 (1)"]


def test_escala_do_mapa_e_do_ranking_comeca_em_escala_inicio(at: AppTest, env: DashboardEnv) -> None:
    import plotly.express as px

    inicio = env.config.dashboard.escala_inicio
    assert inicio == 0.3
    metrica = env.config.dashboard.metrica("tx_mort_pos_neonatal")
    primeira, ultima = px.colors.sample_colorscale(metrica.escala, [inicio, 1.0])
    figuras = _figuras(at)
    principal = [t for t in _mapas(at)[0]["data"] if t["type"] == "choropleth"][-1]
    escala = principal["colorscale"]
    assert escala[0] == [0, primeira] or escala[0] == [0.0, primeira]
    assert escala[-1][1] == ultima and escala[-1][0] == 1
    ranking = next(f for f in figuras if f["data"][0]["type"] == "bar" and f["data"][0].get("orientation") == "h")
    marcador = ranking["data"][0]["marker"]
    assert marcador["colorscale"] == escala  # mesma escala do mapa
    tx = [v for v in data.load_gold(env.config.paths.warehouse).municipios["tx_mort_pos_neonatal"] if v == v]
    assert (marcador["cmin"], marcador["cmax"]) == (min(tx), max(tx))  # faixa = a do mapa (data.faixa_metrica)


def test_escalas_das_metricas_sem_cinza(env: DashboardEnv) -> None:
    """O cinza é reservado aos municípios fora do filtro: nenhuma métrica usa `Greys`/`gray`."""
    escalas = [m.escala for m in env.config.dashboard.metricas]
    assert not any(re.search(r"gr[ae]y", e, re.IGNORECASE) for e in escalas)
    assert env.config.dashboard.metrica("tx_mort_neonatal_precoce").escala == "Teal"


def test_delta_da_ficha_compara_com_o_para(at: AppTest, gold: data.GoldData) -> None:
    at.selectbox(key="ficha_municipio").set_value("1510001").run()
    para = data.kpis(gold.municipios, 1000)
    f = data.ficha(gold.municipios, "1510001")
    deltas = {m.label: m.proto.delta for m in at.metric if m.proto.delta}
    esperado = data.diferenca_para(f["tx_mort_pos_neonatal"], para["tx_pos_neonatal"])
    assert esperado and esperado > 0
    assert deltas["Taxa pós-neonatal"] == f"+{_ptbr(esperado)} vs Pará"
