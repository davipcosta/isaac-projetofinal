"""Apoio aos testes do dashboard: uma Gold **sintética** construída pela camada Gold real sobre uma Silver sintética.

`build_dashboard_env(diretorio, muns)` grava um `config.yaml` (cópia da config de teste, com `paths` no diretório dado
e `dashboard.resultados_gold` apontando para o `lauda/08_resultados_gold.md` do repositório), monta a Silver com
`tests.gold_support.build_silver` e roda `src.gold.run`: o banco tem exatamente o esquema e as regras da Gold real
(quartis e grupos calculados pela própria Gold). O oráculo dos números (`oraculo_*`) sai só das definições `Mun`,
com frações exatas, sem usar `src.dashboard`.

Change `dashboard-apresentacao`: como o `config.yaml` é gravado fora da raiz do projeto, `dashboard.conteudo` aponta,
em caminho **absoluto**, para o `src/dashboard/conteudo.yaml` do repositório (só leitura), e `paths.bronze` aponta, em
caminho absoluto, para uma pasta com um **manifesto sintético** (`manifesto_sintetico`: 11 arquivos das 7 fontes da
config de teste, como o manifesto versionado; nenhum arquivo de dados é gravado, só o manifesto).
"""

from __future__ import annotations

import copy
import hashlib
import json
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import yaml

import src.gold
from src.config import Config, load_config
from src.utils.run_options import RunOptions
from tests.conftest import BASE_CONFIG, PROJECT_ROOT
from tests.db_support import banco_compartilhado, usando_banco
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
CONTEUDO: Path = PROJECT_ROOT / "src" / "dashboard" / "conteudo.yaml"
MANIFESTO: str = "manifest.json"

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


def muns_gradiente() -> list[Mun]:
    """12 municípios em que a parte **descritiva** dos três critérios é atendida (caso "atendida" na tela).

    % sem rede (6% a 72%), % de esgoto precário (4% a 48%) e óbitos pós-neonatais (i por ano) crescem com i; a neonatal
    precoce é constante (1 por ano) e os nascidos vivos são iguais (1.000 por ano): Q4 − Q1 pós-neonatal = +9,00 e
    neonatal precoce = 0,00 nas duas exposições. COSANPA nos 4 de pior acesso (mediana 63% e taxa 10,50), empresa
    privada nos 4 do meio (39% e 6,50), serviço municipal nos 4 de melhor acesso (15% e 2,50).
    """
    muns = []
    for i in range(1, 13):
        rede = 1000 - 60 * i
        rudimentar = 40 * i
        prestadores = (COSANPA,) if i >= 9 else ((PRIVADA,) if i >= 5 else (PREFEITURA,))
        muns.append(Mun(cod(i), f"Gradiente {i:02d}", agua={AGUA_REDE: rede, AGUA_POCO: 1000 - rede},
                        esgoto={ESG_REDE: 1000 - rudimentar, ESG_FOSSA_RUDIMENTAR: rudimentar},
                        nv=(1000, 1000, 1000), pos=(i, i, i), precoce=(1, 1, 1), prestadores=prestadores))
    return muns


def muns_144() -> list[Mun]:
    """144 municípios (todos COSANPA, contagens fixas), para o mapa com 144 features."""
    return [Mun(cod(i), f"Município {i:03d}", agua={AGUA_REDE: 1000 - 5 * i, AGUA_POCO: 5 * i})
            for i in range(1, 145)]


def manifesto_sintetico(fontes: dict[str, Any]) -> list[dict[str, Any]]:
    """Manifesto da Bronze sintético: uma entrada por arquivo de cada fonte (um por ano no Registro Civil).

    Mesmos campos do manifesto real (`source_id`, `filename`, `path`, `url`, `collected_at_utc`, `sha256`,
    `size_bytes`, `format`); tamanhos distintos e conhecidos (`1000 × posição + 7`), sha256 do nome do arquivo.
    """
    entradas: list[dict[str, Any]] = []
    for source_id, fonte in fontes.items():
        for ano in fonte.get("years") or [None]:
            nome = fonte["filename"].replace("{ano}", str(ano)) if ano else fonte["filename"]
            entradas.append({
                "source_id": source_id, "filename": nome, "path": f"{source_id}/{nome}",
                "url": fonte["url"].replace("{ano}", str(ano)) if ano else fonte["url"],
                "collected_at_utc": f"2026-12-01T12:{len(entradas):02d}:00Z",
                "sha256": hashlib.sha256(nome.encode("utf-8")).hexdigest(),
                "size_bytes": 1000 * (len(entradas) + 1) + 7, "format": fonte["format"],
            })
    return entradas


@dataclass(frozen=True)
class DashboardEnv:
    """Config gravada, caminho do `config.yaml`, os municípios usados e o manifesto sintético gravado."""

    config: Config
    config_path: Path
    muns: list[Mun]
    manifesto: list[dict[str, Any]] = field(default_factory=list)


def build_dashboard_env(diretorio: Path, muns: list[Mun], *, manifesto: Any = True, conteudo: Path = CONTEUDO,
                        **dashboard: Any) -> DashboardEnv:
    """Grava a config, o manifesto sintético, a Silver sintética e roda a camada Gold real (tudo em `diretorio`).

    Args:
        diretorio: Pasta do ambiente (config, relatórios e `bronze/manifest.json`); o banco é um PostgreSQL próprio.
        muns: Municípios da Silver sintética.
        manifesto: `True` grava `manifesto_sintetico`; uma lista/objeto é gravado como JSON; `bytes` é gravado como
            veio (manifesto inválido); `None` não grava nada (manifesto ausente).
        conteudo: Arquivo de `dashboard.conteudo` (padrão: o `conteudo.yaml` do projeto), gravado em caminho absoluto.
        **dashboard: Chaves da seção `dashboard` sobrescritas.
    """
    data = copy.deepcopy(BASE_CONFIG)
    data["silver"]["municipios_esperados"] = len(muns)
    data["dashboard"]["resultados_gold"] = str(LAUDA_08)
    data["dashboard"]["conteudo"] = str(Path(conteudo).resolve())
    data["dashboard"].update(dashboard)
    diretorio.mkdir(parents=True, exist_ok=True)
    bronze = (diretorio / "bronze").resolve()
    data["paths"]["bronze"] = str(bronze)
    entradas: list[dict[str, Any]] = []
    if manifesto is not None:
        bronze.mkdir(parents=True, exist_ok=True)
        if manifesto is True:
            entradas = manifesto_sintetico(data["sources"])
            conteudo_manifesto: bytes = json.dumps(entradas, ensure_ascii=False, indent=2).encode("utf-8")
        elif isinstance(manifesto, bytes):
            conteudo_manifesto = manifesto
        else:
            conteudo_manifesto = json.dumps(manifesto, ensure_ascii=False, indent=2).encode("utf-8")
        (bronze / MANIFESTO).write_bytes(conteudo_manifesto)
    # banco próprio do ambiente, fixado no config (as fixtures de módulo o usam em vários testes; o `_app` dos testes
    # da tela põe este nome em PGDATABASE antes de cada execução do script)
    data["database"]["dbname"] = banco_compartilhado().dbname
    path = diretorio / "config.yaml"
    path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
    with usando_banco(data["database"]["dbname"]):
        config = load_config(path)
        build_silver(config.database, muns)
        src.gold.run(config, RunOptions())
    return DashboardEnv(config=config, config_path=path, muns=muns, manifesto=entradas)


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
