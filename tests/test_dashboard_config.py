"""Seção `dashboard` do `config.yaml` (change `dashboard-streamlit`; textos e parâmetros fora do código), offline.

Cobre a leitura da seção (caminhos resolvidos contra a raiz, métricas restritas às colunas do fato, hipóteses H1–H3,
topologia local) e a chave `escala_inicio` (ressalva R4 do reviewer: fração em [0, 1)).
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src.config import METRICAS_DASHBOARD, ConfigError, load_config
from tests.conftest import PROJECT_ROOT

Writer = Callable[[dict[str, Any]], Path]


def test_secao_dashboard_do_repositorio() -> None:
    config = load_config(PROJECT_ROOT / "config.yaml")
    painel = config.dashboard

    assert painel.resultados_gold == PROJECT_ROOT / "lauda" / "08_resultados_gold.md" and painel.resultados_gold.is_file()
    assert [m.coluna for m in painel.metricas] == ["tx_mort_pos_neonatal", "tx_mort_neonatal_precoce",
                                                   "pct_dom_sem_rede_agua", "pct_dom_esgoto_precario"]
    assert set(painel.hipoteses) == {"H1", "H2", "H3"} and all(painel.hipoteses.values())
    assert painel.topojson_url == "app/static/" and not painel.topojson_url.startswith(("http", "//"))
    assert 0 <= painel.escala_inicio < 1 and painel.escala_inicio == 0.3
    assert "sub-registro" in painel.aviso and painel.limitacoes
    assert 0 <= painel.nv_minimo_padrao <= painel.nv_minimo_maximo and painel.nv_minimo_passo > 0
    assert painel.metrica("pct_dom_sem_rede_agua").rotulo


def test_resultados_gold_relativo_a_raiz_do_config(base_config: dict[str, Any], write_config: Writer) -> None:
    config = load_config(write_config(base_config))
    assert config.dashboard.resultados_gold == (config.root / "lauda" / "08_resultados_gold.md").resolve()


@pytest.mark.parametrize("valor", [0, 0.0, 0.3, 0.999])
def test_escala_inicio_aceita_fracao_em_0_1(base_config: dict[str, Any], write_config: Writer, valor: float) -> None:
    base_config["dashboard"]["escala_inicio"] = valor
    assert load_config(write_config(base_config)).dashboard.escala_inicio == float(valor)


@pytest.mark.parametrize("valor", [1, 1.0, -0.1, 2, True, False, "0.3", None, float("nan"), float("inf"), [0.3]])
def test_escala_inicio_fora_de_0_1_e_recusada(base_config: dict[str, Any], write_config: Writer, valor: Any) -> None:
    base_config["dashboard"]["escala_inicio"] = valor
    with pytest.raises(ConfigError, match=r"dashboard\.escala_inicio"):
        load_config(write_config(base_config))


@pytest.mark.parametrize("chave", ["escala_inicio", "topojson_url", "resultados_gold", "aviso", "metricas", "hipoteses"])
def test_chave_obrigatoria_ausente(base_config: dict[str, Any], write_config: Writer, chave: str) -> None:
    del base_config["dashboard"][chave]
    with pytest.raises(ConfigError, match=chave):
        load_config(write_config(base_config))


def test_metrica_fora_do_fato_e_recusada(base_config: dict[str, Any], write_config: Writer) -> None:
    base_config["dashboard"]["metricas"]["geometria_geojson"] = {"rotulo": "x", "unidade": "x", "escala": "Blues"}
    with pytest.raises(ConfigError, match="geometria_geojson"):
        load_config(write_config(base_config))
    assert "geometria_geojson" not in METRICAS_DASHBOARD


def test_hipotese_a_mais_e_recusada(base_config: dict[str, Any], write_config: Writer) -> None:
    base_config["dashboard"]["hipoteses"]["H4"] = "nova"
    with pytest.raises(ConfigError, match="H4"):
        load_config(write_config(base_config))
