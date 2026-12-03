"""Apoio aos testes do dashboard: uma Gold **sintética** construída pela camada Gold real sobre uma Silver sintética.

`build_dashboard_env(diretorio, muns)` grava um `config.yaml` (cópia da config de teste, com `paths` no diretório dado
e `dashboard.resultados_gold` apontando para o `lauda/08_resultados_gold.md` do repositório), monta a Silver com
`tests.gold_support.build_silver` e roda `src.gold.run`: o banco tem exatamente o esquema e as regras da Gold real
(quartis e grupos calculados pela própria Gold). O oráculo dos números (`oraculo_*`) sai só das definições `Mun`,
com frações exatas, sem usar `src.dashboard`.
"""

from __future__ import annotations

import copy
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import yaml

import src.gold
from src.config import Config, load_config
from src.utils.run_options import RunOptions
from tests.conftest import BASE_CONFIG, PROJECT_ROOT
from tests.gold_support import (
    AGUA_POCO,
    AGUA_REDE,
    COSANPA,
    ESG_FOSSA_RUDIMENTAR,
    ESG_REDE,
    ESG_VALA,
    Mun,
    build_silver,
    cod,
)

LAUDA_08: Path = PROJECT_ROOT / "lauda" / "08_resultados_gold.md"

PREFEITURA = ("Prefeitura Municipal", "PM", "Município")
SAAE = ("Serviço Autônomo de Água e Esgoto", "SAAE", "Autarquia")
PRIVADA = ("Águas do Pará S.A.", "APSA", "Empresa privada")

NOMES: tuple[str, ...] = ("Belém", "Marabá", "Óbidos", "São Félix do Xingu", "Abaetetuba", "Breu Branco", "Cametá",
                          "Itaituba", "Santarém", "Altamira", "Bragança", "Ourém")


def _prestadores(i: int) -> tuple[tuple[str, str | None, str], ...]:
    if i <= 4:
        return (COSANPA,)
    if i <= 7:
        return (PREFEITURA,)
    if i == 8:
        return (SAAE,)
    if i <= 10:
        return (PRIVADA,)
    if i == 11:
        return (PREFEITURA, COSANPA)
    return ()


def muns_sinteticos() -> list[Mun]:
    """12 municípios com exposições, contagens e grupos variados (Ourém sem nascidos vivos: taxas NULL na Gold)."""
    muns = []
    for i, nome in enumerate(NOMES, start=1):
        rede = 900 - 70 * i
        rudimentar = (i * 137) % 500 + 10
        muns.append(Mun(
            cod(i), nome,
            agua={AGUA_REDE: rede, AGUA_POCO: 1000 - rede},
            esgoto={ESG_REDE: 1000 - rudimentar - 20, ESG_FOSSA_RUDIMENTAR: rudimentar, ESG_VALA: 20},
            nv=(0, 0, 0) if i == 12 else (100 * i, 90 * i + 7, 110 * i),
            pos=(i % 4, (i * 2) % 3, 1),
            precoce=(i % 3, 1, (i + 1) % 2),
            prestadores=_prestadores(i),
        ))
    return muns


def muns_144() -> list[Mun]:
    """144 municípios (todos COSANPA, contagens fixas), para o mapa com 144 features."""
    return [Mun(cod(i), f"Município {i:03d}", agua={AGUA_REDE: 1000 - 5 * i, AGUA_POCO: 5 * i})
            for i in range(1, 145)]


@dataclass(frozen=True)
class DashboardEnv:
    """Config gravada, caminho do `config.yaml` e os municípios usados."""

    config: Config
    config_path: Path
    muns: list[Mun]


def build_dashboard_env(diretorio: Path, muns: list[Mun], **dashboard: Any) -> DashboardEnv:
    """Grava a config, a Silver sintética e roda a camada Gold real (tudo em `diretorio`)."""
    data = copy.deepcopy(BASE_CONFIG)
    data["silver"]["municipios_esperados"] = len(muns)
    data["dashboard"]["resultados_gold"] = str(LAUDA_08)
    data["dashboard"].update(dashboard)
    diretorio.mkdir(parents=True, exist_ok=True)
    path = diretorio / "config.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    config = load_config(path)
    build_silver(config.paths.warehouse, muns)
    src.gold.run(config, RunOptions())
    return DashboardEnv(config=config, config_path=path, muns=muns)


# --- Oráculo ---------------------------------------------------------------------------------------------------


def half_up(valor: Fraction, casas: str = "0.01") -> float:
    """Arredondamento meio para cima a partir da fração exata."""
    return float((Decimal(valor.numerator) / Decimal(valor.denominator)).quantize(Decimal(casas),
                                                                                    rounding=ROUND_HALF_UP))


def taxa(obitos: int, nascidos: int) -> float | None:
    """Σ óbitos ÷ Σ nascidos vivos × 1.000, arredondada só no fim (ou `None`)."""
    return None if nascidos == 0 else half_up(Fraction(obitos * 1000, nascidos))


def somas(muns: list[Mun]) -> dict[str, int]:
    """Somas do triênio a partir das definições dos municípios."""
    return {
        "nascidos_vivos": sum(sum(m.nv or ()) for m in muns),
        "obitos_pos_neonatal": sum(sum(m.pos or ()) for m in muns),
        "obitos_neonatal_precoce": sum(sum(m.precoce or ()) for m in muns),
    }
