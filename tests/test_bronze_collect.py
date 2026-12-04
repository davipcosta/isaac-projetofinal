"""Testes da coleta paralela da Bronze (task 3.1), com servidor/sessão simulados e sem rede."""

from __future__ import annotations

import importlib
import json
import logging
import re
import sys
import types
from pathlib import Path

import pytest

from src import bronze
from src.bronze.collect import BronzeCollectionError, CollectSettings, Outcome, collect, raise_for_failures
from src.bronze.manifest import MANIFEST_FILENAME, load_manifest
from src.bronze.plan import plan_downloads
from src.config import Config, load_config
from src.utils.files import sha256_bytes, sha256_file
from src.utils.run_options import RunOptions
from tests.bronze_support import FakeResponse, FakeServer, no_sleep, serve_plan

collect_module = importlib.import_module("src.bronze.collect")


@pytest.fixture
def config(write_config, base_config) -> Config:  # type: ignore[no-untyped-def]
    """Config de teste com a Bronze vazia (sem a pré-coleta da fixture `config_file`)."""
    return load_config(write_config(base_config))


def _settings(config: Config, workers: int | None = None) -> CollectSettings:
    return CollectSettings.from_http(config.http, max_workers=workers)


def _run(config: Config, server: FakeServer, *, workers: int | None = None, refresh: bool = False):  # type: ignore[no-untyped-def]
    _, sleep = no_sleep()
    return collect(
        plan_downloads(config), config.paths.bronze, _settings(config, workers),
        refresh=refresh, session_factory=server.session_factory, sleep=sleep,
    )


def _manifest_raw(config: Config) -> list[dict]:  # type: ignore[type-arg]
    return json.loads((config.paths.bronze / MANIFEST_FILENAME).read_text(encoding="utf-8"))


def _bronze_files(config: Config) -> dict[str, str]:
    return {
        p.relative_to(config.paths.bronze).as_posix(): sha256_file(p)
        for p in sorted(config.paths.bronze.rglob("*")) if p.is_file() and p.name != MANIFEST_FILENAME
    }


def test_primeira_coleta_grava_bytes_e_manifesto(config: Config) -> None:
    server, contents = serve_plan(config)

    report = _run(config, server)

    tasks = plan_downloads(config)
    assert report.count(Outcome.DOWNLOADED) == 11 and not report.failures
    for task in tasks:
        path = config.paths.bronze / task.source_id / task.filename
        assert path.read_bytes() == contents[task.url]
    raw = _manifest_raw(config)
    assert [(e["source_id"], e["filename"]) for e in raw] == [t.key for t in tasks]
    for entry, task in zip(raw, tasks, strict=True):
        assert entry["url"] == task.url and entry["format"] == task.format
        assert entry["path"] == task.relative_path
        assert entry["sha256"] == sha256_bytes(contents[task.url])
        assert entry["size_bytes"] == len(contents[task.url])
        assert re.fullmatch(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", entry["collected_at_utc"])
    assert not list(config.paths.bronze.rglob("*.part"))


def test_ingestao_bronze__paralelo_igual_ao_sequencial(write_config, base_config, tmp_path: Path) -> None:  # type: ignore[no-untyped-def]
    snapshots = []
    for workers in (1, 6):
        base_config["paths"]["bronze"] = f"bronze_{workers}"
        config = load_config(write_config(base_config))
        server, _ = serve_plan(config)
        _run(config, server, workers=workers)
        manifest = [{k: v for k, v in e.items() if k != "collected_at_utc"} for e in _manifest_raw(config)]
        snapshots.append((_bronze_files(config), manifest))

    (files_1, manifest_1), (files_n, manifest_n) = snapshots
    assert files_1 == files_n
    assert manifest_1 == manifest_n
    assert len(manifest_1) == len({(e["source_id"], e["filename"]) for e in manifest_1}) == 11


def test_paralelo_usa_varias_threads(config: Config) -> None:
    server, _ = serve_plan(config)

    _run(config, server, workers=4)

    threads = set().union(*server.threads.values())
    assert len(threads) > 1 and all(name.startswith("bronze") for name in threads)
    assert all(session.closed for session in server.sessions)


def test_ingestao_bronze__falha_definitiva_de_um_arquivo(config: Config) -> None:
    server, _ = serve_plan(config)
    failing = next(t for t in plan_downloads(config) if t.filename == "rc_obitos_2022.json")
    server.route(failing.url, FakeResponse(503))

    report = _run(config, server)

    assert report.count(Outcome.DOWNLOADED) == 10 and report.count(Outcome.FAILED) == 1
    assert server.calls_to(failing.url) == 1 + config.http.max_retries
    assert [e["filename"] for e in _manifest_raw(config)].count("rc_obitos_2022.json") == 0
    assert len(_manifest_raw(config)) == 10
    assert not (config.paths.bronze / "rc_obitos" / "rc_obitos_2022.json").exists()
    with pytest.raises(BronzeCollectionError, match=r"rc_obitos/rc_obitos_2022\.json"):
        raise_for_failures(report)


def test_run_da_camada_termina_com_erro_nomeando_todos_os_que_falharam(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    server, _ = serve_plan(config)
    for task in plan_downloads(config):
        if task.source_id in {"sinisa2023", "ibge_municipios"}:
            server.route(task.url, FakeResponse(404))
    _patch_layer(monkeypatch, server)

    with pytest.raises(BronzeCollectionError) as info:
        bronze.run(config, RunOptions())

    message = str(info.value)
    assert "2 arquivo(s)" in message
    assert "sinisa2023/sinisa2023.zip (falhou após 1 tentativa(s): HTTP 404" in message
    assert "ibge_municipios/ibge_municipios.json" in message
    assert len(_manifest_raw(config)) == 9


def test_excecao_inesperada_numa_tarefa_fica_isolada(config: Config) -> None:
    server, _ = serve_plan(config)
    boom = next(t for t in plan_downloads(config) if t.source_id == "censo2022_agua")
    server.route(boom.url, RuntimeError("bug inesperado"))

    report = _run(config, server)

    assert report.count(Outcome.FAILED) == 1 and report.count(Outcome.DOWNLOADED) == 10
    assert "RuntimeError" in (report.failures[0].error or "")


def test_ingestao_bronze__segunda_execucao(config: Config) -> None:
    server, _ = serve_plan(config)
    _run(config, server)
    first_manifest = _manifest_raw(config)
    calls_before = len(server.calls)

    report = _run(config, server)

    assert len(server.calls) == calls_before
    assert report.count(Outcome.SKIPPED) == 11
    assert _manifest_raw(config) == first_manifest


def test_ingestao_bronze__arquivo_corrompido_localmente(config: Config) -> None:
    server, contents = serve_plan(config)
    _run(config, server)
    task = next(t for t in plan_downloads(config) if t.filename == "rc_nascidos_2021.json")
    path = config.paths.bronze / task.source_id / task.filename
    path.write_bytes(b"alterado localmente")
    calls_before = server.calls_to(task.url)

    report = _run(config, server)

    assert server.calls_to(task.url) == calls_before + 1
    assert report.count(Outcome.DOWNLOADED) == 1 and report.count(Outcome.SKIPPED) == 10
    assert path.read_bytes() == contents[task.url]
    entry = load_manifest(config.paths.bronze / MANIFEST_FILENAME)[task.key]
    assert entry.sha256 == sha256_file(path)


def test_ingestao_bronze__recoleta_forcada(config: Config) -> None:
    server, _ = serve_plan(config)
    _run(config, server)
    for entry in (raw := _manifest_raw(config)):
        entry["collected_at_utc"] = "2000-01-01T00:00:00Z"
    (config.paths.bronze / MANIFEST_FILENAME).write_text(json.dumps(raw), encoding="utf-8")
    calls_before = len(server.calls)

    report = _run(config, server, refresh=True)

    assert len(server.calls) == calls_before + 11
    assert report.count(Outcome.DOWNLOADED) == 11
    assert all(e["collected_at_utc"] != "2000-01-01T00:00:00Z" for e in _manifest_raw(config))
    assert len(_manifest_raw(config)) == 11


def test_ingestao_bronze__arquivo_sem_entrada_no_manifesto(config: Config) -> None:
    server, _ = serve_plan(config)
    _run(config, server)
    raw = [e for e in _manifest_raw(config) if e["filename"] != "censo2022_esgoto.json"]
    (config.paths.bronze / MANIFEST_FILENAME).write_text(json.dumps(raw), encoding="utf-8")
    task = next(t for t in plan_downloads(config) if t.filename == "censo2022_esgoto.json")
    calls_before = server.calls_to(task.url)

    report = _run(config, server)

    assert server.calls_to(task.url) == calls_before + 1
    assert report.count(Outcome.DOWNLOADED) == 1
    assert [e["filename"] for e in _manifest_raw(config)].count("censo2022_esgoto.json") == 1


def test_ingestao_bronze__recoleta_falha_com_versao_anterior_valida(config: Config) -> None:
    server, contents = serve_plan(config)
    _run(config, server)
    task = next(t for t in plan_downloads(config) if t.source_id == "sinisa2023")
    old_entry = next(e for e in _manifest_raw(config) if e["source_id"] == "sinisa2023")
    server.route(task.url, FakeResponse(500))

    report = _run(config, server, refresh=True)

    path = config.paths.bronze / task.source_id / task.filename
    assert path.read_bytes() == contents[task.url]
    assert next(e for e in _manifest_raw(config) if e["source_id"] == "sinisa2023") == old_entry
    assert report.count(Outcome.FAILED) == 1 and report.count(Outcome.DOWNLOADED) == 10
    assert not list(config.paths.bronze.rglob("*.part"))
    with pytest.raises(BronzeCollectionError, match=re.escape(task.relative_path)):
        raise_for_failures(report)


def test_ingestao_bronze__log_de_uma_coleta_com_um_arquivo_pulado(
    config: Config, caplog: pytest.LogCaptureFixture
) -> None:
    server, _ = serve_plan(config)
    _run(config, server)
    raw = [e for e in _manifest_raw(config) if e["source_id"] == "ibge_municipios"]
    (config.paths.bronze / MANIFEST_FILENAME).write_text(json.dumps(raw), encoding="utf-8")

    with caplog.at_level(logging.INFO, logger="src.bronze.collect"):
        _run(config, server)

    lines = [r.getMessage() for r in caplog.records if r.name == "src.bronze.collect"]
    per_file = [line for line in lines if re.match(r"^\[(baixado|pulado|falhou)\] ", line)]
    assert len(per_file) == 11
    assert all(re.search(r" — \d+ bytes em \d+\.\d{3} s", line) for line in per_file)
    assert sum(line.startswith("[pulado] ibge_municipios/") for line in per_file) == 1
    assert sum(line.startswith("[baixado] ") for line in per_file) == 10
    assert any("10 baixados, 1 pulados, 0 falhos" in line for line in lines)


def test_manifesto_ilegivel_e_tratado_como_vazio(config: Config) -> None:
    server, _ = serve_plan(config)
    config.paths.bronze.mkdir(parents=True)
    (config.paths.bronze / MANIFEST_FILENAME).write_text("{nao é json", encoding="utf-8")

    report = _run(config, server)

    assert report.count(Outcome.DOWNLOADED) == 11 and len(_manifest_raw(config)) == 11


def test_url_alterada_no_config_forca_nova_coleta(write_config, base_config) -> None:  # type: ignore[no-untyped-def]
    config = load_config(write_config(base_config))
    server, _ = serve_plan(config)
    _run(config, server)
    base_config["sources"]["ibge_municipios"]["url"] = "https://fontes.invalid/ibge_municipios_v2"
    config = load_config(write_config(base_config))
    server2, _ = serve_plan(config)

    report = _run(config, server2)

    assert server2.calls == ["https://fontes.invalid/ibge_municipios_v2"]
    assert report.count(Outcome.DOWNLOADED) == 1


def test_run_da_camada_com_refresh(config: Config, monkeypatch: pytest.MonkeyPatch) -> None:
    server, _ = serve_plan(config)
    _patch_layer(monkeypatch, server)

    bronze.run(config, RunOptions())
    bronze.run(config, RunOptions())
    assert len(server.calls) == 11
    bronze.run(config, RunOptions(refresh=True))
    assert len(server.calls) == 22


def _patch_layer(monkeypatch: pytest.MonkeyPatch, server: FakeServer) -> None:
    """Faz `src.bronze.run` usar o servidor simulado e não dormir no backoff.

    Substitui a função `collect` **no submódulo** `src.bronze.collect` (o pacote não reexporta a função; é por
    esse atributo que `run` a encontra)."""
    original = collect_module.collect

    def patched(*args, **kwargs):  # type: ignore[no-untyped-def]
        return original(*args, session_factory=server.session_factory, sleep=lambda s: None, **kwargs)

    monkeypatch.setattr(collect_module, "collect", patched)


def test_submodulo_collect_nao_e_sombreado_pela_funcao() -> None:
    """`import src.bronze.collect as m` devolve o submódulo (ressalva da auditoria): os atributos do módulo são
    alcançáveis por esse nome, e a função continua em `src.bronze.collect.collect`."""
    import src.bronze.collect as by_import

    assert isinstance(bronze.collect, types.ModuleType)
    assert by_import is collect_module is sys.modules["src.bronze.collect"]
    assert callable(by_import.collect) and by_import.collect is collect
    assert hasattr(by_import, "write_manifest") and hasattr(by_import, "atomic_write_bytes")
