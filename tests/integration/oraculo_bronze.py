"""Oráculo da Bronze para os testes de ponta a ponta: lê `data/bronze/` **só com a biblioteca padrão**.

Os códigos do SIDRA são constantes deste arquivo (conforme `CLAUDE.md` e `lauda/01_objetivo_e_recorte.md`), e não
lidos do `config.yaml`: o oráculo fica independente da configuração que o pipeline usa. Este módulo não importa
`src` (nem `src.silver`/`src.gold`), o que é conferido por `test_oraculo_independente.py`.
"""

from __future__ import annotations

import json
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from pathlib import Path

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
BRONZE: Path = PROJECT_ROOT / "data" / "bronze"
WAREHOUSE: Path = PROJECT_ROOT / "data" / "warehouse.duckdb"
REFERENCIA: Path = PROJECT_ROOT / "lauda" / "reproducao.json"

ANOS: tuple[int, ...] = (2021, 2022, 2023)

# SIDRA 2654 (óbitos, c260 → campo D7C)
OBITO_MENOS_1_ANO, NEONATAL_PRECOCE, NEONATAL_TARDIO, POS_NEONATAL = "5922", "5923", "5931", "5935"
FAIXAS_OBITO: frozenset[str] = frozenset({NEONATAL_PRECOCE, NEONATAL_TARDIO, POS_NEONATAL})

# SIDRA 6803 (água, c1821 → D4C): total e "rede geral como forma principal"
AGUA_TOTAL, AGUA_REDE_GERAL = "72129", "72144"
AGUA_SUBTOTAIS: frozenset[str] = frozenset({"72145", "72153"})

# SIDRA 6805 (esgoto, c11558 → D4C): total, subtotal 46290 (= 72110 + 72111) e os cinco precários
ESGOTO_TOTAL, ESGOTO_SUBTOTAL = "46292", "46290"
ESGOTO_PRECARIO: frozenset[str] = frozenset({"72113", "92858", "72114", "72115", "92861"})

UF_PA: str = "15"


def valor(texto: str) -> int:
    """Valor do SIDRA: `-` é zero absoluto; qualquer outro não numérico (`..`, `...`, `X`) reprova o oráculo."""
    if texto == "-":
        return 0
    if not texto.isdigit():
        raise ValueError(f"valor inesperado na Bronze: {texto!r}")
    return int(texto)


def ler_json(relativo: str) -> list[dict[str, object]]:
    """JSON da Bronze (UTF-8, BOM tolerado)."""
    return json.loads((BRONZE / relativo).read_bytes().decode("utf-8-sig"))


def linhas_sidra(relativo: str) -> list[dict[str, str]]:
    """Linhas de dados de um JSON do SIDRA (a linha 0 é o cabeçalho)."""
    dados = ler_json(relativo)
    return dados[1:]  # type: ignore[return-value]


@dataclass(frozen=True)
class Oraculo:
    """Valores por município recalculados da Bronze.

    Attributes:
        municipios: código → nome (API de Localidades).
        nascidos: código → nascidos vivos somados no triênio.
        pos_neonatal: código → óbitos de 28 a 364 dias no triênio.
        neonatal_precoce: código → óbitos de menos de 7 dias no triênio.
        agua: código → {categoria D4C → domicílios} (inclui total e subtotais).
        esgoto: código → {categoria D4C → domicílios}.
        linhas_por_arquivo: caminho relativo → número de linhas de dados (sem o cabeçalho).
    """

    municipios: dict[str, str]
    nascidos: dict[str, int]
    pos_neonatal: dict[str, int]
    neonatal_precoce: dict[str, int]
    agua: dict[str, dict[str, int]]
    esgoto: dict[str, dict[str, int]]
    linhas_por_arquivo: dict[str, int]

    def pct_sem_rede_agua(self, codigo: str) -> Fraction:
        """100 − 100 × 72144 / 72129 (fração exata)."""
        a = self.agua[codigo]
        return 100 - Fraction(100 * a[AGUA_REDE_GERAL], a[AGUA_TOTAL])

    def pct_esgoto_precario(self, codigo: str) -> Fraction:
        """100 × Σ(72113, 92858, 72114, 72115, 92861) / 46292 (fração exata)."""
        e = self.esgoto[codigo]
        return Fraction(100 * sum(e[k] for k in ESGOTO_PRECARIO), e[ESGOTO_TOTAL])


def carregar() -> Oraculo:
    """Relê os 9 JSON da Bronze e a lista de municípios e devolve o oráculo."""
    municipios = {str(m["id"]): str(m["nome"]) for m in ler_json("ibge_municipios/ibge_municipios.json")}  # type: ignore[index]
    linhas_por_arquivo: dict[str, int] = {}
    nascidos: dict[str, int] = defaultdict(int)
    pos: dict[str, int] = defaultdict(int)
    precoce: dict[str, int] = defaultdict(int)
    for ano in ANOS:
        rel = f"rc_nascidos/rc_nascidos_{ano}.json"
        linhas = linhas_sidra(rel)
        linhas_por_arquivo[rel] = len(linhas)
        for linha in linhas:
            if linha["D3C"] != str(ano):
                raise ValueError(f"{rel}: ano {linha['D3C']}")
            nascidos[linha["D1C"]] += valor(linha["V"])
        rel = f"rc_obitos/rc_obitos_{ano}.json"
        linhas = linhas_sidra(rel)
        linhas_por_arquivo[rel] = len(linhas)
        for linha in linhas:
            if linha["D7C"] == POS_NEONATAL:
                pos[linha["D1C"]] += valor(linha["V"])
            elif linha["D7C"] == NEONATAL_PRECOCE:
                precoce[linha["D1C"]] += valor(linha["V"])
    agua: dict[str, dict[str, int]] = defaultdict(dict)
    esgoto: dict[str, dict[str, int]] = defaultdict(dict)
    for rel, destino in (("censo2022_agua/censo2022_agua.json", agua), ("censo2022_esgoto/censo2022_esgoto.json", esgoto)):
        linhas = linhas_sidra(rel)
        linhas_por_arquivo[rel] = len(linhas)
        for linha in linhas:
            if linha["D4C"] in destino[linha["D1C"]]:
                raise ValueError(f"{rel}: categoria repetida {linha['D1C']}/{linha['D4C']}")
            destino[linha["D1C"]][linha["D4C"]] = valor(linha["V"])
    return Oraculo(municipios, dict(nascidos), dict(pos), dict(precoce), dict(agua), dict(esgoto), linhas_por_arquivo)


def linhas_obitos(ano: int) -> list[dict[str, str]]:
    """Linhas de dados do arquivo de óbitos de um ano."""
    return linhas_sidra(f"rc_obitos/rc_obitos_{ano}.json")
