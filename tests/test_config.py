"""Testes de `src.config`: carregamento tipado, resolução de caminhos e validação de chaves."""

from __future__ import annotations

import dataclasses
import os
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src.config import REQUIRED_SOURCE_IDS, Config, ConfigError, load_config
from tests.conftest import PROJECT_ROOT


def test_config_do_repositorio_carrega() -> None:
    config = load_config(PROJECT_ROOT / "config.yaml")

    assert isinstance(config, Config)
    assert config.root == PROJECT_ROOT
    assert config.paths.data == PROJECT_ROOT / "data"
    assert config.paths.bronze == PROJECT_ROOT / "data" / "bronze"
    assert config.paths.logs == PROJECT_ROOT / "data" / "logs"
    assert config.database.host == (os.environ.get("PGHOST") or "localhost")
    assert config.database.port == int(os.environ.get("PGPORT") or 5432)
    assert config.database.user == (os.environ.get("PGUSER") or "postgres")
    assert config.database.dbname == os.environ["PGDATABASE"]  # banco temporário do teste (conftest)
    assert config.log_file == PROJECT_ROOT / "data" / "logs" / "pipeline.log"
    assert config.paths.benchmarks == PROJECT_ROOT / "data" / "benchmarks"
    assert config.http.max_workers >= 1
    assert [s.id for s in config.sources] == list(REQUIRED_SOURCE_IDS)


def test_caminhos_relativos_resolvidos_contra_diretorio_do_config(config_file: Path, tmp_path: Path) -> None:
    config = load_config(config_file)

    assert config.root == tmp_path.resolve()
    assert all(p.is_absolute() for p in dataclasses.astuple(config.paths))


def test_caminho_absoluto_e_preservado(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any], tmp_path: Path
) -> None:
    absolute = tmp_path / "outro" / "relatorios"
    base_config["paths"]["reports"] = str(absolute)

    assert load_config(write_config(base_config)).paths.reports == absolute


# --- Seção database (PostgreSQL) ----------------------------------------------------------------------------------


def test_database__variaveis_pg_tem_precedencia_sobre_a_secao(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("PGHOST", "servidor.lab")
    monkeypatch.setenv("PGPORT", "5433")
    monkeypatch.setenv("PGDATABASE", "outro_banco")
    monkeypatch.setenv("PGUSER", "aluno")

    db = load_config(write_config(base_config)).database

    assert (db.host, db.port, db.dbname, db.user) == ("servidor.lab", 5433, "outro_banco", "aluno")
    assert db.label == "postgresql://aluno@servidor.lab:5433/outro_banco"  # sem senha


def test_database__variavel_vazia_nao_sobrepoe_a_secao(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    for variavel in ("PGHOST", "PGPORT", "PGDATABASE", "PGUSER"):
        monkeypatch.setenv(variavel, "  ")
    base_config["database"]["dbname"] = "da_secao"

    db = load_config(write_config(base_config)).database

    assert (db.host, db.port, db.dbname, db.user) == ("localhost", 5432, "da_secao", "postgres")


def test_database__senha_no_arquivo_e_recusada(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any]
) -> None:
    base_config["database"]["password"] = "segredo"

    with pytest.raises(ConfigError, match=r"'database\.password'.*PGPASSWORD"):
        load_config(write_config(base_config))


@pytest.mark.parametrize("porta", ["0", "70000", "abc"])
def test_database__porta_invalida_no_ambiente(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any], monkeypatch: pytest.MonkeyPatch,
    porta: str,
) -> None:
    monkeypatch.setenv("PGPORT", porta)

    with pytest.raises(ConfigError, match=r"'database\.port'"):
        load_config(write_config(base_config))


def test_database__config_do_repositorio_nao_tem_senha() -> None:
    texto = (PROJECT_ROOT / "config.yaml").read_text(encoding="utf-8")

    assert "password" not in texto.split("\ndatabase:", 1)[1].split("\nlogging:", 1)[0]


def test_tipos_http(config_file: Path) -> None:
    http = load_config(config_file).http

    assert isinstance(http.timeout, float) and http.timeout == 5.0
    assert isinstance(http.max_workers, int) and http.max_workers == 2
    assert http.max_retries == 1
    assert http.backoff_base == pytest.approx(0.1)


def test_config_e_congelada(config_file: Path) -> None:
    config = load_config(config_file)

    with pytest.raises(dataclasses.FrozenInstanceError):
        config.paths = config.paths  # type: ignore[misc]


@pytest.mark.parametrize(
    "secao, chave",
    [
        ("paths", "data"),
        ("paths", "bronze"),
        ("paths", "logs"),
        ("database", "maintenance_dbname"),
        ("database", "connect_timeout"),
        ("paths", "benchmarks"),
        ("http", "timeout"),
        ("http", "max_workers"),
        ("http", "max_retries"),
        ("http", "backoff_base"),
        ("http", "backoff_max"),
        ("http", "user_agent"),
        ("benchmark", "repetitions"),
        ("logging", "level"),
        ("logging", "filename"),
        ("project", "name"),
    ],
)
def test_chave_obrigatoria_ausente_nomeia_a_chave(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any], secao: str, chave: str
) -> None:
    del base_config[secao][chave]

    with pytest.raises(ConfigError, match=rf"'{secao}\.{chave}'"):
        load_config(write_config(base_config))


@pytest.mark.parametrize("secao", ["project", "paths", "logging", "http", "benchmark", "sources"])
def test_secao_obrigatoria_ausente(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any], secao: str
) -> None:
    del base_config[secao]

    with pytest.raises(ConfigError, match=rf"'{secao}'"):
        load_config(write_config(base_config))


@pytest.mark.parametrize(
    "secao, chave, valor",
    [
        ("http", "max_workers", 0),
        ("http", "max_workers", "4"),
        ("http", "max_workers", True),
        ("http", "max_retries", -1),
        ("http", "timeout", 0),
        ("http", "backoff_base", "rápido"),
        ("logging", "level", "VERBOSO"),
        ("logging", "filename", "sub/pipeline.log"),
        ("database", "maintenance_dbname", ""),
        ("database", "connect_timeout", 0),
    ],
)
def test_valor_invalido_nomeia_a_chave(
    write_config: Callable[[dict[str, Any]], Path],
    base_config: dict[str, Any],
    secao: str,
    chave: str,
    valor: Any,
) -> None:
    base_config[secao][chave] = valor

    with pytest.raises(ConfigError, match=rf"'{secao}\.{chave}'"):
        load_config(write_config(base_config))


def test_arquivo_inexistente(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="não encontrado"):
        load_config(tmp_path / "nao_existe.yaml")


def test_yaml_invalido(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text("paths: [sem fechar\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="YAML inválido"):
        load_config(path)


def test_topo_nao_mapeamento(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text("- um\n- dois\n", encoding="utf-8")

    with pytest.raises(ConfigError, match="mapeamento"):
        load_config(path)


def test_sources_vazia_falta_fonte_obrigatoria(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any]
) -> None:
    base_config["sources"] = {}

    with pytest.raises(ConfigError, match=r"'sources\.ibge_municipios'"):
        load_config(write_config(base_config))


def test_sources_preserva_ordem_e_e_congelada(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any]
) -> None:
    base_config["sources"] = dict(reversed(list(base_config["sources"].items())))

    sources = load_config(write_config(base_config)).sources

    assert [s.id for s in sources] == list(reversed(REQUIRED_SOURCE_IDS))
    with pytest.raises(dataclasses.FrozenInstanceError):
        sources[0].url = "https://outra"  # type: ignore[misc]


def test_sources_invalida(write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any]) -> None:
    base_config["sources"] = ["lista", "não", "mapeamento"]

    with pytest.raises(ConfigError, match="'sources'"):
        load_config(write_config(base_config))


# --- Casos de borda adicionados pelo tester (change setup-projeto) ---------------------------------------
# Cenário "Configuração válida": tipos, caminhos relativos x absolutos, independência do diretório corrente.
# Cenário "Chave obrigatória ausente": arquivo inexistente/malformado, tipos errados, valores nulos.


def test_execucao_pipeline__configuracao_valida__objeto_tipado(config_file: Path) -> None:
    config = load_config(config_file)

    assert isinstance(config.root, Path)
    assert isinstance(config.project_name, str) and config.project_name == "teste"
    assert all(isinstance(p, Path) for p in dataclasses.astuple(config.paths))
    assert isinstance(config.http.max_retries, int) and not isinstance(config.http.max_retries, bool)
    assert isinstance(config.http.backoff_base, float)
    assert isinstance(config.sources, tuple)


def test_caminhos_independem_do_diretorio_corrente(
    config_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    outro = tmp_path / "outro_cwd"
    outro.mkdir()
    monkeypatch.chdir(outro)

    config = load_config(config_file)

    assert config.paths.data == tmp_path.resolve() / "data"
    assert outro not in config.paths.reports.parents


def test_caminho_do_config_relativo_ao_cwd(config_file: Path, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)

    config = load_config("config.yaml")

    assert config.root == tmp_path.resolve()
    assert config.root.is_absolute()
    assert config.paths.logs == tmp_path.resolve() / "data" / "logs"


def test_caminho_relativo_com_ponto_ponto_e_normalizado(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any], tmp_path: Path
) -> None:
    base_config["paths"]["bronze"] = "../compartilhado/bronze"

    bronze = load_config(write_config(base_config)).paths.bronze

    assert bronze == tmp_path.resolve().parent / "compartilhado" / "bronze"
    assert ".." not in bronze.parts


def test_utf8_com_acentos_nos_valores(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any], tmp_path: Path
) -> None:
    base_config["project"]["name"] = "Saneamento e mortalidade — Pará (município, ação)"
    base_config["paths"]["bronze"] = "dados/bronze_município"
    base_config["sources"]["sinisa2023"]["expected_member"] = "Água - Base Municipal/SINISA_AGUA_Indicadores.xlsx"

    config = load_config(write_config(base_config))

    assert config.project_name == "Saneamento e mortalidade — Pará (município, ação)"
    assert config.paths.bronze == tmp_path.resolve() / "dados" / "bronze_município"
    sinisa = next(s for s in config.sources if s.id == "sinisa2023")
    assert sinisa.expected_member is not None and sinisa.expected_member.startswith("Água - Base Municipal/")


def test_utf8_com_bom_e_aceito(tmp_path: Path, base_config: dict[str, Any]) -> None:
    import yaml

    base_config["project"]["name"] = "Pará"
    path = tmp_path / "config.yaml"
    path.write_text(yaml.safe_dump(base_config, allow_unicode=True), encoding="utf-8-sig")

    assert load_config(path).project_name == "Pará"


def test_arquivo_fora_de_utf8_vira_config_error(tmp_path: Path, base_config: dict[str, Any]) -> None:
    """Um config.yaml salvo em Latin-1 (acentos) deve gerar ConfigError, não UnicodeDecodeError."""
    import yaml

    base_config["project"]["name"] = "Pará"
    path = tmp_path / "config.yaml"
    # caracteres sem equivalente em Latin-1 (Σ e travessões dos textos da seção dashboard) viram "?"; o "á" de
    # "Pará" continua em Latin-1 (0xE1), que não é UTF-8 válido
    path.write_bytes(yaml.safe_dump(base_config, allow_unicode=True).encode("latin-1", errors="replace"))

    with pytest.raises(ConfigError):
        load_config(path)


def test_arquivo_vazio(tmp_path: Path) -> None:
    path = tmp_path / "config.yaml"
    path.write_text("", encoding="utf-8")

    with pytest.raises(ConfigError, match="mapeamento"):
        load_config(path)


def test_diretorio_no_lugar_do_arquivo(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="não encontrado"):
        load_config(tmp_path)


@pytest.mark.parametrize(
    "conteudo",
    [
        "paths: [sem fechar\n",
        "paths:\n  data: data\n bronze: x\n",  # indentação inconsistente
        "paths: {data: data\n",
        "chave: 'aspas sem fechar\n",
        "\tpaths: data\n",  # tab não é indentação válida em YAML
    ],
)
def test_yaml_malformado_variantes(tmp_path: Path, conteudo: str) -> None:
    path = tmp_path / "config.yaml"
    path.write_text(conteudo, encoding="utf-8")

    with pytest.raises(ConfigError, match="YAML inválido"):
        load_config(path)


def test_chave_com_valor_nulo_conta_como_ausente(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any]
) -> None:
    base_config["paths"]["reports"] = None

    with pytest.raises(ConfigError, match=r"ausente.*'paths\.reports'"):
        load_config(write_config(base_config))


@pytest.mark.parametrize("secao, valor", [("paths", "data"), ("http", [1, 2]), ("logging", 3), ("project", "x")])
def test_secao_com_tipo_errado(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any], secao: str, valor: Any
) -> None:
    base_config[secao] = valor

    with pytest.raises(ConfigError, match=rf"'{secao}' deve ser um mapeamento"):
        load_config(write_config(base_config))


@pytest.mark.parametrize(
    "secao, chave, valor",
    [
        ("paths", "reports", 123),
        ("database", "connect_timeout", "10"),
        ("paths", "data", ["data"]),
        ("paths", "logs", "   "),
        ("project", "name", ""),
        ("project", "name", 42),
        ("http", "timeout", "60"),
        ("http", "timeout", -1.5),
        ("http", "timeout", True),
        ("http", "backoff_base", 0),
        ("http", "max_retries", 1.5),
        ("http", "max_retries", False),
        ("http", "max_workers", 2.0),
        ("logging", "level", 10),
        ("logging", "filename", "../fora.log"),
    ],
)
def test_tipo_errado_nomeia_a_chave(
    write_config: Callable[[dict[str, Any]], Path],
    base_config: dict[str, Any],
    secao: str,
    chave: str,
    valor: Any,
) -> None:
    base_config[secao][chave] = valor

    with pytest.raises(ConfigError, match=rf"'{secao}\.{chave}'"):
        load_config(write_config(base_config))


@pytest.mark.parametrize("chave", ["timeout", "backoff_base"])
@pytest.mark.parametrize("valor", [float("nan"), float("inf")])
def test_numero_nao_finito_e_recusado(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any], chave: str, valor: float
) -> None:
    """`.nan`/`.inf` são floats válidos em YAML, mas não são "número > 0" utilizável como espera/timeout."""
    base_config["http"][chave] = valor

    with pytest.raises(ConfigError, match=rf"'http\.{chave}'"):
        load_config(write_config(base_config))


def test_limites_minimos_aceitos(write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any]) -> None:
    base_config["http"].update({"max_workers": 1, "max_retries": 0, "timeout": 0.5, "backoff_base": 0.01})

    http = load_config(write_config(base_config)).http

    assert (http.max_workers, http.max_retries, http.timeout, http.backoff_base) == (1, 0, 0.5, 0.01)


def test_nivel_de_log_normalizado_para_maiusculas(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any]
) -> None:
    base_config["logging"]["level"] = " debug "

    assert load_config(write_config(base_config)).logging.level == "DEBUG"


def test_fonte_com_parametros_que_nao_sao_mapeamento(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any]
) -> None:
    base_config["sources"] = {"ibge_municipios": "https://exemplo"}

    with pytest.raises(ConfigError, match=r"'sources\.ibge_municipios'"):
        load_config(write_config(base_config))


def test_chave_obrigatoria_ausente_no_config_do_repositorio_copiado(tmp_path: Path) -> None:
    """Remove `database.maintenance_dbname` de uma cópia do config.yaml real (com comentários) e confere a mensagem."""
    original = (PROJECT_ROOT / "config.yaml").read_text(encoding="utf-8")
    sem_banco = "\n".join(line for line in original.splitlines()
                           if not line.strip().startswith("maintenance_dbname:"))
    assert sem_banco != original
    path = tmp_path / "config.yaml"
    path.write_text(sem_banco, encoding="utf-8")

    with pytest.raises(ConfigError, match=r"'database\.maintenance_dbname'"):
        load_config(path)


def test_arquivo_sem_permissao_de_leitura_vira_config_error(config_file: Path) -> None:
    import os

    if os.geteuid() == 0:
        pytest.skip("root lê o arquivo mesmo sem permissão; cenário de OSError não reproduzível")
    config_file.chmod(0o000)
    try:
        with pytest.raises(ConfigError, match="não foi possível ler"):
            load_config(config_file)
    finally:
        config_file.chmod(0o644)
