"""Testes dos utilitários de I/O (tasks 2.1, 2.2, 2.3): retry/backoff, sha256, escrita atômica, checagens."""

from __future__ import annotations

import hashlib
import logging
import os
import threading
import unicodedata
from datetime import UTC, datetime
from pathlib import Path

import pytest
import requests

from src.bronze.checks import StructureError, check_json, check_sidra_json, check_zip, validate
from src.bronze.plan import DownloadTask
from src.utils import files
from src.utils.files import atomic_write_bytes, sha256_bytes, sha256_file
from src.utils.http import (
    DownloadError,
    RetryPolicy,
    SessionPool,
    fetch_with_retry,
    parse_retry_after,
)
from tests.bronze_support import CONNECTION_ERROR, FakeResponse, FakeServer, no_sleep, sidra_bytes, zip_bytes

URL = "https://fontes.invalid/arquivo"
OK = FakeResponse(200, b"[1]")


def _fetch(server: FakeServer, policy: RetryPolicy, sleep, check=lambda content: None):  # type: ignore[no-untyped-def]
    return fetch_with_retry(
        URL,
        sessions=SessionPool("agente/1.0", server.session_factory),
        timeout=7.0,
        policy=policy,
        check=check,
        label="fonte/arquivo.json",
        sleep=sleep,
    )


# --- 2.1 Download com retry e backoff ----------------------------------------------------------------------


def test_ingestao_bronze__falha_transitoria(caplog: pytest.LogCaptureFixture) -> None:
    server = FakeServer({URL: [FakeResponse(503), OK]})
    waits, sleep = no_sleep()

    with caplog.at_level(logging.WARNING, logger="src.utils.http"):
        result = _fetch(server, RetryPolicy(3, 1.0, 30.0), sleep)

    assert result.content == b"[1]" and result.attempts == 2
    assert waits == [1.0]
    assert any("tentativa 1/4" in r.getMessage() and "HTTP 503" in r.getMessage() and "1.0 s" in r.getMessage()
               for r in caplog.records)


def test_ingestao_bronze__limite_de_tentativas() -> None:
    server = FakeServer({URL: FakeResponse(500)})
    waits, sleep = no_sleep()

    with pytest.raises(DownloadError) as info:
        _fetch(server, RetryPolicy(3, 0.5, 30.0), sleep)

    assert server.calls_to(URL) == 4
    assert waits == [0.5, 1.0, 2.0]
    assert info.value.attempts == 4 and "HTTP 500" in str(info.value)
    assert "fonte/arquivo.json" in str(info.value)


def test_backoff_limitado_por_backoff_max() -> None:
    server = FakeServer({URL: FakeResponse(502)})
    waits, sleep = no_sleep()

    with pytest.raises(DownloadError):
        _fetch(server, RetryPolicy(4, 1.0, 3.0), sleep)

    assert waits == [1.0, 2.0, 3.0, 3.0]


@pytest.mark.parametrize("status", [400, 403, 404, 410])
def test_ingestao_bronze__erro_de_cliente_nao_e_repetido(status: int) -> None:
    server = FakeServer({URL: [FakeResponse(status), OK]})
    waits, sleep = no_sleep()

    with pytest.raises(DownloadError, match=f"HTTP {status}") as info:
        _fetch(server, RetryPolicy(3, 1.0, 30.0), sleep)

    assert server.calls_to(URL) == 1 and waits == [] and info.value.attempts == 1


def test_429_respeita_retry_after_limitado() -> None:
    server = FakeServer({URL: [FakeResponse(429, headers={"Retry-After": "7"}),
                               FakeResponse(429, headers={"Retry-After": "120"}),
                               FakeResponse(429), OK]})
    waits, sleep = no_sleep()

    result = _fetch(server, RetryPolicy(3, 1.0, 30.0), sleep)

    assert result.attempts == 4
    assert waits == [7.0, 30.0, 4.0]  # Retry-After; Retry-After limitado a backoff_max; sem cabeçalho: exponencial


def test_resposta_200_reprovada_na_checagem_e_repetida(caplog: pytest.LogCaptureFixture) -> None:
    server = FakeServer({URL: [FakeResponse(200, b"<html>erro</html>"), FakeResponse(200, sidra_bytes())]})
    waits, sleep = no_sleep()

    with caplog.at_level(logging.WARNING):
        result = _fetch(server, RetryPolicy(2, 1.0, 30.0), sleep, check=check_sidra_json)

    assert result.attempts == 2 and waits == [1.0]
    assert any("checagem estrutural" in r.getMessage() for r in caplog.records)


def test_resposta_200_sempre_reprovada_esgota_tentativas() -> None:
    server = FakeServer({URL: FakeResponse(200, b"Parametro invalido")})
    _, sleep = no_sleep()

    with pytest.raises(DownloadError, match="checagem estrutural"):
        _fetch(server, RetryPolicy(1, 1.0, 30.0), sleep, check=check_sidra_json)

    assert server.calls_to(URL) == 2


@pytest.mark.parametrize(
    "erro", [CONNECTION_ERROR, requests.Timeout("lento"), requests.exceptions.ChunkedEncodingError("cortado")]
)
def test_erros_de_rede_sao_repetidos(erro: Exception) -> None:
    server = FakeServer({URL: [erro, OK]})
    _, sleep = no_sleep()

    assert _fetch(server, RetryPolicy(1, 1.0, 30.0), sleep).attempts == 2


def test_erro_de_requisicao_nao_transitorio_nao_e_repetido() -> None:
    server = FakeServer({URL: [requests.exceptions.InvalidURL("url ruim"), OK]})
    _, sleep = no_sleep()

    with pytest.raises(DownloadError, match="InvalidURL"):
        _fetch(server, RetryPolicy(3, 1.0, 30.0), sleep)
    assert server.calls_to(URL) == 1


def test_max_retries_zero_faz_uma_tentativa() -> None:
    server = FakeServer({URL: FakeResponse(503)})
    waits, sleep = no_sleep()

    with pytest.raises(DownloadError):
        _fetch(server, RetryPolicy(0, 1.0, 30.0), sleep)
    assert server.calls_to(URL) == 1 and waits == []


def test_timeout_e_user_agent_vem_dos_parametros() -> None:
    server = FakeServer({URL: OK})
    _, sleep = no_sleep()

    _fetch(server, RetryPolicy(0, 1.0, 30.0), sleep)

    assert server.sessions[0].timeouts == [7.0]
    assert server.sessions[0].headers["User-Agent"] == "agente/1.0"


def test_session_pool_uma_sessao_por_thread_e_fecha_todas() -> None:
    server = FakeServer()
    pool = SessionPool("ua", server.session_factory)
    seen: list[object] = []

    def worker() -> None:
        seen.extend([pool.get(), pool.get()])

    threads = [threading.Thread(target=worker) for _ in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert len(server.sessions) == 3
    assert seen[0] is seen[1]
    pool.close()
    assert all(session.closed for session in server.sessions)


def test_parse_retry_after() -> None:
    now = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)

    assert parse_retry_after(None) is None
    assert parse_retry_after("  ") is None
    assert parse_retry_after("15") == 15.0
    assert parse_retry_after("Tue, 01 Dec 2026 12:00:20 GMT", now=now) == 20.0
    assert parse_retry_after("Tue, 01 Dec 2026 11:00:00 GMT", now=now) == 0.0
    assert parse_retry_after("amanhã") is None


# --- 2.2 sha256 e escrita atômica --------------------------------------------------------------------------


def test_ingestao_bronze__integridade_do_arquivo_gravado(tmp_path: Path) -> None:
    data = "conteúdo bruto com acentos e \x00 bytes".encode()
    path = tmp_path / "fonte" / "arquivo.json"

    digest = atomic_write_bytes(path, data)

    assert path.read_bytes() == data
    assert digest == sha256_bytes(data) == sha256_file(path) == hashlib.sha256(data).hexdigest()
    assert not (tmp_path / "fonte" / "arquivo.json.part").exists()


def test_ingestao_bronze__gravacao_atomica(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Falha durante a gravação: nem arquivo parcial no destino nem `.part` residual."""
    path = tmp_path / "arquivo.zip"

    def falha_no_meio(fd: int) -> None:
        raise OSError("disco cheio (simulado)")

    monkeypatch.setattr(files.os, "fsync", falha_no_meio)

    with pytest.raises(OSError, match="disco cheio"):
        atomic_write_bytes(path, b"x" * 10_000)

    assert list(tmp_path.iterdir()) == []


def test_gravacao_atomica_preserva_versao_anterior_em_erro(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "arquivo.json"
    path.write_bytes(b"versao antiga")

    def replace_falha(src: str, dst: str) -> None:
        raise OSError("falha no replace (simulada)")

    monkeypatch.setattr(files.os, "replace", replace_falha)

    with pytest.raises(OSError):
        atomic_write_bytes(path, b"versao nova")

    assert path.read_bytes() == b"versao antiga"
    assert sorted(p.name for p in tmp_path.iterdir()) == ["arquivo.json"]


def test_gravacao_com_hash_divergente_nao_toca_o_destino(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    path = tmp_path / "arquivo.json"
    monkeypatch.setattr(files, "sha256_file", lambda p: "0" * 64)

    with pytest.raises(files.IntegrityError):
        atomic_write_bytes(path, b"dados")

    assert list(tmp_path.iterdir()) == []


def test_sobrescrita_atomica_troca_conteudo(tmp_path: Path) -> None:
    path = tmp_path / "a.json"
    atomic_write_bytes(path, b"1")
    atomic_write_bytes(path, b"2")

    assert path.read_bytes() == b"2"
    assert os.listdir(tmp_path) == ["a.json"]


# --- 2.3 Checagens estruturais -----------------------------------------------------------------------------

SIDRA_TASK = DownloadTask("rc_obitos", "rc_obitos_2021.json", URL, "sidra_json")
ZIP_MEMBER = "SINISA_Resultados_Ref2023/Água - Base Municipal/SINISA_AGUA_Indicadores_Base Municipal_2023.xlsx"
ZIP_TASK = DownloadTask("sinisa2023", "SINISA_Resultados_Ref2023.zip", URL, "zip", ZIP_MEMBER)


def test_ingestao_bronze__json_do_sidra_valido() -> None:
    content = sidra_bytes(rows=3)

    validate(SIDRA_TASK, content)  # não levanta
    check_sidra_json(b"\xef\xbb\xbf" + content)  # BOM UTF-8 aceito


@pytest.mark.parametrize(
    "content",
    [
        b"<html><body>Erro interno</body></html>",
        b"Parametro invalido: tabela inexistente",
        b"",
        b"{}",
        b"[]",
        b'[{"V": "Valor"}]',  # só o cabeçalho
        b'[{"X": "sem V"}, {"V": "1"}]',
        b'["texto", {"V": "1"}]',
        b"\xff\xfe nao utf8",
    ],
)
def test_ingestao_bronze__resposta_invalida_do_sidra(content: bytes) -> None:
    with pytest.raises(StructureError) as info:
        validate(SIDRA_TASK, content)

    assert "rc_obitos" in str(info.value) and "rc_obitos_2021.json" in str(info.value)


def test_checagem_json_localidades() -> None:
    check_json(b'[{"id": 1500107}]')
    for invalid in (b"[]", b"{}", b"nao json"):
        with pytest.raises(StructureError):
            check_json(invalid)


def test_zip_com_membro_esperado_e_aceito() -> None:
    validate(ZIP_TASK, zip_bytes([ZIP_MEMBER, "outro.txt"]))


def test_zip_com_nome_em_nfd_confere_em_nfc() -> None:
    check_zip(zip_bytes([unicodedata.normalize("NFD", ZIP_MEMBER)]), ZIP_MEMBER)
    check_zip(zip_bytes([ZIP_MEMBER]), unicodedata.normalize("NFD", ZIP_MEMBER))


def test_ingestao_bronze__zip_do_sinisa_sem_o_membro_esperado() -> None:
    content = zip_bytes(["SINISA_Resultados_Ref2023/Esgoto - Base Municipal/SINISA_ESGOTO.xlsx"])

    with pytest.raises(StructureError) as info:
        validate(ZIP_TASK, content)

    assert ZIP_MEMBER in str(info.value)
    assert "sinisa2023" in str(info.value)


@pytest.mark.parametrize("content", [b"PK\x03\x04 corrompido", b"<html>403</html>", b""])
def test_conteudo_que_nao_e_zip_e_rejeitado(content: bytes) -> None:
    with pytest.raises(StructureError, match="zip"):
        validate(ZIP_TASK, content)


def test_checagem_nao_altera_os_bytes() -> None:
    content = zip_bytes([ZIP_MEMBER])
    before = sha256_bytes(content)

    validate(ZIP_TASK, content)

    assert sha256_bytes(content) == before
