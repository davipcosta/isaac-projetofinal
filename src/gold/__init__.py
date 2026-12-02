"""Camada Gold: tabelas analíticas no grão município (esquema `gold` do DuckDB), só com o que H1–H3 usam.

Ponto de entrada da camada para o orquestrador (`src.pipeline`): `run(config, options)`

1. confere que o esquema `silver` existe e que os dados respeitam as regras da Gold que não são restrições do banco
   (domicílios > 0 por município, natureza jurídica de prestador único mapeada a um grupo) — falha antes de alterar
   o esquema `gold`;
2. numa única transação: recria o esquema (`schema.sql`, com `COMMENT ON COLUMN` em toda coluna), insere as duas
   dimensões e o fato a partir da Silver (`src.gold.load`) e roda as validações (`src.gold.quality`);
3. grava o relatório em `paths.reports/gold.relatorio_qualidade`; se alguma validação falhou, desfaz a transação
   (o esquema anterior fica intacto) e termina com erro que nomeia as validações; senão, confirma;
4. depois de confirmar, calcula a impressão digital do esquema `gold` (`src.gold.fingerprint`) e a grava em
   `paths.reports/reproducao.impressao_digital`.

A reconstrução é completa e determinística: duas execuções sobre a mesma Silver produzem as mesmas tabelas.
"""

from __future__ import annotations

import logging
import time
from typing import Any

import duckdb

from src.bronze.manifest import utc_timestamp
from src.config import Config
from src.gold.load import GoldDataError, GoldInputError, apply_schema, check_inputs, check_silver, load_tables
from src.gold.quality import (
    GoldContext,
    GoldQualityError,
    failure_summary,
    municipios_por_grupo,
    run_checks,
    table_counts,
    uf_summary,
)
from src.utils.files import display_path
from src.utils.quality import CheckResult, blocking_failures, write_report
from src.utils.run_options import RunOptions

logger = logging.getLogger(__name__)

__all__ = ["GoldDataError", "GoldInputError", "GoldQualityError", "run"]


def run(config: Config, options: RunOptions) -> None:
    """Executa a camada Gold.

    Args:
        config: Configuração validada do pipeline.
        options: Opções da execução (a Gold não usa `refresh`: ela sempre reconstrói tudo da Silver).

    Raises:
        GoldInputError: Esquema `silver` ausente ou incompleto (nada é alterado).
        GoldDataError: Dados da Silver que contrariam uma regra da Gold (nada é alterado).
        GoldQualityError: Validação falhou (relatório gravado; esquema `gold` anterior mantido).
        FingerprintError: Tabela da Gold sem PK ou coluna de tipo não suportado pela impressão digital.
    """
    start = time.perf_counter()
    context = GoldContext(municipios_esperados=config.silver.municipios_esperados, gold=config.gold)
    if not config.paths.warehouse.is_file():
        banco = display_path(config.paths.warehouse, config.root)
        raise GoldInputError(f"Banco {banco} não existe; execute a camada silver antes da gold")
    con = duckdb.connect(str(config.paths.warehouse))
    try:
        check_silver(con)
        results, counts, extras = _load_and_validate(con, config, context)
        failed = blocking_failures(results)
        if failed:
            con.rollback()
        else:
            con.commit()
    except BaseException:
        _rollback_quietly(con)
        raise
    finally:
        con.close()
    elapsed = time.perf_counter() - start
    write_report(config.gold_report_file, _report(config, results, counts, extras, failed, elapsed))
    report_path = display_path(config.gold_report_file, config.root)
    if failed:
        raise GoldQualityError(
            f"Validação(ões) da Gold falharam: {'; '.join(failure_summary(results))}. Esquema gold anterior mantido; "
            f"detalhes em {report_path}"
        )
    logger.info("Gold: %d tabelas, %d linhas, em %.3f s; relatório em %s",
                len(counts), sum(counts.values()), elapsed, report_path)
    # Import tardio: `python -m src.gold.fingerprint` importa este pacote antes de executar o módulo; importá-lo no topo
    # faria o runpy avisar que o módulo já estava em `sys.modules`.
    from src.gold.fingerprint import fingerprint_of_warehouse, write_fingerprint

    write_fingerprint(config, fingerprint_of_warehouse(config.paths.warehouse))


def _load_and_validate(
    con: duckdb.DuckDBPyConnection, config: Config, context: GoldContext
) -> tuple[list[CheckResult], dict[str, int], dict[str, Any]]:
    """Abre a transação, confere as entradas, recria o esquema, carrega as tabelas e valida (sem confirmar)."""
    con.begin()
    check_inputs(con, config.gold)
    apply_schema(con)
    load_tables(con, config.gold)
    results = run_checks(con, context)
    extras = {
        "municipios_por_grupo": municipios_por_grupo(con),
        "resumo_uf": uf_summary(con, config.gold.multiplicador_taxa),
    }
    return results, table_counts(con), extras


def _rollback_quietly(con: duckdb.DuckDBPyConnection) -> None:
    """Desfaz a transação aberta, se houver, sem mascarar o erro original."""
    try:
        con.rollback()
    except duckdb.Error as exc:
        logger.debug("Rollback sem transação ativa: %s", exc)


def _report(
    config: Config,
    results: list[CheckResult],
    counts: dict[str, int],
    extras: dict[str, Any],
    failed: list[str],
    elapsed: float,
) -> dict[str, Any]:
    """Monta o relatório da Gold."""
    return {
        "camada": "gold",
        "gerado_em_utc": utc_timestamp(),
        "status": "falhou" if failed else "ok",
        "bloqueantes_que_falharam": failed,
        "banco": display_path(config.paths.warehouse, config.root).as_posix(),
        "esquema_gravado": not failed,
        "duracao_s": {"total": round(elapsed, 3)},
        "parametros": {"multiplicador_taxa": config.gold.multiplicador_taxa, "n_quantis": config.gold.n_quantis},
        "contagens_por_tabela": counts,
        **extras,
        "validacoes": [
            {"nome": r.nome, "severidade": r.severidade, "descricao": r.descricao, "status": r.status,
             "detalhe": r.detalhe}
            for r in results
        ],
    }
