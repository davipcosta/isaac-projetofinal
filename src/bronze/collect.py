"""Coleta paralela da Bronze: downloads com `ThreadPoolExecutor`, gravação atômica e manifesto.

Fluxo de `collect`:

1. remove os `.part` residuais de execuções anteriores interrompidas (só a thread principal, antes de qualquer
   download) e lê o manifesto existente;
2. na thread principal, marca como **pulado** cada arquivo íntegro (existe em disco, tem entrada no manifesto
   com a mesma URL e o mesmo formato, e o sha256 em disco confere), a menos que `refresh` seja pedido;
3. baixa os demais em paralelo (`max_workers` threads, uma sessão HTTP por thread); cada thread só grava o
   seu próprio arquivo e **devolve** um resultado; erro de uma tarefa vira resultado `falhou`, sem derrubar
   as outras;
4. reordena os resultados pela ordem do plano e, só na thread principal, monta e grava o manifesto (atômico):
   entrada nova para o que foi baixado, entrada antiga para o que foi pulado, e entrada antiga preservada para
   o que falhou se o arquivo anterior continuar íntegro;
5. registra uma linha de log por arquivo (desfecho, bytes, duração) e um resumo com as contagens.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable, Sequence
from concurrent.futures import Future, ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from enum import StrEnum
from functools import partial
from pathlib import Path

import requests

from src.bronze.checks import validate
from src.bronze.manifest import ManifestEntry, ManifestKey, load_manifest, manifest_path, utc_timestamp, write_manifest
from src.bronze.plan import DownloadTask
from src.config import HttpConfig
from src.utils.files import PART_SUFFIX, atomic_write_bytes, sha256_file
from src.utils.http import DownloadError, HttpSession, RetryPolicy, SessionPool, fetch_with_retry

logger = logging.getLogger(__name__)


class Outcome(StrEnum):
    """Desfecho da coleta de um arquivo."""

    DOWNLOADED = "baixado"
    SKIPPED = "pulado"
    FAILED = "falhou"


@dataclass(frozen=True)
class CollectSettings:
    """Parâmetros de rede e de paralelismo da coleta.

    Attributes:
        max_workers: Número de threads de download.
        timeout: Timeout por requisição, em segundos.
        user_agent: Cabeçalho `User-Agent`.
        policy: Política de retry/backoff.
    """

    max_workers: int
    timeout: float
    user_agent: str
    policy: RetryPolicy

    @classmethod
    def from_http(cls, http: HttpConfig, max_workers: int | None = None) -> CollectSettings:
        """Monta os parâmetros a partir da seção `http` do config (com `max_workers` opcionalmente trocado)."""
        return cls(
            max_workers=max_workers if max_workers is not None else http.max_workers,
            timeout=http.timeout,
            user_agent=http.user_agent,
            policy=RetryPolicy(http.max_retries, http.backoff_base, http.backoff_max),
        )


@dataclass(frozen=True)
class TaskResult:
    """Resultado da coleta de um arquivo.

    Attributes:
        task: Tarefa coletada.
        outcome: Desfecho (baixado, pulado ou falhou).
        size_bytes: Bytes do arquivo em disco (0 se falhou).
        duration_s: Duração da tarefa, em segundos.
        attempts: Tentativas HTTP feitas (0 se pulado).
        entry: Entrada de manifesto do arquivo baixado ou pulado; `None` se falhou.
        error: Motivo da falha, quando houver.
    """

    task: DownloadTask
    outcome: Outcome
    size_bytes: int
    duration_s: float
    attempts: int = 0
    entry: ManifestEntry | None = None
    error: str | None = None


@dataclass(frozen=True)
class CollectionReport:
    """Resultado de uma coleta completa.

    Attributes:
        results: Um resultado por tarefa, na ordem do plano.
        manifest: Entradas gravadas no manifesto, na ordem gravada.
        elapsed_s: Tempo total da coleta, em segundos.
    """

    results: tuple[TaskResult, ...]
    manifest: tuple[ManifestEntry, ...]
    elapsed_s: float

    def count(self, outcome: Outcome) -> int:
        """Número de arquivos com o desfecho dado."""
        return sum(1 for result in self.results if result.outcome is outcome)

    @property
    def failures(self) -> list[TaskResult]:
        """Resultados que falharam, na ordem do plano."""
        return [result for result in self.results if result.outcome is Outcome.FAILED]


class BronzeCollectionError(RuntimeError):
    """Um ou mais arquivos não puderam ser coletados (os demais foram gravados e estão no manifesto)."""


def collect(
    tasks: Sequence[DownloadTask],
    bronze_dir: Path,
    settings: CollectSettings,
    *,
    refresh: bool = False,
    session_factory: Callable[[], HttpSession] = requests.Session,
    sleep: Callable[[float], None] = time.sleep,
) -> CollectionReport:
    """Coleta as tarefas para `bronze_dir`, em paralelo, e regrava o manifesto.

    Args:
        tasks: Tarefas do plano (ordem do plano = ordem do relatório).
        bronze_dir: Diretório da Bronze (arquivos em `<bronze_dir>/<source_id>/<filename>`).
        settings: Parâmetros de rede e paralelismo.
        refresh: Se `True`, baixa tudo de novo mesmo que esteja íntegro.
        session_factory: Cria as sessões HTTP (injetável nos testes).
        sleep: Função de espera do backoff (injetável nos testes).

    Returns:
        O relatório com o resultado de cada tarefa e o manifesto gravado.
    """
    start = time.perf_counter()
    remove_stale_parts(bronze_dir)
    manifest_file = manifest_path(bronze_dir)
    previous = load_manifest(manifest_file)
    results: dict[ManifestKey, TaskResult] = {}
    pending: list[DownloadTask] = []
    for task in tasks:
        skipped = None if refresh else _skip_if_intact(task, bronze_dir, previous)
        if skipped is None:
            pending.append(task)
        else:
            results[task.key] = skipped
            _log_result(skipped)
    results.update(_download_all(pending, bronze_dir, settings, session_factory, sleep))
    ordered = tuple(results[task.key] for task in tasks)
    entries = _build_manifest(ordered, previous, bronze_dir)
    written = write_manifest(manifest_file, entries)
    report = CollectionReport(results=ordered, manifest=tuple(written), elapsed_s=time.perf_counter() - start)
    logger.info(
        "Resumo da coleta Bronze: %d baixados, %d pulados, %d falhos (%d arquivos em %.3f s; %d no manifesto)",
        report.count(Outcome.DOWNLOADED), report.count(Outcome.SKIPPED), report.count(Outcome.FAILED),
        len(ordered), report.elapsed_s, len(written),
    )
    return report


def raise_for_failures(report: CollectionReport) -> None:
    """Levanta `BronzeCollectionError` nomeando todos os arquivos que falharam, se houver algum.

    Args:
        report: Relatório da coleta.

    Raises:
        BronzeCollectionError: Se algum arquivo falhou.
    """
    failures = report.failures
    if failures:
        details = "; ".join(f"{result.task.relative_path} ({result.error})" for result in failures)
        raise BronzeCollectionError(f"{len(failures)} arquivo(s) da Bronze falharam: {details}")


def remove_stale_parts(bronze_dir: Path) -> list[Path]:
    """Remove os arquivos `*.part` deixados sob `bronze_dir` por uma execução anterior interrompida.

    Um `.part` só existe durante a escrita atômica de um arquivo; no início de uma coleta, qualquer `.part`
    encontrado é resíduo de um processo morto no meio da gravação (o caminho final nunca é afetado) e é
    apagado, com um aviso no log por arquivo. Chamada só pela thread principal, antes de qualquer download.

    Args:
        bronze_dir: Diretório da Bronze.

    Returns:
        Os caminhos removidos, em ordem.
    """
    if not bronze_dir.is_dir():
        return []
    removed: list[Path] = []
    for stale in sorted(bronze_dir.rglob(f"*{PART_SUFFIX}")):
        if not stale.is_file():
            continue
        shown = stale.relative_to(bronze_dir).as_posix()
        try:
            stale.unlink()
        except OSError as exc:
            logger.warning("Não foi possível remover o arquivo parcial residual %s: %s", shown, exc)
            continue
        logger.warning("Arquivo parcial residual de execução anterior removido: %s", shown)
        removed.append(stale)
    return removed


def _skip_if_intact(
    task: DownloadTask, bronze_dir: Path, previous: dict[ManifestKey, ManifestEntry]
) -> TaskResult | None:
    """Devolve um resultado `pulado` se o arquivo em disco confere com o manifesto; senão `None`."""
    start = time.perf_counter()
    entry = previous.get(task.key)
    path = bronze_dir / task.source_id / task.filename
    if entry is None or entry.url != task.url or entry.format != task.format or not path.is_file():
        return None
    if not _file_matches(path, entry.sha256):
        logger.warning("%s: sha256 em disco não confere com o manifesto; será baixado de novo", task.relative_path)
        return None
    return TaskResult(task, Outcome.SKIPPED, entry.size_bytes, time.perf_counter() - start, entry=entry)


def _file_matches(path: Path, sha256: str) -> bool:
    """Indica se o arquivo existe e tem o sha256 dado (erro de leitura conta como não conferir)."""
    try:
        return path.is_file() and sha256_file(path) == sha256
    except OSError as exc:
        logger.warning(
            "Não foi possível ler %s para conferir o sha256: %s", Path(path.parent.name, path.name).as_posix(), exc
        )
        return False


def _download_all(
    tasks: Sequence[DownloadTask],
    bronze_dir: Path,
    settings: CollectSettings,
    session_factory: Callable[[], HttpSession],
    sleep: Callable[[float], None],
) -> dict[ManifestKey, TaskResult]:
    """Baixa as tarefas em paralelo; cada exceção fica isolada no resultado da sua tarefa."""
    if not tasks:
        return {}
    sessions = SessionPool(settings.user_agent, session_factory)
    results: dict[ManifestKey, TaskResult] = {}
    try:
        with ThreadPoolExecutor(max_workers=settings.max_workers, thread_name_prefix="bronze") as executor:
            futures: dict[Future[TaskResult], DownloadTask] = {
                executor.submit(_download_one, task, bronze_dir, settings, sessions, sleep): task for task in tasks
            }
            for future in as_completed(futures):
                result = _result_of(future, futures[future])
                results[result.task.key] = result
                _log_result(result)
    finally:
        sessions.close()
    return results


def _result_of(future: Future[TaskResult], task: DownloadTask) -> TaskResult:
    """Extrai o resultado de uma tarefa, convertendo uma exceção inesperada em resultado `falhou`."""
    try:
        return future.result()
    except Exception as exc:  # isola a falha: as outras tarefas continuam
        logger.exception("%s: erro inesperado na coleta", task.relative_path)
        return TaskResult(task, Outcome.FAILED, 0, 0.0, error=f"{type(exc).__name__}: {exc}")


def _download_one(
    task: DownloadTask,
    bronze_dir: Path,
    settings: CollectSettings,
    sessions: SessionPool,
    sleep: Callable[[float], None],
) -> TaskResult:
    """Baixa, checa e grava um arquivo (executa numa thread do pool)."""
    start = time.perf_counter()
    try:
        fetched = fetch_with_retry(
            task.url,
            sessions=sessions,
            timeout=settings.timeout,
            policy=settings.policy,
            check=partial(validate, task),
            label=task.relative_path,
            sleep=sleep,
        )
    except DownloadError as exc:
        error = f"falhou após {exc.attempts} tentativa(s): {exc.reason}"
        return TaskResult(task, Outcome.FAILED, 0, time.perf_counter() - start, exc.attempts, error=error)
    try:
        digest = atomic_write_bytes(bronze_dir / task.source_id / task.filename, fetched.content)
    except OSError as exc:
        error = f"erro ao gravar: {exc}"
        return TaskResult(task, Outcome.FAILED, 0, time.perf_counter() - start, fetched.attempts, error=error)
    entry = ManifestEntry(
        source_id=task.source_id,
        filename=task.filename,
        path=task.relative_path,
        url=task.url,
        collected_at_utc=utc_timestamp(),
        sha256=digest,
        size_bytes=len(fetched.content),
        format=task.format,
    )
    duration = time.perf_counter() - start
    return TaskResult(task, Outcome.DOWNLOADED, entry.size_bytes, duration, fetched.attempts, entry=entry)


def _build_manifest(
    results: Iterable[TaskResult], previous: dict[ManifestKey, ManifestEntry], bronze_dir: Path
) -> list[ManifestEntry]:
    """Monta as entradas do manifesto (só a thread principal chama).

    Baixado → entrada nova; pulado → entrada anterior; falhou → entrada anterior só se o arquivo anterior
    continuar íntegro. Entradas antigas de arquivos fora do plano são mantidas se o arquivo continuar íntegro.
    """
    entries: dict[ManifestKey, ManifestEntry] = {}
    planned: set[ManifestKey] = set()
    for result in results:
        planned.add(result.task.key)
        if result.entry is not None:
            entries[result.task.key] = result.entry
        elif (old := previous.get(result.task.key)) is not None and _still_valid(old, bronze_dir):
            logger.warning("%s: mantida a versão anterior válida (coletada em %s)", old.path, old.collected_at_utc)
            entries[old.key] = old
    for key, old in previous.items():
        if key not in planned and _still_valid(old, bronze_dir):
            entries[key] = old
    return list(entries.values())


def _still_valid(entry: ManifestEntry, bronze_dir: Path) -> bool:
    """Indica se o arquivo de uma entrada antiga continua em disco com o mesmo sha256."""
    return _file_matches(bronze_dir / entry.source_id / entry.filename, entry.sha256)


def _log_result(result: TaskResult) -> None:
    """Registra uma linha de log com o desfecho, os bytes e a duração de um arquivo."""
    path = result.task.relative_path
    if result.outcome is Outcome.FAILED:
        logger.error("[%s] %s — %d bytes em %.3f s: %s", result.outcome, path, 0, result.duration_s, result.error)
        return
    detail = (
        "sha256 confere com o manifesto"
        if result.outcome is Outcome.SKIPPED
        else f"{result.attempts} tentativa(s)"
    )
    logger.info("[%s] %s — %d bytes em %.3f s (%s)", result.outcome, path, result.size_bytes, result.duration_s, detail)
