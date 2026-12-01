"""Fixtures compartilhadas: configuração mínima válida em diretório temporário e limpeza do logging."""

from __future__ import annotations

import copy
import logging
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import yaml

from src.config import load_config
from src.utils import logging_setup
from tests.bronze_support import populate_bronze

PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent

SINISA_MEMBER: str = (
    "SINISA_Resultados_Ref2023/Água - Base Municipal/SINISA_AGUA_Indicadores_Base Municipal_2023.xlsx"
)
"""Membro do zip do SINISA usado nas configurações de teste (mesmo caminho do config.yaml real)."""

TEST_BASE_URL: str = "https://fontes.invalid"
"""Host de teste: o domínio `.invalid` nunca resolve (RFC 2606), então nenhuma requisição chega à rede."""


def _source(source_id: str, fmt: str, *, years: list[int] | None = None, member: str | None = None) -> dict[str, Any]:
    """Fonte mínima válida para os testes (URL em `fontes.invalid`)."""
    suffix = "/{ano}" if years else ""
    extension = "zip" if fmt == "zip" else "json"
    filename = f"{source_id}_{{ano}}.{extension}" if years else f"{source_id}.{extension}"
    source: dict[str, Any] = {
        "agency": "Órgão de teste",
        "description": f"Fonte de teste {source_id}",
        "url": f"{TEST_BASE_URL}/{source_id}{suffix}",
        "format": fmt,
        "filename": filename,
        "license": "Licença de teste",
        "page": f"{TEST_BASE_URL}/{source_id}/pagina",
    }
    if years:
        source["years"] = years
    if member:
        source["expected_member"] = member
    return source


BASE_CONFIG: dict[str, Any] = {
    "project": {"name": "teste"},
    "paths": {
        "data": "data",
        "bronze": "data/bronze",
        "logs": "data/logs",
        "warehouse": "data/warehouse.duckdb",
        "benchmarks": "data/benchmarks",
    },
    "logging": {"level": "INFO", "filename": "pipeline.log"},
    "http": {
        "timeout": 5,
        "max_workers": 2,
        "max_retries": 1,
        "backoff_base": 0.1,
        "backoff_max": 1.0,
        "user_agent": "agente-de-teste/1.0",
    },
    "benchmark": {"repetitions": 3},
    "notebooks": {"camadas": [], "timeout": 60},
    "sources": {
        "ibge_municipios": _source("ibge_municipios", "json"),
        "censo2022_agua": _source("censo2022_agua", "sidra_json"),
        "censo2022_esgoto": _source("censo2022_esgoto", "sidra_json"),
        "rc_obitos": _source("rc_obitos", "sidra_json", years=[2021, 2022, 2023]),
        "rc_nascidos": _source("rc_nascidos", "sidra_json", years=[2021, 2022, 2023]),
        "sinisa2023": _source("sinisa2023", "zip", member=SINISA_MEMBER),
    },
}


@pytest.fixture
def base_config() -> dict[str, Any]:
    """Cópia profunda e mutável da configuração mínima válida."""
    return copy.deepcopy(BASE_CONFIG)


@pytest.fixture
def write_config(tmp_path: Path) -> Callable[[dict[str, Any]], Path]:
    """Fábrica que grava um dicionário como `config.yaml` em `tmp_path` e devolve o caminho."""

    def _write(data: dict[str, Any]) -> Path:
        path = tmp_path / "config.yaml"
        path.write_text(yaml.safe_dump(data, allow_unicode=True, sort_keys=False), encoding="utf-8")
        return path

    return _write


@pytest.fixture
def config_file(write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any]) -> Path:
    """`config.yaml` válido em `tmp_path` (dados, logs e banco também ficam em `tmp_path`).

    A Bronze desse diretório já vem coletada (arquivos sintéticos + manifesto), de modo que rodar a camada
    bronze de verdade só pula arquivos e não faz nenhuma requisição de rede.
    """
    path = write_config(base_config)
    populate_bronze(load_config(path))
    return path


_LOOPBACK_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0", ""})


class NetworkBlockedError(OSError):
    """Tentativa de acesso à rede num teste unitário (fora de `@pytest.mark.integration`)."""


@pytest.fixture(autouse=True)
def _bloqueia_rede(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Nos testes unitários, qualquer resolução de nome ou conexão fora do loopback levanta `NetworkBlockedError`
    e o teste **falha** na finalização (mesmo que o código sob teste engula a exceção, como faz a coleta).

    Prova o cenário "Benchmark fora da suíte padrão" (nenhuma requisição de rede em `make test`). Testes
    `integration` não são afetados. Um teste que provoca a tentativa de propósito pode limpar a lista devolvida.
    """
    attempts: list[str] = []
    if request.node.get_closest_marker("integration") is not None:
        yield attempts
        return
    import socket

    real_getaddrinfo = socket.getaddrinfo
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def _blocked(host: object) -> bool:
        return isinstance(host, str | bytes) and (host.decode() if isinstance(host, bytes) else host) not in _LOOPBACK_HOSTS

    def guarded_getaddrinfo(host, *args, **kwargs):  # type: ignore[no-untyped-def]
        if _blocked(host):
            attempts.append(f"getaddrinfo({host!r})")
            raise NetworkBlockedError(f"rede bloqueada nos testes unitários: {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    def _check_address(sock: socket.socket, address: object) -> None:
        if sock.family in (socket.AF_INET, socket.AF_INET6) and isinstance(address, tuple) and _blocked(address[0]):
            attempts.append(f"connect({address!r})")
            raise NetworkBlockedError(f"rede bloqueada nos testes unitários: {address!r}")

    def guarded_connect(self, address):  # type: ignore[no-untyped-def]
        _check_address(self, address)
        return real_connect(self, address)

    def guarded_connect_ex(self, address):  # type: ignore[no-untyped-def]
        _check_address(self, address)
        return real_connect_ex(self, address)

    monkeypatch.setattr(socket, "getaddrinfo", guarded_getaddrinfo)
    monkeypatch.setattr(socket.socket, "connect", guarded_connect)
    monkeypatch.setattr(socket.socket, "connect_ex", guarded_connect_ex)
    yield attempts
    assert attempts == [], f"teste unitário tentou acessar a rede: {attempts}"


@pytest.fixture(autouse=True)
def _reset_pipeline_logging() -> Iterator[None]:
    """Remove e fecha os handlers instalados por `setup_logging` ao fim de cada teste."""
    yield
    logging_setup._remove_pipeline_handlers(logging.getLogger())
