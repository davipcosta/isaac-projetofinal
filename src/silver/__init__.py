"""Camada Silver: modelo relacional (3FN) limpo e validado no esquema `silver` do PostgreSQL.

Ponto de entrada da camada para o orquestrador (`src.pipeline`): `run(config, options)`

1. confere cada arquivo da Bronze contra o manifesto (existência e sha256) — falha antes de tocar no banco;
2. lê e transforma as fontes em memória (`src.silver.build`), com as regras da seção `silver` do `config.yaml`;
3. cria o banco do projeto se ele ainda não existir (`database` do `config.yaml`) e, numa única transação: recria o
   esquema (`schema.sql`), insere as 13 tabelas em ordem de dependência e roda as
   validações (`src.silver.quality`);
4. grava o relatório de qualidade em `paths.reports`; se alguma validação bloqueante falhou, desfaz a transação
   (o esquema anterior fica intacto) e termina com erro que nomeia as validações; senão, confirma.

A reconstrução é completa e determinística: duas execuções sobre a mesma Bronze produzem as mesmas tabelas.
"""

from __future__ import annotations

import logging
import time
from typing import Any

from src.bronze.manifest import utc_timestamp
from src.config import Config
from src.silver.bronze_input import verify_bronze
from src.silver.build import SilverInput, build_input
from src.silver.load import apply_schema, load_tables
from src.silver.quality import (
    QualityContext,
    SilverQualityError,
    register_references,
    run_checks,
    table_counts,
    unregister_references,
)
from src.utils.db import Connection, DatabaseError, connect, ensure_database
from src.utils.files import display_path
from src.utils.quality import CheckResult, blocking_failures, failure_summary, write_report
from src.utils.run_options import RunOptions

logger = logging.getLogger(__name__)


def run(config: Config, options: RunOptions) -> None:
    """Executa a camada Silver.

    Args:
        config: Configuração validada do pipeline.
        options: Opções da execução (a Silver não usa `refresh`: ela sempre reconstrói tudo da Bronze local).

    Raises:
        BronzeInputError: Arquivo da Bronze ausente ou com sha256 diferente do manifesto (nada é alterado).
        SidraFormatError, LocalidadesFormatError, SinisaFormatError, MalhaFormatError, SilverDataError: Dados que
            contrariam as regras configuradas (nada é alterado).
        SilverQualityError: Validação bloqueante falhou (relatório gravado; esquema anterior mantido).
    """
    start = time.perf_counter()
    files = verify_bronze(config)
    data = build_input(config, files)
    read_seconds = time.perf_counter() - start
    context = QualityContext(
        municipios_esperados=config.silver.municipios_esperados,
        anos=data.anos_registro_civil,
        naturezas_locais=config.silver.sinisa.naturezas_locais,
        limiar_nomes_parecidos=config.silver.sinisa.limiar_nomes_parecidos,
    )
    ensure_database(config.database)
    con = connect(config.database)
    try:
        results, counts = _load_and_validate(con, config, data, context)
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
    report = _report(config, data, results, counts, failed, read_seconds, elapsed)
    write_report(config.silver_report_file, report)
    report_path = display_path(config.silver_report_file, config.root)
    if failed:
        raise SilverQualityError(
            f"Validação(ões) bloqueante(s) da Silver falharam: {', '.join(failure_summary(results))}. "
            "Esquema silver anterior mantido; "
            f"detalhes em {report_path}"
        )
    logger.info(
        "Silver: %d tabelas, %d linhas, em %.3f s (leitura da Bronze %.3f s); relatório em %s",
        len(counts), sum(counts.values()), elapsed, read_seconds, report_path,
    )


def _load_and_validate(
    con: Connection, config: Config, data: SilverInput, context: QualityContext
) -> tuple[list[CheckResult], dict[str, int]]:
    """Recria o esquema, carrega as tabelas e roda as validações na transação aberta pela 1.ª instrução (sem confirmar)."""
    apply_schema(con)
    load_tables(con, data, ano_referencia=config.silver.sinisa.ano_referencia)
    register_references(con, data)
    results = run_checks(con, context)
    unregister_references(con)
    return results, table_counts(con)


def _rollback_quietly(con: Connection) -> None:
    """Desfaz a transação aberta, se houver, sem mascarar o erro original."""
    try:
        con.rollback()
    except DatabaseError as exc:
        logger.debug("Rollback sem transação ativa: %s", exc)


def _report(
    config: Config,
    data: SilverInput,
    results: list[CheckResult],
    counts: dict[str, int],
    failed: list[str],
    read_seconds: float,
    elapsed: float,
) -> dict[str, Any]:
    """Monta o relatório de qualidade."""
    return {
        "camada": "silver",
        "gerado_em_utc": utc_timestamp(),
        "status": "falhou" if failed else "ok",
        "bloqueantes_que_falharam": failed,
        "banco": config.database.label,
        "esquema_gravado": not failed,
        "duracao_s": {"leitura_e_transformacao": round(read_seconds, 3), "total": round(elapsed, 3)},
        "bronze_lida": [item.relative_path for item in data.bronze],
        "contagens_por_tabela": counts,
        "validacoes": [
            {"nome": r.nome, "severidade": r.severidade, "descricao": r.descricao, "status": r.status,
             "detalhe": r.detalhe}
            for r in results
        ],
    }
