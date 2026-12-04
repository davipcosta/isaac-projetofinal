"""Validações de qualidade da Silver e relatório `<paths.reports>/<silver.relatorio_qualidade>`.

As validações são uma lista declarada (`CHECKS`) de (nome, severidade, descrição, função). Cada função consulta o
banco (SQL do PostgreSQL, dentro da transação da carga) e devolve se passou e um detalhe numérico. Severidades:

- **bloqueante**: se falhar, a camada grava o relatório, desfaz a transação (o esquema anterior fica intacto) e
  termina com erro que nomeia as validações que falharam;
- **alerta**: só registra números para o registro de decisões (`lauda/09_registro_decisoes.md`); nunca interrompe.
  O status de um alerta é `falhou` quando ele encontra ocorrências (por exemplo, municípios sem prestador) e `ok`
  quando não encontra; alertas puramente descritivos (concordância entre fontes) têm sempre status `ok`.

Os totais de referência do SIDRA (Total da água e do esgoto, óbitos "menos de 1 ano"), os nomes de município como
cada fonte os escreve e os códigos de todas as features da malha municipal são expostos como tabelas temporárias
(`ref_*`) só para estas validações; não são gravados.

O formato do resultado (`CheckResult`), as severidades, os status e a gravação do relatório são comuns à Silver e à
Gold e ficam em `src.utils.quality`.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import dataclass
from difflib import SequenceMatcher
from itertools import combinations
from typing import Any


from src.silver.build import SilverInput
from src.silver.load import SILVER_TABLES
from src.utils.db import Connection, fetch_all, fetch_dicts, register_frame, scalar, unregister_frame
from src.utils.quality import ALERTA, BLOQUEANTE, STATUS_FALHOU, STATUS_OK, CheckResult

logger = logging.getLogger(__name__)

_MAX_LISTED: int = 30


class SilverQualityError(RuntimeError):
    """Alguma validação bloqueante falhou (o relatório já foi gravado)."""


@dataclass(frozen=True)
class QualityContext:
    """Parâmetros das validações (vêm da configuração e da Bronze lida).

    Attributes:
        municipios_esperados: Municípios esperados na API de Localidades.
        anos: Anos do Registro Civil.
        naturezas_locais: Naturezas jurídicas de prestador local (exigem município-sede).
        limiar_nomes_parecidos: Similaridade mínima para o alerta de nomes de prestadores regionais.
    """

    municipios_esperados: int
    anos: tuple[int, ...]
    naturezas_locais: tuple[str, ...]
    limiar_nomes_parecidos: float


CheckFunction = Callable[[Connection, QualityContext], tuple[bool, dict[str, Any]]]


@dataclass(frozen=True)
class Check:
    """Validação declarada: nome, severidade, descrição e função que consulta o banco."""

    nome: str
    severidade: str
    descricao: str
    funcao: CheckFunction


def register_references(con: Connection, data: SilverInput) -> None:
    """Registra as referências usadas só nas validações (totais do SIDRA, códigos e nomes por fonte).

    Args:
        con: Conexão da carga.
        data: Entrada da Silver.
    """
    register_frame(con, "ref_total_agua", data.agua.totais)
    register_frame(con, "ref_total_esgoto", data.esgoto.totais)
    register_frame(con, "ref_total_obitos", data.obitos.totais)
    register_frame(con, "ref_sinisa_municipios", data.sinisa.atendimento[["cod_municipio"]])
    register_frame(con, "ref_nomes_fontes", data.nomes_fontes)
    register_frame(con, "ref_malha_codigos", data.geometria.codigos)


REFERENCE_VIEWS: tuple[str, ...] = (
    "ref_total_agua", "ref_total_esgoto", "ref_total_obitos", "ref_sinisa_municipios", "ref_nomes_fontes",
    "ref_malha_codigos",
)
"""Tabelas temporárias criadas por `register_references`."""


def unregister_references(con: Connection) -> None:
    """Apaga as tabelas temporárias criadas por `register_references`."""
    for name in REFERENCE_VIEWS:
        unregister_frame(con, name)


def run_checks(con: Connection, context: QualityContext) -> list[CheckResult]:
    """Executa todas as validações de `CHECKS`, na ordem declarada.

    Args:
        con: Conexão com o esquema `silver` carregado e as referências registradas.
        context: Parâmetros das validações.

    Returns:
        Um resultado por validação.
    """
    results = []
    for check in CHECKS:
        ok, detail = check.funcao(con, context)
        status = STATUS_OK if ok else STATUS_FALHOU
        results.append(CheckResult(check.nome, check.severidade, check.descricao, status, detail))
        log = logger.info if ok else (logger.error if check.severidade == BLOQUEANTE else logger.warning)
        log("Validação %s (%s): %s", check.nome, check.severidade, status)
    return results


def table_counts(con: Connection) -> dict[str, int]:
    """Número de linhas de cada tabela da Silver.

    Args:
        con: Conexão com o esquema `silver` carregado.

    Returns:
        Tabela → linhas, na ordem de `SILVER_TABLES`.
    """
    return {table: int(scalar(con, f"SELECT COUNT(*) FROM silver.{table}")) for table in SILVER_TABLES}


# --- Funções de validação -----------------------------------------------------------------------------------


_scalar = scalar
_rows = fetch_dicts


def _geometry_coverage(con: Connection, context: QualityContext) -> tuple[bool, dict[str, Any]]:
    """Uma feature da malha por município de `silver.municipio`: nenhum código a menos, a mais ou repetido."""
    missing = [r["cod_municipio"] for r in _rows(con, """
        SELECT cod_municipio FROM silver.municipio
        WHERE cod_municipio NOT IN (SELECT cod_municipio FROM ref_malha_codigos) ORDER BY 1
    """)]
    extra = [r["cod_municipio"] for r in _rows(con, """
        SELECT DISTINCT cod_municipio FROM ref_malha_codigos
        WHERE cod_municipio NOT IN (SELECT cod_municipio FROM silver.municipio) ORDER BY 1
    """)]
    repeated = [r["cod_municipio"] for r in _rows(con, """
        SELECT cod_municipio FROM ref_malha_codigos GROUP BY 1 HAVING COUNT(*) > 1 ORDER BY 1
    """)]
    stored = int(_scalar(con, "SELECT COUNT(*) FROM silver.municipio_geometria"))
    municipios = int(_scalar(con, "SELECT COUNT(*) FROM silver.municipio"))
    by_type = _rows(con, """
        SELECT CAST(geometria_geojson AS JSON) ->> 'type' AS tipo, COUNT(*) AS municipios
        FROM silver.municipio_geometria GROUP BY 1 ORDER BY 1
    """)
    ok = not missing and not extra and not repeated and stored == municipios
    detail: dict[str, Any] = {
        "features_na_malha": int(_scalar(con, "SELECT COUNT(*) FROM ref_malha_codigos")),
        "municipios": municipios, "geometrias_gravadas": stored, "por_tipo": by_type,
        "sem_geometria": missing[:_MAX_LISTED], "codigos_a_mais": extra[:_MAX_LISTED],
        "codigos_repetidos": repeated[:_MAX_LISTED],
    }
    if not ok:
        parts = [f"{label}: {', '.join(codes[:_MAX_LISTED])}"
                 for label, codes in (("municípios sem geometria", missing), ("códigos fora de silver.municipio", extra),
                                      ("códigos repetidos na malha", repeated)) if codes]
        detail["resumo"] = "; ".join(parts) or f"{stored} geometrias gravadas para {municipios} municípios"
    return ok, detail


def _municipios(con: Connection, context: QualityContext) -> tuple[bool, dict[str, Any]]:
    found = _scalar(con, "SELECT COUNT(*) FROM silver.municipio")
    return found == context.municipios_esperados, {"esperado": context.municipios_esperados, "encontrado": found}


def _leaves_sum(fact: str, reference: str) -> CheckFunction:
    """Soma das folhas = total do SIDRA, por município (água ou esgoto)."""

    def check(con: Connection, context: QualityContext) -> tuple[bool, dict[str, Any]]:
        sql = f"""
            WITH folhas AS (SELECT cod_municipio, SUM(domicilios) AS soma FROM silver.{fact} GROUP BY cod_municipio)
            SELECT COALESCE(r.cod_municipio, f.cod_municipio) AS cod_municipio, r.total, f.soma
            FROM {reference} AS r FULL OUTER JOIN folhas AS f ON f.cod_municipio = r.cod_municipio
            WHERE r.total IS DISTINCT FROM f.soma ORDER BY 1
        """
        divergent = _rows(con, sql)
        totals = fetch_all(
            con,
            f"SELECT (SELECT COUNT(*) FROM {reference}), (SELECT SUM(total) FROM {reference}), "
            f"(SELECT SUM(domicilios) FROM silver.{fact})",
        )[0]
        detail = {
            "municipios_conferidos": int(totals[0]),
            "total_sidra_uf": int(totals[1] or 0),
            "soma_folhas_uf": int(totals[2] or 0),
            "municipios_divergentes": len(divergent),
            "divergencias": divergent[:_MAX_LISTED],
        }
        return not divergent, detail

    return check


def _components_sum(con: Connection, context: QualityContext) -> tuple[bool, dict[str, Any]]:
    sql = """
        WITH comp AS (SELECT cod_municipio, ano, SUM(obitos) AS soma FROM silver.obito_infantil GROUP BY 1, 2)
        SELECT COALESCE(r.cod_municipio, c.cod_municipio) AS cod_municipio, COALESCE(r.ano, c.ano) AS ano,
               r.total AS menos_1_ano, c.soma AS soma_componentes
        FROM ref_total_obitos AS r FULL OUTER JOIN comp AS c ON c.cod_municipio = r.cod_municipio AND c.ano = r.ano
        WHERE r.total IS DISTINCT FROM c.soma ORDER BY 1, 2
    """
    divergent = _rows(con, sql)
    per_year = _rows(con, """
        SELECT o.ano, f.componente, SUM(o.obitos) AS obitos
        FROM silver.obito_infantil AS o JOIN silver.faixa_idade_obito AS f USING (cod_faixa)
        GROUP BY o.ano, f.componente, f.idade_min_dias ORDER BY o.ano, f.idade_min_dias
    """)
    totals = _rows(con, "SELECT ano, SUM(total) AS menos_1_ano FROM ref_total_obitos GROUP BY ano ORDER BY ano")
    detail = {
        "pares_municipio_ano_conferidos": int(_scalar(con, "SELECT COUNT(*) FROM ref_total_obitos")),
        "divergentes": len(divergent),
        "divergencias": divergent[:_MAX_LISTED],
        "uf_por_ano_componente": per_year,
        "uf_por_ano_menos_1_ano": totals,
    }
    return not divergent, detail


def _coverage(table: str, factors: Callable[[Connection, QualityContext], dict[str, int]]) -> CheckFunction:
    """Linhas da tabela = produto das dimensões (com PK única e FKs, isso garante combinações completas)."""

    def check(con: Connection, context: QualityContext) -> tuple[bool, dict[str, Any]]:
        dims = factors(con, context)
        expected = 1
        for value in dims.values():
            expected *= value
        found = int(_scalar(con, f"SELECT COUNT(*) FROM silver.{table}"))
        return found == expected, {"dimensoes": dims, "esperado": expected, "encontrado": found}

    return check


def _n(table: str) -> Callable[[Connection], int]:
    return lambda con: int(_scalar(con, f"SELECT COUNT(*) FROM silver.{table}"))


def _sinisa_known(con: Connection, context: QualityContext) -> tuple[bool, dict[str, Any]]:
    unknown = [row["cod_municipio"] for row in _rows(con, """
        SELECT DISTINCT r.cod_municipio FROM ref_sinisa_municipios AS r
        WHERE r.cod_municipio NOT IN (SELECT cod_municipio FROM silver.municipio) ORDER BY 1
    """)]
    total = int(_scalar(con, "SELECT COUNT(DISTINCT cod_municipio) FROM ref_sinisa_municipios"))
    return not unknown, {"municipios_sinisa": total, "desconhecidos": unknown}


def _percent_range(con: Connection, context: QualityContext) -> tuple[bool, dict[str, Any]]:
    out = int(_scalar(con, """
        SELECT COUNT(*) FROM silver.sinisa_atendimento_agua
        WHERE pct_dom_atendidos IS NOT NULL AND pct_dom_atendidos NOT BETWEEN 0 AND 100
    """))
    stats = fetch_all(con, """
        SELECT COUNT(pct_dom_atendidos), COUNT(*) - COUNT(pct_dom_atendidos),
               CAST(MIN(pct_dom_atendidos) AS DOUBLE PRECISION), CAST(MAX(pct_dom_atendidos) AS DOUBLE PRECISION)
        FROM silver.sinisa_atendimento_agua
    """)[0]
    status = _rows(con, """
        SELECT status_calculo, COUNT(*) AS municipios FROM silver.sinisa_atendimento_agua GROUP BY 1 ORDER BY 1
    """)
    detail = {"fora_de_0_100": out, "calculados": stats[0], "nulos": stats[1], "minimo": stats[2],
              "maximo": stats[3], "por_status": status}
    return out == 0, detail


def _seat_consistency(con: Connection, context: QualityContext) -> tuple[bool, dict[str, Any]]:
    violations = _rows(con, """
        SELECT p.id_prestador, p.nome, n.descricao AS natureza, p.cod_municipio_sede
        FROM silver.prestador_agua AS p JOIN silver.natureza_juridica AS n USING (id_natureza)
        WHERE (n.descricao = ANY(%(locais)s)) <> (p.cod_municipio_sede IS NOT NULL)
        ORDER BY p.id_prestador
    """, {"locais": list(context.naturezas_locais)})  # type: ignore[arg-type]
    by_kind = _rows(con, """
        SELECT CASE WHEN cod_municipio_sede IS NULL THEN 'regional' ELSE 'local' END AS tipo, COUNT(*) AS prestadores
        FROM silver.prestador_agua GROUP BY 1 ORDER BY 1
    """)
    return not violations, {"naturezas_locais": list(context.naturezas_locais), "violacoes": violations,
                            "prestadores_por_tipo": by_kind}


def _without_provider(con: Connection, context: QualityContext) -> tuple[bool, dict[str, Any]]:
    missing = _rows(con, """
        SELECT m.cod_municipio, m.nome_municipio FROM silver.municipio AS m
        WHERE m.cod_municipio NOT IN (SELECT cod_municipio FROM silver.municipio_prestador_agua)
        ORDER BY 1
    """)
    with_provider = int(_scalar(con, "SELECT COUNT(DISTINCT cod_municipio) FROM silver.municipio_prestador_agua"))
    multiple = _rows(con, """
        SELECT cod_municipio, COUNT(*) AS prestadores FROM silver.municipio_prestador_agua
        GROUP BY 1 HAVING COUNT(*) > 1 ORDER BY 1
    """)
    detail = {"municipios_com_prestador": with_provider, "municipios_sem_prestador": len(missing),
              "vinculos": int(_scalar(con, "SELECT COUNT(*) FROM silver.municipio_prestador_agua")),
              "municipios_com_mais_de_um_prestador": multiple, "sem_prestador": missing}
    return not missing, detail


def _similar_regional_names(con: Connection, context: QualityContext) -> tuple[bool, dict[str, Any]]:
    names = [row["nome"] for row in _rows(con, """
        SELECT nome FROM silver.prestador_agua WHERE cod_municipio_sede IS NULL ORDER BY nome
    """)]
    pairs = [
        {"nome_a": a, "nome_b": b, "similaridade": round(ratio, 3)}
        for a, b in combinations(names, 2)
        if (ratio := SequenceMatcher(None, a.casefold(), b.casefold()).ratio()) >= context.limiar_nomes_parecidos
    ]
    return not pairs, {"prestadores_regionais": len(names), "limiar": context.limiar_nomes_parecidos,
                       "pares_parecidos": pairs, "nomes": names}


def _census_sinisa_agreement(con: Connection, context: QualityContext) -> tuple[bool, dict[str, Any]]:
    sql = """
        WITH censo AS (
            SELECT a.cod_municipio,
                   100.0 * CAST(SUM(CASE WHEN f.rede_geral_principal THEN a.domicilios ELSE 0 END) AS DOUBLE PRECISION)
                       / NULLIF(SUM(a.domicilios), 0) AS pct_censo
            FROM silver.censo_domicilio_agua AS a JOIN silver.forma_abastecimento_agua AS f USING (cod_forma)
            GROUP BY a.cod_municipio
        ), pares AS (
            SELECT c.cod_municipio, c.pct_censo, CAST(s.pct_dom_atendidos AS DOUBLE PRECISION) AS pct_sinisa
            FROM censo AS c JOIN silver.sinisa_atendimento_agua AS s USING (cod_municipio)
            WHERE s.pct_dom_atendidos IS NOT NULL AND c.pct_censo IS NOT NULL
        ), postos AS (
            SELECT *,
                   (2 * RANK() OVER (ORDER BY pct_censo) + COUNT(*) OVER (PARTITION BY pct_censo) - 1) / 2.0 AS r_censo,
                   (2 * RANK() OVER (ORDER BY pct_sinisa) + COUNT(*) OVER (PARTITION BY pct_sinisa) - 1) / 2.0 AS r_sinisa
            FROM pares
        )
        SELECT COUNT(*) AS n_pares,
               CORR(r_censo, r_sinisa) AS spearman,
               CORR(pct_censo, pct_sinisa) AS pearson,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY pct_sinisa - pct_censo) AS mediana_sinisa_menos_censo_pp,
               percentile_cont(0.25) WITHIN GROUP (ORDER BY pct_sinisa - pct_censo) AS p25_sinisa_menos_censo_pp,
               percentile_cont(0.75) WITHIN GROUP (ORDER BY pct_sinisa - pct_censo) AS p75_sinisa_menos_censo_pp,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY pct_censo) AS mediana_pct_censo,
               percentile_cont(0.5) WITHIN GROUP (ORDER BY pct_sinisa) AS mediana_pct_sinisa,
               COUNT(*) FILTER (WHERE pct_sinisa = 0) AS sinisa_zero,
               COUNT(*) FILTER (WHERE pct_sinisa < pct_censo) AS sinisa_abaixo_do_censo
        FROM postos
    """
    row = _rows(con, sql)[0]
    detail = {key: (round(value, 4) if isinstance(value, float) else value) for key, value in row.items()}
    detail["medida_censo"] = "% de domicílios na categoria marcada rede_geral_principal (72144), a mesma de H1"
    detail["medida_sinisa"] = "pct_dom_atendidos (IAG0004), só municípios com indicador calculado"
    return True, detail


def _name_conference(con: Connection, context: QualityContext) -> tuple[bool, dict[str, Any]]:
    divergent = _rows(con, """
        SELECT r.fonte, r.cod_municipio, r.nome AS nome_fonte, m.nome_municipio AS nome_localidades
        FROM ref_nomes_fontes AS r JOIN silver.municipio AS m USING (cod_municipio)
        WHERE r.nome IS DISTINCT FROM m.nome_municipio ORDER BY 1, 2
    """)
    compared = _rows(con, "SELECT fonte, COUNT(*) AS municipios FROM ref_nomes_fontes GROUP BY 1 ORDER BY 1")
    return not divergent, {"comparados": compared, "divergentes": len(divergent), "divergencias": divergent}


CHECKS: tuple[Check, ...] = (
    Check("municipios_esperados", BLOQUEANTE,
          "silver.municipio tem exatamente os municípios esperados da API de Localidades", _municipios),
    Check("geometria_uma_por_municipio", BLOQUEANTE,
          "A malha municipal tem exatamente uma feature por município de silver.municipio (nenhum código a menos, a "
          "mais ou repetido)", _geometry_coverage),
    Check("agua_folhas_somam_total", BLOQUEANTE,
          "Por município, a soma das folhas de água é igual ao Total do SIDRA 6803",
          _leaves_sum("censo_domicilio_agua", "ref_total_agua")),
    Check("esgoto_folhas_somam_total", BLOQUEANTE,
          "Por município, a soma das folhas de esgotamento é igual ao Total do SIDRA 6805",
          _leaves_sum("censo_domicilio_esgoto", "ref_total_esgoto")),
    Check("obitos_componentes_somam_menos_1_ano", BLOQUEANTE,
          "Por município e ano, neonatal precoce + neonatal tardio + pós-neonatal = menos de 1 ano", _components_sum),
    Check("cobertura_censo_agua", BLOQUEANTE, "Uma linha por município × forma de abastecimento",
          _coverage("censo_domicilio_agua", lambda con, ctx: {
              "municipios": _n("municipio")(con), "formas": _n("forma_abastecimento_agua")(con)})),
    Check("cobertura_censo_esgoto", BLOQUEANTE, "Uma linha por município × tipo de esgotamento",
          _coverage("censo_domicilio_esgoto", lambda con, ctx: {
              "municipios": _n("municipio")(con), "tipos": _n("tipo_esgotamento")(con)})),
    Check("cobertura_obito_infantil", BLOQUEANTE, "Uma linha por município × ano × faixa de idade",
          _coverage("obito_infantil", lambda con, ctx: {
              "municipios": _n("municipio")(con), "anos": len(ctx.anos), "faixas": _n("faixa_idade_obito")(con)})),
    Check("cobertura_nascido_vivo", BLOQUEANTE, "Uma linha por município × ano",
          _coverage("nascido_vivo", lambda con, ctx: {"municipios": _n("municipio")(con), "anos": len(ctx.anos)})),
    Check("sinisa_municipios_existem", BLOQUEANTE,
          "Todo município do SINISA (UF do recorte) existe em silver.municipio", _sinisa_known),
    Check("percentuais_entre_0_e_100", BLOQUEANTE,
          "Nenhum percentual do SINISA fora de 0–100", _percent_range),
    Check("sede_coerente_com_natureza", BLOQUEANTE,
          "Município-sede preenchido se e somente se a natureza é local (Município ou Autarquia)", _seat_consistency),
    Check("municipios_sem_prestador_sinisa", ALERTA,
          "Municípios sem prestador de água no SINISA 2023", _without_provider),
    Check("prestadores_regionais_nomes_parecidos", ALERTA,
          "Pares de prestadores regionais com nomes muito parecidos (possível grafia divergente)",
          _similar_regional_names),
    Check("concordancia_censo_sinisa_agua", ALERTA,
          "Concordância descritiva entre a cobertura de água do Censo (72144) e do SINISA (IAG0004)",
          _census_sinisa_agreement),
    Check("nomes_municipio_entre_fontes", ALERTA,
          "Nomes de município no SIDRA e no SINISA iguais aos da API de Localidades (só conferência)",
          _name_conference),
)
"""Validações da Silver, na ordem de execução."""
