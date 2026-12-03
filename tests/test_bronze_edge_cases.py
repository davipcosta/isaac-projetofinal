"""Casos de borda da Bronze (change `ingestao-bronze`), offline, com servidor/sessão simulados.

Complementa `test_bronze_collect.py` e `test_http_files_checks.py`: paralelo com latências diferentes e respostas
fora de ordem, várias falhas isoladas com vários workers, 429 com `Retry-After` acima do teto, resposta 200 com
HTML, JSON do SIDRA com BOM e acentos, zip com nome de membro em NFD (com e sem a marca UTF-8), manifesto
corrompido/malformado, `.part` residual de execução anterior, `--refresh` com falha preservando a versão anterior,
manifesto gravado só pela thread principal e benchmark que não toca a Bronze do pipeline.
"""

from __future__ import annotations

import importlib
import io
import json
import logging
import random
import re
import threading
import time
import unicodedata
import zipfile
from datetime import UTC, datetime, timedelta
from email.utils import format_datetime
from pathlib import Path
from typing import Any

import pytest
import requests

from src.bronze import benchmark
from src.bronze.checks import StructureError, check_sidra_json, check_zip, validate
from src.bronze.collect import BronzeCollectionError, CollectSettings, Outcome, collect, raise_for_failures
from src.bronze.manifest import MANIFEST_FILENAME, load_manifest
from src.bronze.plan import DownloadTask, plan_downloads
from src.bronze.preview import preview_file
from src.config import Config, load_config
from src.utils.files import sha256_bytes, sha256_file
from src.utils.http import RetryPolicy, SessionPool, fetch_with_retry
from tests.bronze_support import (
    CONNECTION_ERROR,
    FakeResponse,
    FakeServer,
    Reply,
    content_for,
    no_sleep,
    serve_plan,
    zip_bytes,
)
from tests.conftest import PROJECT_ROOT, SINISA_MEMBER

collect_module = importlib.import_module("src.bronze.collect")  # o submódulo (não a função `collect`)

FIXTURES = Path(__file__).resolve().parent / "fixtures" / "bronze"


# --- apoio ------------------------------------------------------------------------------------------------


class LatencyServer(FakeServer):
    """Servidor simulado em que cada URL demora um tempo próprio; registra a ordem em que as respostas terminam."""

    def __init__(self, routes: dict[str, Reply | list[Reply]], delays: dict[str, float]) -> None:
        super().__init__(routes)
        self.delays = delays
        self.finished: list[str] = []
        self._finish_lock = threading.Lock()

    def respond(self, url: str) -> FakeResponse:
        time.sleep(self.delays.get(url, 0.0))
        try:
            return super().respond(url)
        finally:
            with self._finish_lock:
                self.finished.append(url)


@pytest.fixture
def config(write_config, base_config) -> Config:  # type: ignore[no-untyped-def]
    """Config de teste com a Bronze vazia em `tmp_path`."""
    return load_config(write_config(base_config))


def _collect(config: Config, server: FakeServer, *, workers: int | None = None, refresh: bool = False,
             tasks: list[DownloadTask] | None = None):  # type: ignore[no-untyped-def]
    _, sleep = no_sleep()
    return collect(
        tasks if tasks is not None else plan_downloads(config),
        config.paths.bronze,
        CollectSettings.from_http(config.http, max_workers=workers),
        refresh=refresh,
        session_factory=server.session_factory,
        sleep=sleep,
    )


def _manifest_raw(config: Config) -> list[dict[str, Any]]:
    return json.loads((config.paths.bronze / MANIFEST_FILENAME).read_text(encoding="utf-8"))


def _files(bronze: Path) -> dict[str, str]:
    """Todos os arquivos da Bronze (exceto o manifesto), com o sha256 de cada um."""
    return {
        p.relative_to(bronze).as_posix(): sha256_file(p)
        for p in sorted(bronze.rglob("*")) if p.is_file() and p.name != MANIFEST_FILENAME
    }


def _task(config: Config, filename: str) -> DownloadTask:
    return next(t for t in plan_downloads(config) if t.filename == filename)


def _path(config: Config, task: DownloadTask) -> Path:
    return config.paths.bronze / task.source_id / task.filename


# --- Coleta paralela determinística -------------------------------------------------------------------------


def test_ingestao_bronze__paralelo_igual_ao_sequencial__latencias_e_ordem_de_chegada(
    write_config, base_config  # type: ignore[no-untyped-def]
) -> None:
    """Latências decrescentes na ordem do plano: com 6 workers as respostas chegam fora de ordem, mas os
    arquivos (sha256), o manifesto e a ordem do relatório são idênticos aos da execução com 1 worker."""
    snapshots = []
    finish_orders = []
    for workers in (1, 6):
        base_config["paths"]["bronze"] = f"bronze_{workers}"
        config = load_config(write_config(base_config))
        tasks = plan_downloads(config)
        routes: dict[str, Reply | list[Reply]] = {t.url: FakeResponse(200, content_for(t)) for t in tasks}
        # Algumas URLs falham uma vez antes de responder (retry no meio do paralelismo).
        for t in tasks[::3]:
            routes[t.url] = [FakeResponse(503), FakeResponse(200, content_for(t))]
        delays = {t.url: 0.005 * (len(tasks) - i) for i, t in enumerate(tasks)}
        server = LatencyServer(routes, delays)

        report = _collect(config, server, workers=workers)

        assert [r.task.key for r in report.results] == [t.key for t in tasks]
        assert [e.key for e in report.manifest] == [t.key for t in tasks]
        manifest = [{k: v for k, v in e.items() if k != "collected_at_utc"} for e in _manifest_raw(config)]
        snapshots.append((_files(config.paths.bronze), manifest))
        finish_orders.append([u for u in server.finished])
        assert len(server.calls) == len(tasks) + len(tasks[::3])  # sem requisições duplicadas

    (files_1, manifest_1), (files_6, manifest_6) = snapshots
    assert finish_orders[0] != finish_orders[1], "o paralelo deveria ter recebido as respostas fora de ordem"
    assert files_1 == files_6 and len(files_1) == 11
    assert manifest_1 == manifest_6
    keys = [(e["source_id"], e["filename"]) for e in manifest_6]
    assert keys == sorted(keys) and len(keys) == len(set(keys)) == 11


def test_manifesto_ordenado_mesmo_com_tarefas_fora_de_ordem(config: Config) -> None:
    """O manifesto é ordenado por (fonte, arquivo) mesmo que as tarefas cheguem embaralhadas."""
    tasks = plan_downloads(config)
    shuffled = tasks[:]
    random.Random(7).shuffle(shuffled)
    assert shuffled != tasks
    server, _ = serve_plan(config)

    report = _collect(config, server, workers=4, tasks=shuffled)

    assert [r.task.key for r in report.results] == [t.key for t in shuffled]  # relatório na ordem recebida
    assert [(e["source_id"], e["filename"]) for e in _manifest_raw(config)] == [t.key for t in tasks]


def test_manifesto_gravado_so_pela_thread_principal_e_uma_vez(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[str] = []
    original = collect_module.write_manifest

    def spy(path, entries):  # type: ignore[no-untyped-def]
        calls.append(threading.current_thread().name)
        return original(path, entries)

    monkeypatch.setattr(collect_module, "write_manifest", spy)
    server, _ = serve_plan(config)

    _collect(config, server, workers=6)

    assert calls == [threading.main_thread().name]


# --- Retry com backoff e falha isolada ---------------------------------------------------------------------


def test_ingestao_bronze__falha_definitiva_de_um_arquivo__varias_falhas_com_varios_workers(config: Config) -> None:
    """Três arquivos falham por motivos diferentes, com 6 workers: os outros 7 são gravados e o erro nomeia os 3."""
    server, contents = serve_plan(config)
    failing = {
        "censo2022_agua.json": FakeResponse(404),
        "rc_nascidos_2022.json": FakeResponse(503),
        "rc_obitos_2023.json": requests.exceptions.ChunkedEncodingError("conexão cortada no meio"),
    }
    for filename, reply in failing.items():
        server.route(_task(config, filename).url, reply)

    report = _collect(config, server, workers=6)

    assert report.count(Outcome.FAILED) == 3 and report.count(Outcome.DOWNLOADED) == 8
    assert sorted(r.task.filename for r in report.failures) == sorted(failing)
    assert sorted(e["filename"] for e in _manifest_raw(config)) == sorted(
        t.filename for t in plan_downloads(config) if t.filename not in failing
    )
    for task in plan_downloads(config):
        if task.filename in failing:
            assert not _path(config, task).exists()
        else:
            assert _path(config, task).read_bytes() == contents[task.url]
    assert server.calls_to(_task(config, "censo2022_agua.json").url) == 1  # 404 não é repetido
    assert server.calls_to(_task(config, "rc_nascidos_2022.json").url) == 1 + config.http.max_retries
    assert server.calls_to(_task(config, "rc_obitos_2023.json").url) == 1 + config.http.max_retries
    with pytest.raises(BronzeCollectionError) as info:
        raise_for_failures(report)
    message = str(info.value)
    assert "3 arquivo(s)" in message
    for filename in failing:
        assert filename in message
    assert not list(config.paths.bronze.rglob("*.part"))


def test_429_com_retry_after_acima_do_teto_via_coleta(write_config, base_config) -> None:  # type: ignore[no-untyped-def]
    """429 com Retry-After (segundos e data HTTP) maior que backoff_max: espera limitada ao teto, depois grava."""
    base_config["http"].update({"max_retries": 3, "backoff_base": 0.1, "backoff_max": 2.0})
    config = load_config(write_config(base_config))
    server, contents = serve_plan(config)
    task = _task(config, "rc_obitos_2021.json")
    future = format_datetime(datetime.now(UTC) + timedelta(hours=1), usegmt=True)
    server.route(task.url, [
        FakeResponse(429, headers={"Retry-After": "3600"}),
        FakeResponse(429, headers={"Retry-After": future}),
        FakeResponse(429, headers={"Retry-After": "ilegível"}),
        FakeResponse(200, contents[task.url]),
    ])
    waits, sleep = no_sleep()

    report = collect([task], config.paths.bronze, CollectSettings.from_http(config.http),
                     session_factory=server.session_factory, sleep=sleep)

    assert report.results[0].outcome is Outcome.DOWNLOADED and report.results[0].attempts == 4
    assert waits == [2.0, 2.0, 0.4]  # teto; teto (data HTTP); cabeçalho ilegível → backoff exponencial 0.1*2**2
    assert _path(config, task).read_bytes() == contents[task.url]


def test_429_sem_novas_tentativas_disponiveis_falha(write_config, base_config) -> None:  # type: ignore[no-untyped-def]
    base_config["http"]["max_retries"] = 2
    config = load_config(write_config(base_config))
    server, _ = serve_plan(config)
    task = _task(config, "rc_obitos_2021.json")
    server.route(task.url, FakeResponse(429, headers={"Retry-After": "1"}))

    report = _collect(config, server, tasks=[task])

    assert report.results[0].outcome is Outcome.FAILED
    assert server.calls_to(task.url) == 3
    assert "429" in (report.results[0].error or "")


def test_resposta_200_com_html_e_reprovada_e_repetida_via_coleta(
    config: Config, caplog: pytest.LogCaptureFixture
) -> None:
    """HTML com status 200 (página de erro do portal) conta como tentativa falha; a segunda resposta é gravada."""
    server, contents = serve_plan(config)
    sidra = _task(config, "censo2022_esgoto.json")
    sinisa = next(t for t in plan_downloads(config) if t.format == "zip")
    html = b"<!DOCTYPE html><html><body>Servi\xc3\xa7o indispon\xc3\xadvel</body></html>"
    server.route(sidra.url, [FakeResponse(200, html), FakeResponse(200, contents[sidra.url])])
    server.route(sinisa.url, [FakeResponse(200, html), FakeResponse(200, contents[sinisa.url])])

    with caplog.at_level(logging.WARNING, logger="src.utils.http"):
        report = _collect(config, server, workers=3)

    assert report.count(Outcome.DOWNLOADED) == 11
    for task in (sidra, sinisa):
        result = next(r for r in report.results if r.task == task)
        assert result.attempts == 2
        assert _path(config, task).read_bytes() == contents[task.url]
    warnings = [r.getMessage() for r in caplog.records]
    assert any(sidra.relative_path in w and "checagem estrutural" in w for w in warnings)
    assert any(sinisa.relative_path in w and "zip" in w for w in warnings)


def test_resposta_200_sempre_html_nao_grava_nada(config: Config) -> None:
    server, _ = serve_plan(config)
    task = _task(config, "rc_nascidos_2023.json")
    server.route(task.url, FakeResponse(200, b"<html>erro</html>"))

    report = _collect(config, server)

    assert report.count(Outcome.FAILED) == 1
    assert server.calls_to(task.url) == 1 + config.http.max_retries
    assert not _path(config, task).exists()
    assert not list(config.paths.bronze.rglob("*.part"))
    assert "rc_nascidos_2023.json" not in {e["filename"] for e in _manifest_raw(config)}
    assert "rc_nascidos" in (report.failures[0].error or "")  # a mensagem identifica a fonte


def test_erro_de_cliente_nao_e_repetido__via_coleta(config: Config) -> None:
    server, _ = serve_plan(config)
    task = _task(config, "ibge_municipios.json")
    server.route(task.url, [FakeResponse(404), FakeResponse(200, content_for(task))])

    report = _collect(config, server)

    assert server.calls_to(task.url) == 1
    assert report.failures[0].task == task and report.failures[0].attempts == 1


def test_esperas_crescentes_registradas_no_log(caplog: pytest.LogCaptureFixture) -> None:
    """Limite de tentativas: o log registra cada nova tentativa com a espera (1, 2, 4 s)."""
    url = "https://fontes.invalid/x"
    server = FakeServer({url: FakeResponse(500)})
    waits, sleep = no_sleep()

    with caplog.at_level(logging.WARNING, logger="src.utils.http"), pytest.raises(Exception):
        fetch_with_retry(url, sessions=SessionPool("ua", server.session_factory), timeout=1.0,
                         policy=RetryPolicy(3, 1.0, 30.0), check=lambda c: None, label="f/x.json", sleep=sleep)

    messages = [r.getMessage() for r in caplog.records if "nova tentativa" in r.getMessage()]
    assert [re.search(r"em (\d+\.\d) s", m).group(1) for m in messages] == ["1.0", "2.0", "4.0"]  # type: ignore[union-attr]
    assert waits == [1.0, 2.0, 4.0]
    assert server.calls_to(url) == 4


def test_apenas_get_e_usado(config: Config) -> None:
    """A sessão simulada só tem `get`: qualquer HEAD/POST levantaria AttributeError e falharia a coleta."""
    server, _ = serve_plan(config)

    report = _collect(config, server)

    assert report.count(Outcome.DOWNLOADED) == 11
    assert not hasattr(server.sessions[0], "head")


# --- Bytes preservados, encoding e zip ----------------------------------------------------------------------


def test_ingestao_bronze__integridade_do_arquivo_gravado__via_coleta_bytes_arbitrarios(config: Config) -> None:
    """BOM, acentos e CRLF no JSON do SIDRA chegam ao disco sem nenhuma alteração."""
    raw = (FIXTURES / "sidra_bom_acentos_crlf.json").read_bytes()
    assert raw.startswith(b"\xef\xbb\xbf") and b"\r\n" in raw
    task = _task(config, "censo2022_agua.json")
    server, _ = serve_plan(config)
    server.route(task.url, FakeResponse(200, raw))

    report = _collect(config, server, tasks=[task])

    on_disk = _path(config, task).read_bytes()
    entry = load_manifest(config.paths.bronze / MANIFEST_FILENAME)[task.key]
    assert on_disk == raw
    assert entry.sha256 == sha256_bytes(raw) == sha256_file(_path(config, task))
    assert entry.size_bytes == len(raw) == report.results[0].size_bytes


def test_json_do_sidra_com_bom_e_acentos_e_aceito_e_previa_le_os_rotulos(config: Config) -> None:
    raw = (FIXTURES / "sidra_bom_acentos_crlf.json").read_bytes()
    check_sidra_json(raw)
    task = _task(config, "censo2022_agua.json")
    server, _ = serve_plan(config)
    server.route(task.url, FakeResponse(200, raw))
    _collect(config, server, tasks=[task])
    entry = load_manifest(config.paths.bronze / MANIFEST_FILENAME)[task.key]

    preview = preview_file(config.paths.bronze, entry)

    assert (preview.rows, preview.columns) == (4, 6)
    assert "Município" in preview.head.columns
    assert list(preview.head["Valor"]) == ["1234", "-", "..", "X"]  # símbolos do SIDRA intocados (são da Silver)
    assert preview.head["Município"].iloc[0] == "Abaetetuba - PA"
    assert _path(config, task).read_bytes() == raw  # a prévia não alterou o arquivo


def test_json_em_latin1_e_rejeitado_com_fonte_e_arquivo() -> None:
    task = DownloadTask("censo2022_agua", "censo2022_agua.json", "https://fontes.invalid/a", "sidra_json")
    latin1 = '[{"D1N": "Município", "V": "Valor"}, {"D1N": "Belém - PA", "V": "1"}]'.encode("latin-1")

    with pytest.raises(StructureError, match=r"fonte 'censo2022_agua', arquivo 'censo2022_agua\.json'.*JSON"):
        validate(task, latin1)


@pytest.mark.parametrize(
    "content",
    [
        b'{"V": "Valor"}',  # objeto em vez de lista
        b'[{"V": "Valor"}, ]',  # JSON malformado
        b"null",
        b'[null, {"V": "1"}]',
        b"\xef\xbb\xbf[]",  # BOM + lista vazia
    ],
)
def test_resposta_invalida_do_sidra__variantes(content: bytes) -> None:
    with pytest.raises(StructureError):
        check_sidra_json(content)


class _LegacyZipInfo(zipfile.ZipInfo):
    """ZipInfo que grava o nome em UTF-8 **sem** a marca UTF-8 (0x800), como zips gerados no Windows."""

    def _encodeFilenameFlags(self):  # type: ignore[no-untyped-def]  # noqa: N802 (nome da API do zipfile)
        return self.filename.encode("utf-8"), self.flag_bits & ~0x800


def _legacy_zip(name: str) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(_LegacyZipInfo(name), b"planilha")
    return buffer.getvalue()


@pytest.mark.parametrize("form", ["NFC", "NFD"])
def test_zip_sem_marca_utf8_com_nome_utf8_e_aceito(form: str) -> None:
    name = unicodedata.normalize(form, SINISA_MEMBER)
    content = _legacy_zip(name)
    with zipfile.ZipFile(io.BytesIO(content)) as archive:
        assert archive.infolist()[0].flag_bits & 0x800 == 0  # pré-condição: sem a marca
        assert archive.namelist()[0] != name  # o zipfile leu como CP437 (mojibake)

    check_zip(content, SINISA_MEMBER)


def test_zip_com_membro_em_nfd_via_coleta_e_gravado_sem_alteracao(config: Config) -> None:
    sinisa = next(t for t in plan_downloads(config) if t.format == "zip")
    content = zip_bytes([unicodedata.normalize("NFD", SINISA_MEMBER), "outro.txt"])
    server, _ = serve_plan(config)
    server.route(sinisa.url, FakeResponse(200, content))

    report = _collect(config, server, tasks=[sinisa])

    assert report.results[0].outcome is Outcome.DOWNLOADED
    assert _path(config, sinisa).read_bytes() == content
    with zipfile.ZipFile(_path(config, sinisa)) as archive:
        assert unicodedata.normalize("NFD", SINISA_MEMBER) in archive.namelist()  # nome bruto preservado


def test_zip_com_membro_parecido_mas_diferente_e_rejeitado() -> None:
    """Só a normalização Unicode é tolerada: outro nome (sem acento, outro diretório) é rejeitado."""
    for wrong in (SINISA_MEMBER.replace("Água", "Agua"), SINISA_MEMBER.split("/", 1)[1],
                  SINISA_MEMBER.replace(".xlsx", ".xls")):
        with pytest.raises(StructureError, match="membro esperado"):
            check_zip(zip_bytes([wrong]), SINISA_MEMBER)


def test_zip_truncado_e_rejeitado() -> None:
    content = zip_bytes([SINISA_MEMBER])
    with pytest.raises(StructureError):
        check_zip(content[: len(content) // 2], SINISA_MEMBER)


# --- Gravação atômica e .part ------------------------------------------------------------------------------


def test_ingestao_bronze__gravacao_atomica__transferencia_interrompida_via_coleta(config: Config) -> None:
    """A transferência é cortada no meio em todas as tentativas: nada no caminho final, nenhum `.part`."""
    server, _ = serve_plan(config)
    task = _task(config, "rc_obitos_2022.json")
    server.route(task.url, requests.exceptions.ChunkedEncodingError("Connection broken: IncompleteRead"))

    report = _collect(config, server)

    assert report.count(Outcome.FAILED) == 1
    assert not _path(config, task).exists()
    assert not list(config.paths.bronze.rglob("*.part"))


def test_ingestao_bronze__gravacao_atomica__erro_de_disco_via_coleta(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Erro de disco ao gravar um arquivo: ele falha isolado, sem arquivo parcial; os outros são gravados."""
    task = _task(config, "rc_nascidos_2021.json")
    original = collect_module.atomic_write_bytes

    def failing_write(path: Path, data: bytes) -> str:
        if path.name == task.filename:
            raise OSError(28, "No space left on device")
        return original(path, data)

    monkeypatch.setattr(collect_module, "atomic_write_bytes", failing_write)
    server, _ = serve_plan(config)

    report = _collect(config, server, workers=4)

    assert [r.task for r in report.failures] == [task]
    assert "erro ao gravar" in (report.failures[0].error or "")
    assert not _path(config, task).exists()
    assert len(_manifest_raw(config)) == 10


@pytest.mark.parametrize("desfecho", ["baixado", "pulado", "falhou"])
def test_ingestao_bronze__residuo_de_execucao_interrompida(
    config: Config, desfecho: str, caplog: pytest.LogCaptureFixture
) -> None:
    """Cenário "Resíduo de execução interrompida": um `.part` deixado por uma execução anterior interrompida (ex.:
    processo morto) não sobra no diretório, qualquer que seja o desfecho do arquivo nesta execução, e o log
    registra a remoção do resíduo."""
    server, contents = serve_plan(config)
    task = _task(config, "rc_obitos_2021.json")
    if desfecho == "pulado":
        _collect(config, server)
    if desfecho == "falhou":
        server.route(task.url, FakeResponse(404))
    stale = _path(config, task).with_name(task.filename + ".part")
    stale.parent.mkdir(parents=True, exist_ok=True)
    stale.write_bytes(b'[{"V": "Valor"}, {"V": "pela met')

    with caplog.at_level(logging.WARNING, logger="src.bronze.collect"):
        report = _collect(config, server)

    result = next(r for r in report.results if r.task == task)
    assert result.outcome.value == desfecho
    assert not list(config.paths.bronze.rglob("*.part")), "`.part` residual permaneceu na Bronze"
    if desfecho != "falhou":
        assert _path(config, task).read_bytes() == contents[task.url]
    removals = [r.getMessage() for r in caplog.records if "residual" in r.getMessage()]
    assert len(removals) == 1 and "rc_obitos/rc_obitos_2021.json.part" in removals[0]


def test_part_residual_varios_niveis_log_e_so_arquivos(config: Config, caplog: pytest.LogCaptureFixture) -> None:
    """A limpeza remove `.part` em qualquer profundidade (inclusive de fonte que saiu do config), com um WARNING
    por arquivo (caminho relativo, sem o absoluto da máquina); não toca diretórios chamados `*.part`, nem arquivos
    que só contêm "part" no nome, nem arquivos fora da Bronze."""
    server, _ = serve_plan(config)
    _collect(config, server)
    bronze = config.paths.bronze
    stale = [bronze / "rc_obitos" / "rc_obitos_2022.json.part", bronze / "fonte_antiga" / "x" / "y.zip.part",
             bronze / "solto.part"]
    for path in stale:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"parcial")
    keep_dir = bronze / "diretorio.part"
    keep_dir.mkdir()
    keep_files = [bronze / "rc_obitos" / "part.json", bronze / "rc_obitos" / "x.partial", keep_dir / "dentro.txt"]
    for path in keep_files:
        path.write_bytes(b"manter")
    outside = config.paths.data / "fora.part"
    outside.write_bytes(b"fora da bronze")

    with caplog.at_level(logging.WARNING, logger="src.bronze.collect"):
        report = _collect(config, server)

    assert report.count(Outcome.SKIPPED) == 11
    assert not any(p.exists() for p in stale)
    assert all(p.read_bytes() == b"manter" for p in keep_files) and keep_dir.is_dir()
    assert outside.read_bytes() == b"fora da bronze"
    warnings = [r.getMessage() for r in caplog.records if "residual" in r.getMessage()]
    assert len(warnings) == 3
    assert any("fonte_antiga/x/y.zip.part" in w for w in warnings)
    assert not any(str(bronze) in w for w in warnings)


def test_part_residual_que_nao_pode_ser_removido_nao_derruba_a_coleta(
    config: Config, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    """Se apagar um `.part` falha (permissão, disco somente leitura), a coleta avisa e segue com os demais."""
    server, contents = serve_plan(config)
    bronze = config.paths.bronze
    bloqueado = bronze / "rc_obitos" / "rc_obitos_2021.json.part"
    removivel = bronze / "rc_obitos" / "rc_obitos_2023.json.part"
    for path in (bloqueado, removivel):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"parcial")
    real_unlink = Path.unlink

    def unlink(self: Path, *args: Any, **kwargs: Any) -> None:
        if self == bloqueado:
            raise PermissionError(13, "Permission denied", str(self))
        real_unlink(self, *args, **kwargs)

    monkeypatch.setattr(Path, "unlink", unlink)
    with caplog.at_level(logging.WARNING, logger="src.bronze.collect"):
        removed = collect_module.remove_stale_parts(bronze)

    assert removed == [removivel] and bloqueado.exists() and not removivel.exists()
    assert any("Não foi possível remover" in r.getMessage() and "rc_obitos_2021.json.part" in r.getMessage()
               for r in caplog.records)
    monkeypatch.setattr(Path, "unlink", real_unlink)
    report = _collect(config, server)
    assert report.count(Outcome.DOWNLOADED) == 11 and not report.failures
    assert _path(config, _task(config, "rc_obitos_2021.json")).read_bytes() == contents[
        _task(config, "rc_obitos_2021.json").url]


def test_part_residual_sem_diretorio_da_bronze_nao_falha(tmp_path: Path) -> None:
    assert collect_module.remove_stale_parts(tmp_path / "nao_existe") == []


def test_erro_de_leitura_ao_conferir_sha256_rebaixa_o_arquivo(config: Config, monkeypatch: pytest.MonkeyPatch,
                                                              caplog: pytest.LogCaptureFixture) -> None:
    """Variante de `test_arquivo_ilegivel_em_disco_e_rebaixado` que roda também como root: o cálculo do sha256
    levanta `OSError` só para um arquivo; ele conta como não íntegro (aviso no log) e é baixado de novo."""
    server, contents = serve_plan(config)
    _collect(config, server)
    task = _task(config, "censo2022_esgoto.json")
    real_sha = collect_module.sha256_file

    def flaky(path: Path) -> str:
        if Path(path) == _path(config, task):
            raise OSError(5, "Input/output error")
        return real_sha(path)

    monkeypatch.setattr(collect_module, "sha256_file", flaky)
    with caplog.at_level(logging.WARNING, logger="src.bronze.collect"):
        report = _collect(config, server)

    assert next(r for r in report.results if r.task == task).outcome is Outcome.DOWNLOADED
    assert report.count(Outcome.SKIPPED) == 10
    assert _path(config, task).read_bytes() == contents[task.url]
    assert any("Não foi possível ler" in r.getMessage() for r in caplog.records)


# --- Manifesto consistente ---------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "conteudo",
    [
        b"",
        b"{nao e json",
        b'{"source_id": "x"}',  # objeto em vez de lista
        b"\xff\xfe\x00l\x00i\x00x\x00o",  # UTF-16 / binário
        '[{"source_id": "çã"}]'.encode("latin-1"),  # Latin-1
        b"null",
    ],
)
def test_manifesto_corrompido_ou_ilegivel_rebaixa_tudo_e_regrava(config: Config, conteudo: bytes) -> None:
    server, contents = serve_plan(config)
    _collect(config, server)
    (config.paths.bronze / MANIFEST_FILENAME).write_bytes(conteudo)
    calls_before = len(server.calls)

    report = _collect(config, server)

    assert report.count(Outcome.DOWNLOADED) == 11 and len(server.calls) == calls_before + 11
    raw = _manifest_raw(config)
    assert len(raw) == 11 and len({(e["source_id"], e["filename"]) for e in raw}) == 11
    for entry in raw:
        assert entry["sha256"] == sha256_file(config.paths.bronze / entry["path"])
    assert len(_files(config.paths.bronze)) == 11  # nenhum arquivo duplicado


def test_manifesto_com_entradas_malformadas(config: Config) -> None:
    """Entradas malformadas (campo ausente, tipo errado, booleano, item que não é objeto) são ignoradas e o arquivo
    é rebaixado. (Chave repetida tem teste próprio: `test_manifesto_com_chave_repetida_rebaixa_o_arquivo`.)"""
    server, _ = serve_plan(config)
    _collect(config, server)
    raw = _manifest_raw(config)
    by_name = {e["filename"]: e for e in raw}
    broken = [
        {k: v for k, v in by_name["censo2022_agua.json"].items() if k != "sha256"},
        {**by_name["censo2022_esgoto.json"], "size_bytes": str(by_name["censo2022_esgoto.json"]["size_bytes"])},
        {**by_name["ibge_municipios.json"], "size_bytes": True},
        "texto solto",
    ]
    intact = [e for e in raw if e["filename"] not in {"censo2022_agua.json", "censo2022_esgoto.json",
                                                         "ibge_municipios.json"}]
    (config.paths.bronze / MANIFEST_FILENAME).write_text(json.dumps(intact + broken), encoding="utf-8")
    calls_before = len(server.calls)

    report = _collect(config, server)

    assert report.count(Outcome.DOWNLOADED) == 3 and report.count(Outcome.SKIPPED) == 8
    assert len(server.calls) == calls_before + 3
    new_raw = _manifest_raw(config)
    keys = [(e["source_id"], e["filename"]) for e in new_raw]
    assert len(keys) == len(set(keys)) == 11
    assert all(isinstance(e["size_bytes"], int) and not isinstance(e["size_bytes"], bool) for e in new_raw)


def test_ingestao_bronze__arquivo_sem_entrada_no_manifesto__manifesto_apagado(config: Config) -> None:
    server, _ = serve_plan(config)
    _collect(config, server)
    (config.paths.bronze / MANIFEST_FILENAME).unlink()

    report = _collect(config, server)

    assert report.count(Outcome.DOWNLOADED) == 11
    assert len(_manifest_raw(config)) == 11 and len(_files(config.paths.bronze)) == 11


def test_entrada_sem_arquivo_em_disco_e_removida_ou_rebaixada(config: Config) -> None:
    """Entrada no manifesto cujo arquivo sumiu: o arquivo é rebaixado; se falhar, a entrada órfã sai do manifesto."""
    server, contents = serve_plan(config)
    _collect(config, server)
    ok = _task(config, "rc_nascidos_2021.json")
    gone = _task(config, "rc_nascidos_2022.json")
    _path(config, ok).unlink()
    _path(config, gone).unlink()
    server.route(gone.url, FakeResponse(500))

    report = _collect(config, server)

    assert _path(config, ok).read_bytes() == contents[ok.url]
    assert [r.task for r in report.failures] == [gone]
    names = [e["filename"] for e in _manifest_raw(config)]
    assert "rc_nascidos_2021.json" in names and "rc_nascidos_2022.json" not in names
    assert len(names) == 10


def test_ingestao_bronze__recoleta_falha_com_versao_anterior_valida__varios_motivos(
    config: Config, monkeypatch: pytest.MonkeyPatch
) -> None:
    """--refresh: um arquivo recebe HTML 200, outro conexão recusada e outro erro de disco ao gravar; os três
    ficam byte a byte como estavam, com a entrada antiga intacta (inclusive a data de coleta)."""
    server, contents = serve_plan(config)
    _collect(config, server)
    html = _task(config, "censo2022_agua.json")
    refused = _task(config, "ibge_municipios.json")
    disk = _task(config, "rc_obitos_2023.json")
    old_raw = {e["filename"]: e for e in _manifest_raw(config)}
    old_stat = {t.filename: _path(config, t).stat().st_mtime_ns for t in (html, refused, disk)}
    server2, new_contents = serve_plan(config, marker="-v2")
    server2.route(html.url, FakeResponse(200, b"<html>manutencao</html>"))
    server2.route(refused.url, CONNECTION_ERROR)
    original = collect_module.atomic_write_bytes

    def failing_write(path: Path, data: bytes) -> str:
        if path.name == disk.filename:
            raise OSError(28, "No space left on device")
        return original(path, data)

    monkeypatch.setattr(collect_module, "atomic_write_bytes", failing_write)

    report = _collect(config, server2, refresh=True, workers=6)

    assert sorted(r.task.filename for r in report.failures) == sorted([html.filename, refused.filename, disk.filename])
    new_raw = {e["filename"]: e for e in _manifest_raw(config)}
    assert len(new_raw) == 11
    for task in (html, refused, disk):
        assert _path(config, task).read_bytes() == contents[task.url]
        assert _path(config, task).stat().st_mtime_ns == old_stat[task.filename]
        assert new_raw[task.filename] == old_raw[task.filename]
    for name, entry in new_raw.items():
        if name not in {html.filename, refused.filename, disk.filename}:
            assert entry["sha256"] != old_raw[name]["sha256"]  # os demais foram recoletados (conteúdo v2)
    assert not list(config.paths.bronze.rglob("*.part"))
    with pytest.raises(BronzeCollectionError) as info:
        raise_for_failures(report)
    for task in (html, refused, disk):
        assert task.relative_path in str(info.value)


def test_recoleta_falha_sem_versao_anterior_valida_nao_mantem_entrada(config: Config) -> None:
    """Se o arquivo anterior foi corrompido em disco e a recoleta falha, a entrada antiga (sha256 que não confere)
    não é mantida: o manifesto só lista arquivos íntegros."""
    server, _ = serve_plan(config)
    _collect(config, server)
    task = _task(config, "censo2022_esgoto.json")
    _path(config, task).write_bytes(b"corrompido")
    server.route(task.url, FakeResponse(503))

    report = _collect(config, server)

    assert [r.task for r in report.failures] == [task]
    assert task.filename not in {e["filename"] for e in _manifest_raw(config)}
    for entry in _manifest_raw(config):
        assert entry["sha256"] == sha256_file(config.paths.bronze / entry["path"])


# --- Idempotência, log e refresh ----------------------------------------------------------------------------


def test_ingestao_bronze__segunda_execucao__manifesto_byte_a_byte_e_sem_duplicar(config: Config) -> None:
    server, _ = serve_plan(config)
    _collect(config, server, workers=6)
    manifest_before = (config.paths.bronze / MANIFEST_FILENAME).read_bytes()
    files_before = _files(config.paths.bronze)

    for _ in range(2):
        report = _collect(config, server, workers=6)
        assert report.count(Outcome.SKIPPED) == 11 and report.count(Outcome.DOWNLOADED) == 0

    assert len(server.calls) == 11
    assert (config.paths.bronze / MANIFEST_FILENAME).read_bytes() == manifest_before
    assert _files(config.paths.bronze) == files_before
    assert sorted(p.name for p in config.paths.bronze.iterdir()) == sorted(
        {t.source_id for t in plan_downloads(config)} | {MANIFEST_FILENAME}
    )


def test_ingestao_bronze__arquivo_corrompido_localmente__truncado_para_zero_bytes(config: Config) -> None:
    server, contents = serve_plan(config)
    _collect(config, server)
    task = next(t for t in plan_downloads(config) if t.format == "zip")
    _path(config, task).write_bytes(b"")

    report = _collect(config, server)

    assert next(r for r in report.results if r.task == task).outcome is Outcome.DOWNLOADED
    assert _path(config, task).read_bytes() == contents[task.url]


def test_ingestao_bronze__recoleta_forcada__bytes_novos_substituem(config: Config) -> None:
    server, _ = serve_plan(config)
    _collect(config, server)
    server2, new_contents = serve_plan(config, marker="-novo")

    report = _collect(config, server2, refresh=True)

    assert report.count(Outcome.DOWNLOADED) == 11 and len(server2.calls) == 11
    for task in plan_downloads(config):
        assert _path(config, task).read_bytes() == new_contents[task.url]
    for entry in _manifest_raw(config):
        assert entry["sha256"] == sha256_bytes(new_contents[entry["url"]])


def test_ingestao_bronze__log_de_uma_coleta_com_um_arquivo_pulado__bytes_reais(
    config: Config, caplog: pytest.LogCaptureFixture
) -> None:
    """Cada linha por arquivo traz os bytes reais do arquivo; o resumo conta 9/1/0 e só aparece uma vez."""
    server, contents = serve_plan(config)
    skipped = _task(config, "ibge_municipios.json")
    _collect(config, server, tasks=[skipped])

    with caplog.at_level(logging.INFO, logger="src.bronze.collect"):
        _collect(config, server, workers=6)

    lines = [r.getMessage() for r in caplog.records if r.name == "src.bronze.collect"]
    for task in plan_downloads(config):
        line = next(m for m in lines if f"] {task.relative_path} — " in m)
        assert f" — {len(contents[task.url])} bytes em " in line
        expected = "pulado" if task == skipped else "baixado"
        assert line.startswith(f"[{expected}] ")
    summaries = [m for m in lines if m.startswith("Resumo da coleta Bronze")]
    assert len(summaries) == 1 and "10 baixados, 1 pulados, 0 falhos" in summaries[0]


def test_log_com_falha_conta_falhos_no_resumo(config: Config, caplog: pytest.LogCaptureFixture) -> None:
    server, _ = serve_plan(config)
    server.route(_task(config, "rc_obitos_2021.json").url, FakeResponse(404))
    server.route(_task(config, "rc_obitos_2022.json").url, FakeResponse(404))

    with caplog.at_level(logging.INFO, logger="src.bronze.collect"):
        _collect(config, server)

    errors = [r for r in caplog.records if r.name == "src.bronze.collect" and r.levelno == logging.ERROR]
    assert len(errors) == 2 and all(r.getMessage().startswith("[falhou] rc_obitos/") for r in errors)
    assert any("9 baixados, 0 pulados, 2 falhos" in r.getMessage() for r in caplog.records)


# --- Benchmark ---------------------------------------------------------------------------------------------


def test_benchmark_com_config_real_nao_toca_a_bronze_do_pipeline(monkeypatch: pytest.MonkeyPatch) -> None:
    """Benchmark com o `config.yaml` do repositório e servidor simulado: `data/bronze/` (se existir) fica
    intocado — nenhum arquivo criado, alterado (mtime/sha256) ou removido — e nenhum diretório temporário sobra."""
    config = load_config(PROJECT_ROOT / "config.yaml")
    bronze = config.paths.bronze

    def snapshot() -> dict[str, tuple[int, int]]:
        if not bronze.exists():
            return {}
        return {p.relative_to(bronze).as_posix(): (p.stat().st_mtime_ns, p.stat().st_size)
                for p in sorted(bronze.rglob("*"))}

    before = snapshot()
    used_dirs: list[Path] = []
    original = benchmark.collect

    def spy(tasks, bronze_dir, *args, **kwargs):  # type: ignore[no-untyped-def]
        used_dirs.append(Path(bronze_dir))
        return original(tasks, bronze_dir, *args, **kwargs)

    monkeypatch.setattr(benchmark, "collect", spy)
    server, _ = serve_plan(config)

    result = benchmark.run_benchmark(config, parallel_workers=4, session_factory=server.session_factory,
                                     sleep=lambda s: None)

    assert snapshot() == before
    assert len(used_dirs) == 2 * config.benchmark.repetitions
    assert len(set(used_dirs)) == len(used_dirs)  # diretório novo a cada execução
    for directory in used_dirs:
        assert not directory.is_relative_to(bronze) and not directory.exists()
    assert result["files_count"] == 11 and result["parallel"]["workers"] == 4
    assert len(server.calls) == 2 * config.benchmark.repetitions * 11


def test_benchmark_fora_da_suite_padrao__nenhum_teste_unitario_acessa_a_rede(_bloqueia_rede: list[str]) -> None:
    """`make test` roda `pytest -m "not integration"`; a fixture autouse `_bloqueia_rede` (conftest) falha qualquer
    teste unitário que tente abrir conexão fora do loopback. Aqui se confere que a guarda está ativa, inclusive
    para o benchmark chamado com a sessão HTTP padrão (rede real)."""
    with pytest.raises(OSError, match="rede bloqueada"):
        requests.get("https://servicodados.ibge.gov.br/api/v1/localidades/estados/15/municipios", timeout=1)
    assert _bloqueia_rede and "servicodados.ibge.gov.br" in _bloqueia_rede[0]

    config = load_config(PROJECT_ROOT / "config.yaml")
    with pytest.raises(BronzeCollectionError):  # todas as tarefas falham: a rede está bloqueada
        benchmark.run_benchmark(config, sleep=lambda s: None)  # guarda-de-rede: sessão real, rede bloqueada
    assert any("apisidra.ibge.gov.br" in attempt for attempt in _bloqueia_rede)
    _bloqueia_rede.clear()  # tentativas provocadas de propósito por este teste


@pytest.mark.parametrize("via", ["variavel_de_ambiente", "proxies_explicito"])
def test_guarda_de_rede_resiste_a_proxy_em_loopback(
    _bloqueia_rede: list[str], monkeypatch: pytest.MonkeyPatch, via: str
) -> None:
    """Com um proxy HTTP(S) escutando em `127.0.0.1` (como nos ambientes em nuvem, em que `HTTPS_PROXY` aponta para
    um host local), a conexão com o proxy passaria pela guarda de socket e o proxy acessaria a rede. A guarda
    remove as variáveis de proxy e recusa a URL externa no `HTTPAdapter`, antes de qualquer conexão: o proxy não
    recebe nenhuma conexão, qualquer que seja a configuração da máquina."""
    import os
    import socket

    from tests.conftest import PROXY_ENV_VARS

    assert [name for name in PROXY_ENV_VARS if name in os.environ] == []  # camada 1: ambiente limpo
    fake_proxy = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    fake_proxy.bind(("127.0.0.1", 0))
    fake_proxy.listen(8)
    fake_proxy.settimeout(0.3)
    proxy_url = f"http://127.0.0.1:{fake_proxy.getsockname()[1]}"
    kwargs: dict[str, Any] = {}
    if via == "variavel_de_ambiente":  # o teste reintroduz o proxy depois da limpeza feita pela fixture
        for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy"):
            monkeypatch.setenv(name, proxy_url)
    else:
        kwargs["proxies"] = {"https": proxy_url, "http": proxy_url}

    try:
        with pytest.raises(requests.ConnectionError, match="rede bloqueada"):
            requests.get("https://apisidra.ibge.gov.br/values/t/6803", timeout=1, **kwargs)
        with pytest.raises(OSError, match="rede bloqueada"):  # camada 3: cliente sem `requests`
            socket.create_connection(("servicodados.ibge.gov.br", 443), timeout=1)
        with pytest.raises(TimeoutError):
            fake_proxy.accept()  # nenhuma conexão chegou ao proxy
    finally:
        fake_proxy.close()
    assert len(_bloqueia_rede) == 2
    assert "apisidra.ibge.gov.br" in _bloqueia_rede[0] and "servicodados.ibge.gov.br" in _bloqueia_rede[1]
    _bloqueia_rede.clear()  # tentativas provocadas de propósito por este teste


def test_guarda_de_rede_deixa_passar_loopback(_bloqueia_rede: list[str]) -> None:
    """A guarda não bloqueia o loopback: um servidor HTTP local responde a `requests` normalmente (sem isso, a
    guarda poderia "passar" o teste anterior simplesmente bloqueando tudo)."""
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:  # noqa: N802
            body = b"[]"
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *args: object) -> None:
            return

    server = HTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.handle_request, daemon=True)
    thread.start()
    try:
        response = requests.get(f"http://127.0.0.1:{server.server_address[1]}/x", timeout=5)
    finally:
        thread.join(timeout=5)
        server.server_close()

    assert response.status_code == 200 and response.content == b"[]"
    assert _bloqueia_rede == []


def test_makefile_test_exclui_integration_e_benchmark() -> None:
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")
    recipe = makefile.split("\ntest:\n", 1)[1].split("\n\n", 1)[0]

    assert '-m "not integration"' in recipe and "benchmark" not in recipe


# --- ramos de erro restantes (cobertura de comportamento, não de linha) --------------------------------------


def test_zip_sem_marca_utf8_com_nome_cp437_legitimo_e_mantido() -> None:
    """Nome sem a marca UTF-8 cujos bytes não são UTF-8 (CP437 de verdade): fica a leitura CP437, sem erro."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        # 'ó' em CP437 é o byte 0xA2, que sozinho não é UTF-8 válido
        class _Cp437(zipfile.ZipInfo):
            def _encodeFilenameFlags(self):  # type: ignore[no-untyped-def]  # noqa: N802
                return self.filename.encode("cp437"), self.flag_bits & ~0x800

        archive.writestr(_Cp437("relatório.txt"), b"x")
    check_zip(buffer.getvalue(), "relatório.txt")
    with pytest.raises(StructureError, match="membro esperado"):
        check_zip(buffer.getvalue(), SINISA_MEMBER)


def test_formato_sem_checagem_e_rejeitado_com_fonte_e_arquivo() -> None:
    for task in (DownloadTask("x", "x.csv", "https://fontes.invalid/x", "csv"),
                 DownloadTask("z", "z.zip", "https://fontes.invalid/z", "zip", expected_member=None)):
        with pytest.raises(StructureError, match=rf"fonte '{task.source_id}', arquivo '{re.escape(task.filename)}'"):
            validate(task, b"[1, 2]")


def test_arquivo_ilegivel_em_disco_e_rebaixado(config: Config) -> None:
    """Sem permissão de leitura, o sha256 não pode ser conferido: o arquivo conta como não íntegro e é rebaixado."""
    import os

    if os.geteuid() == 0:
        pytest.skip("root lê arquivos sem permissão; o cenário não se reproduz")
    server, contents = serve_plan(config)
    _collect(config, server)
    task = _task(config, "rc_obitos_2022.json")
    _path(config, task).chmod(0)

    try:
        report = _collect(config, server)
    finally:
        _path(config, task).chmod(0o644)

    assert next(r for r in report.results if r.task == task).outcome is Outcome.DOWNLOADED
    assert _path(config, task).read_bytes() == contents[task.url]


@pytest.mark.parametrize("caso", ["config_inexistente", "config_invalida", "workers_0", "workers_negativo"])
def test_benchmark_main_rejeita_config_invalida_e_workers_invalidos(
    tmp_path: Path, config_file: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, caso: str
) -> None:
    """Erros de uso do benchmark terminam com código 1 **antes** de medir: `run_benchmark` não é chamado, o erro
    é logado com o motivo e nenhum resultado é gravado (não depende da guarda de rede para falhar)."""
    calls: list[Any] = []
    monkeypatch.setattr(benchmark, "run_benchmark", lambda *a, **k: calls.append((a, k)))
    invalid = tmp_path / "invalido.yaml"
    invalid.write_text("paths: [isto, nao, e, um, mapa]\n", encoding="utf-8")
    argv, motivo = {
        "config_inexistente": (["--config", str(tmp_path / "nao_existe.yaml")], "Configuração inválida"),
        "config_invalida": (["--config", str(invalid)], "Configuração inválida"),
        "workers_0": (["--config", str(config_file), "--workers", "0"], "--workers deve ser >= 1"),
        "workers_negativo": (["--config", str(config_file), "--workers", "-2"], "--workers deve ser >= 1"),
    }[caso]

    with caplog.at_level(logging.INFO):
        code = benchmark.main(argv)  # guarda-de-rede: run_benchmark substituído, termina antes de medir

    assert code == 1 and calls == []
    errors = [r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR]
    assert any(motivo in message for message in errors), errors
    assert benchmark.load_result(load_config(config_file)) is None


def test_notebook_ilegivel_e_nomeado(tmp_path: Path) -> None:
    from src.utils import notebooks

    broken = tmp_path / "quebrado.ipynb"
    broken.write_text("{nao é notebook", encoding="utf-8")

    with pytest.raises(notebooks.NotebookExecutionError, match="quebrado.ipynb") as info:
        notebooks.execute_notebook(broken, timeout=10, cwd=tmp_path)

    assert info.value.notebook == broken
    assert broken.read_text(encoding="utf-8") == "{nao é notebook"  # não regravado


@pytest.mark.parametrize("caso", ["inexistente", "invalida"])
def test_notebooks_main_com_config_invalida_retorna_1(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture, caso: str
) -> None:
    """Config inexistente ou inválida: código 1, erro logado e nenhum notebook executado."""
    from src.utils import notebooks

    executed: list[Any] = []
    monkeypatch.setattr(notebooks, "execute_all", lambda *a, **k: executed.append(a))
    path = tmp_path / f"{caso}.yaml"
    if caso == "invalida":
        path.write_text("notebooks: 3\n", encoding="utf-8")

    with caplog.at_level(logging.INFO):
        code = notebooks.main(["--config", str(path)])

    assert code == notebooks.EXIT_FAILURE and code != notebooks.EXIT_OK and executed == []
    assert any("Configuração inválida" in r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR)


# --- follow-up do reviewer: mutantes sobreviventes ----------------------------------------------------------


def _write_manifest_raw(config: Config, raw: list[Any]) -> None:
    (config.paths.bronze / MANIFEST_FILENAME).write_text(json.dumps(raw, ensure_ascii=False), encoding="utf-8")


def _orphan_entry(config: Config, content: bytes, *, sha256: str | None = None) -> dict[str, Any]:
    """Grava `fonte_antiga/antigo.json` (fonte que saiu do config) e devolve a entrada de manifesto dele."""
    path = config.paths.bronze / "fonte_antiga" / "antigo.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(content)
    return {
        "source_id": "fonte_antiga", "filename": "antigo.json", "path": "fonte_antiga/antigo.json",
        "url": "https://fontes.invalid/antiga", "collected_at_utc": "2025-01-01T00:00:00Z",
        "sha256": sha256 or sha256_bytes(content), "size_bytes": len(content), "format": "json",
    }


@pytest.mark.parametrize("estado", ["intacto", "apagado", "alterado"])
def test_entrada_fora_do_plano_so_e_mantida_se_o_arquivo_continua_integro(config: Config, estado: str) -> None:
    """(a) Entrada de um arquivo que não está mais no plano (fonte retirada do config). Comportamento atual
    (`_build_manifest`): o arquivo não é baixado nem apagado e a entrada é mantida **só** se o arquivo ainda existe
    com o mesmo sha256 — coerente com "uma entrada por arquivo presente e válido na Bronze". Se o arquivo sumiu ou
    mudou, a entrada sai do manifesto (sem entrada que aponte para bytes que não são os registrados)."""
    server, _ = serve_plan(config)
    _collect(config, server)
    content = b'[{"id": 1}]'
    orphan = _orphan_entry(config, content)
    _write_manifest_raw(config, [*_manifest_raw(config), orphan])
    orphan_path = config.paths.bronze / orphan["path"]
    if estado == "apagado":
        orphan_path.unlink()
    elif estado == "alterado":
        orphan_path.write_bytes(b'[{"id": 2}]')
    calls_before = len(server.calls)

    report = _collect(config, server)

    assert len(server.calls) == calls_before and report.count(Outcome.SKIPPED) == 11  # fora do plano: nada baixado
    raw = _manifest_raw(config)
    kept = [e for e in raw if e["source_id"] == "fonte_antiga"]
    if estado == "intacto":
        assert kept == [orphan] and len(raw) == 12
        assert [(e["source_id"], e["filename"]) for e in raw] == sorted((e["source_id"], e["filename"]) for e in raw)
    else:
        assert kept == [] and len(raw) == 11
    if estado == "alterado":
        assert orphan_path.read_bytes() == b'[{"id": 2}]'  # a Bronze não apaga nem reescreve arquivos fora do plano


def test_entrada_fora_do_plano_com_sha256_que_nao_confere_desde_o_inicio_e_descartada(config: Config) -> None:
    server, _ = serve_plan(config)
    _collect(config, server)
    orphan = _orphan_entry(config, b'[{"id": 1}]', sha256="0" * 64)
    _write_manifest_raw(config, [*_manifest_raw(config), orphan])

    _collect(config, server)

    assert "fonte_antiga" not in {e["source_id"] for e in _manifest_raw(config)}


@pytest.mark.parametrize("campo, valor", [("format", "json"), ("url", "https://fontes.invalid/outra")])
def test_skip_exige_mesmo_formato_e_mesma_url_do_manifesto(config: Config, campo: str, valor: str) -> None:
    """(b) Arquivo em disco com sha256 que confere, mas cuja entrada registra outro formato (ou outra URL) que a
    tarefa atual: não é pulado; é baixado de novo e a entrada passa a ter o formato/URL do config."""
    server, contents = serve_plan(config)
    _collect(config, server)
    task = _task(config, "censo2022_agua.json")
    assert task.format == "sidra_json" and getattr(task, campo) != valor
    raw = _manifest_raw(config)
    for entry in raw:
        if entry["filename"] == task.filename:
            entry[campo] = valor
            assert entry["sha256"] == sha256_file(_path(config, task))  # o hash continua conferindo
    _write_manifest_raw(config, raw)
    calls_before = server.calls_to(task.url)

    report = _collect(config, server)

    assert server.calls_to(task.url) == calls_before + 1
    assert next(r for r in report.results if r.task == task).outcome is Outcome.DOWNLOADED
    assert report.count(Outcome.SKIPPED) == 10
    entry = load_manifest(config.paths.bronze / MANIFEST_FILENAME)[task.key]
    assert entry.format == task.format and entry.url == task.url
    assert _path(config, task).read_bytes() == contents[task.url]


@pytest.mark.parametrize("ordem", ["correta_primeiro", "correta_por_ultimo"])
def test_ingestao_bronze__chave_repetida_no_manifesto(config: Config, ordem: str) -> None:
    """Cenário "Chave repetida no manifesto" (mutante (c) da auditoria): duas entradas com a mesma chave (fonte,
    arquivo), uma com o sha256 certo e outra com sha256 errado, nas duas ordens. Nenhuma das duas é usada: o
    arquivo é baixado de novo e o manifesto final tem uma única entrada. Valer a primeira ou valer a última faz
    um dos dois casos pular o arquivo (os dois mutantes morrem)."""
    server, contents = serve_plan(config)
    _collect(config, server)
    task = _task(config, "rc_nascidos_2022.json")
    raw = _manifest_raw(config)
    good = next(e for e in raw if e["filename"] == task.filename)
    bad = {**good, "sha256": "f" * 64, "collected_at_utc": "2000-01-01T00:00:00Z"}
    others = [e for e in raw if e is not good]
    pair = [good, bad] if ordem == "correta_primeiro" else [bad, good]
    _write_manifest_raw(config, others + pair)
    calls_before = server.calls_to(task.url)

    report = _collect(config, server)

    assert server.calls_to(task.url) == calls_before + 1, "chave repetida deveria forçar nova coleta do arquivo"
    assert next(r for r in report.results if r.task == task).outcome is Outcome.DOWNLOADED
    assert report.count(Outcome.SKIPPED) == 10
    entries = [e for e in _manifest_raw(config) if e["filename"] == task.filename]
    assert len(entries) == 1 and entries[0]["sha256"] == sha256_bytes(contents[task.url])
    assert entries[0]["collected_at_utc"] != "2000-01-01T00:00:00Z"


# --- benchmark.main / load_result e notebooks.main sem rede ---------------------------------------------------


def test_benchmark_main_grava_resultado_e_load_result_le(config_file: Path, monkeypatch: pytest.MonkeyPatch,
                                                         caplog: pytest.LogCaptureFixture) -> None:
    """`main` com o servidor simulado injetado: código 0, resultado gravado em `paths.benchmarks`, `load_result`
    devolve exatamente o que foi gravado, e a Bronze do config (pré-coletada) não muda."""
    config = load_config(config_file)
    bronze_before = _files(config.paths.bronze)
    manifest_before = (config.paths.bronze / MANIFEST_FILENAME).read_bytes()
    server, _ = serve_plan(config)
    original = benchmark.run_benchmark
    seen_workers: list[int | None] = []

    def offline(cfg, *, parallel_workers=None, **kwargs):  # type: ignore[no-untyped-def]
        seen_workers.append(parallel_workers)
        return original(cfg, parallel_workers=parallel_workers, session_factory=server.session_factory,
                        sleep=lambda s: None)

    monkeypatch.setattr(benchmark, "run_benchmark", offline)
    assert benchmark.load_result(config) is None

    with caplog.at_level(logging.INFO):
        code = benchmark.main(["--config", str(config_file), "--workers", "3"])  # guarda-de-rede

    assert code == 0 and seen_workers == [3]
    result = benchmark.load_result(config)
    assert result is not None
    assert result == json.loads((config.paths.benchmarks / "bronze_download.json").read_text(encoding="utf-8"))
    assert result["parallel"]["workers"] == 3 and result["files_count"] == 11
    assert any("speedup" in r.getMessage() for r in caplog.records)
    assert _files(config.paths.bronze) == bronze_before
    assert (config.paths.bronze / MANIFEST_FILENAME).read_bytes() == manifest_before


def test_benchmark_main_falha_de_download_retorna_1_sem_gravar(config_file: Path,
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    config = load_config(config_file)
    server, _ = serve_plan(config)
    server.route(plan_downloads(config)[0].url, FakeResponse(404))
    original = benchmark.run_benchmark

    def offline(cfg, *, parallel_workers=None, **kwargs):  # type: ignore[no-untyped-def]
        return original(cfg, parallel_workers=parallel_workers, session_factory=server.session_factory,
                        sleep=lambda s: None)

    monkeypatch.setattr(benchmark, "run_benchmark", offline)

    assert benchmark.main(["--config", str(config_file)]) == 1  # guarda-de-rede
    assert benchmark.load_result(config) is None
    assert not (config.paths.benchmarks / "bronze_download.json").exists()


def test_notebooks_main_com_celula_com_erro_retorna_1_e_nomeia(
    write_config, base_config, tmp_path: Path, caplog: pytest.LogCaptureFixture  # type: ignore[no-untyped-def]
) -> None:
    """Caminho de erro de `notebooks.main` no próprio processo (o teste do coder usa subprocesso): código 1, log
    com o notebook que falhou e os que não foram executados; o notebook com erro não é regravado."""
    import nbformat
    from nbformat.v4 import new_code_cell, new_notebook

    from src.utils import notebooks

    def make(name: str, source: str) -> Path:
        nb = new_notebook(cells=[new_code_cell(source)])
        nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
        path = tmp_path / name
        nbformat.write(nb, path)
        return path

    bad = make("01_falha.ipynb", "raise RuntimeError('erro proposital')")
    after = make("02_depois.ipynb", "1 + 1")
    bad_before = bad.read_bytes()
    base_config["notebooks"]["camadas"] = [bad.name, after.name]
    config_path = write_config(base_config)

    with caplog.at_level(logging.INFO):
        code = notebooks.main(["--config", str(config_path)])

    assert code == notebooks.EXIT_FAILURE
    errors = " ".join(r.getMessage() for r in caplog.records if r.levelno >= logging.ERROR)
    assert "01_falha.ipynb" in errors and "RuntimeError" in errors and "02_depois.ipynb" in errors
    assert bad.read_bytes() == bad_before
    assert all(not cell.get("outputs") for cell in nbformat.read(after, as_version=4).cells)


def test_notebooks_main_sem_notebooks_configurados_retorna_0_com_aviso(
    write_config, base_config, caplog: pytest.LogCaptureFixture  # type: ignore[no-untyped-def]
) -> None:
    from src.utils import notebooks

    base_config["notebooks"]["camadas"] = []
    with caplog.at_level(logging.WARNING):
        assert notebooks.main(["--config", str(write_config(base_config))]) == notebooks.EXIT_OK
    assert any("notebooks.camadas" in r.getMessage() for r in caplog.records)
