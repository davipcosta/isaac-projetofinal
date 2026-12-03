"""Validações da Gold e relatório `<paths.reports>/<gold.relatorio_qualidade>`.

As validações são uma lista declarada (`CHECKS`), todas **bloqueantes**: cada função consulta o banco (dentro da
transação da carga) e devolve se passou e um detalhe numérico. Se alguma falhar, a camada grava o relatório, desfaz a
transação (o esquema `gold` anterior fica intacto) e termina com erro que nomeia as validações e, quando houver, o
resumo de cada falha (por exemplo, o prestador que viola a regra da sigla exigida).

O formato do resultado (`CheckResult`) e do relatório é o mesmo da Silver (primitivas comuns em `src.utils.quality`).
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

import duckdb

from src.config import REGRA_NATUREZA, GoldConfig
from src.gold.load import COMPONENTE_NEONATAL_PRECOCE, COMPONENTE_POS_NEONATAL, FATO, GOLD_TABLES
from src.utils.db import fetch_all, fetch_dicts, scalar
from src.utils.quality import BLOQUEANTE, STATUS_FALHOU, STATUS_OK, CheckResult

logger = logging.getLogger(__name__)

_MAX_LISTED: int = 30

EXPOSICOES: tuple[tuple[str, str], ...] = (
    ("pct_dom_sem_rede_agua", "quartil_sem_rede_agua"),
    ("pct_dom_esgoto_precario", "quartil_esgoto_precario"),
)
"""Pares (percentual, quartil) do fato."""

TAXAS: tuple[tuple[str, str], ...] = (
    ("obitos_neonatal_precoce", "tx_mort_neonatal_precoce"),
    ("obitos_pos_neonatal", "tx_mort_pos_neonatal"),
)
"""Pares (contagem de óbitos, taxa) do fato."""

CASAS_MEDIANA: int = 3
"""Casas decimais da mediana no relatório. A mediana de 144 valores com 2 casas é a média dos dois centrais, que tem no
máximo 3 casas: arredondar a 3 casas só remove o erro de representação do DOUBLE (2,5949999… → 2,595)."""


class GoldQualityError(RuntimeError):
    """Alguma validação da Gold falhou (o relatório já foi gravado e o esquema anterior foi mantido)."""


@dataclass(frozen=True)
class GoldContext:
    """Parâmetros das validações.

    Attributes:
        municipios_esperados: Municípios esperados (= `silver.municipios_esperados`).
        gold: Regras da Gold (multiplicador, quantis, grupos de prestador).
    """

    municipios_esperados: int
    gold: GoldConfig


CheckFunction = Callable[[duckdb.DuckDBPyConnection, GoldContext], tuple[bool, dict[str, Any]]]


@dataclass(frozen=True)
class GoldCheck:
    """Validação declarada: nome, descrição e função que consulta o banco."""

    nome: str
    descricao: str
    funcao: CheckFunction


def run_checks(con: duckdb.DuckDBPyConnection, context: GoldContext) -> list[CheckResult]:
    """Executa todas as validações de `CHECKS`, na ordem declarada.

    Args:
        con: Conexão com os esquemas `silver` e `gold` carregados.
        context: Parâmetros das validações.

    Returns:
        Um resultado por validação (todas bloqueantes).
    """
    results = []
    for check in CHECKS:
        ok, detail = check.funcao(con, context)
        status = STATUS_OK if ok else STATUS_FALHOU
        results.append(CheckResult(check.nome, BLOQUEANTE, check.descricao, status, detail))
        (logger.info if ok else logger.error)("Validação %s (%s): %s", check.nome, BLOQUEANTE, status)
    return results


def failure_summary(results: list[CheckResult]) -> list[str]:
    """Nome e resumo (quando houver) de cada validação que falhou, para a mensagem de erro.

    Args:
        results: Resultados de `run_checks`.

    Returns:
        Um texto por validação que falhou.
    """
    return [
        f"{r.nome} ({r.detalhe['resumo']})" if r.detalhe.get("resumo") else r.nome
        for r in results if r.status == STATUS_FALHOU
    ]


def table_counts(con: duckdb.DuckDBPyConnection) -> dict[str, int]:
    """Número de linhas de cada tabela da Gold, na ordem de `GOLD_TABLES`."""
    return {table: int(scalar(con, f"SELECT COUNT(*) FROM gold.{table}")) for table in GOLD_TABLES}


def municipios_por_grupo(con: duckdb.DuckDBPyConnection) -> list[dict[str, Any]]:
    """Municípios por grupo de prestador (todos os grupos da dimensão, inclusive os vazios), na ordem do id."""
    return fetch_dicts(con, f"""
        SELECT d.id_tipo_prestador, d.descricao, COUNT(f.cod_municipio) AS municipios
        FROM gold.dim_tipo_prestador_agua AS d LEFT JOIN gold.{FATO} AS f USING (id_tipo_prestador)
        GROUP BY ALL ORDER BY d.id_tipo_prestador
    """)


def uf_summary(con: duckdb.DuckDBPyConnection, multiplicador: int) -> dict[str, Any]:
    """Totais do Pará no triênio e taxas agregadas (Σ óbitos ÷ Σ nascidos vivos × multiplicador), para o relatório."""
    row = fetch_dicts(con, f"""
        SELECT SUM(nascidos_vivos) AS nascidos_vivos, SUM(obitos_neonatal_precoce) AS obitos_neonatal_precoce,
               SUM(obitos_pos_neonatal) AS obitos_pos_neonatal,
               ROUND(SUM(obitos_neonatal_precoce) * $m / SUM(nascidos_vivos), 2) AS tx_neonatal_precoce_agregada,
               ROUND(SUM(obitos_pos_neonatal) * $m / SUM(nascidos_vivos), 2) AS tx_pos_neonatal_agregada
        FROM gold.{FATO}
    """, {"m": float(multiplicador)})[0]
    return {key: (int(value) if key.startswith(("nascidos", "obitos")) and value is not None else value)
            for key, value in row.items()}


def _mediana(coluna: str) -> str:
    """Expressão SQL da mediana de uma coluna do fato, pelo método único da Gold (decisão 48).

    `MEDIAN` sobre o DECIMAL do DuckDB trunca a média dos dois valores centrais na escala da coluna (2,595 → 2,59);
    sobre DOUBLE ela é a média exata dos dois centrais (a mesma do `median()` do pandas no notebook). O valor vai ao
    relatório com `CASAS_MEDIANA` casas; o notebook e a `lauda/` apresentam 2 casas, meio para cima (2,595 → 2,60).

    Args:
        coluna: Nome da coluna (DECIMAL) do fato.

    Returns:
        A expressão `ROUND(MEDIAN(CAST(coluna AS DOUBLE)), CASAS_MEDIANA)`.
    """
    return f"ROUND(MEDIAN(CAST({coluna} AS DOUBLE)), {CASAS_MEDIANA})"


# --- Funções de validação -----------------------------------------------------------------------------------


def _rows_per_municipio(con: duckdb.DuckDBPyConnection, context: GoldContext) -> tuple[bool, dict[str, Any]]:
    stats = fetch_all(con, f"""
        SELECT (SELECT COUNT(*) FROM gold.{FATO}), (SELECT COUNT(DISTINCT cod_municipio) FROM gold.{FATO}),
               (SELECT COUNT(*) FROM gold.dim_municipio), (SELECT COUNT(*) FROM silver.municipio)
    """)[0]
    absent = [r["cod_municipio"] for r in fetch_dicts(con, f"""
        SELECT cod_municipio FROM gold.dim_municipio
        WHERE cod_municipio NOT IN (SELECT cod_municipio FROM gold.{FATO}) ORDER BY 1
    """)]
    fato, distintos, dim, silver = (int(v) for v in stats)
    expected = context.municipios_esperados
    detail = {"esperado": expected, "linhas_fato": fato, "codigos_distintos_fato": distintos,
              "linhas_dim_municipio": dim, "linhas_silver_municipio": silver,
              "municipios_da_dimensao_ausentes_no_fato": absent[:_MAX_LISTED]}
    return fato == distintos == dim == silver == expected and not absent, detail


def _conservation(con: duckdb.DuckDBPyConnection, context: GoldContext) -> tuple[bool, dict[str, Any]]:
    silver = fetch_dicts(con, """
        WITH o AS (
            SELECT o.cod_municipio,
                   SUM(o.obitos) FILTER (WHERE f.componente = $precoce) AS precoce,
                   SUM(o.obitos) FILTER (WHERE f.componente = $pos) AS pos
            FROM silver.obito_infantil AS o JOIN silver.faixa_idade_obito AS f USING (cod_faixa) GROUP BY 1
        ), n AS (SELECT cod_municipio, SUM(nascidos_vivos) AS nv FROM silver.nascido_vivo GROUP BY 1)
        SELECT m.cod_municipio, COALESCE(n.nv, 0) AS nv, COALESCE(o.precoce, 0) AS precoce, COALESCE(o.pos, 0) AS pos
        FROM silver.municipio AS m LEFT JOIN n USING (cod_municipio) LEFT JOIN o USING (cod_municipio)
    """, {"precoce": COMPONENTE_NEONATAL_PRECOCE, "pos": COMPONENTE_POS_NEONATAL})
    gold = {r["cod_municipio"]: r for r in fetch_dicts(con, f"""
        SELECT cod_municipio, nascidos_vivos AS nv, obitos_neonatal_precoce AS precoce, obitos_pos_neonatal AS pos
        FROM gold.{FATO}
    """)}
    divergent = [r["cod_municipio"] for r in silver
                 if any(gold.get(r["cod_municipio"], {}).get(k) != r[k] for k in ("nv", "precoce", "pos"))]
    totals = {
        coluna: {"silver": int(sum(r[k] for r in silver)), "gold": int(sum(r[k] for r in gold.values()))}
        for coluna, k in (("nascidos_vivos", "nv"), ("obitos_neonatal_precoce", "precoce"),
                          ("obitos_pos_neonatal", "pos"))
    }
    anos = [int(r["ano"]) for r in fetch_dicts(con, "SELECT DISTINCT ano FROM silver.nascido_vivo ORDER BY 1")]
    detail = {"anos_somados": anos, "totais": totals, "municipios_divergentes": len(divergent),
              "divergencias": sorted(divergent)[:_MAX_LISTED]}
    ok = not divergent and all(t["silver"] == t["gold"] for t in totals.values())
    return ok, detail


def _percent_domain(con: duckdb.DuckDBPyConnection, context: GoldContext) -> tuple[bool, dict[str, Any]]:
    detail: dict[str, Any] = {}
    ok = True
    for coluna, _ in EXPOSICOES:
        row = fetch_dicts(con, f"""
            SELECT COUNT(*) FILTER (WHERE {coluna} IS NULL OR {coluna} NOT BETWEEN 0 AND 100) AS fora_de_0_100,
                   CAST(MIN({coluna}) AS DOUBLE) AS minimo, {_mediana(coluna)} AS mediana,
                   CAST(MAX({coluna}) AS DOUBLE) AS maximo
            FROM gold.{FATO}
        """)[0]
        detail[coluna] = row
        ok = ok and row["fora_de_0_100"] == 0
    return ok, detail


def _quantiles(con: duckdb.DuckDBPyConnection, context: GoldContext) -> tuple[bool, dict[str, Any]]:
    k = context.gold.n_quantis
    n = int(scalar(con, f"SELECT COUNT(*) FROM gold.{FATO}"))
    allowed = {n // k, -(-n // k)}
    detail: dict[str, Any] = {"n_quantis": k, "municipios": n, "tamanhos_aceitos": sorted(allowed)}
    ok = True
    for pct, quartil in EXPOSICOES:
        rows = fetch_dicts(con, f"""
            SELECT q.q AS quantil, COUNT(f.cod_municipio) AS municipios,
                   CAST(MIN(f.{pct}) AS DOUBLE) AS minimo, CAST(MAX(f.{pct}) AS DOUBLE) AS maximo
            FROM range(1, $k + 1) AS q(q) LEFT JOIN gold.{FATO} AS f ON f.{quartil} = q.q
            GROUP BY q.q ORDER BY q.q
        """, {"k": k})
        outside = int(scalar(con, f"SELECT COUNT(*) FROM gold.{FATO} WHERE {quartil} NOT BETWEEN 1 AND $k", {"k": k}))
        filled = [r for r in rows if r["municipios"] > 0]
        unordered = [
            {"quantil": a["quantil"], "maximo": a["maximo"],
             "quantil_seguinte": b["quantil"], "minimo_seguinte": b["minimo"]}
            for a, b in zip(filled, filled[1:], strict=False) if a["maximo"] > b["minimo"]
        ]
        balanced = all(r["municipios"] in allowed for r in rows)
        detail[quartil] = {"por_quantil": rows, "fora_do_dominio": outside, "balanceado": balanced,
                           "fora_de_ordem": unordered}
        ok = ok and balanced and not outside and not unordered
    return ok, detail


def _rates(con: duckdb.DuckDBPyConnection, context: GoldContext) -> tuple[bool, dict[str, Any]]:
    detail: dict[str, Any] = {"multiplicador": context.gold.multiplicador_taxa}
    ok = True
    for obitos, taxa in TAXAS:
        row = fetch_dicts(con, f"""
            SELECT COUNT(*) FILTER (WHERE nascidos_vivos = 0) AS sem_nascidos,
                   COUNT(*) FILTER (WHERE {taxa} IS NULL) AS nulas,
                   COUNT(*) FILTER (WHERE ({taxa} IS NULL) <> (nascidos_vivos = 0)) AS nulas_incoerentes,
                   COUNT(*) FILTER (WHERE nascidos_vivos > 0 AND {taxa} <> CAST(
                       ROUND(CAST({obitos} AS DOUBLE) * $m / NULLIF(nascidos_vivos, 0), 2) AS DECIMAL(7,2)
                   )) AS divergentes,
                   CAST(MIN({taxa}) AS DOUBLE) AS minimo, {_mediana(taxa)} AS mediana,
                   CAST(MAX({taxa}) AS DOUBLE) AS maximo
            FROM gold.{FATO}
        """, {"m": context.gold.multiplicador_taxa})[0]
        detail[taxa] = row
        ok = ok and row["nulas_incoerentes"] == 0 and row["divergentes"] == 0
    return ok, detail


def _orphans(con: duckdb.DuckDBPyConnection, context: GoldContext) -> tuple[bool, dict[str, Any]]:
    row = fetch_dicts(con, f"""
        SELECT COUNT(*) FILTER (WHERE cod_municipio NOT IN (SELECT cod_municipio FROM gold.dim_municipio))
                   AS orfaos_dim_municipio,
               COUNT(*) FILTER (WHERE id_tipo_prestador NOT IN (
                   SELECT id_tipo_prestador FROM gold.dim_tipo_prestador_agua)) AS orfaos_dim_tipo_prestador_agua
        FROM gold.{FATO}
    """)[0]
    return row["orfaos_dim_municipio"] == 0 and row["orfaos_dim_tipo_prestador_agua"] == 0, row


def _required_acronym(con: duckdb.DuckDBPyConnection, context: GoldContext) -> tuple[bool, dict[str, Any]]:
    groups: list[dict[str, Any]] = []
    violations: list[dict[str, Any]] = []
    for grupo in context.gold.grupos_prestador:
        if grupo.regra != REGRA_NATUREZA or grupo.sigla_exigida is None:
            continue
        rows = fetch_dicts(con, """
            SELECT p.id_prestador, p.nome, p.sigla, n.descricao AS natureza
            FROM silver.prestador_agua AS p JOIN silver.natureza_juridica AS n USING (id_natureza)
            WHERE list_contains($naturezas, n.descricao) ORDER BY p.id_prestador
        """, {"naturezas": list(grupo.naturezas)})
        wrong = [r for r in rows if r["sigla"] != grupo.sigla_exigida]
        groups.append({"grupo": grupo.descricao, "naturezas": list(grupo.naturezas),
                       "sigla_exigida": grupo.sigla_exigida, "prestadores": len(rows),
                       "prestadores_conferidos": [r["nome"] for r in rows]})
        violations += [{**r, "grupo": grupo.descricao, "sigla_exigida": grupo.sigla_exigida} for r in wrong]
    detail: dict[str, Any] = {"grupos": groups, "violacoes": violations}
    if violations:
        detail["resumo"] = "; ".join(
            f"prestador '{v['nome']}' (sigla {v['sigla']!r}, natureza '{v['natureza']}') não tem a sigla "
            f"{v['sigla_exigida']} exigida pelo grupo '{v['grupo']}'"
            for v in violations
        )
    return not violations, detail


def _group_sum(con: duckdb.DuckDBPyConnection, context: GoldContext) -> tuple[bool, dict[str, Any]]:
    groups = municipios_por_grupo(con)
    total = sum(int(g["municipios"]) for g in groups)
    return total == context.municipios_esperados, {"esperado": context.municipios_esperados, "soma": total,
                                                    "por_grupo": groups}


CHECKS: tuple[GoldCheck, ...] = (
    GoldCheck("uma_linha_por_municipio",
              "O fato tem uma linha por município esperado, sem repetição, e cobre toda a dim_municipio e a Silver",
              _rows_per_municipio),
    GoldCheck("conservacao_de_totais",
              "Nascidos vivos e óbitos (neonatal precoce, pós-neonatal) do fato = soma dos anos da Silver, por "
              "município e no total", _conservation),
    GoldCheck("percentuais_entre_0_e_100", "Exposições do fato preenchidas e entre 0 e 100", _percent_domain),
    GoldCheck("quantis_balanceados_e_ordenados",
              "Quantis no domínio 1..n_quantis, com tamanhos que diferem no máximo em 1 e sem sobreposição de "
              "percentuais entre quantis vizinhos", _quantiles),
    GoldCheck("taxas_coerentes",
              "Taxa NULL se e somente se não há nascidos vivos; senão = ROUND(óbitos × multiplicador ÷ nascidos, 2)",
              _rates),
    GoldCheck("sem_fk_orfa", "Nenhuma linha do fato sem correspondência nas dimensões", _orphans),
    GoldCheck("sigla_exigida_por_natureza",
              "Todo prestador com natureza de um grupo com sigla_exigida tem essa sigla (Sociedade de economia mista "
              "= COSANPA)", _required_acronym),
    GoldCheck("municipios_por_grupo_somam_esperado",
              "Soma dos municípios por grupo de prestador = municípios esperados", _group_sum),
)
"""Validações da Gold, na ordem de execução (todas bloqueantes)."""
