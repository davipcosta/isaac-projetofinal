"""Testes do benchmark da Bronze (task 4.1) com servidor simulado: estrutura do resultado, sem tocar a Bronze."""

from __future__ import annotations

import json
import statistics
from pathlib import Path

import pytest

from src.bronze import benchmark
from src.bronze.collect import BronzeCollectionError
from src.bronze.manifest import MANIFEST_FILENAME
from src.bronze.plan import plan_downloads
from src.config import load_config
from tests.bronze_support import FakeResponse, serve_plan
from tests.conftest import PROJECT_ROOT


def test_benchmark_offline_estrutura_e_bronze_intocada(config_file: Path) -> None:
    config = load_config(config_file)
    bronze_before = (config.paths.bronze / MANIFEST_FILENAME).read_bytes()
    server, _ = serve_plan(config, marker="-benchmark")

    result = benchmark.run_benchmark(config, parallel_workers=3, session_factory=server.session_factory)

    assert len(server.calls) == 2 * 3 * 11  # 2 configurações × 3 repetições × 11 arquivos
    assert (config.paths.bronze / MANIFEST_FILENAME).read_bytes() == bronze_before
    assert result["repetitions"] == 3 and result["files_count"] == 11
    assert result["sequential"]["workers"] == 1 and result["parallel"]["workers"] == 3
    for mode in ("sequential", "parallel"):
        runs = result[mode]["runs_s"]
        assert len(runs) == 3 and result[mode]["median_s"] == pytest.approx(statistics.median(runs), abs=1e-3)
    assert [item["path"] for item in result["files"]] == [t.relative_path for t in plan_downloads(config)]
    assert all(len(item["sequential_runs_s"]) == 3 and len(item["parallel_runs_s"]) == 3 for item in result["files"])
    assert set(result["amdahl"]) == {"slowest_file", "slowest_file_median_s", "other_files_sequential_median_s",
                                     "serial_fraction", "theoretical_max_speedup", "parallel_time_over_slowest_file"}


def test_benchmark_grava_resultado_em_paths_benchmarks(config_file: Path) -> None:
    config = load_config(config_file)
    server, _ = serve_plan(config)
    result = benchmark.run_benchmark(config, session_factory=server.session_factory)

    path = benchmark.write_result(config, result)

    assert path == config.paths.benchmarks / "bronze_download.json"
    assert json.loads(path.read_text(encoding="utf-8")) == result


def test_benchmark_falha_se_algum_download_falhar(config_file: Path) -> None:
    config = load_config(config_file)
    server, _ = serve_plan(config)
    server.route(plan_downloads(config)[0].url, FakeResponse(404))

    with pytest.raises(BronzeCollectionError):
        benchmark.run_benchmark(config, session_factory=server.session_factory, sleep=lambda s: None)


def test_benchmark_fora_da_suite_padrao() -> None:
    """`make test` exclui `integration` e nenhum teste chama o benchmark com a rede real (sessão padrão)."""
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")
    test_block = makefile.split("\ntest:", 1)[1].split("\n\n", 1)[0]

    assert "src.bronze.benchmark" not in test_block
    for path in (PROJECT_ROOT / "tests").glob("test_*.py"):
        if path.name == Path(__file__).name:
            continue
        text = path.read_text(encoding="utf-8")
        # Exceção explícita (`# guarda-de-rede`): chamadas que terminam antes de qualquer requisição ou que rodam
        # com a rede bloqueada pela fixture autouse `_bloqueia_rede` do conftest (que reprova o teste se houver
        # tentativa de conexão não esperada).
        for line in text.splitlines():
            if "benchmark.main(" in line:
                assert "# guarda-de-rede" in line, (path, line)
            if "run_benchmark(" in line and "def " not in line:
                assert "session_factory=" in line or "# guarda-de-rede" in line, (path, line)


def test_resumo_calcula_speedup_e_amdahl_com_tempos_controlados() -> None:
    """Tempos sintéticos: zip de 10 s e 3 arquivos de 1 s; sequencial 13 s, paralelo 11 s."""
    from src.bronze.collect import CollectionReport, Outcome, TaskResult
    from src.bronze.plan import DownloadTask

    tasks = [DownloadTask("a", f"a{i}.json", f"https://x.invalid/{i}", "json") for i in range(3)]
    tasks.append(DownloadTask("z", "z.zip", "https://x.invalid/z", "zip", "m"))

    def report(durations: list[float], elapsed: float) -> CollectionReport:
        results = tuple(TaskResult(t, Outcome.DOWNLOADED, 100, d, 1) for t, d in zip(tasks, durations, strict=True))
        return CollectionReport(results=results, manifest=(), elapsed_s=elapsed)

    seq = [report([1.0, 1.0, 1.0, 10.0], 13.0)] * 3
    par = [report([1.0, 1.0, 1.0, 10.0], 11.0)] * 3

    result = benchmark._summarize(tasks, {"sequential": 1, "parallel": 4}, {"sequential": seq, "parallel": par},
                                  "2026-01-01T00:00:00Z", 3)

    assert result["speedup"] == round(13 / 11, 2)
    assert result["amdahl"]["slowest_file"] == "z/z.zip"
    assert result["amdahl"]["other_files_sequential_median_s"] == 3.0
    assert result["amdahl"]["theoretical_max_speedup"] == 1.3
    assert result["amdahl"]["serial_fraction"] == round(10 / 13, 3)
    assert result["amdahl"]["parallel_time_over_slowest_file"] == 1.1
    assert result["total_bytes"] == 400
