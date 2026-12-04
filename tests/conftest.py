"""Fixtures compartilhadas: configuração mínima válida em diretório temporário e limpeza do logging."""

from __future__ import annotations

import copy
import logging
import os
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest
import requests
import requests.adapters
import yaml

from src.config import load_config
from src.utils import logging_setup
from src.utils.db import DatabaseError, connect, fetch_all, scalar
from tests.bronze_support import populate_bronze
from tests.db_support import PADRAO, PREFIXO, banco_do_teste

PROJECT_ROOT: Path = Path(__file__).resolve().parent.parent

_MPLBACKEND_ORIGINAL: str | None = os.environ.get("MPLBACKEND")
"""`MPLBACKEND` do ambiente antes da coleta. `import streamlit` (testes do dashboard) faz
`os.environ["MPLBACKEND"] = "Agg"` no processo inteiro; os kernels dos notebooks executados depois pelos testes herdariam
a variável e o `plt.show()` deixaria de gravar as figuras (saídas `image/png`)."""

SINISA_MEMBER: str = (
    "SINISA_Resultados_Ref2023/Água - Base Municipal/SINISA_AGUA_Indicadores_Base Municipal_2023.xlsx"
)
"""Membro do zip do SINISA usado nas configurações de teste (mesmo caminho do config.yaml real)."""

TEST_BASE_URL: str = "https://fontes.invalid"
"""Host de teste: o domínio `.invalid` nunca resolve (RFC 2606), então nenhuma requisição chega à rede."""


def _source(source_id: str, fmt: str, *, years: list[int] | None = None, member: str | None = None) -> dict[str, Any]:
    """Fonte mínima válida para os testes (URL em `fontes.invalid`)."""
    suffix = "/{ano}" if years else ""
    extension = {"zip": "zip", "geojson": "geojson"}.get(fmt, "json")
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


def _repository_section(name: str) -> dict[str, Any]:
    """Seção `name` do config.yaml do repositório (cópia profunda, para os testes poderem alterá-la)."""
    with (PROJECT_ROOT / "config.yaml").open(encoding="utf-8") as handle:
        return copy.deepcopy(yaml.safe_load(handle)[name])


def _repository_silver_section() -> dict[str, Any]:
    """Seção `silver` do config.yaml do repositório (cópia profunda, para os testes poderem alterá-la)."""
    return _repository_section("silver")


BASE_CONFIG: dict[str, Any] = {
    "project": {"name": "teste"},
    "paths": {
        "data": "data",
        "bronze": "data/bronze",
        "logs": "data/logs",
        "benchmarks": "data/benchmarks",
        "reports": "data/reports",
    },
    # Banco dos testes: PGDATABASE (fixture `_banco_temporario`) troca o nome por um banco temporário por teste.
    "database": dict(PADRAO),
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
        "ibge_malha_municipal": _source("ibge_malha_municipal", "geojson"),
        "censo2022_agua": _source("censo2022_agua", "sidra_json"),
        "censo2022_esgoto": _source("censo2022_esgoto", "sidra_json"),
        "rc_obitos": _source("rc_obitos", "sidra_json", years=[2021, 2022, 2023]),
        "rc_nascidos": _source("rc_nascidos", "sidra_json", years=[2021, 2022, 2023]),
        "sinisa2023": _source("sinisa2023", "zip", member=SINISA_MEMBER),
    },
    # Regras da Silver: as mesmas do config.yaml do repositório (ids de fonte iguais aos daqui).
    "silver": _repository_silver_section(),
    # Regras da Gold: as mesmas do config.yaml do repositório (change agregacao-gold).
    "gold": _repository_section("gold"),
    # Impressão digital e referência de reprodução: as mesmas do config.yaml do repositório (testes-e-auditoria-final).
    "reproducao": _repository_section("reproducao"),
    # Textos e parâmetros do dashboard: os mesmos do config.yaml do repositório (change dashboard-streamlit).
    "dashboard": _repository_section("dashboard"),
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


@pytest.fixture
def silver_config_file(write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any]) -> Path:
    """`config.yaml` em `tmp_path` com uma Bronze sintética pequena e coerente, em que a Silver roda de ponta a ponta.

    Ver `tests/silver_support.py` (3 municípios; `silver.municipios_esperados` ajustado).
    """
    from tests.silver_support import mini_silver_config, populate_silver_bronze

    path = write_config(mini_silver_config(base_config))
    populate_silver_bronze(load_config(path))
    return path


_LOOPBACK_HOSTS: frozenset[str] = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0", ""})

PROXY_ENV_VARS: tuple[str, ...] = tuple(
    name for base in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY") for name in (base, base.lower())
)
"""Variáveis de ambiente de proxy lidas pelo `requests`/`urllib` (maiúsculas e minúsculas)."""


class NetworkBlockedError(requests.exceptions.ConnectionError):
    """Tentativa de acesso à rede num teste unitário (fora de `@pytest.mark.integration`).

    É um `requests.ConnectionError` (logo também `OSError`): o código sob teste a trata como um erro de conexão
    qualquer, e o teste falha na finalização da fixture `_bloqueia_rede`.
    """


def _host_bloqueado(host: object) -> bool:
    """`True` se `host` (str/bytes) não é loopback; `None` e outros tipos (ex.: endereços AF_UNIX) passam."""
    if isinstance(host, bytes):
        host = host.decode(errors="replace")
    return isinstance(host, str) and host.strip("[]").lower() not in _LOOPBACK_HOSTS


@pytest.fixture(autouse=True)
def _bloqueia_rede(request: pytest.FixtureRequest, monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Nos testes unitários, qualquer acesso à rede fora do loopback levanta `NetworkBlockedError` e o teste
    **falha** na finalização (mesmo que o código sob teste engula a exceção, como faz a coleta).

    Três camadas, para não depender da máquina:

    1. as variáveis de proxy (`HTTP(S)_PROXY`, `ALL_PROXY`, `NO_PROXY`, maiúsculas e minúsculas) são removidas: com
       um proxy em loopback (ambientes de nuvem/corporativos), a conexão seria com `127.0.0.1`, passaria pela
       guarda de socket, e quem acessaria a rede seria o proxy;
    2. `requests.adapters.HTTPAdapter.send` recusa URLs cujo host não é loopback **antes** de escolher proxy ou
       abrir conexão (cobre proxy configurado por código ou pelo próprio teste);
    3. `socket.getaddrinfo`, `socket.socket.connect` e `connect_ex` recusam hosts fora do loopback (cobre clientes
       que não usam `requests`).

    Prova o cenário "Benchmark fora da suíte padrão" (nenhuma requisição de rede em `make test`). Testes
    `integration` não são afetados. Um teste que provoca a tentativa de propósito pode limpar a lista devolvida.
    """
    attempts: list[str] = []
    if request.node.get_closest_marker("integration") is not None:
        yield attempts
        return
    import socket
    from urllib.parse import urlsplit

    for name in PROXY_ENV_VARS:
        monkeypatch.delenv(name, raising=False)

    real_send = requests.adapters.HTTPAdapter.send
    real_getaddrinfo = socket.getaddrinfo
    real_connect = socket.socket.connect
    real_connect_ex = socket.socket.connect_ex

    def guarded_send(self, req, *args, **kwargs):  # type: ignore[no-untyped-def]
        if _host_bloqueado(urlsplit(req.url).hostname):
            attempts.append(f"HTTPAdapter.send({req.url!r})")
            raise NetworkBlockedError(f"rede bloqueada nos testes unitários: {req.url!r}", request=req)
        return real_send(self, req, *args, **kwargs)

    def guarded_getaddrinfo(host, *args, **kwargs):  # type: ignore[no-untyped-def]
        if _host_bloqueado(host):
            attempts.append(f"getaddrinfo({host!r})")
            raise NetworkBlockedError(f"rede bloqueada nos testes unitários: {host!r}")
        return real_getaddrinfo(host, *args, **kwargs)

    def _check_address(sock: socket.socket, address: object) -> None:
        if (sock.family in (socket.AF_INET, socket.AF_INET6) and isinstance(address, tuple)
                and _host_bloqueado(address[0])):
            attempts.append(f"connect({address!r})")
            raise NetworkBlockedError(f"rede bloqueada nos testes unitários: {address!r}")

    def guarded_connect(self, address):  # type: ignore[no-untyped-def]
        _check_address(self, address)
        return real_connect(self, address)

    def guarded_connect_ex(self, address):  # type: ignore[no-untyped-def]
        _check_address(self, address)
        return real_connect_ex(self, address)

    monkeypatch.setattr(requests.adapters.HTTPAdapter, "send", guarded_send)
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


@pytest.fixture(autouse=True)
def _restaura_mplbackend(monkeypatch: pytest.MonkeyPatch) -> None:
    """Desfaz, em cada teste, o `MPLBACKEND=Agg` que o `import streamlit` deixa no ambiente do processo."""
    if _MPLBACKEND_ORIGINAL is None:
        monkeypatch.delenv("MPLBACKEND", raising=False)
    else:
        monkeypatch.setenv("MPLBACKEND", _MPLBACKEND_ORIGINAL)


# --- PostgreSQL: um banco temporário por teste --------------------------------------------------------------------

_POSTGRES: dict[str, str | None] = {"erro": None, "servidor": None}
"""Resultado da conexão de teste feita no início da sessão (`pytest_sessionstart`)."""

_CONTADOR: list[int] = [0]


def pytest_sessionstart(session: pytest.Session) -> None:
    """Confere uma vez se o PostgreSQL dos testes aceita conexão (o resultado vai para o cabeçalho e o resumo)."""
    db = banco_do_teste()
    try:
        with connect(db, dbname=db.maintenance_dbname, autocommit=True) as con:
            _POSTGRES["servidor"] = f"{db.user}@{db.host}:{db.port} (PostgreSQL {scalar(con, 'SHOW server_version')})"
    except DatabaseError as exc:
        _POSTGRES["erro"] = f"{db.user}@{db.host}:{db.port}: {str(exc).strip().splitlines()[0]}"


def pytest_report_header(config: pytest.Config) -> str:
    """Mostra no cabeçalho do pytest qual PostgreSQL os testes usam, ou por que ele está indisponível."""
    if _POSTGRES["erro"]:
        return f"PostgreSQL INDISPONÍVEL ({_POSTGRES['erro']}): os testes que usam banco vão falhar"
    return f"PostgreSQL dos testes: {_POSTGRES['servidor']}; bancos temporários {PREFIXO}_*"


def pytest_terminal_summary(terminalreporter: Any, exitstatus: int, config: pytest.Config) -> None:
    """Repete, no fim, o aviso de PostgreSQL indisponível com a orientação de configuração."""
    if _POSTGRES["erro"]:
        terminalreporter.write_sep("=", "PostgreSQL indisponível", red=True)
        terminalreporter.write_line(
            f"Não foi possível conectar ao PostgreSQL ({_POSTGRES['erro']}). Os testes que usam banco falharam por "
            "isso. Inicie o servidor e configure PGHOST, PGPORT, PGUSER e PGPASSWORD no .env (modelo: .env.example; "
            "o usuário precisa da permissão CREATEDB) e rode `make test` de novo."
        )


def pytest_sessionfinish(session: pytest.Session, exitstatus: int) -> None:
    """Apaga os bancos compartilhados (`tests.db_support.banco_compartilhado`) criados por esta sessão."""
    if _POSTGRES["erro"]:
        return
    db = banco_do_teste()
    with connect(db, dbname=db.maintenance_dbname, autocommit=True) as con:
        for (banco,) in fetch_all(con, "SELECT datname FROM pg_database WHERE datname LIKE %s",
                                  [f"{PREFIXO}_{os.getpid()}_env".replace("_", r"\_") + "%"]):
            con.execute(f'DROP DATABASE IF EXISTS "{banco}" WITH (FORCE)')


@pytest.fixture(autouse=True)
def _banco_temporario(monkeypatch: pytest.MonkeyPatch) -> Iterator[str]:
    """Põe em `PGDATABASE` o nome de um banco exclusivo do teste e, no fim, apaga esse banco e seus irmãos.

    O banco só é criado se o teste usar banco (a camada silver ou `tests.db_support.abrir` o criam). A limpeza usa
    uma conexão ao banco de manutenção; se o PostgreSQL estiver indisponível, nenhum banco pode ter sido criado.
    """
    _CONTADOR[0] += 1
    nome = f"{PREFIXO}_{os.getpid()}_{_CONTADOR[0]}"
    monkeypatch.setenv("PGDATABASE", nome)
    db = banco_do_teste()  # fixado antes do teste: ele pode trocar as variáveis PG* (desfeitas só depois daqui)
    yield nome
    if _POSTGRES["erro"]:
        return
    with connect(db, dbname=db.maintenance_dbname, autocommit=True) as con:
        for (banco,) in fetch_all(con, "SELECT datname FROM pg_database WHERE datname = %s OR datname LIKE %s",
                                  [nome, nome.replace("_", r"\_") + r"\_%"]):
            con.execute(f'DROP DATABASE IF EXISTS "{banco}" WITH (FORCE)')
