"""Tela do dashboard (`src/dashboard/app.py`) com `streamlit.testing.v1.AppTest` e inspeção estática, offline.

Changes `dashboard-streamlit` e `dashboard-apresentacao`. Tudo sobre um banco **sintético**
(`tests/dashboard_support.py`; a Gold real está em `tests/integration/test_dashboard_real.py`), com o `conteudo.yaml`
do projeto e um manifesto da Bronze sintético (caminhos absolutos na config gravada em `tmp_path`).

Cenários da spec `openspec/changes/dashboard-apresentacao/specs/dashboard/spec.md` (nome `test_dashboard__<cenario>`):

- "Renderização sem erro", "Somente Gold" (estático e dinâmico: sem rede pela guarda `_bloqueia_rede` do conftest,
  `read_only=True`, conexão fechada, sem escrita, sem `src.bronze`, mapa sem `choropleth_map`/`mapbox`,
  `.streamlit/config.toml`), "Banco ausente";
- "Mapa com os 144 municípios", "Contraste neonatal precoce em H1 e H2", "Ficha do município", "Download da tabela",
  "Filtros fora da barra lateral";
- "Sem inferência", "Aviso e análise seguinte";
- "Lista fechada de arquivos" (espião de `open`: só os arquivos da lista, todos em leitura; sha256 e mtime intactos) e
  "Somente leitura do manifesto";
- "Ordem e rótulos das seções", "Apresentador no cabeçalho", "Configuração inválida das seções" (na tela),
  "Conteúdo ausente ou inválido", "Conteúdo da introdução";
- "Arquivos da Bronze listados", "Ligação pelas chaves", "Manifesto ausente ou inválido", "Entrada malformada no
  manifesto";
- "Blocos de cada hipótese", "Como medimos com as categorias da fonte", "Critério descritivo avaliado sobre os números
  exibidos", "Critério de H3", "Critério com filtros" (atendida, não atendida, indisponível, seleção atual);
- "Figuras renderizadas sem linhas", "Código sem linhas";
- "Estilo local", "Barra de navegação";
- "Escala rosa do mapa", "Mesma cor nas barras".

Os números esperados saem de um oráculo independente (frações exatas das contagens da Gold, formatação pt-BR escrita
aqui), não de `src.dashboard`.
"""

from __future__ import annotations

import ast
import base64
import builtins
import colorsys
import hashlib
import html
import io
import json
import math
import pathlib
import re
import sys
import tomllib
from collections.abc import Iterator
from fractions import Fraction
from pathlib import Path
from typing import Any

import numpy as np
import pytest
import yaml
from streamlit.runtime.memory_media_file_storage import MemoryMediaFileStorage
from streamlit.testing.v1 import AppTest

from src.config import DatabaseConfig, load_config
from src.dashboard import CONFIG_ENV_VAR, data, estilo
from src.gold.fingerprint import fingerprint_of_database
from src.utils.db import database_exists
from tests.conftest import PROJECT_ROOT
from tests.dashboard_support import (
    CONTEUDO,
    DashboardEnv,
    build_dashboard_env,
    half_up,
    muns_144,
    muns_gradiente,
    muns_sinteticos,
    somas,
)
from tests.db_support import abrir, banco_do_teste, copia_do_banco, estado_do_banco

DASHBOARD_DIR = PROJECT_ROOT / "src" / "dashboard"
FONTES_PY = sorted(DASHBOARD_DIR.glob("*.py"))
STREAMLIT_TOML = PROJECT_ROOT / ".streamlit" / "config.toml"
TIMEOUT = 60
MULT = 1000

ROTULOS_SECOES = ["Introdução", "Dados e ligações", "H1 — Água", "H2 — Esgoto", "H3 — Prestador de água", "Municípios"]
APRESENTADORES = {0: "Rafael da Cruz Diniz", 1: "Rafael da Cruz Diniz", 2: "Ramon Silva de Souza",
                  3: "Thiago Gomes Beltrão Pamplona", 4: "Davi Pimentel Costa"}
INTRO, DADOS, H1, H2, H3, MUNICIPIOS = range(6)
PALAVRAS_PROIBIDAS = ("confirmad", "refutad", "significativ")


def _app(config_path: str) -> None:
    """Script do AppTest (precisa ser autocontido: o Streamlit executa só o corpo desta função).

    O `conftest` põe em `PGDATABASE` um banco por teste, e a variável tem precedência sobre o `config.yaml`; aqui o
    banco nomeado na config gravada pelo teste volta a valer (a fixture restaura `PGDATABASE` ao fim do teste).
    """
    import os

    import yaml

    from src.dashboard.app import main

    with open(config_path, encoding="utf-8") as arquivo:
        dados = yaml.safe_load(arquivo)
    if isinstance(dados, dict) and isinstance(dados.get("database"), dict):
        os.environ["PGDATABASE"] = dados["database"]["dbname"]
    main(config_path)


def _rodar(config_path: Path) -> AppTest:
    at = AppTest.from_function(_app, args=(str(config_path),), default_timeout=TIMEOUT)
    at.run()
    return at


def _ptbr(valor: float, casas: int = 2) -> str:
    """Formatação pt-BR escrita aqui (oráculo independente de `data.fmt_num`)."""
    return f"{valor:,.{casas}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def _sinal(valor: float) -> str:
    """Diferença com sinal explícito, como exibida (`+0,68`, `−0,48`, `0,00`)."""
    texto = _ptbr(abs(valor))
    return f"+{texto}" if valor > 0 else (f"−{texto}" if valor < 0 else texto)


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _sha_mtime(path: Path) -> tuple[str, int]:
    return _sha(path), path.stat().st_mtime_ns


def _arvore(raiz: Path) -> dict[str, tuple[str, int]]:
    return {str(p.relative_to(raiz)): _sha_mtime(p) for p in sorted(raiz.rglob("*")) if p.is_file()}


def _metricas(no: Any) -> list[tuple[str, str]]:
    return [(m.label, m.value) for m in no.metric]


def _kpis_intro(at: AppTest) -> list[tuple[str, str]]:
    return _metricas(at.tabs[INTRO])


def _ficha(at: AppTest) -> dict[str, str]:
    return dict(_metricas(at.tabs[MUNICIPIOS]))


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


def _figuras(no: Any) -> list[dict[str, Any]]:
    return [_decodifica(json.loads(el.proto.spec)) for el in no.get("plotly_chart")]


def _figura(no: Any, chave: str) -> dict[str, Any]:
    """Figura pela chave do `st.plotly_chart` (o id do elemento termina com `-<chave>`)."""
    achadas = [el for el in no.get("plotly_chart") if el.proto.id.endswith(f"-{chave}")]
    assert len(achadas) == 1, (chave, [el.proto.id[-30:] for el in no.get("plotly_chart")])
    return _decodifica(json.loads(achadas[0].proto.spec))


def _configs_plotly(at: AppTest) -> list[dict[str, Any]]:
    return [json.loads(el.proto.config) for el in at.get("plotly_chart")]


def _mapas(no: Any) -> list[dict[str, Any]]:
    return [f for f in _figuras(no) if any(t.get("type") == "choropleth" for t in f["data"])]


def _html_de(no: Any) -> str:
    return "\n".join(m.value for m in no.markdown)


def _texto_puro(trecho: str) -> str:
    """HTML/markdown → texto (sem tags, entidades desfeitas, sem `**` nem crases)."""
    return " ".join(html.unescape(re.sub(r"<[^>]+>", " ", trecho)).replace("**", "").replace("`", "").split())


def _compacto(trecho: str) -> str:
    """`_texto_puro` sem espaço nenhum (para comparar com `_inicio`)."""
    return "".join(_texto_puro(trecho).split())


def _todo_texto(no: Any) -> str:
    partes = [m.value for m in no.markdown] + [c.value for c in no.caption] + [w.value for w in no.warning]
    partes += [i.value for i in no.info] + [e.value for e in no.error]
    return "\n".join(str(p) for p in partes)


def _textos(at: AppTest) -> str:
    return _todo_texto(at) + "\n" + "\n".join(t.value for t in at.title)


def _hls(cor: str) -> tuple[float, float, float]:
    """Matiz (graus), luminosidade e saturação HSL (0–100) de `#RRGGBB`."""
    r, g, b = (int(cor[i:i + 2], 16) / 255 for i in (1, 3, 5))
    h, l_, s = colorsys.rgb_to_hls(r, g, b)
    return h * 360, l_ * 100, s * 100


def _conteudo() -> dict[str, Any]:
    return yaml.safe_load(CONTEUDO.read_text(encoding="utf-8"))


def _inicio(texto: str, n: int = 40) -> str:
    """Trecho de um texto do conteudo.yaml para procurar na tela: o maior pedaço sem marcadores `{...}`, sem markdown
    e sem espaços (a tela troca `**x**`/`` `x` `` por tags, o que muda os espaços em volta da pontuação)."""
    pedacos = re.split(r"\{[^{}]*\}", texto.replace("**", "").replace("`", ""))
    return "".join(max(pedacos, key=len).split())[:n]


@pytest.fixture(scope="module")
def env(tmp_path_factory: pytest.TempPathFactory) -> DashboardEnv:
    return build_dashboard_env(tmp_path_factory.mktemp("app"), muns_sinteticos(), titulo="Painel sintético de teste")


@pytest.fixture(scope="module")
def gold(env: DashboardEnv) -> data.GoldData:
    return data.load_gold(env.config.database)


@pytest.fixture(scope="module")
def fato_gold(env: DashboardEnv) -> dict[str, dict[str, Any]]:
    con = abrir(env.config.database, read_only=True)
    try:
        cursor = con.execute("SELECT * FROM gold.fato_saneamento_mortalidade")
        linhas = cursor.fetchall()
        colunas = [d.name for d in cursor.description]
    finally:
        con.close()
    return {li[0]: dict(zip(colunas, li)) for li in linhas}


@pytest.fixture
def at(env: DashboardEnv) -> AppTest:
    return _rodar(env.config_path)


@pytest.fixture(scope="module")
def at_padrao(env: DashboardEnv) -> AppTest:
    """Uma renderização sem interação, compartilhada pelos testes que só leem a tela."""
    return _rodar(env.config_path)


# --- Renderização sem erro --------------------------------------------------------------------------------------


def test_dashboard__renderizacao_sem_erro__gold_sintetica(at: AppTest, env: DashboardEnv) -> None:
    assert not at.exception, at.exception
    assert not at.error
    # o config.yaml passado a main() é o usado: título na barra de navegação
    assert '<span class="navbar-brand">Painel sintético de teste</span>' in _html_de(at)
    assert [t.label for t in at.tabs] == ROTULOS_SECOES
    assert len(_mapas(at.tabs[INTRO])) == 1  # mapa panorama
    assert [len(_mapas(at.tabs[i])) for i in (H1, H2, H3)] == [2, 2, 1]  # as três seções de hipótese
    assert len(at.tabs[MUNICIPIOS].dataframe) == 1 and len(at.get("download_button")) == 1  # tabela de municípios
    labels = [m[0] for m in _kpis_intro(at)]
    assert labels == ["Municípios", "Nascidos vivos", "Óbitos pós-neonatais", "Taxa pós-neonatal",
                      "Taxa neonatal precoce"]


def test_dashboard__kpis_do_para__na_tela(at: AppTest, env: DashboardEnv) -> None:
    s = somas(env.muns)
    tx_pos = half_up(Fraction(s["obitos_pos_neonatal"] * 1000, s["nascidos_vivos"]))
    tx_pre = half_up(Fraction(s["obitos_neonatal_precoce"] * 1000, s["nascidos_vivos"]))

    assert _kpis_intro(at) == [("Municípios", "12"), ("Nascidos vivos", _ptbr(s["nascidos_vivos"], 0)),
                               ("Óbitos pós-neonatais", _ptbr(s["obitos_pos_neonatal"], 0)),
                               ("Taxa pós-neonatal", _ptbr(tx_pos)), ("Taxa neonatal precoce", _ptbr(tx_pre))]
    assert _metricas(at)[0] == ("Municípios selecionados", "12 de 12")  # contador da barra de filtros, antes de tudo


def test_dashboard__mapa_na_tela_com_todos_os_municipios(at: AppTest, gold: data.GoldData) -> None:
    mapa = _figura(at, "mapa")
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
    principal = [t for t in _figura(at, "mapa")["data"] if t["type"] == "choropleth"][-1]
    assert len(principal["geojson"]["features"]) == len(set(principal["locations"])) == 144


@pytest.mark.parametrize("coluna", ["tx_mort_neonatal_precoce", "pct_dom_sem_rede_agua", "pct_dom_esgoto_precario"])
def test_metrica_do_mapa_selecionavel(at: AppTest, gold: data.GoldData, coluna: str) -> None:
    radio = at.radio(key="metrica_mapa")
    assert radio.label.startswith("Métrica do mapa") and len(radio.options) == 4

    radio.set_value(coluna).run()

    assert not at.exception
    principal = [t for t in _figura(at, "mapa")["data"] if t["type"] == "choropleth"][-1]
    esperado = dict(zip(gold.municipios["cod_municipio"], gold.municipios[coluna]))
    assert [None if math.isnan(esperado[c]) else esperado[c] for c in principal["locations"]] == principal["z"]
    ranking = _figura(at, "ranking")["data"][0]
    validos = sorted([v for v in principal["z"] if v is not None], reverse=True)
    ausentes = [None] * (len(principal["z"]) - len(validos))
    assert ranking["x"] == (validos + ausentes)[:len(ranking["x"])]  # ausentes por último (data.ranking)


# --- A topologia-base do mapa é local (decisão 62) --------------------------------------------------------------


def test_mapa_usa_a_topologia_local_e_nao_a_cdn(at_padrao: AppTest, env: DashboardEnv) -> None:
    at = at_padrao
    configs = [c for c, f in zip(_configs_plotly(at), _figuras(at)) if any(t.get("type") == "choropleth"
                                                                           for t in f["data"])]
    assert len(configs) == 7, "esperados 7 mapas: panorama, 2 em H1, 2 em H2, H3 e ficha"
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
    banco = env.config.database
    sha, fp = estado_do_banco(banco), fingerprint_of_database(banco).hash_global
    kpis_antes = _kpis_intro(at)

    at.multiselect(key="filtro_grupos").set_value([1, 3]).run()
    at.slider(key="filtro_nv").set_value(700).run()

    assert not at.exception
    selecionados = gold.municipios[gold.municipios["id_tipo_prestador"].isin([1, 3])
                                   & (gold.municipios["nascidos_vivos"] >= 700)]
    assert sorted(selecionados["cod_municipio"]) == ["1510003", "1510004", "1510009", "1510010"]  # Marabá: 607 NV
    assert _metricas(at)[0] == ("Municípios selecionados", "4 de 12")
    assert _kpis_intro(at) == kpis_antes  # KPIs da Introdução continuam os do Pará inteiro
    traces = [t for t in _figura(at, "mapa")["data"] if t["type"] == "choropleth"]
    assert sorted(traces[-1]["locations"]) == sorted(selecionados["cod_municipio"])  # escala só nos selecionados
    assert len(traces) == 2 and len(traces[0]["locations"]) == 8  # os demais desenhados em cinza
    assert len(set(traces[0]["z"])) == 1
    assert at.get("download_button")[0].proto.label == "Baixar CSV (4 municípios)"
    # quartis de H1 continuam os da Gold (n por quartil = contagem dos quartis gravados entre os selecionados)
    contagens = selecionados["quartil_sem_rede_agua"].value_counts().to_dict()
    texto = json.dumps(_figura(at, "quartis_H1"), ensure_ascii=False)
    for q in (1, 2, 3, 4):
        n = contagens.get(q, 0)
        assert (f"n = {n}" in texto) if n else (f"<b>Q{q}</b><br>sem municípios" in texto)
    assert estado_do_banco(banco) == sha and fingerprint_of_database(banco).hash_global == fp


def test_filtro_que_esvazia_a_selecao_nao_quebra(at: AppTest) -> None:
    at.multiselect(key="filtro_grupos").set_value([]).run()

    assert not at.exception and not at.error
    assert _metricas(at)[0] == ("Municípios selecionados", "0 de 12")
    assert any("Nenhum município" in i.value for i in at.info)
    assert at.get("download_button")[0].proto.label == "Baixar CSV (0 municípios)"
    for i in (H1, H2, H3):  # critério sem quartis nem grupos: indisponível, sem erro
        assert "indisponível na seleção" in _html_de(at.tabs[i])


# --- Filtros fora da barra lateral ------------------------------------------------------------------------------


def test_dashboard__filtros_fora_da_barra_lateral(at: AppTest, env: DashboardEnv) -> None:
    assert len(at.sidebar.children) == 0
    assert [m.key for m in at.multiselect] == ["filtro_grupos"]  # uma única vez
    assert [s.key for s in at.slider] == ["filtro_nv"]
    filhos = list(at.main.children.values())
    posicao_filtros = next(i for i, c in enumerate(filhos) if hasattr(c, "get") and c.get("multiselect"))
    posicao_abas = next(i for i, c in enumerate(filhos) if getattr(c, "type", "") == "tab_container")
    assert posicao_filtros < posicao_abas  # antes das seções
    assert filhos[posicao_filtros].get("slider")  # os dois filtros no mesmo cartão do topo
    for aba in at.tabs:
        assert not aba.get("multiselect") and not aba.get("slider")
    assert not re.search(r"\bst\.sidebar\b|\bsidebar\.", "\n".join(p.read_text("utf-8") for p in FONTES_PY))


def test_dashboard__filtros_fora_da_barra_lateral__valem_para_todas_as_secoes(at: AppTest,
                                                                               gold: data.GoldData) -> None:
    at.multiselect(key="filtro_grupos").set_value([2, 3]).run()
    sel = gold.municipios[gold.municipios["id_tipo_prestador"].isin([2, 3])]

    assert not at.exception and len(sel) == 6
    assert sorted(t for f in [_figura(at, "mapa")] for t in f["data"][-1]["locations"]) == sorted(sel["cod_municipio"])
    for i, chave in ((H1, "dispersao_H1"), (H2, "dispersao_H2"), (H3, "dispersao_H3")):
        pontos = sum(len(t["x"]) for t in _figura(at, chave)["data"])
        assert pontos == 6, chave
        assert "seleção atual: 6 de 12 municípios" in _html_de(at.tabs[i])
        assert "Vale para a seleção atual (6 de 12 municípios)." in _html_de(at.tabs[i])
    assert dict(_metricas(at.tabs[H1]))["Municípios na seleção"] == "6"
    grupos_mapa = [t["name"] for t in _figura(at, "mapa_H3_grupos")["data"]]
    assert grupos_mapa == ["Fora do filtro (6)", "Serviço municipal (4)", "Empresa privada (2)"]
    assert at.get("download_button")[0].proto.label == "Baixar CSV (6 municípios)"
    assert _kpis_intro(at)[0] == ("Municípios", "12")  # KPIs da Introdução: sempre o Pará (D3)


# --- Contraste neonatal precoce em H1 e H2 -----------------------------------------------------------------------


def test_dashboard__contraste_neonatal_precoce_em_h1_e_h2(at_padrao: AppTest, env: DashboardEnv) -> None:
    at = at_padrao
    con = abrir(env.config.database, read_only=True)
    try:
        linhas = con.execute("SELECT quartil_sem_rede_agua, quartil_esgoto_precario, nascidos_vivos, "
                             "obitos_pos_neonatal, obitos_neonatal_precoce FROM gold.fato_saneamento_mortalidade").fetchall()
    finally:
        con.close()
    barras = [_figura(at, "quartis_H1"), _figura(at, "quartis_H2")]

    for figura, indice in zip(barras, (0, 1)):
        assert [t.get("name") for t in figura["data"]] == ["Pós-neonatal (28–364 dias)",
                                                          "Neonatal precoce (0–6 dias, contraste)"]
        assert all(t["type"] == "bar" for t in figura["data"])
        assert figura["layout"]["barmode"] == "group"  # lado a lado
        pos, pre = figura["data"][0], figura["data"][1]
        for q in range(1, 5):
            grupo = [li for li in linhas if li[indice] == q]
            nv = sum(li[2] for li in grupo)
            assert pos["y"][q - 1] == half_up(Fraction(sum(li[3] for li in grupo) * 1000, nv))
            assert pre["y"][q - 1] == half_up(Fraction(sum(li[4] for li in grupo) * 1000, nv))
    assert sum(1 for m in _metricas(at) if m[0].startswith("Q4 − Q1, taxa neonatal precoce")) == 2


def test_h3_mostra_o_n_de_cada_grupo(at_padrao: AppTest) -> None:
    texto = json.dumps(_figura(at_padrao, "grupos_taxa"), ensure_ascii=False)
    for n in (4, 2, 1):
        assert f"<b>n = {n}</b>" in texto


# --- Ficha do município -----------------------------------------------------------------------------------------


def test_dashboard__ficha_do_municipio__na_tela(at: AppTest, gold: data.GoldData) -> None:
    caixa = at.selectbox(key="ficha_municipio")
    assert caixa.value == "1510011" and len(caixa.options) == 12  # padrão: mais nascidos vivos (Bragança)

    caixa.set_value("1510001").run()

    assert not at.exception
    assert any(m.value == "### Belém" for m in at.tabs[MUNICIPIOS].markdown)
    f = data.ficha(gold.municipios, "1510001")
    metricas = _ficha(at)
    assert metricas["Nascidos vivos"] == _ptbr(f["nascidos_vivos"], 0)
    assert metricas["Óbitos pós-neonatais"] == _ptbr(f["obitos_pos_neonatal"], 0)
    assert metricas["Taxa pós-neonatal"] == _ptbr(f["tx_mort_pos_neonatal"])
    assert metricas["Taxa neonatal precoce"] == _ptbr(f["tx_mort_neonatal_precoce"])
    assert metricas["Sem rede de água"] == f"{_ptbr(f['pct_dom_sem_rede_agua'])}%"
    assert metricas["Esgoto precário"] == f"{_ptbr(f['pct_dom_esgoto_precario'])}%"
    assert metricas["Quartis água · esgoto"] == f"Q{f['quartil_sem_rede_agua']} · Q{f['quartil_esgoto_precario']}"
    assert any(f["grupo_prestador"] in c.value for c in at.tabs[MUNICIPIOS].caption)
    assert any("taxa instável" in w.value for w in at.tabs[MUNICIPIOS].warning)  # 307 nascidos vivos < 1.000


def test_ficha_ignora_os_filtros(at: AppTest) -> None:
    at.multiselect(key="filtro_grupos").set_value([5]).run()
    caixa = at.selectbox(key="ficha_municipio")
    assert len(caixa.options) == 12
    caixa.set_value("1510001").run()
    assert not at.exception and _ficha(at)["Quartis água · esgoto"].startswith("Q")


def test_ficha_de_municipio_sem_nascidos_vivos(at: AppTest) -> None:
    at.selectbox(key="ficha_municipio").set_value("1510012").run()

    assert not at.exception
    metricas = _ficha(at)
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
    exibida = at.tabs[MUNICIPIOS].dataframe[-1].value
    assert list(exibida.columns) == cabecalho and len(exibida) == 6


def test_busca_na_tabela_filtra_o_csv(env: DashboardEnv,
                                      arquivos_baixaveis: list[tuple[bytes, str, str | None]]) -> None:
    at = _rodar(env.config_path)
    at.text_input(key="busca_tabela").input("belem").run()

    linhas = arquivos_baixaveis[-1][0].decode("utf-8").splitlines()
    assert len(linhas) == 2 and linhas[1].startswith("1510001,Belém,")
    assert at.get("download_button")[0].proto.label == "Baixar CSV (1 municípios)"


# --- Aviso e análise seguinte -----------------------------------------------------------------------------------


def test_dashboard__aviso_e_analise_seguinte__na_tela(at_padrao: AppTest, env: DashboardEnv) -> None:
    at = at_padrao
    avisos = [w.value for w in at.tabs[INTRO].warning]
    assert env.config.dashboard.aviso in avisos
    assert any("sub-registro" in a and "Taxas registradas" in a for a in avisos)
    analises = data.analise_seguinte(env.config.dashboard.resultados_gold)
    for h, aba in (("H1", H1), ("H2", H2), ("H3", H3)):
        infos = [i.value for i in at.tabs[aba].info]
        texto = next((i for i in infos if f"Análise seguinte ({h})" in i), None)
        assert texto is not None, h
        assert analises[h] and analises[h] in texto
    assert not any("não encontrado em lauda/08" in w.value for w in at.warning)


def test_analise_seguinte_ausente_vira_aviso_e_nao_erro(env: DashboardEnv, tmp_path: Path) -> None:
    md = tmp_path / "08.md"
    md.write_text("**Análise seguinte (H1):** só H1.\n", encoding="utf-8")
    texto = env.config_path.read_text(encoding="utf-8").replace(
        str(env.config.dashboard.resultados_gold), str(md))
    assert str(md) in texto
    cfg = tmp_path / "config.yaml"
    cfg.write_text(texto, encoding="utf-8")

    at = _rodar(cfg)

    assert not at.exception
    assert any("Análise seguinte (H1)" in i.value and "só H1." in i.value for i in at.info)
    faltando = [w.value for w in at.warning if "não encontrado" in w.value]
    assert len(faltando) == 2 and "(H2)" in faltando[0] and "(H3)" in faltando[1]


def test_rodape_mostra_o_hash_atual(at_padrao: AppTest, env: DashboardEnv) -> None:
    hash_atual = fingerprint_of_database(env.config.database).hash_global
    assert any(hash_atual in c.value for c in at_padrao.caption)


# --- Banco ausente ----------------------------------------------------------------------------------------------


def _config_com_banco(env: DashboardEnv, destino: Path, banco: DatabaseConfig) -> Path:
    dados = yaml.safe_load(env.config_path.read_text(encoding="utf-8"))
    dados["database"].update(dbname=banco.dbname, connect_timeout=1)  # 1 s: também a espera máxima por bloqueio
    cfg = destino / "config.yaml"
    cfg.write_text(yaml.safe_dump(dados, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return cfg


def _assert_orienta_make_run(at: AppTest) -> None:
    assert not at.exception, at.exception
    erros = [e.value for e in at.error]
    assert len(erros) == 1 and "make run" in erros[0]
    texto = _textos(at)
    assert "Traceback" not in texto and 'File "' not in texto
    assert not at.metric and not at.tabs and not at.get("plotly_chart")


def test_dashboard__banco_ausente(env: DashboardEnv, tmp_path: Path) -> None:
    banco = banco_do_teste("nao_existe")
    at = _rodar(_config_com_banco(env, tmp_path, banco))

    _assert_orienta_make_run(at)
    assert not database_exists(banco)  # o dashboard não cria o banco


@pytest.mark.parametrize("conteudo", ["sem_gold", "gold_vazio", "gold_incompleto"])
def test_dashboard__banco_ausente__sem_esquema_gold(env: DashboardEnv, tmp_path: Path, conteudo: str) -> None:
    if conteudo == "gold_incompleto":
        banco = copia_do_banco(env.config.database, "w")
        con = abrir(banco)
        con.execute("DROP TABLE gold.fato_saneamento_mortalidade")
    else:
        banco = banco_do_teste("w")
        con = abrir(banco)
        con.execute("CREATE SCHEMA silver; CREATE TABLE silver.municipio (cod_municipio VARCHAR)")
        if conteudo == "gold_vazio":
            con.execute("CREATE SCHEMA gold")
    con.close()
    antes = estado_do_banco(banco)

    at = _rodar(_config_com_banco(env, tmp_path, banco))

    _assert_orienta_make_run(at)
    assert estado_do_banco(banco) == antes


def test_banco_bloqueado_por_escrita_em_outro_processo_vira_mensagem(env: DashboardEnv, tmp_path: Path) -> None:
    """Um `make run` em andamento (outro processo com a Gold bloqueada para escrita) não vira stack trace.

    O escritor recria a Gold numa transação (`DROP SCHEMA ... CASCADE`), que segura bloqueio exclusivo nas tabelas;
    a leitura do dashboard espera no máximo `connect_timeout` segundos (`lock_timeout`) e vira a mensagem de `make run`.
    """
    import subprocess
    import time

    banco = copia_do_banco(env.config.database, "w")
    pronto = tmp_path / "pronto"
    escritor = subprocess.Popen([sys.executable, "-c", (
        "import pathlib, time, psycopg\n"
        f"con = psycopg.connect(host={banco.host!r}, port={banco.port}, user={banco.user!r}, dbname={banco.dbname!r})\n"
        "con.execute('LOCK TABLE gold.fato_saneamento_mortalidade, gold.dim_municipio, "
        "gold.dim_tipo_prestador_agua IN ACCESS EXCLUSIVE MODE')\n"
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
    monkeypatch.setenv("PGDATABASE", env.config.database.dbname)  # o `__main__` não passa por `_app`
    at = AppTest.from_file(str(DASHBOARD_DIR / "app.py"), default_timeout=TIMEOUT)
    at.run()
    assert not at.exception and '<span class="navbar-brand">Painel sintético de teste</span>' in _html_de(at)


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
                            "pg_class", "pg_namespace"}
    assert all("nspname = 'gold'" in s for s in consultas if "pg_class" in s)  # catálogo: só o esquema gold
    assert "silver." not in re.sub(r"#.*", "", "\n".join(_strings_sql(_codigo())))  # nenhuma consulta à Silver


def test_dashboard__somente_gold__conexao_read_only_e_fechada() -> None:
    chamadas = []
    for p in FONTES_PY:
        for n in ast.walk(ast.parse(p.read_text(encoding="utf-8"))):
            if isinstance(n, ast.Call) and "connect" in {getattr(n.func, "attr", None), getattr(n.func, "id", None)}:
                chamadas.append((p.name, n))
    assert [nome for nome, _ in chamadas] == ["data.py", "data.py"]  # assinatura da Gold e leitura da Gold
    for _, chamada in chamadas:
        kw = {k.arg: k.value for k in chamada.keywords}
        assert isinstance(kw.get("read_only"), ast.Constant) and kw["read_only"].value is True
    fonte = (DASHBOARD_DIR / "data.py").read_text(encoding="utf-8")
    assert re.search(r"finally:\s*\n\s*con\.close\(\)", fonte)
    assert re.search(r"with connect\(db, read_only=True\) as con:", fonte)  # o bloco `with` fecha a conexão


_REDE = ("requests", "urllib", "http.client", "httpx", "aiohttp", "socket", "websocket", "urllib3", "ftplib", "smtplib")


def test_dashboard__somente_gold__sem_rede_e_sem_escrita() -> None:
    for p in FONTES_PY:
        arvore = ast.parse(p.read_text(encoding="utf-8"))
        importados = {a.name for n in ast.walk(arvore) if isinstance(n, ast.Import) for a in n.names}
        importados |= {n.module or "" for n in ast.walk(arvore) if isinstance(n, ast.ImportFrom)}
        assert not {m for m in importados if m.split(".")[0] in {r.split(".")[0] for r in _REDE}}, (p.name, importados)
        assert not {m for m in importados if m.startswith(("src.bronze", "src.silver"))}, (p.name, importados)
        for n in ast.walk(arvore):
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute):
                assert n.func.attr not in {"write_text", "write_bytes", "mkdir", "unlink", "replace_file",
                                           "to_parquet", "to_excel", "rmtree", "touch", "dump", "safe_dump"}, (
                    p.name, n.func.attr)
                if n.func.attr == "to_csv":
                    assert not n.args and "path_or_buf" not in {k.arg for k in n.keywords}  # só para bytes
            if isinstance(n, ast.Call) and isinstance(n.func, ast.Name) and n.func.id == "open":
                pytest.fail(f"{p.name}: open() no dashboard")
    sql = " ".join(s for p in FONTES_PY for s in _strings_sql(p.read_text(encoding="utf-8")))
    for comando in ("INSERT", "UPDATE", "DELETE", "CREATE", "DROP", "ALTER", "COPY", "ATTACH", "EXPORT"):
        assert not re.search(rf"\b{comando}\b", sql), comando
    assert not re.search(r"https?://", _codigo())


def test_dashboard__somente_gold__sem_src_bronze_no_processo_do_dashboard() -> None:
    """Importar o app não carrega `src.bronze` (coletor) nem `src.silver` (ressalva R10 da revisão)."""
    import subprocess

    codigo = ("import sys, src.dashboard.app, src.dashboard.data; "
              "print(sorted(m for m in sys.modules if m.startswith(('src.bronze', 'src.silver'))))")
    saida = subprocess.run([sys.executable, "-c", codigo], cwd=PROJECT_ROOT, capture_output=True, text=True,
                           check=True, timeout=120)
    assert saida.stdout.strip().splitlines()[-1] == "[]", saida.stdout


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


def test_app_nao_calcula_taxas_por_conta_propria() -> None:
    """Design: nenhum cálculo no app.py — somas/razões das contagens e o critério ficam em data.py."""
    fonte = (DASHBOARD_DIR / "app.py").read_text(encoding="utf-8")
    assert not re.search(r"\.sum\(\)\s*[*/]|/\s*\w+\[\"nascidos_vivos\"\]", fonte)
    assert "multiplicador_taxa" not in fonte.replace("config.gold.multiplicador_taxa", "")
    assert "Fraction" not in fonte and ".median(" not in fonte


# --- Lista fechada de arquivos / Somente leitura do manifesto ---------------------------------------------------


@pytest.fixture
def espiao_de_arquivos(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[tuple[str, str, str]]]:
    """Registra (arquivo, modo, quem chamou) de todo `open` cujo chamador direto (fora do `pathlib`) é código de
    `src/` — o que o app e o `src.config` abrem; bibliotecas (Streamlit, Plotly, pandas) não entram."""
    abertos: list[tuple[str, str, str]] = []
    real = io.open
    raiz_src = str(PROJECT_ROOT / "src")
    pathlib_py = pathlib.__file__

    def espia(arquivo: Any, mode: str = "r", *args: Any, **kwargs: Any) -> Any:
        quadro = sys._getframe(1)
        while quadro is not None and quadro.f_code.co_filename == pathlib_py:
            quadro = quadro.f_back
        origem = quadro.f_code.co_filename if quadro is not None else ""
        if origem.startswith(raiz_src):
            abertos.append((str(arquivo), mode, origem))
        return real(arquivo, mode, *args, **kwargs)

    monkeypatch.setattr(io, "open", espia)
    monkeypatch.setattr(builtins, "open", espia)
    yield abertos


def test_dashboard__lista_fechada_de_arquivos(env: DashboardEnv, espiao_de_arquivos: list[tuple[str, str, str]],
                                              tmp_path: Path) -> None:
    config = env.config
    permitidos = {str(env.config_path), str(config.dashboard.conteudo), str(config.paths.bronze / "manifest.json"),
                  str(config.dashboard.resultados_gold), str(config.reproducao.referencia),
                  str(config.fingerprint_file)}
    projeto_antes = {p: _sha_mtime(p) for p in (CONTEUDO, config.dashboard.resultados_gold)}
    ambiente_antes = _arvore(env.config_path.parent)

    at = _rodar(env.config_path)
    at.multiselect(key="filtro_grupos").set_value([1, 2]).run()
    at.selectbox(key="ficha_municipio").set_value("1510001").run()
    at.radio(key="metrica_mapa").set_value("pct_dom_sem_rede_agua").run()

    assert not at.exception
    abertos = {a for a, _, _ in espiao_de_arquivos}
    assert abertos <= permitidos, abertos - permitidos
    assert {str(env.config_path), str(config.dashboard.conteudo),
            str(config.paths.bronze / "manifest.json"), str(config.dashboard.resultados_gold)} <= abertos
    assert {m for _, m, _ in espiao_de_arquivos} == {"r"}  # todos em modo leitura
    assert {Path(o).name for _, _, o in espiao_de_arquivos} <= {"data.py", "config.py"}
    # o banco é lido pelo servidor PostgreSQL (sem `open` do Python) e só em leitura: nada no diretório muda
    assert _arvore(env.config_path.parent) == ambiente_antes
    assert {p: _sha_mtime(p) for p in projeto_antes} == projeto_antes


def test_dashboard__lista_fechada_de_arquivos__leituras_no_codigo() -> None:
    """Estático: as únicas leituras de arquivo de `src/dashboard/` são as das 4 funções da lista (manifesto,
    conteúdo, `lauda/08` e os dois JSON de impressão digital)."""
    leitores: set[str] = set()
    for p in FONTES_PY:
        arvore = ast.parse(p.read_text(encoding="utf-8"))
        for funcao in (n for n in ast.walk(arvore) if isinstance(n, ast.FunctionDef)):
            for n in ast.walk(funcao):
                if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute) and n.func.attr in {
                        "read_text", "read_bytes", "open", "load", "safe_load", "read_csv", "read_json"}:
                    leitores.add(f"{p.name}:{funcao.name}:{n.func.attr}")
    assert leitores == {"data.py:analise_seguinte:read_text", "data.py:_hash_global:read_text",
                        "data.py:arquivos_bronze:read_text", "data.py:carregar_conteudo:read_text",
                        "data.py:carregar_conteudo:safe_load"}


def test_dashboard__somente_leitura_do_manifesto(env: DashboardEnv) -> None:
    manifesto = env.config.paths.bronze / "manifest.json"
    pasta_antes = _arvore(env.config.paths.bronze)
    antes = _sha_mtime(manifesto)

    at = _rodar(env.config_path)
    at.multiselect(key="filtro_grupos").set_value([3]).run()

    assert not at.exception
    assert _sha_mtime(manifesto) == antes
    assert _arvore(env.config.paths.bronze) == pasta_antes


# --- Ordem e rótulos das seções / Apresentador no cabeçalho -----------------------------------------------------


def test_dashboard__ordem_e_rotulos_das_secoes(at_padrao: AppTest, env: DashboardEnv) -> None:
    rotulos_config = [s.rotulo for s in load_config(PROJECT_ROOT / "config.yaml").dashboard.secoes]
    assert rotulos_config == ROTULOS_SECOES
    assert [t.label for t in at_padrao.tabs] == [s.rotulo for s in env.config.dashboard.secoes] == ROTULOS_SECOES
    for i, aba in enumerate(at_padrao.tabs):
        cabecalho = aba.markdown[0].value  # o primeiro elemento de cada seção é o cabeçalho
        assert 'class="secao-header"' in cabecalho
        assert f'<div class="secao-titulo">{html.escape(ROTULOS_SECOES[i])}</div>' in cabecalho
        assert f"Seção {i + 1} de 6" in cabecalho


def test_dashboard__ordem_e_rotulos_das_secoes__vem_do_config(tmp_path: Path) -> None:
    secoes = [{"id": "intro", "rotulo": "Abertura"}, {"id": "dados", "rotulo": "Fontes <e> chaves"},
              {"id": "H1", "rotulo": "Água"}, {"id": "H2", "rotulo": "Esgoto"}, {"id": "H3", "rotulo": "Prestador"},
              {"id": "municipios", "rotulo": "Consulta"}]
    env_r = build_dashboard_env(tmp_path, muns_sinteticos(), secoes=secoes)

    at = _rodar(env_r.config_path)

    assert not at.exception
    assert [t.label for t in at.tabs] == [s["rotulo"] for s in secoes]
    assert '<div class="secao-titulo">Fontes &lt;e&gt; chaves</div>' in at.tabs[DADOS].markdown[0].value
    assert "Apresenta:" not in _html_de(at)  # nenhum apresentador configurado
    assert "Sem apresentador" in _html_de(at.tabs[INTRO])  # cartões das hipóteses


def test_dashboard__apresentador_no_cabecalho(at_padrao: AppTest) -> None:
    for i, aba in enumerate(at_padrao.tabs):
        cabecalho = aba.markdown[0].value
        if i in APRESENTADORES:
            assert f"Apresenta: {APRESENTADORES[i]}" in cabecalho, i
            assert [n for n in set(APRESENTADORES.values()) if n in cabecalho] == [APRESENTADORES[i]]
        else:
            assert "Apresenta:" not in cabecalho and "Consulta livre" in cabecalho  # Municípios
    # cartões das hipóteses na Introdução: enunciado e apresentador
    intro = _html_de(at_padrao.tabs[INTRO])
    for h, aba in (("H1", H1), ("H2", H2), ("H3", H3)):
        assert f'<div class="hip-quem">Apresenta: {APRESENTADORES[aba]}</div>' in intro, h


def test_apresentador_vindo_do_config_e_escapado(tmp_path: Path) -> None:
    from tests.conftest import BASE_CONFIG

    secoes = [dict(s) for s in BASE_CONFIG["dashboard"]["secoes"]]
    secoes[2]["apresentador"] = "Ana <script>alert(1)</script> & Cia"
    env_a = build_dashboard_env(tmp_path, muns_sinteticos(), secoes=secoes)

    at = _rodar(env_a.config_path)

    cabecalho = at.tabs[H1].markdown[0].value
    assert "Apresenta: Ana &lt;script&gt;alert(1)&lt;/script&gt; &amp; Cia" in cabecalho
    assert "<script" not in _html_de(at)


def test_dashboard__configuracao_invalida_das_secoes__na_tela(env: DashboardEnv, tmp_path: Path) -> None:
    """Na tela, o `ConfigError` de seção vira a mensagem "Configuração inválida", nomeando a chave, sem stack trace."""
    documento = yaml.safe_load(env.config_path.read_text(encoding="utf-8"))
    documento["dashboard"]["secoes"][2]["apresentador"] = "  "
    cfg = tmp_path / "config.yaml"
    cfg.write_text(yaml.safe_dump(documento, allow_unicode=True), encoding="utf-8")

    at = _rodar(cfg)

    assert not at.exception and len(at.error) == 1
    assert "Configuração inválida" in at.error[0].value and "dashboard.secoes[2].apresentador" in at.error[0].value
    assert not at.tabs and "Traceback" not in _textos(at)


# --- Conteúdo ausente ou inválido -------------------------------------------------------------------------------


def _conteudo_alterado(destino: Path, alterar: Any) -> Path:
    documento = _conteudo()
    alterar(documento)
    destino.write_text(yaml.safe_dump(documento, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return destino


@pytest.mark.parametrize("caso", ["ausente", "yaml_invalido", "chave_faltando", "texto_vazio", "marcador_desconhecido",
                                  "marcador_com_atributo"])
def test_dashboard__conteudo_ausente_ou_invalido(at_padrao: AppTest, tmp_path: Path, caso: str) -> None:
    alvo = tmp_path / "textos.yaml"
    chave = {"ausente": None, "yaml_invalido": None, "chave_faltando": "hipoteses.H2.mecanismo",
             "texto_vazio": "introducao.lead", "marcador_desconhecido": "dados.chave",
             "marcador_com_atributo": "hipoteses.H1.leitura[0]"}[caso]
    if caso == "yaml_invalido":
        alvo.write_text("introducao: {lead: [sem fechar\n", encoding="utf-8")
    elif caso == "chave_faltando":
        _conteudo_alterado(alvo, lambda d: d["hipoteses"]["H2"].pop("mecanismo"))
    elif caso == "texto_vazio":
        _conteudo_alterado(alvo, lambda d: d["introducao"].update(lead="  "))
    elif caso == "marcador_desconhecido":
        _conteudo_alterado(alvo, lambda d: d["dados"].update(chave="São {numero_magico} municípios."))
    elif caso == "marcador_com_atributo":
        _conteudo_alterado(alvo, lambda d: d["hipoteses"]["H1"]["leitura"].__setitem__(0, "Ver {municipios.real}."))
    env_c = build_dashboard_env(tmp_path / "env", muns_sinteticos(), conteudo=alvo)

    at = _rodar(env_c.config_path)

    assert not at.exception and not at.error
    avisos = [w.value for w in at.warning if "Textos das seções indisponíveis" in w.value]
    assert len(avisos) == 1 and "textos.yaml" in avisos[0]
    if chave:
        assert chave in avisos[0]
    assert "Traceback" not in _textos(at) and 'File "' not in _textos(at)
    # as seções renderizam sem os textos longos …
    assert [t.label for t in at.tabs] == ROTULOS_SECOES
    tudo = _todo_texto(at)
    c = _conteudo()
    for texto in (c["introducao"]["contexto"][1], c["dados"]["fontes"]["censo2022_agua"]["uso"], c["dados"]["regras_ligacao"][0],
                  c["criterio"]["quartis"]):
        assert _inicio(texto) not in _compacto(tudo)
    # … e números, gráficos e tabelas continuam (os mesmos da renderização com o conteúdo do projeto)
    assert _metricas(at) == _metricas(at_padrao)
    assert len(at.get("plotly_chart")) == len(at_padrao.get("plotly_chart")) == 17
    assert len(at.dataframe) == len(at_padrao.dataframe) and len(at.get("graphviz_chart")) == 1
    for i in (H1, H2, H3):
        assert "Parte descritiva do critério" in _html_de(at.tabs[i])  # o critério continua avaliado
    assert "não pôde ser lido" not in "\n".join(w.value for w in at.warning if "manifesto" in w.value.lower())


def test_conteudo_do_projeto_aparece_na_tela(at_padrao: AppTest) -> None:
    """Controle do teste acima: com o conteúdo válido, os textos longos aparecem (marcadores preenchidos)."""
    tudo = _compacto(_todo_texto(at_padrao))
    c = _conteudo()
    for texto in (c["introducao"]["contexto"][1], c["dados"]["fontes"]["censo2022_agua"]["uso"], c["dados"]["regras_ligacao"][0],
                  c["criterio"]["quartis"]):
        assert _inicio(texto) in tudo
    assert "{" not in "".join(m.value for m in at_padrao.markdown if "<style>" not in m.value)  # nada sem preencher
    assert not any("Textos das seções indisponíveis" in w.value for w in at_padrao.warning)


# --- Conteúdo da introdução -------------------------------------------------------------------------------------


def test_dashboard__conteudo_da_introducao(at_padrao: AppTest, env: DashboardEnv) -> None:
    intro = at_padrao.tabs[INTRO]
    pagina = _html_de(intro)
    painel = env.config.dashboard

    assert f'<p class="lead">{html.escape(painel.pergunta)}</p>' in pagina  # pergunta do config.yaml
    for h in ("H1", "H2", "H3"):
        assert html.escape(painel.hipoteses[h]) in pagina  # enunciados nos cartões
    assert [m[0] for m in _kpis_intro(at_padrao)] == ["Municípios", "Nascidos vivos", "Óbitos pós-neonatais",
                                                     "Taxa pós-neonatal", "Taxa neonatal precoce"]
    assert len(_mapas(intro)) == 1 and _figura(intro, "ranking")["data"][0]["orientation"] == "h"  # mapa + ranking
    assert any("sub-registro" in w.value for w in intro.warning)
    assert "Por que o componente pós-neonatal" in pagina and "Limitações gerais" in pagina
    for limitacao in painel.limitacoes:
        assert html.escape(limitacao) in pagina
    contexto = _conteudo()["introducao"]["contexto"]
    assert all(_inicio(t) in _compacto(pagina) for t in contexto)


# --- Arquivos da Bronze listados / Ligação pelas chaves ---------------------------------------------------------


def test_dashboard__arquivos_da_bronze_listados(at_padrao: AppTest, env: DashboardEnv) -> None:
    aba = at_padrao.tabs[DADOS]
    metricas = dict(_metricas(aba))
    total = sum(e["size_bytes"] for e in env.manifesto)

    assert (metricas["Fontes"], metricas["Arquivos brutos"]) == ("7", "11")
    assert metricas["Tamanho total (bytes)"] == _ptbr(total, 0) == "66.077"
    tabelas = [df.value for df in aba.dataframe if "Arquivo" in df.value.columns]
    assert len(tabelas) == 7  # um cartão por fonte
    assert sum(len(t) for t in tabelas) == 11
    exibidos = {(row["Arquivo"], row["URL"], row["Coleta (UTC)"], row["Formato"], row["sha256"])
                for t in tabelas for row in t.to_dict("records")}
    assert exibidos == {(e["filename"], e["url"], e["collected_at_utc"], e["format"],
                         f"{e['sha256'][:8]}…{e['sha256'][-8:]}") for e in env.manifesto}
    tamanhos = sorted(int(row["Tamanho (bytes)"].replace(".", "")) for t in tabelas for row in t.to_dict("records"))
    assert tamanhos == sorted(e["size_bytes"] for e in env.manifesto)
    assert not any("sem arquivo" in w.value or "não pôde ser lido" in w.value for w in aba.warning)


def test_dashboard__ligacao_pelas_chaves(at_padrao: AppTest, env: DashboardEnv) -> None:
    aba = at_padrao.tabs[DADOS]
    chave = next(df.value for df in aba.dataframe if "Campo do código IBGE" in df.value.columns)
    campos = dict(zip(chave["Fonte"], chave["Campo do código IBGE"]))
    cobertos = dict(zip(chave["Fonte"], chave["Municípios cobertos"]))

    assert dict(_metricas(aba))["Chave comum"] == "cod_municipio"
    assert campos == {"ibge_municipios": "id", "ibge_malha_municipal": "properties.codarea", "censo2022_agua": "D1C",
                      "censo2022_esgoto": "D1C", "rc_obitos": "D1C", "rc_nascidos": "D1C",
                      "sinisa2023": "Codigo do IBGE"}
    assert cobertos == {f: ("11 de 12" if f == "sinisa2023" else "12 de 12") for f in campos}  # da Gold
    assert dict(zip(chave["Fonte"], chave["Arquivos"])) == {f: (3 if f.startswith("rc_") else 1) for f in campos}
    pagina = _html_de(aba)
    assert "Chave comum: cod_municipio" in pagina and "VARCHAR(7)" in pagina
    dot = aba.get("graphviz_chart")[0].proto.spec
    for fonte, campo in campos.items():
        assert f'"f_{fonte}"' in dot
        assert f'label="{campo} → cod_municipio"' in dot, fonte
    assert dot.count('[label="cod_municipio"') >= 8  # Silver → Gold pela chave
    assert '"t_gold.fato_saneamento_mortalidade"' in dot and '"t_gold.dim_municipio"' in dot
    # regras de ligação com os marcadores calculados da Gold (sem informação = 1, SINISA 11 de 12)
    assert "Cobertura do SINISA: 11 de 12 municípios" in _texto_puro(pagina)
    assert '"Sem informação" (1 municípios)' in _texto_puro(pagina)


# --- Manifesto ausente ou inválido / Entrada malformada ---------------------------------------------------------


@pytest.mark.parametrize("manifesto", [None, b"{ nao e json", b"\x00\x01", {"arquivos": []}],
                         ids=["ausente", "json_invalido", "binario", "objeto"])
def test_dashboard__manifesto_ausente_ou_invalido(at_padrao: AppTest, tmp_path: Path, manifesto: Any) -> None:
    env_m = build_dashboard_env(tmp_path / "env", muns_sinteticos(), manifesto=manifesto)
    bronze = env_m.config.paths.bronze
    antes = _arvore(bronze) if bronze.exists() else None

    at = _rodar(env_m.config_path)

    assert not at.exception and not at.error
    aba = at.tabs[DADOS]
    avisos = [w.value for w in aba.warning]
    assert any("manifesto da Bronze não pôde ser lido" in a for a in avisos), avisos
    assert dict(_metricas(aba))["Arquivos brutos"] == "0" and dict(_metricas(aba))["Tamanho total (bytes)"] == "0"
    assert sum(1 for i in aba.info if "Não há arquivo desta fonte no manifesto" in i.value) == 7
    # as demais seções renderizam normalmente
    assert [t.label for t in at.tabs] == ROTULOS_SECOES
    for i in (INTRO, H1, H2, H3, MUNICIPIOS):
        assert _metricas(at.tabs[i]) == _metricas(at_padrao.tabs[i])
        assert len(at.tabs[i].get("plotly_chart")) == len(at_padrao.tabs[i].get("plotly_chart"))
    # nada gravado
    assert (_arvore(bronze) if bronze.exists() else None) == antes
    if manifesto is None:
        assert not bronze.exists()


def test_dashboard__entrada_malformada_no_manifesto(tmp_path: Path) -> None:
    from tests.conftest import BASE_CONFIG
    from tests.dashboard_support import manifesto_sintetico

    entradas = [e for e in manifesto_sintetico(BASE_CONFIG["sources"]) if e["source_id"] != "sinisa2023"]
    del entradas[3]["sha256"]
    entradas[5]["size_bytes"] = "1.000"
    entradas.append({"source_id": "rc_obitos", "format": "sidra_json"})  # sem filename
    env_m = build_dashboard_env(tmp_path / "env", muns_sinteticos(), manifesto=entradas)

    at = _rodar(env_m.config_path)

    assert not at.exception and not at.error
    aba = at.tabs[DADOS]
    avisos = [w.value for w in aba.warning]
    assert any(f"entrada nº 4 (índice 3), '{entradas[3]['filename']}'" in a and "sha256" in a for a in avisos)
    assert any(f"entrada nº 6 (índice 5), '{entradas[5]['filename']}'" in a and "size_bytes" in a for a in avisos)
    assert any("entrada nº 11 (índice 10) omitida" in a for a in avisos)  # sem filename: só a posição
    assert any("Fonte 'sinisa2023' sem arquivo no manifesto" in a for a in avisos)
    assert any("Fonte 'censo2022_esgoto' sem arquivo no manifesto" in a for a in avisos)  # o único dela era o nº 4
    assert dict(_metricas(aba))["Arquivos brutos"] == "8"  # 10 entradas − 2 malformadas (a nº 11 também é)
    infos = [i.value for i in aba.info if "Não há arquivo desta fonte no manifesto" in i.value]
    assert len(infos) == 2  # os cartões do SINISA e do esgoto
    chave = next(df.value for df in aba.dataframe if "Campo do código IBGE" in df.value.columns)
    arquivos = dict(zip(chave["Fonte"], chave["Arquivos"]))
    assert arquivos == {"ibge_municipios": 1, "ibge_malha_municipal": 1, "censo2022_agua": 1, "censo2022_esgoto": 0,
                        "rc_obitos": 2, "rc_nascidos": 3, "sinisa2023": 0}


def test_textos_do_manifesto_nunca_vao_como_html(tmp_path: Path) -> None:
    from tests.conftest import BASE_CONFIG
    from tests.dashboard_support import manifesto_sintetico

    entradas = manifesto_sintetico(BASE_CONFIG["sources"])
    entradas[0]["filename"] = '<img src=x onerror="alert(1)">.json'
    entradas[0]["url"] = "javascript:alert(1)"
    entradas[1]["collected_at_utc"] = "<script>alert(2)</script>"
    entradas[2]["size_bytes"] = "<b>grande</b>"  # malformada: vai para o aviso
    env_m = build_dashboard_env(tmp_path / "env", muns_sinteticos(), manifesto=entradas)

    at = _rodar(env_m.config_path)

    assert not at.exception
    html_injetado = _html_de(at)
    assert "<img" not in html_injetado and "<script" not in html_injetado and "javascript:" not in html_injetado
    tabelas = [df.value for df in at.tabs[DADOS].dataframe if "Arquivo" in df.value.columns]
    assert '<img src=x onerror="alert(1)">.json' in {a for t in tabelas for a in t["Arquivo"]}  # texto, em tabela
    assert "<script>alert(2)</script>" in {a for t in tabelas for a in t["Coleta (UTC)"]}
    # avisos do manifesto vão por st.warning (sem HTML); o texto malformado fica como texto
    assert any("'<b>grande</b>'" in w.value for w in at.tabs[DADOS].warning)


# --- Blocos de cada hipótese / Como medimos ---------------------------------------------------------------------


def _cartao_de(no: Any, titulo: str) -> Any:
    """O contêiner de cartão (`_cartao`) cujo cabeçalho tem o título dado, procurado em toda a árvore de `no`."""
    achados: list[Any] = []

    def visita(bloco: Any) -> None:
        filhos = getattr(bloco, "children", None)
        if not isinstance(filhos, dict):
            return
        primeiro = str(getattr(filhos.get(0), "value", ""))
        if 'class="card-header"' in primeiro and f"<span>{html.escape(titulo)}</span>" in primeiro:
            achados.append(bloco)
        for filho in filhos.values():
            visita(filho)

    visita(no)
    assert len(achados) == 1, (titulo, len(achados))
    return achados[0]


@pytest.mark.parametrize("aba, hipotese", [(H1, "H1"), (H2, "H2"), (H3, "H3")])
def test_dashboard__blocos_de_cada_hipotese(at_padrao: AppTest, env: DashboardEnv, aba: int, hipotese: str) -> None:
    secao = at_padrao.tabs[aba]
    cabecalho = secao.markdown[0].value
    assert html.escape(env.config.dashboard.hipoteses[hipotese]) in cabecalho  # enunciado no cabeçalho
    assert "critério" in cabecalho  # badge do estado do critério
    assert len(secao.metric) >= 4 and secao.dataframe and len(secao.get("plotly_chart")) >= 4
    leitura = _cartao_de(secao, "Leitura")
    assert "Parte descritiva do critério" in _html_de(leitura) and "Análise seguinte" in _todo_texto(leitura)
    assert _cartao_de(secao, "Como medimos").markdown
    for chave in ("mecanismo", "sustentaria", "leitura", "limitacao"):  # o roteiro é falado, não fica na tela
        textos = _conteudo()["hipoteses"][hipotese][chave]
        for texto in textos if isinstance(textos, list) else [textos]:
            assert _inicio(data.preencher(texto, data.marcadores(data.load_gold(env.config.database), env.config))) \
                not in _compacto(_todo_texto(secao))
    mapas = _mapas(secao)
    if hipotese == "H3":
        assert len(mapas) == 1 and all(t.get("showlegend") for t in mapas[0]["data"])  # mapa dos grupos
        assert [t["name"].rsplit(" (", 1)[0] for t in mapas[0]["data"]] == [
            "Companhia estadual (COSANPA)", "Serviço municipal", "Empresa privada", "Mais de um prestador",
            "Sem informação no SINISA 2023"]
    else:
        coluna = "pct_dom_sem_rede_agua" if hipotese == "H1" else "pct_dom_esgoto_precario"
        assert len(mapas) == 2  # exposição e taxa pós-neonatal
        assert _figura(secao, f"mapa_{hipotese}_{coluna}") and _figura(secao, f"mapa_{hipotese}_tx_mort_pos_neonatal")


def test_dashboard__como_medimos_com_as_categorias_da_fonte(at_padrao: AppTest, env: DashboardEnv) -> None:
    regras = env.config.silver
    for aba, tabela, codigos in (
        (H1, regras.censo_agua, [72144]),
        (H2, regras.censo_esgoto, [72113, 92858, 72114, 72115, 92861]),
    ):
        bloco = _cartao_de(at_padrao.tabs[aba], "Como medimos")
        pagina = _html_de(bloco)
        exposicao = next(m.value for m in bloco.markdown if "Exposição" in m.value)
        assert [c.codigo for c in tabela.categorias if c.marcada] == codigos  # do config
        assert f"Tabela SIDRA <b>{tabela.tabela_sidra}</b>" in exposicao
        assert re.findall(r'<li><span class="badge text-bg-light">(\d+)</span>', exposicao) == [str(c) for c in codigos]
        for c in tabela.categorias:
            if c.marcada:
                assert html.escape(c.descricao) in exposicao
        assert f"Total = categoria <b>{tabela.total}</b>" in exposicao
        assert "46290" not in pagina  # subtotal descartado nunca aparece como categoria
        assert "<b>2654</b>" in pagina and "<b>2612</b>" in pagina and "5935" in pagina and "5923" in pagina
    assert "6803" in _html_de(_cartao_de(at_padrao.tabs[H1], "Como medimos"))
    assert "6805" in _html_de(_cartao_de(at_padrao.tabs[H2], "Como medimos"))
    h3 = _cartao_de(at_padrao.tabs[H3], "Como medimos")
    papeis = h3.dataframe[0].value
    assert list(papeis["Papel no critério"]) == ["hipótese", "comparação", "comparação", "transparência",
                                                 "transparência"]
    assert list(papeis["Municípios (Pará)"]) == [4, 4, 2, 1, 1]
    assert "<code>Natureza Jurídica</code>" in _html_de(h3)


def test_como_medimos_segue_o_config_na_tela(tmp_path: Path) -> None:
    """Nada digitado: retirar 92858 das categorias precárias do config tira a categoria do cartão de H2."""
    from tests.conftest import BASE_CONFIG

    env_c = build_dashboard_env(tmp_path, muns_sinteticos())
    documento = yaml.safe_load(env_c.config_path.read_text(encoding="utf-8"))
    documento["silver"]["censo_esgoto"]["categorias"][92858]["precario"] = False
    env_c.config_path.write_text(yaml.safe_dump(documento, allow_unicode=True), encoding="utf-8")
    assert BASE_CONFIG["silver"]["censo_esgoto"]["categorias"][92858]["precario"] is True

    at = _rodar(env_c.config_path)

    exposicao = next(m.value for m in _cartao_de(at.tabs[H2], "Como medimos").markdown if "Exposição" in m.value)
    assert re.findall(r'<li><span class="badge text-bg-light">(\d+)</span>', exposicao) == [
        "72113", "72114", "72115", "92861"]


# --- Critério descritivo (H1/H2), critério de H3 e critério com filtros -----------------------------------------


def _alerta_criterio(no: Any) -> str:
    alertas = [m.value for m in no.markdown if "Parte descritiva do critério de lauda/01_objetivo_e_recorte.md" in m.value]
    assert len(alertas) == 1
    return alertas[0]


def _oraculo_quartis(fato: dict[str, dict[str, Any]], quartil: str, codigos: set[str]) -> tuple[Fraction, Fraction]:
    def taxa(q: int, obitos: str) -> Fraction:
        membros = [g for c, g in fato.items() if c in codigos and g[quartil] == q]
        return Fraction(sum(g[obitos] for g in membros) * MULT, sum(g["nascidos_vivos"] for g in membros))

    return (taxa(4, "obitos_pos_neonatal") - taxa(1, "obitos_pos_neonatal"),
            taxa(4, "obitos_neonatal_precoce") - taxa(1, "obitos_neonatal_precoce"))


@pytest.mark.parametrize("aba, quartil", [(H1, "quartil_sem_rede_agua"), (H2, "quartil_esgoto_precario")])
def test_dashboard__criterio_descritivo_avaliado_sobre_os_numeros_exibidos(
    at_padrao: AppTest, fato_gold: dict[str, dict[str, Any]], aba: int, quartil: str,
) -> None:
    dif_pos, dif_pre = _oraculo_quartis(fato_gold, quartil, set(fato_gold))
    atendido = dif_pos > 0 and dif_pos > dif_pre
    alerta = _alerta_criterio(at_padrao.tabs[aba])
    metricas = dict(_metricas(at_padrao.tabs[aba]))

    assert ("alert-success" in alerta) is atendido and ("alert-secondary" in alerta) is not atendido
    assert ("atendida — critério descritivo atendido, sem teste" if atendido else
            "não atendida — hipótese não sustentada descritivamente") in alerta
    assert f"Q4 − Q1 pós-neonatal: <b>{_sinal(half_up(dif_pos))}</b>" in alerta
    assert f"Q4 − Q1 neonatal precoce: <b>{_sinal(half_up(dif_pre))}</b>" in alerta
    assert metricas["Q4 − Q1, taxa pós-neonatal"] == _sinal(half_up(dif_pos))  # o mesmo número exibido no KPI
    assert metricas["Q4 − Q1, taxa neonatal precoce"] == _sinal(half_up(dif_pre))
    assert "Avaliado sobre os 12 municípios do Pará (sem filtro)." in alerta
    assert "Análise seguinte" in _todo_texto(_cartao_de(at_padrao.tabs[aba], "Leitura"))
    for palavra in PALAVRAS_PROIBIDAS:
        assert palavra not in _todo_texto(at_padrao.tabs[aba]).lower(), palavra


def test_dashboard__criterio_de_h3(at_padrao: AppTest, fato_gold: dict[str, dict[str, Any]]) -> None:
    def grupo(i: int) -> tuple[Fraction, Fraction]:
        membros = [g for g in fato_gold.values() if g["id_tipo_prestador"] == i]
        pcts = sorted(Fraction(g["pct_dom_sem_rede_agua"]) for g in membros)
        n = len(pcts)
        mediana = pcts[n // 2] if n % 2 else (pcts[n // 2 - 1] + pcts[n // 2]) / 2
        return Fraction(sum(g["obitos_pos_neonatal"] for g in membros) * MULT,
                        sum(g["nascidos_vivos"] for g in membros)), mediana

    valores = {i: grupo(i) for i in (1, 2, 3)}
    atendido = all(valores[1][k] > max(valores[2][k], valores[3][k]) for k in (0, 1))
    alerta = _alerta_criterio(at_padrao.tabs[H3])

    assert ("não atendida" in alerta) is not atendido
    for i, nome in ((1, "Companhia estadual (COSANPA)"), (2, "Serviço municipal"), (3, "Empresa privada")):
        tx, md = valores[i]
        assert f"{nome}: mediana <b>{_ptbr(half_up(md))}</b> % · taxa <b>{_ptbr(half_up(tx))}</b>" in alerta
    metricas = dict(_metricas(at_padrao.tabs[H3]))
    assert metricas["Maior taxa entre os outros"] == _ptbr(half_up(max(valores[2][0], valores[3][0])))
    assert metricas["Maior mediana entre os outros"] == _ptbr(half_up(max(valores[2][1], valores[3][1])))
    assert metricas["Taxa pós-neonatal — Companhia estadual (COSANPA)"] == _ptbr(half_up(valores[1][0]))
    for palavra in PALAVRAS_PROIBIDAS:
        assert palavra not in _todo_texto(at_padrao.tabs[H3]).lower(), palavra


def test_dashboard__criterio_atendido_na_tela(tmp_path: Path) -> None:
    env_g = build_dashboard_env(tmp_path, muns_gradiente())

    at = _rodar(env_g.config_path)

    assert not at.exception
    for aba in (H1, H2):
        alerta = _alerta_criterio(at.tabs[aba])
        assert 'class="alert alert-success"' in alerta
        assert "atendida — critério descritivo atendido, sem teste" in alerta and "não atendida" not in alerta
        assert "Q4 − Q1 pós-neonatal: <b>+9,00</b> · Q4 − Q1 neonatal precoce: <b>0,00</b>" in alerta
    alerta = _alerta_criterio(at.tabs[H3])
    assert 'class="alert alert-success"' in alerta
    assert "Companhia estadual (COSANPA): mediana <b>63,00</b> % · taxa <b>10,50</b>" in alerta
    assert "Empresa privada: mediana <b>39,00</b> % · taxa <b>6,50</b>" in alerta
    for aba in (H1, H2, H3):
        for palavra in PALAVRAS_PROIBIDAS:
            assert palavra not in _todo_texto(at.tabs[aba]).lower()


def test_dashboard__criterio_com_filtros__reavaliado_na_selecao(at: AppTest, gold: data.GoldData,
                                                                fato_gold: dict[str, dict[str, Any]]) -> None:
    at.slider(key="filtro_nv").set_value(500).run()  # tira 1510012 (0 NV) e 1510001 (307); Q1 e Q4 continuam
    sel = set(gold.municipios.loc[gold.municipios["nascidos_vivos"] >= 500, "cod_municipio"])
    n = len(sel)

    assert not at.exception and n == 10
    for aba, quartil in ((H1, "quartil_sem_rede_agua"), (H2, "quartil_esgoto_precario")):
        dif_pos, dif_pre = _oraculo_quartis(fato_gold, quartil, sel)
        alerta = _alerta_criterio(at.tabs[aba])
        assert f"Q4 − Q1 pós-neonatal: <b>{_sinal(half_up(dif_pos))}</b>" in alerta
        assert f"Q4 − Q1 neonatal precoce: <b>{_sinal(half_up(dif_pre))}</b>" in alerta
        assert f"Vale para a seleção atual ({n} de 12 municípios)." in alerta
        assert ("não atendida" in alerta) is not (dif_pos > 0 and dif_pos > dif_pre)
    assert f"Vale para a seleção atual ({n} de 12 municípios)." in _alerta_criterio(at.tabs[H3])


def test_dashboard__criterio_com_filtros__quartil_ou_grupo_vazio(at: AppTest) -> None:
    at.multiselect(key="filtro_grupos").set_value([1]).run()  # só COSANPA: i = 1..4 → quartis de água 1 e 2

    assert not at.exception and not at.error
    h1 = _alerta_criterio(at.tabs[H1])
    assert 'class="alert alert-warning"' in h1 and "indisponível na seleção" in h1 and "Q4" in h1
    assert "Vale para a seleção atual (4 de 12 municípios)." in h1
    assert "Amplie os filtros" in h1 and "Q4 − Q1 pós-neonatal" not in h1
    h3 = _alerta_criterio(at.tabs[H3])
    assert "indisponível na seleção" in h3 and "Serviço municipal" in h3 and "Empresa privada" in h3
    assert dict(_metricas(at.tabs[H1]))["Q4 − Q1, taxa pós-neonatal"] == "—"
    assert dict(_metricas(at.tabs[H3]))["Maior taxa entre os outros"] == "—"


# --- Figuras renderizadas sem linhas / Código sem linhas --------------------------------------------------------

TRACOS_PERMITIDOS = {"choropleth", "bar", "scatter", "pie"}  # pie só como rosca (hole), decisão 82
TRACOS_PROIBIDOS = {"indicator", "funnelarea", "sunburst", "treemap"}


def _assert_sem_linhas(figuras: list[dict[str, Any]]) -> None:
    assert figuras
    for figura in figuras:
        layout = figura.get("layout", {})
        assert not layout.get("shapes"), layout.get("shapes")
        assert "yaxis2" not in layout and not any(k.startswith("yaxis") and k != "yaxis" for k in layout)
        for traco in figura["data"]:
            tipo = traco.get("type", "scatter")  # Plotly: traço sem tipo é scatter
            assert tipo not in TRACOS_PROIBIDOS and tipo in TRACOS_PERMITIDOS, tipo
            if tipo == "pie":
                assert traco.get("hole", 0) >= 0.5, traco.get("hole")  # rosca, nunca pizza cheia
            if tipo == "scatter":
                assert traco.get("mode") == "markers", traco.get("mode")  # nem ausente (lines+markers) nem lines
                assert not traco.get("fill") or traco["fill"] == "none"
                assert "line" not in {k for k in traco if k != "marker"}
    assert "trendline" not in json.dumps(figuras) and '"hline"' not in json.dumps(figuras)


def test_dashboard__kpis_sem_minigraficos(at: AppTest) -> None:
    metricas = [metrica for metrica in at.metric]
    for aba in at.tabs:
        metricas.extend(aba.metric)
    assert metricas
    assert all(not metrica.proto.chart_data for metrica in metricas)


def test_dashboard__legendas_visiveis_nos_graficos(at_padrao: AppTest) -> None:
    texto = _textos(at_padrao)
    for legenda in (
        "Cada área é um município; a cor representa",
        "Rosa = mortalidade pós-neonatal; cinza = neonatal precoce",
        "Cada ponto = um município; eixo X = exposição",
        "Cada cor identifica o grupo de prestador",
        "Cores fortes = COSANPA, serviço municipal e empresa privada",
        "para a mesma métrica do mapa",
    ):
        assert legenda in texto


def test_dashboard__figuras_renderizadas_sem_linhas(at: AppTest) -> None:
    _assert_sem_linhas(_figuras(at))
    for eixo in ("eixo_H1", "eixo_H2"):
        at.radio(key=eixo).set_value("tx_mort_neonatal_precoce").run()
    at.radio(key="metrica_mapa").set_value("pct_dom_esgoto_precario").run()
    at.radio(key="ordem_ranking").set_value("Menores valores").run()
    _assert_sem_linhas(_figuras(at))
    at.multiselect(key="filtro_grupos").set_value([2]).run()
    at.slider(key="filtro_nv").set_value(500).run()
    _assert_sem_linhas(_figuras(at))
    assert len(at.get("plotly_chart")) == 17


def test_dashboard__figuras_renderizadas_sem_linhas__detecta_violacao() -> None:
    """Controle: a checagem reprova linhas de fato (scatter sem `mode`, `lines+markers`, shapes, eixo duplo, pizza cheia)."""
    base = {"data": [{"type": "bar"}], "layout": {}}
    for ruim in ({"data": [{"type": "scatter"}], "layout": {}},
                 {"data": [{"type": "scatter", "mode": "lines+markers"}], "layout": {}},
                 {"data": [{"type": "scatter", "mode": "markers", "fill": "tozeroy"}], "layout": {}},
                 {"data": [{"type": "bar"}], "layout": {"shapes": [{"type": "line"}]}},
                 {"data": [{"type": "bar"}], "layout": {"yaxis2": {}}},
                 {"data": [{"type": "pie"}], "layout": {}}, {"data": [{"type": "indicator"}], "layout": {}}):
        with pytest.raises(AssertionError):
            _assert_sem_linhas([base, ruim])
    _assert_sem_linhas([base, {"data": [{"type": "pie", "hole": 0.7}], "layout": {}}])  # rosca é permitida


_CODIGO_PROIBIDO = [r"px\.line\b", r"px\.area\b", r"px\.pie\b", r"go\.Indicator\b", r"add_hline",
                    r"add_vline", r"add_shape", r"st\.line_chart", r"st\.area_chart", r"secondary_y", r"yaxis2",
                    r"st\.bar_chart", r"st\.altair_chart", r"st\.vega_lite_chart", r"mode\s*=\s*['\"][^'\"]*lines",
                    r"\bfill\s*=", r"go\.Funnelarea", r"go\.Sunburst", r"go\.Treemap", r"px\.scatter\b"]


@pytest.mark.parametrize("padrao", _CODIGO_PROIBIDO)
def test_dashboard__codigo_sem_linhas(padrao: str) -> None:
    for p in FONTES_PY:
        assert not re.search(padrao, p.read_text(encoding="utf-8")), (p.name, padrao)


def test_codigo_sem_linhas__todo_scatter_declara_mode_markers() -> None:
    arvore = ast.parse((DASHBOARD_DIR / "app.py").read_text(encoding="utf-8"))
    scatters = [n for n in ast.walk(arvore) if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)
                and n.func.attr == "Scatter"]
    assert len(scatters) == 2
    for chamada in scatters:
        kw = {k.arg: k.value for k in chamada.keywords}
        assert isinstance(kw.get("mode"), ast.Constant) and kw["mode"].value == "markers"


# --- Estilo local / Barra de navegação --------------------------------------------------------------------------


def _literais_sem_docstring(fonte: str) -> list[str]:
    arvore = ast.parse(fonte)
    docstrings = {id(n.body[0].value) for n in ast.walk(arvore)
                  if isinstance(n, (ast.Module, ast.FunctionDef, ast.ClassDef)) and n.body
                  and isinstance(n.body[0], ast.Expr) and isinstance(n.body[0].value, ast.Constant)}
    return [n.value for n in ast.walk(arvore) if isinstance(n, ast.Constant) and isinstance(n.value, str)
            and id(n) not in docstrings]


def test_literais_sem_docstring_pega_o_codigo_e_ignora_a_documentacao() -> None:
    fonte = '"""Sem <link>."""\nX = "<link rel=x>"\ndef f():\n    """<script>"""\n    return "a"\n'
    assert _literais_sem_docstring(fonte) == ["<link rel=x>", "a"]


def test_dashboard__estilo_local(at_padrao: AppTest) -> None:
    css = estilo.CSS
    assert css.strip().startswith("<style>") and css.strip().endswith("</style>")
    for proibido in (r"<link", r"@import", r"<script", r"https?://", r"url\(", r"//[a-z0-9.-]+\.[a-z]{2,}/"):
        assert not re.search(proibido, css, re.IGNORECASE), proibido
    for p in FONTES_PY:  # literais do código (docstrings que citam o que é proibido não contam)
        for literal in _literais_sem_docstring(p.read_text(encoding="utf-8")):
            assert not re.search(r"<link|@import|<script|\.css$|https?://", literal, re.IGNORECASE), (p.name, literal)
    injetado = [m.value for m in at_padrao.markdown]
    assert sum(1 for m in injetado if "<style>" in m) == 1 and injetado[0].strip() == css.strip()
    for trecho in injetado:
        assert not re.search(r"<link|@import|<script|<iframe", trecho, re.IGNORECASE)
        for estilo_bloco in re.findall(r"<style>(.*?)</style>", trecho, re.DOTALL):
            assert not re.search(r"https?://|url\(", estilo_bloco)
    assert "#0d6efd" in css and "#212529" in css and "#f8f9fa" in css  # paleta do Bootstrap
    assert 'system-ui, -apple-system, "Segoe UI"' in css


def test_dashboard__estilo_local__tema_do_streamlit() -> None:
    tema = tomllib.loads(STREAMLIT_TOML.read_text(encoding="utf-8"))["theme"]
    assert tema["base"] == "dark" and tema["primaryColor"].lower() == "#0d6efd"
    assert tema["backgroundColor"].lower() == "#0e1014" and tema["textColor"].lower() == "#e6e8eb"
    assert not any("http" in str(v) for v in tema.values())  # nenhuma fonte baixada


def test_dashboard__barra_de_navegacao(at_padrao: AppTest, env: DashboardEnv) -> None:
    filhos = list(at_padrao.main.children.values())
    navbar = [i for i, c in enumerate(filhos) if 'class="bs-navbar"' in str(getattr(c, "value", ""))]
    filtros = next(i for i, c in enumerate(filhos) if hasattr(c, "get") and c.get("multiselect"))
    abas = next(i for i, c in enumerate(filhos) if getattr(c, "type", "") == "tab_container")

    assert navbar == [1] and navbar[0] < filtros < abas  # depois só do <style>; antes dos filtros e das seções
    nav = filhos[1].value
    assert f'<span class="navbar-brand">{html.escape(env.config.dashboard.titulo)}</span>' in nav
    assert f'<span class="navbar-text">{html.escape(env.config.dashboard.subtitulo)}</span>' in nav
    assert not at_padrao.title  # o título não é mais um st.title solto


def test_barra_de_navegacao_escapa_o_titulo(tmp_path: Path) -> None:
    env_t = build_dashboard_env(tmp_path, muns_sinteticos(), titulo="A & B <i>x</i>", subtitulo="<b>fontes</b>")
    at = _rodar(env_t.config_path)
    nav = at.main.children[1].value
    assert "A &amp; B &lt;i&gt;x&lt;/i&gt;" in nav and "&lt;b&gt;fontes&lt;/b&gt;" in nav and "<i>" not in nav


# --- Escala rosa do mapa / Mesma cor nas barras -----------------------------------------------------------------


def test_dashboard__escala_rosa_do_mapa__cores_do_config(env: DashboardEnv) -> None:
    painel = load_config(PROJECT_ROOT / "config.yaml").dashboard
    escala = painel.metrica("tx_mort_pos_neonatal").escala
    assert isinstance(escala, tuple) and len(escala) >= 2

    hls = [_hls(c) for c in escala]
    assert all(300 <= h <= 350 for h, _, _ in hls), hls  # rosa/magenta, sem vermelho nem laranja
    _, l0, s0 = hls[0]
    assert l0 <= 35 and s0 >= 50  # começa em rosa-escuro (tema escuro: o valor alto brilha)
    assert [round(l_, 1) for _, l_, _ in hls] == sorted(round(l_, 1) for _, l_, _ in hls)  # escura→clara
    _, l_fora, s_fora = _hls(painel.cores.fora)
    assert s_fora <= 10 and l_fora <= l0 - 5  # cinza neutro, mais escuro que o primeiro rosa
    assert env.config.dashboard.metrica("tx_mort_pos_neonatal").escala == escala  # a do ambiente de teste é a mesma


def test_dashboard__escala_rosa_do_mapa__na_tela(at: AppTest, env: DashboardEnv) -> None:
    painel = env.config.dashboard
    escala = list(painel.metrica("tx_mort_pos_neonatal").escala)
    esperado = [[i / (len(escala) - 1), c] for i, c in enumerate(escala)]

    principal = [t for t in _figura(at, "mapa")["data"] if t["type"] == "choropleth"][-1]
    assert principal["colorscale"] == esperado  # a lista inteira, sem o recorte de escala_inicio (D8)
    ranking = _figura(at, "ranking")["data"][0]["marker"]
    assert ranking["colorscale"] == esperado
    assert ranking["line"] == {"width": 1, "color": painel.cores.desfecho}  # contorno na cor do desfecho
    tx = [v for v in data.load_gold(env.config.database).municipios["tx_mort_pos_neonatal"] if v == v]
    assert (ranking["cmin"], ranking["cmax"]) == (min(tx), max(tx))  # faixa = a do mapa (data.faixa_metrica)
    for hipotese in ("H1", "H2"):  # o mapa da taxa nas seções de hipótese usa a mesma escala rosa
        mapa = _figura(at, f"mapa_{hipotese}_tx_mort_pos_neonatal")
        assert [t for t in mapa["data"] if t["type"] == "choropleth"][-1]["colorscale"] == esperado

    at.multiselect(key="filtro_grupos").set_value([1]).run()
    fora = _figura(at, "mapa")["data"][0]
    assert fora["colorscale"] == [[0, painel.cores.fora], [1, painel.cores.fora]] and fora["showscale"] is False


def test_escala_nomeada_continua_recortada_em_escala_inicio(at: AppTest, env: DashboardEnv) -> None:
    import plotly.express as px

    inicio = env.config.dashboard.escala_inicio
    assert inicio == 0.3
    at.radio(key="metrica_mapa").set_value("pct_dom_sem_rede_agua").run()
    primeira, ultima = px.colors.sample_colorscale("ice", [inicio, 1.0])
    escala = [t for t in _figura(at, "mapa")["data"] if t["type"] == "choropleth"][-1]["colorscale"]
    assert escala[0] == [0, primeira] and escala[-1] == [1, ultima] and len(escala) == 11
    ranking = _figura(at, "ranking")["data"][0]["marker"]
    assert ranking["colorscale"] == escala and ranking["line"]["color"] == ultima


def test_escalas_das_metricas_sem_cinza(env: DashboardEnv) -> None:
    """O cinza é reservado aos municípios fora do filtro: nenhuma métrica usa `Greys`/`gray` nem cor dessaturada."""
    for metrica in env.config.dashboard.metricas:
        if isinstance(metrica.escala, str):
            assert not re.search(r"gr[ae]y", metrica.escala, re.IGNORECASE), metrica.escala
        else:
            assert all(_hls(c)[2] > 30 for c in metrica.escala), metrica.escala
    assert env.config.dashboard.metrica("tx_mort_neonatal_precoce").escala == "Tealgrn_r"


def test_dashboard__mesma_cor_nas_barras(at_padrao: AppTest, env: DashboardEnv) -> None:
    cores = env.config.dashboard.cores
    assert len({cores.desfecho.lower(), cores.fora.lower(), cores.contraste.lower()}) == 3
    for chave in ("quartis_H1", "quartis_H2"):
        pos, pre = _figura(at_padrao, chave)["data"]
        assert pos["marker"]["color"] == cores.desfecho and pre["marker"]["color"] == cores.contraste
    assert _figura(at_padrao, "grupos_taxa")["data"][0]["marker"]["color"] == cores.desfecho
    assert _figura(at_padrao, "grupos_agua")["data"][0]["marker"]["color"] == cores.agua
    # destaque da ficha na cor do desfecho
    ficha = [t for t in _figura(at_padrao, "mapa_ficha")["data"] if t["type"] == "choropleth"]
    assert ficha[-1]["colorscale"] == [[0, cores.desfecho], [1, cores.desfecho]] and len(ficha[-1]["locations"]) == 1
    assert ficha[0]["colorscale"] == [[0, cores.fora], [1, cores.fora]]


def test_dashboard__mesma_cor_nas_barras__grupos_sem_rosa(at_padrao: AppTest, env: DashboardEnv) -> None:
    grupos = load_config(PROJECT_ROOT / "config.yaml").dashboard.cores.grupos
    assert grupos == env.config.dashboard.cores.grupos
    for cor in grupos:
        h, _, _ = _hls(cor)
        assert not 300 <= h <= 360, (cor, h)  # ≥ 30° do rosa do desfecho (330°)
    mapa = _figura(at_padrao, "mapa_H3_grupos")["data"]
    assert [t["colorscale"] for t in mapa] == [[[0, c], [1, c]] for c in grupos]  # ordem de gold.grupos_prestador
    dispersao = _figura(at_padrao, "dispersao_H3")["data"]
    assert [t["marker"]["color"] for t in dispersao] == list(grupos)
