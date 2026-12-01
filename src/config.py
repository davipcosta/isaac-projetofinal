"""Carregamento e validação do `config.yaml` do pipeline.

Todos os parâmetros do pipeline (caminhos, HTTP, paralelismo, benchmark, notebooks, fontes) vêm de um único arquivo
YAML. Este módulo o converte em dataclasses congeladas, resolve os caminhos relativos contra o diretório do
arquivo (raiz do projeto) e valida as chaves obrigatórias, levantando `ConfigError` com o nome da chave
ausente ou inválida.
"""

from __future__ import annotations

import logging
import math
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

logger = logging.getLogger(__name__)

_LOG_LEVELS: frozenset[str] = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})

REQUIRED_SOURCE_IDS: tuple[str, ...] = (
    "ibge_municipios",
    "censo2022_agua",
    "censo2022_esgoto",
    "rc_obitos",
    "rc_nascidos",
    "sinisa2023",
)
"""Ids de fonte que o `config.yaml` deve declarar em `sources` (as camadas dependem deles)."""

SOURCE_FORMATS: frozenset[str] = frozenset({"sidra_json", "json", "zip"})
"""Formatos de arquivo bruto aceitos (cada um tem sua checagem estrutural na Bronze)."""

YEAR_PLACEHOLDER: str = "{ano}"
"""Marcador substituído pelo ano na URL e no nome do arquivo das fontes com `years`."""

_SOURCE_ID_RE = re.compile(r"^[a-z0-9_]+$")
_URL_SCHEMES: frozenset[str] = frozenset({"http", "https"})
_MIN_YEAR, _MAX_YEAR = 1000, 9999


class ConfigError(Exception):
    """Configuração ausente, malformada ou com chave obrigatória faltando/inválida."""


@dataclass(frozen=True)
class PathsConfig:
    """Caminhos absolutos usados pelo pipeline.

    Attributes:
        data: Diretório raiz dos dados gerados (fora do versionamento).
        bronze: Diretório dos arquivos brutos da camada Bronze.
        logs: Diretório dos arquivos de log.
        warehouse: Arquivo do banco DuckDB (schemas `silver` e `gold`).
        benchmarks: Diretório dos resultados de benchmark (por exemplo, o da coleta da Bronze).
    """

    data: Path
    bronze: Path
    logs: Path
    warehouse: Path
    benchmarks: Path


@dataclass(frozen=True)
class LoggingConfig:
    """Parâmetros do logging.

    Attributes:
        level: Nível mínimo registrado (`DEBUG`, `INFO`, `WARNING`, `ERROR` ou `CRITICAL`).
        filename: Nome do arquivo de log, gravado dentro de `PathsConfig.logs`.
    """

    level: str
    filename: str


@dataclass(frozen=True)
class HttpConfig:
    """Parâmetros de acesso HTTP e de paralelismo dos downloads.

    Attributes:
        timeout: Tempo máximo por requisição, em segundos.
        max_workers: Número de threads do download paralelo.
        max_retries: Novas tentativas após a primeira falha transitória.
        backoff_base: Base, em segundos, da espera exponencial entre tentativas.
        backoff_max: Teto, em segundos, de qualquer espera entre tentativas (inclusive `Retry-After`).
        user_agent: Valor do cabeçalho `User-Agent` enviado às fontes.
    """

    timeout: float
    max_workers: int
    max_retries: int
    backoff_base: float
    backoff_max: float
    user_agent: str


@dataclass(frozen=True)
class BenchmarkConfig:
    """Parâmetros do benchmark de coleta da Bronze (`python -m src.bronze.benchmark`).

    Attributes:
        repetitions: Repetições de cada configuração de workers; o tempo reportado é a mediana.
    """

    repetitions: int


@dataclass(frozen=True)
class NotebooksConfig:
    """Notebooks de camada executados por `python -m src.utils.notebooks` (`make notebooks`).

    Attributes:
        camadas: Caminhos absolutos dos notebooks, na ordem de execução.
        timeout: Tempo máximo de execução de cada célula, em segundos.
    """

    camadas: tuple[Path, ...]
    timeout: int


@dataclass(frozen=True)
class SourceConfig:
    """Fonte de dados declarada em `sources`.

    Attributes:
        id: Identificador da fonte (chave em `sources`; também o nome do subdiretório na Bronze).
        agency: Órgão produtor.
        description: O que a fonte contém.
        url: URL de download; contém `{ano}` quando a fonte tem `years`.
        format: Formato do arquivo bruto (`sidra_json`, `json` ou `zip`).
        filename: Nome do arquivo na Bronze; contém `{ano}` quando a fonte tem `years`.
        license: Licença ou termos de uso.
        page: Página pública da fonte (documentação/metadados).
        years: Anos coletados (um arquivo por ano); vazio quando a fonte é um arquivo único.
        expected_member: Caminho completo do membro que o zip deve conter (só para `format: zip`).
    """

    id: str
    agency: str
    description: str
    url: str
    format: str
    filename: str
    license: str
    page: str
    years: tuple[int, ...] = ()
    expected_member: str | None = None


@dataclass(frozen=True)
class Config:
    """Configuração completa e validada do pipeline.

    Attributes:
        root: Raiz do projeto (diretório do `config.yaml`).
        project_name: Nome do projeto.
        paths: Caminhos absolutos.
        logging: Parâmetros de logging.
        http: Parâmetros de HTTP e paralelismo.
        benchmark: Parâmetros do benchmark de coleta.
        notebooks: Notebooks de camada e seu timeout.
        sources: Fontes de dados, na ordem em que aparecem no arquivo.
    """

    root: Path
    project_name: str
    paths: PathsConfig
    logging: LoggingConfig
    http: HttpConfig
    benchmark: BenchmarkConfig
    notebooks: NotebooksConfig
    sources: tuple[SourceConfig, ...]

    @property
    def log_file(self) -> Path:
        """Caminho absoluto do arquivo de log."""
        return self.paths.logs / self.logging.filename


def load_config(path: str | Path) -> Config:
    """Lê, valida e converte o `config.yaml` em um objeto `Config`.

    Args:
        path: Caminho do arquivo de configuração.

    Returns:
        A configuração validada, com caminhos absolutos resolvidos contra o diretório do arquivo.

    Raises:
        ConfigError: Se o arquivo não existir, não for YAML válido ou faltar/for inválida alguma chave
            obrigatória (a mensagem nomeia a chave, por exemplo `paths.warehouse`).
    """
    config_path = Path(path).resolve()
    raw = _read_yaml(config_path)
    root = config_path.parent
    config = Config(
        root=root,
        project_name=_str(_section(raw, "project"), "name", "project"),
        paths=_parse_paths(_section(raw, "paths"), root),
        logging=_parse_logging(_section(raw, "logging")),
        http=_parse_http(_section(raw, "http")),
        benchmark=_parse_benchmark(_section(raw, "benchmark")),
        notebooks=_parse_notebooks(_section(raw, "notebooks"), root),
        sources=_parse_sources(_section(raw, "sources")),
    )
    logger.debug("Configuração carregada de %s", config_path)
    return config


def _read_yaml(config_path: Path) -> Mapping[str, Any]:
    """Lê o arquivo YAML e garante que o topo é um mapeamento."""
    if not config_path.is_file():
        raise ConfigError(f"Arquivo de configuração não encontrado: {config_path}")
    try:
        with config_path.open(encoding="utf-8") as handle:
            raw = yaml.safe_load(handle)
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{config_path} não está codificado em UTF-8 ({exc})") from exc
    except OSError as exc:
        raise ConfigError(f"não foi possível ler {config_path} ({exc})") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML inválido em {config_path}: {exc}") from exc
    if not isinstance(raw, Mapping):
        raise ConfigError(f"O topo de {config_path} deve ser um mapeamento de chaves")
    return raw


def _require(mapping: Mapping[str, Any], key: str, prefix: str) -> Any:
    """Devolve `mapping[key]` ou levanta `ConfigError` nomeando a chave completa."""
    full_key = f"{prefix}.{key}" if prefix else key
    if key not in mapping or mapping[key] is None:
        raise ConfigError(f"Chave obrigatória ausente no config: '{full_key}'")
    return mapping[key]


def _section(raw: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    """Devolve a seção `name` do topo, exigindo que seja um mapeamento."""
    value = _require(raw, name, "")
    if not isinstance(value, Mapping):
        raise ConfigError(f"A chave '{name}' deve ser um mapeamento")
    return value


def _str(section: Mapping[str, Any], key: str, prefix: str) -> str:
    """Lê uma string não vazia."""
    value = _require(section, key, prefix)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"A chave '{prefix}.{key}' deve ser um texto não vazio")
    return value.strip()


def _int(section: Mapping[str, Any], key: str, prefix: str, minimum: int) -> int:
    """Lê um inteiro (não booleano) maior ou igual a `minimum`."""
    value = _require(section, key, prefix)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ConfigError(f"A chave '{prefix}.{key}' deve ser um inteiro >= {minimum}, recebido: {value!r}")
    return value


def _positive_float(section: Mapping[str, Any], key: str, prefix: str) -> float:
    """Lê um número (int ou float, não booleano) finito e estritamente positivo (recusa `.nan` e `.inf`)."""
    value = _require(section, key, prefix)
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value) or value <= 0:
        raise ConfigError(f"A chave '{prefix}.{key}' deve ser um número finito > 0, recebido: {value!r}")
    return float(value)


def _path(section: Mapping[str, Any], key: str, root: Path) -> Path:
    """Lê um caminho e o resolve contra a raiz do projeto quando relativo."""
    candidate = Path(_str(section, key, "paths"))
    return candidate if candidate.is_absolute() else (root / candidate).resolve()


def _parse_paths(section: Mapping[str, Any], root: Path) -> PathsConfig:
    """Converte a seção `paths`."""
    return PathsConfig(
        data=_path(section, "data", root),
        bronze=_path(section, "bronze", root),
        logs=_path(section, "logs", root),
        warehouse=_path(section, "warehouse", root),
        benchmarks=_path(section, "benchmarks", root),
    )


def _parse_logging(section: Mapping[str, Any]) -> LoggingConfig:
    """Converte a seção `logging`, validando o nível."""
    level = _str(section, "level", "logging").upper()
    if level not in _LOG_LEVELS:
        raise ConfigError(f"A chave 'logging.level' deve ser um de {sorted(_LOG_LEVELS)}, recebido: {level!r}")
    filename = _str(section, "filename", "logging")
    if Path(filename).name != filename:
        raise ConfigError(f"A chave 'logging.filename' deve ser só um nome de arquivo, recebido: {filename!r}")
    return LoggingConfig(level=level, filename=filename)


def _parse_http(section: Mapping[str, Any]) -> HttpConfig:
    """Converte a seção `http`, exigindo `backoff_max >= backoff_base`."""
    backoff_base = _positive_float(section, "backoff_base", "http")
    backoff_max = _positive_float(section, "backoff_max", "http")
    if backoff_max < backoff_base:
        raise ConfigError(
            f"A chave 'http.backoff_max' ({backoff_max}) deve ser >= 'http.backoff_base' ({backoff_base})"
        )
    return HttpConfig(
        timeout=_positive_float(section, "timeout", "http"),
        max_workers=_int(section, "max_workers", "http", minimum=1),
        max_retries=_int(section, "max_retries", "http", minimum=0),
        backoff_base=backoff_base,
        backoff_max=backoff_max,
        user_agent=_str(section, "user_agent", "http"),
    )


def _parse_benchmark(section: Mapping[str, Any]) -> BenchmarkConfig:
    """Converte a seção `benchmark`."""
    return BenchmarkConfig(repetitions=_int(section, "repetitions", "benchmark", minimum=1))


def _parse_notebooks(section: Mapping[str, Any], root: Path) -> NotebooksConfig:
    """Converte a seção `notebooks`: lista ordenada de `.ipynb` (sem repetição) e timeout por célula."""
    raw_paths = _require(section, "camadas", "notebooks")
    if not isinstance(raw_paths, list):
        raise ConfigError("A chave 'notebooks.camadas' deve ser uma lista de caminhos de notebooks")
    paths: list[Path] = []
    for item in raw_paths:
        if not isinstance(item, str) or not item.strip().endswith(".ipynb"):
            raise ConfigError(f"A chave 'notebooks.camadas' deve conter só caminhos '.ipynb', recebido: {item!r}")
        candidate = Path(item.strip())
        paths.append(candidate if candidate.is_absolute() else (root / candidate).resolve())
    if len(set(paths)) != len(paths):
        raise ConfigError(f"A chave 'notebooks.camadas' tem notebooks repetidos: {raw_paths!r}")
    return NotebooksConfig(camadas=tuple(paths), timeout=_int(section, "timeout", "notebooks", minimum=1))


def _parse_sources(section: Mapping[str, Any]) -> tuple[SourceConfig, ...]:
    """Converte a seção `sources`, exigindo as fontes de `REQUIRED_SOURCE_IDS`.

    Raises:
        ConfigError: Se faltar uma fonte obrigatória ou se alguma fonte for inválida.
    """
    sources: list[SourceConfig] = []
    for source_id, params in section.items():
        prefix = f"sources.{source_id}"
        if not isinstance(source_id, str) or not _SOURCE_ID_RE.match(source_id):
            raise ConfigError(f"O id de fonte '{prefix}' deve usar só letras minúsculas, dígitos e '_'")
        if not isinstance(params, Mapping):
            raise ConfigError(f"A fonte '{prefix}' deve ser um mapeamento de parâmetros")
        sources.append(_parse_source(source_id, params, prefix))
    declared = {source.id for source in sources}
    for required in REQUIRED_SOURCE_IDS:
        if required not in declared:
            raise ConfigError(f"Fonte obrigatória ausente no config: 'sources.{required}'")
    return tuple(sources)


def _parse_source(source_id: str, params: Mapping[str, Any], prefix: str) -> SourceConfig:
    """Converte e valida uma fonte (URL, formato, anos, nome de arquivo e membro esperado do zip)."""
    source_format = _str(params, "format", prefix)
    if source_format not in SOURCE_FORMATS:
        raise ConfigError(
            f"A chave '{prefix}.format' deve ser um de {sorted(SOURCE_FORMATS)}, recebido: {source_format!r}"
        )
    years = _parse_years(params, prefix)
    url = _url(params, "url", prefix)
    filename = _str(params, "filename", prefix)
    for key, value in (("url", url), ("filename", filename)):
        if bool(years) != (YEAR_PLACEHOLDER in value):
            expected = "deve conter" if years else "só pode conter"
            raise ConfigError(
                f"A chave '{prefix}.{key}' {expected} '{YEAR_PLACEHOLDER}' "
                f"{'quando' if years else 'se'} a fonte declara 'years'"
            )
    _check_filename(filename.replace(YEAR_PLACEHOLDER, "0000"), f"{prefix}.filename")
    return SourceConfig(
        id=source_id,
        agency=_str(params, "agency", prefix),
        description=_str(params, "description", prefix),
        url=url,
        format=source_format,
        filename=filename,
        license=_str(params, "license", prefix),
        page=_url(params, "page", prefix),
        years=years,
        expected_member=_parse_expected_member(params, source_format, prefix),
    )


def _url(section: Mapping[str, Any], key: str, prefix: str) -> str:
    """Lê uma URL HTTP(S) não vazia."""
    value = _str(section, key, prefix)
    parts = urlsplit(value)
    if parts.scheme not in _URL_SCHEMES or not parts.netloc:
        raise ConfigError(f"A chave '{prefix}.{key}' deve ser uma URL http(s), recebido: {value!r}")
    return value


def _parse_years(params: Mapping[str, Any], prefix: str) -> tuple[int, ...]:
    """Lê `years` (opcional): lista não vazia de anos inteiros de 4 dígitos, sem repetição."""
    raw_years = params.get("years")
    if raw_years is None:
        return ()
    key = f"{prefix}.years"
    if not isinstance(raw_years, list) or not raw_years:
        raise ConfigError(f"A chave '{key}' deve ser uma lista não vazia de anos")
    for year in raw_years:
        if isinstance(year, bool) or not isinstance(year, int) or not _MIN_YEAR <= year <= _MAX_YEAR:
            raise ConfigError(f"A chave '{key}' deve conter só anos inteiros de 4 dígitos, recebido: {year!r}")
    if len(set(raw_years)) != len(raw_years):
        raise ConfigError(f"A chave '{key}' tem anos repetidos: {raw_years!r}")
    return tuple(raw_years)


def _check_filename(filename: str, key: str) -> None:
    """Exige um nome de arquivo simples (sem diretórios, sem `..`, sem começar com ponto)."""
    if Path(filename).name != filename or filename.startswith(".") or "\\" in filename:
        raise ConfigError(f"A chave '{key}' deve ser só um nome de arquivo, recebido: {filename!r}")


def _parse_expected_member(params: Mapping[str, Any], source_format: str, prefix: str) -> str | None:
    """Lê `expected_member`: obrigatório para `zip` e proibido nos demais formatos."""
    if source_format == "zip":
        return _str(params, "expected_member", prefix)
    if params.get("expected_member") is not None:
        raise ConfigError(f"A chave '{prefix}.expected_member' só se aplica a fontes com 'format: zip'")
    return None
