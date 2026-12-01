"""Benchmark da coleta da Bronze: `python -m src.bronze.benchmark [--config ...] [--workers N]`.

Roda o plano completo de downloads com 1 worker (sequencial) e com N workers (padrão: `http.max_workers`),
`benchmark.repetitions` vezes cada, alternando as duas configurações a cada repetição para que variações da
rede no tempo afetem ambas igualmente. Cada execução baixa tudo (`refresh`) num diretório temporário novo,
que é apagado ao fim: a Bronze do pipeline (`paths.bronze`) não é tocada. O resultado (tempos de cada
execução, medianas, tempo de cada arquivo, speedup e o teto de Amdahl dado pelo arquivo mais lento) é gravado
em `<paths.benchmarks>/bronze_download.json`.

Faz ~`2 × repetitions × 10` requisições reais, por isso não roda em `make test`.
"""

from __future__ import annotations

import argparse
import json
import logging
import statistics
import sys
import tempfile
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import requests

from src.bronze.collect import CollectionReport, CollectSettings, collect, raise_for_failures
from src.bronze.manifest import utc_timestamp
from src.bronze.plan import DownloadTask, plan_downloads
from src.config import Config, ConfigError, load_config
from src.utils.files import atomic_write_json, display_path
from src.utils.http import HttpSession
from src.utils.logging_setup import setup_logging

logger = logging.getLogger(__spec__.name if __spec__ is not None else __name__)

RESULT_FILENAME: str = "bronze_download.json"
"""Nome do arquivo de resultado, gravado em `paths.benchmarks`."""

DEFAULT_CONFIG: Path = Path(__file__).resolve().parent.parent.parent / "config.yaml"
"""`config.yaml` da raiz do projeto."""

_DIGITS: int = 3


def run_benchmark(
    config: Config,
    *,
    parallel_workers: int | None = None,
    session_factory: Callable[[], HttpSession] = requests.Session,
    sleep: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Mede a coleta completa com 1 worker e com N workers.

    Args:
        config: Configuração validada (fontes, HTTP e `benchmark.repetitions`).
        parallel_workers: Workers da configuração paralela (padrão: `config.http.max_workers`).
        session_factory: Cria as sessões HTTP (injetável nos testes).
        sleep: Função de espera do backoff (injetável nos testes).

    Returns:
        O resultado do benchmark, pronto para ser gravado em JSON.

    Raises:
        BronzeCollectionError: Se algum arquivo falhar em alguma execução (a medição seria inválida).
    """
    tasks = plan_downloads(config)
    workers = {"sequential": 1, "parallel": parallel_workers or config.http.max_workers}
    reports: dict[str, list[CollectionReport]] = {"sequential": [], "parallel": []}
    started_at = utc_timestamp()
    for repetition in range(1, config.benchmark.repetitions + 1):
        for mode, count in workers.items():
            settings = CollectSettings.from_http(config.http, max_workers=count)
            report = _timed_collect(tasks, settings, session_factory, sleep)
            reports[mode].append(report)
            logger.info(
                "Benchmark: repetição %d/%d, %d worker(s): %.3f s",
                repetition, config.benchmark.repetitions, count, report.elapsed_s,
            )
    return _summarize(tasks, workers, reports, started_at, config.benchmark.repetitions)


def write_result(config: Config, result: dict[str, Any]) -> Path:
    """Grava o resultado do benchmark em `<paths.benchmarks>/bronze_download.json` (atômico).

    Args:
        config: Configuração validada.
        result: Resultado de `run_benchmark`.

    Returns:
        Caminho do arquivo gravado.
    """
    path = config.paths.benchmarks / RESULT_FILENAME
    atomic_write_json(path, result)
    return path


def load_result(config: Config) -> dict[str, Any] | None:
    """Lê o último resultado gravado do benchmark, se existir.

    Args:
        config: Configuração validada.

    Returns:
        O conteúdo de `<paths.benchmarks>/bronze_download.json`, ou `None` se o arquivo não existir.
    """
    path = config.paths.benchmarks / RESULT_FILENAME
    if not path.is_file():
        return None
    result: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return result


def _timed_collect(
    tasks: Sequence[DownloadTask],
    settings: CollectSettings,
    session_factory: Callable[[], HttpSession],
    sleep: Callable[[float], None],
) -> CollectionReport:
    """Executa uma coleta completa num diretório temporário descartável."""
    with tempfile.TemporaryDirectory(prefix="bronze_benchmark_") as temporary:
        report = collect(
            tasks, Path(temporary), settings, refresh=True, session_factory=session_factory, sleep=sleep
        )
    raise_for_failures(report)
    return report


def _summarize(
    tasks: Sequence[DownloadTask],
    workers: dict[str, int],
    reports: dict[str, list[CollectionReport]],
    started_at: str,
    repetitions: int,
) -> dict[str, Any]:
    """Calcula medianas, tempo por arquivo, speedup e a análise de Amdahl.

    O arquivo mais lento (Z, o zip do SINISA) é um fluxo único: nenhuma execução paralela termina antes dele.
    Com S = soma dos tempos dos demais arquivos numa execução sequencial, o teto do speedup é `(Z + S) / Z` e a
    fração serial é `Z / (Z + S)`. Z é a mediana de todas as execuções (o tempo de um fluxo único não depende
    dos workers) e S a mediana das execuções sequenciais. `parallel_time_over_slowest_file` (mediana de
    `tempo_paralelo / tempo_do_zip_na_mesma_execução`) mostra quão perto do limite cada execução paralela ficou,
    sem depender da variação do zip entre execuções. Razões sem arredondamento intermediário; `None` se o
    denominador for zero.
    """
    medians = {mode: statistics.median(report.elapsed_s for report in runs) for mode, runs in reports.items()}
    modes = {
        mode: {
            "workers": workers[mode],
            "runs_s": [round(report.elapsed_s, _DIGITS) for report in runs],
            "median_s": round(medians[mode], _DIGITS),
        }
        for mode, runs in reports.items()
    }
    pooled = [_pooled_durations(index, reports) for index in range(len(tasks))]
    files = [_file_times(index, task, reports) for index, task in enumerate(tasks)]
    slowest_index = max(range(len(tasks)), key=lambda index: statistics.median(pooled[index]))
    slowest_time = statistics.median(pooled[slowest_index])
    others_time = statistics.median(
        sum(result.duration_s for index, result in enumerate(run.results) if index != slowest_index)
        for run in reports["sequential"]
    )
    overlap = [
        ratio
        for run in reports["parallel"]
        if (ratio := _ratio(run.elapsed_s, run.results[slowest_index].duration_s, 6)) is not None
    ]
    return {
        "measured_at_utc": started_at,
        "finished_at_utc": utc_timestamp(),
        "repetitions": repetitions,
        "files_count": len(tasks),
        "total_bytes": sum(item["size_bytes"] for item in files),
        "sequential": modes["sequential"],
        "parallel": modes["parallel"],
        "speedup": _ratio(medians["sequential"], medians["parallel"], 2),
        "amdahl": {
            "slowest_file": tasks[slowest_index].relative_path,
            "slowest_file_median_s": round(slowest_time, _DIGITS),
            "other_files_sequential_median_s": round(others_time, _DIGITS),
            "serial_fraction": _ratio(slowest_time, slowest_time + others_time, 3),
            "theoretical_max_speedup": _ratio(slowest_time + others_time, slowest_time, 2),
            "parallel_time_over_slowest_file": round(statistics.median(overlap), 2) if overlap else None,
        },
        "files": files,
    }


def _ratio(numerator: float, denominator: float, digits: int) -> float | None:
    """Razão arredondada, ou `None` se o denominador for zero."""
    return round(numerator / denominator, digits) if denominator > 0 else None


def _pooled_durations(index: int, reports: dict[str, list[CollectionReport]]) -> list[float]:
    """Durações de um arquivo em todas as execuções, sequenciais e paralelas juntas."""
    return [run.results[index].duration_s for runs in reports.values() for run in runs]


def _file_times(index: int, task: DownloadTask, reports: dict[str, list[CollectionReport]]) -> dict[str, Any]:
    """Tempos de um arquivo em todas as execuções (o índice é a posição da tarefa no plano).

    `all_runs_median_s` é a mediana sobre as execuções sequenciais e paralelas juntas: a transferência de um
    único arquivo é um fluxo só, cuja duração não depende do número de workers, então juntar as amostras dá
    uma estimativa mais estável do seu tempo típico.
    """
    first = reports["sequential"][0].results[index]
    item: dict[str, Any] = {"path": task.relative_path, "size_bytes": first.size_bytes}
    for mode, runs in reports.items():
        durations = [run.results[index].duration_s for run in runs]
        item[f"{mode}_runs_s"] = [round(value, _DIGITS) for value in durations]
        item[f"{mode}_median_s"] = round(statistics.median(durations), _DIGITS)
    item["all_runs_median_s"] = round(statistics.median(_pooled_durations(index, reports)), _DIGITS)
    return item


def build_parser() -> argparse.ArgumentParser:
    """Cria o parser da linha de comando do benchmark."""
    parser = argparse.ArgumentParser(
        prog="python -m src.bronze.benchmark",
        description="Mede a coleta da Bronze com 1 worker e com N workers (rede real; diretório temporário).",
    )
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="caminho do config.yaml")
    parser.add_argument("--workers", type=int, default=None, help="workers da execução paralela (padrão: config)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Ponto de entrada: mede, grava o resultado e registra o speedup.

    Args:
        argv: Argumentos (sem o nome do programa); `None` usa `sys.argv[1:]`.

    Returns:
        0 em sucesso; 1 em configuração inválida ou falha de download.
    """
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        setup_logging("INFO")
        logger.error("Configuração inválida: %s", exc)
        return 1
    setup_logging(config.logging.level, config.log_file)
    if args.workers is not None and args.workers < 1:
        logger.error("--workers deve ser >= 1, recebido: %d", args.workers)
        return 1
    try:
        result = run_benchmark(config, parallel_workers=args.workers)
    except Exception:
        logger.exception("Benchmark da Bronze falhou; nenhum resultado gravado")
        return 1
    path = write_result(config, result)
    logger.info(
        "Benchmark: sequencial %.3f s × paralelo (%d workers) %.3f s → speedup %s (teto de Amdahl %s); %s",
        result["sequential"]["median_s"], result["parallel"]["workers"], result["parallel"]["median_s"],
        result["speedup"], result["amdahl"]["theoretical_max_speedup"], display_path(path, config.root),
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
