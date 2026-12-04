"""Apoio aos testes da Bronze: conteúdos sintéticos por formato, sessão HTTP simulada e Bronze pré-coletada."""

from __future__ import annotations

import io
import json
import threading
import zipfile
from collections import defaultdict, deque
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from pathlib import Path

import requests

from src.bronze.manifest import ManifestEntry, manifest_path, write_manifest
from src.bronze.plan import DownloadTask, plan_downloads
from src.config import Config
from src.utils.files import atomic_write_bytes


def sidra_bytes(rows: int = 2, marker: str = "") -> bytes:
    """JSON no formato do SIDRA: cabeçalho (com `V`) + `rows` linhas de dados."""
    header = {"NC": "Nível Territorial (Código)", "D1C": "Município (Código)", "V": "Valor"}
    data = [{"NC": "6", "D1C": f"15{index:05d}", "V": f"{index}{marker}"} for index in range(rows)]
    return json.dumps([header, *data], ensure_ascii=False).encode("utf-8")


def localidades_bytes(marker: str = "") -> bytes:
    """JSON no formato da API de Localidades (lista de municípios)."""
    return json.dumps([{"id": 1500107, "nome": f"Abaetetuba{marker}"}], ensure_ascii=False).encode("utf-8")


def geojson_bytes(marker: str = "") -> bytes:
    """GeoJSON no formato da API de Malhas (FeatureCollection com um polígono em `properties.codarea`)."""
    ring = [[-48.5, -1.5], [-48.4, -1.5], [-48.4, -1.4], [-48.5, -1.4], [-48.5, -1.5]]
    feature = {"type": "Feature", "geometry": {"type": "Polygon", "coordinates": [ring]},
               "properties": {"codarea": f"1500107{marker}"}}
    return json.dumps({"type": "FeatureCollection", "features": [feature]}, ensure_ascii=False).encode("utf-8")


_ZIP_DATE_TIME: tuple[int, int, int, int, int, int] = (2024, 1, 1, 0, 0, 0)


def zip_bytes(members: Iterable[str], marker: str = "") -> bytes:
    """Zip em memória com os membros dados (conteúdo textual pequeno).

    A data dos membros é fixa: com a data atual (padrão do `writestr`), duas chamadas em segundos diferentes
    gerariam bytes diferentes e tornariam instáveis os testes que comparam sha256 entre execuções.
    """
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        for member in members:
            archive.writestr(zipfile.ZipInfo(member, date_time=_ZIP_DATE_TIME), f"conteúdo {member}{marker}")
    return buffer.getvalue()


def content_for(task: DownloadTask, marker: str = "") -> bytes:
    """Conteúdo sintético válido para o formato da tarefa (o `marker` permite gerar versões diferentes)."""
    if task.format == "sidra_json":
        return sidra_bytes(marker=f"{task.filename}{marker}")
    if task.format == "json":
        return localidades_bytes(marker)
    if task.format == "geojson":
        return geojson_bytes(marker)
    return zip_bytes([task.expected_member or "membro.xlsx", "outro/arquivo.txt"], marker)


def populate_bronze(config: Config, marker: str = "") -> list[ManifestEntry]:
    """Grava todos os arquivos do plano com conteúdo sintético válido e o manifesto correspondente."""
    entries = []
    for task in plan_downloads(config):
        content = content_for(task, marker)
        digest = atomic_write_bytes(config.paths.bronze / task.source_id / task.filename, content)
        entries.append(
            ManifestEntry(
                source_id=task.source_id,
                filename=task.filename,
                path=task.relative_path,
                url=task.url,
                collected_at_utc="2026-01-01T00:00:00Z",
                sha256=digest,
                size_bytes=len(content),
                format=task.format,
            )
        )
    return write_manifest(manifest_path(config.paths.bronze), entries)


@dataclass
class FakeResponse:
    """Resposta HTTP simulada (`status_code`, `headers`, `content`)."""

    status_code: int = 200
    content: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)


Reply = FakeResponse | BaseException


class FakeServer:
    """Servidor simulado e thread-safe: por URL, uma fila de respostas (a última se repete quando a fila acaba).

    Também serve como fábrica de sessões (`server.session_factory`) e registra cada GET em `calls`.
    """

    def __init__(self, routes: Mapping[str, Reply | list[Reply]] | None = None) -> None:
        self._lock = threading.Lock()
        self._queues: dict[str, deque[Reply]] = {}
        self.calls: list[str] = []
        self.sessions: list[FakeSession] = []
        self.threads: defaultdict[str, set[str]] = defaultdict(set)
        for url, replies in (routes or {}).items():
            self.route(url, replies)

    def route(self, url: str, replies: Reply | list[Reply]) -> None:
        """Define as respostas de uma URL."""
        sequence = replies if isinstance(replies, list) else [replies]
        with self._lock:
            self._queues[url] = deque(sequence)

    def respond(self, url: str) -> FakeResponse:
        """Devolve (ou levanta) a próxima resposta da URL."""
        with self._lock:
            self.calls.append(url)
            self.threads[url].add(threading.current_thread().name)
            queue = self._queues.get(url)
            if not queue:
                reply: Reply = FakeResponse(404, b"nao encontrado")
            elif len(queue) > 1:
                reply = queue.popleft()
            else:
                reply = queue[0]
        if isinstance(reply, BaseException):
            raise reply
        return reply

    def calls_to(self, url: str) -> int:
        """Quantas requisições a URL recebeu."""
        return sum(1 for call in self.calls if call == url)

    def session_factory(self) -> FakeSession:
        """Cria uma sessão simulada ligada a este servidor."""
        session = FakeSession(self)
        with self._lock:
            self.sessions.append(session)
        return session


class FakeSession:
    """Sessão simulada: só `get`, `headers` e `close`, como `requests.Session`."""

    def __init__(self, server: FakeServer) -> None:
        self.server = server
        self.headers: dict[str, str] = {}
        self.timeouts: list[float] = []
        self.closed = False

    def get(self, url: str, *, timeout: float) -> FakeResponse:
        """Encaminha o GET ao servidor simulado."""
        self.timeouts.append(timeout)
        return self.server.respond(url)

    def close(self) -> None:
        """Marca a sessão como fechada."""
        self.closed = True


def serve_plan(config: Config, marker: str = "") -> tuple[FakeServer, dict[str, bytes]]:
    """Servidor simulado que responde 200 com conteúdo válido a cada URL do plano."""
    contents = {task.url: content_for(task, marker) for task in plan_downloads(config)}
    return FakeServer({url: FakeResponse(200, body) for url, body in contents.items()}), contents


def no_sleep() -> tuple[list[float], Callable[[float], None]]:
    """Função de espera que só registra os tempos pedidos."""
    waits: list[float] = []
    return waits, waits.append


CONNECTION_ERROR = requests.ConnectionError("conexão recusada (simulada)")
