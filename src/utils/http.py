"""Download HTTP (só GET) com retry, backoff exponencial e uma sessão `requests` por thread.

Regras de repetição (no máximo `1 + max_retries` tentativas por URL):

- repetem: erro de conexão, timeout, transferência interrompida (`ChunkedEncodingError`), HTTP 429, HTTP 5xx
  e conteúdo reprovado pela checagem passada pelo chamador (`ContentCheckError`);
- não repetem: demais respostas fora de 2xx (por exemplo, 404) e demais erros do `requests` (URL inválida);
- espera antes da tentativa `n + 1`: `min(backoff_max, backoff_base * 2 ** (n - 1))`; num 429 com
  `Retry-After`, o valor do cabeçalho (limitado a `backoff_max`).

A função de espera é injetável para que os testes rodem sem dormir. Nada do conteúdo baixado é executado:
ele só é devolvido como bytes ao chamador.
"""

from __future__ import annotations

import logging
import threading
import time
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Protocol

import requests

logger = logging.getLogger(__name__)


class HttpResponse(Protocol):
    """Parte de `requests.Response` usada aqui (permite respostas simuladas nos testes)."""

    status_code: int
    headers: Mapping[str, str]
    content: bytes


class HttpSession(Protocol):
    """Parte de `requests.Session` usada aqui (permite sessões simuladas nos testes)."""

    headers: dict[str, str]

    def get(self, url: str, *, timeout: float) -> HttpResponse:
        """Faz um GET e devolve a resposta com o corpo já lido."""
        ...

    def close(self) -> None:
        """Fecha as conexões da sessão."""
        ...


class ContentCheckError(Exception):
    """Conteúdo recebido com status 2xx, mas reprovado na checagem do chamador (conta como falha transitória)."""


class DownloadError(Exception):
    """Falha definitiva de um download (tentativas esgotadas ou erro que não se repete).

    Attributes:
        label: Identificação do arquivo no log (por exemplo, `rc_obitos/rc_obitos_2021.json`).
        attempts: Número de tentativas feitas.
        reason: Motivo da última falha.
    """

    def __init__(self, label: str, attempts: int, reason: str) -> None:
        self.label = label
        self.attempts = attempts
        self.reason = reason
        super().__init__(f"{label}: falhou após {attempts} tentativa(s): {reason}")


@dataclass(frozen=True)
class RetryPolicy:
    """Política de repetição.

    Attributes:
        max_retries: Novas tentativas após a primeira (total de tentativas = `1 + max_retries`).
        backoff_base: Base da espera exponencial, em segundos.
        backoff_max: Teto de qualquer espera, em segundos.
    """

    max_retries: int
    backoff_base: float
    backoff_max: float

    @property
    def max_attempts(self) -> int:
        """Total máximo de tentativas."""
        return 1 + self.max_retries

    def wait_after(self, attempt: int, retry_after: float | None = None) -> float:
        """Calcula a espera depois da tentativa `attempt` (1, 2, ...) ter falhado.

        Args:
            attempt: Número da tentativa que falhou (começa em 1).
            retry_after: Segundos pedidos pelo servidor (`Retry-After` de um 429), se houver.

        Returns:
            Segundos a esperar, sempre entre 0 e `backoff_max`.
        """
        if retry_after is not None:
            return min(self.backoff_max, max(0.0, retry_after))
        return min(self.backoff_max, self.backoff_base * 2 ** (attempt - 1))


@dataclass(frozen=True)
class FetchResult:
    """Resultado de um download bem-sucedido.

    Attributes:
        content: Bytes recebidos, sem alteração.
        attempts: Tentativas necessárias (1 = primeira deu certo).
    """

    content: bytes
    attempts: int


class SessionPool:
    """Fornece uma sessão HTTP por thread (sessões `requests` não são garantidamente thread-safe).

    Args:
        user_agent: Valor do cabeçalho `User-Agent` de todas as sessões.
        factory: Cria uma sessão nova; padrão `requests.Session` (os testes passam sessões simuladas).
    """

    def __init__(self, user_agent: str, factory: Callable[[], HttpSession] = requests.Session) -> None:
        self._user_agent = user_agent
        self._factory = factory
        self._local = threading.local()
        self._lock = threading.Lock()
        self._sessions: list[HttpSession] = []

    def get(self) -> HttpSession:
        """Devolve a sessão da thread atual, criando-a na primeira chamada."""
        session: HttpSession | None = getattr(self._local, "session", None)
        if session is None:
            session = self._factory()
            session.headers.update({"User-Agent": self._user_agent})
            self._local.session = session
            with self._lock:
                self._sessions.append(session)
        return session

    def close(self) -> None:
        """Fecha todas as sessões criadas por este pool."""
        with self._lock:
            sessions, self._sessions = self._sessions, []
        for session in sessions:
            session.close()


class _TransientFailure(Exception):
    """Falha que justifica nova tentativa (com espera opcional pedida pelo servidor)."""

    def __init__(self, reason: str, retry_after: float | None = None) -> None:
        super().__init__(reason)
        self.retry_after = retry_after


class _PermanentFailure(Exception):
    """Falha que não se resolve repetindo a requisição."""


def fetch_with_retry(
    url: str,
    *,
    sessions: SessionPool,
    timeout: float,
    policy: RetryPolicy,
    check: Callable[[bytes], None],
    label: str,
    sleep: Callable[[float], None] = time.sleep,
) -> FetchResult:
    """Baixa `url` com GET, repetindo falhas transitórias com backoff exponencial.

    Args:
        url: Endereço a baixar.
        sessions: Pool que fornece a sessão da thread atual.
        timeout: Timeout de conexão/leitura por requisição, em segundos.
        policy: Política de repetição.
        check: Valida o conteúdo recebido; deve levantar `ContentCheckError` para reprová-lo.
        label: Identificação do arquivo nas mensagens de log e de erro.
        sleep: Função de espera (injetável nos testes).

    Returns:
        O conteúdo aceito e o número de tentativas usadas.

    Raises:
        DownloadError: Se todas as tentativas falharem ou se a falha não for repetível (ex.: HTTP 404).
    """
    for attempt in range(1, policy.max_attempts + 1):
        try:
            content = _get_once(sessions.get(), url, timeout)
            check(content)
            return FetchResult(content=content, attempts=attempt)
        except _PermanentFailure as exc:
            raise DownloadError(label, attempt, str(exc)) from exc
        except _TransientFailure as exc:
            reason, retry_after = str(exc), exc.retry_after
        except ContentCheckError as exc:
            reason, retry_after = f"conteúdo reprovado na checagem estrutural: {exc}", None
        if attempt == policy.max_attempts:
            raise DownloadError(label, attempt, reason)
        wait = policy.wait_after(attempt, retry_after)
        logger.warning(
            "%s: tentativa %d/%d falhou (%s); nova tentativa em %.1f s",
            label, attempt, policy.max_attempts, reason, wait,
        )
        sleep(wait)
    raise AssertionError("inalcançável: o laço sempre retorna ou levanta")  # pragma: no cover


def _get_once(session: HttpSession, url: str, timeout: float) -> bytes:
    """Faz uma tentativa de GET e classifica o desfecho em sucesso, falha transitória ou permanente."""
    try:
        response = session.get(url, timeout=timeout)
    except (requests.ConnectionError, requests.Timeout, requests.exceptions.ChunkedEncodingError) as exc:
        raise _TransientFailure(f"{type(exc).__name__}: {exc}") from exc
    except requests.RequestException as exc:
        raise _PermanentFailure(f"{type(exc).__name__}: {exc}") from exc
    status = response.status_code
    if status == 429:
        retry_after = parse_retry_after(response.headers.get("Retry-After"))
        raise _TransientFailure("HTTP 429 (limite de requisições)", retry_after)
    if status >= 500:
        raise _TransientFailure(f"HTTP {status}")
    if not 200 <= status < 300:
        raise _PermanentFailure(f"HTTP {status} (sem nova tentativa)")
    return response.content


def parse_retry_after(value: str | None, now: datetime | None = None) -> float | None:
    """Interpreta o cabeçalho `Retry-After` (segundos ou data HTTP).

    Args:
        value: Valor do cabeçalho, ou `None` se ausente.
        now: Instante de referência para datas HTTP (padrão: agora, em UTC).

    Returns:
        Segundos de espera (>= 0), ou `None` se o cabeçalho estiver ausente ou ilegível.
    """
    if value is None or not value.strip():
        return None
    text = value.strip()
    if text.isdigit():
        return float(text)
    try:
        when = parsedate_to_datetime(text)
    except (TypeError, ValueError):
        return None
    if when.tzinfo is None:
        when = when.replace(tzinfo=UTC)
    reference = now if now is not None else datetime.now(UTC)
    return max(0.0, (when - reference).total_seconds())
