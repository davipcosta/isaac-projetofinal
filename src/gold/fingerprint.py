"""Impressão digital da Gold e reprodução do zero: `python -m src.gold.fingerprint {--gravar-referencia|--reproduzir}`.

**Impressão digital** (decisão 50 de `lauda/09_registro_decisoes.md`): um sha256 por tabela do esquema `gold` e um
sha256 global, sobre uma serialização canônica do conteúdo (e não sobre os arquivos do servidor, que mudam com
metadados internos mesmo com o mesmo conteúdo):

- tabelas: `information_schema.tables` com `table_schema = 'gold'`, em ordem alfabética;
- colunas: `pg_attribute`, na ordem de declaração, com o tipo do catálogo (`format_type`) traduzido para o vocabulário
  canônico (`character varying`/`text` → `VARCHAR`, `numeric(p,s)` → `DECIMAL(p,s)`, `integer` → `INTEGER`,
  `smallint` → `SMALLINT`; decisão 75); cabeçalho = `json.dumps([[nome, tipo], …])`;
- linhas: `SELECT <colunas> … ORDER BY <colunas da PK>`, cada uma como `json.dumps([valores], ensure_ascii=False)`,
  com DECIMAL → `str(Decimal)` (escala fixa do tipo, ex.: `"0.00"`), INTEGER/SMALLINT → `int`, VARCHAR → `str` e
  NULL → `null`; o JSON escapa separadores, quebras de linha e aspas, então a serialização é inequívoca;
- hash da tabela = sha256(UTF-8 de `cabecalho + "\\n" + "\\n".join(linhas)`);
- hash global = sha256(UTF-8 de `json.dumps([[tabela, hash], …])`).

Tabela do esquema `gold` sem PK, ou coluna de tipo fora de {DECIMAL, INTEGER, SMALLINT, VARCHAR}, interrompem o cálculo
com `FingerprintError` que nomeia a tabela ou a coluna. A versão do PostgreSQL, a data/hora e o sha256 do
`manifest.json` da Bronze vão para o arquivo, mas ficam fora do hash. Como o vocabulário e a serialização não dependem
do banco, a mesma Gold tem o mesmo hash que tinha quando o projeto usava DuckDB (decisão 75).

A camada gold (`src.gold.run`) grava a impressão digital em `<paths.reports>/<reproducao.impressao_digital>` ao fim de
cada execução bem-sucedida. Este módulo também é a linha de comando da reprodução:

- `--gravar-referencia`: calcula a impressão digital do banco atual e grava a referência versionada
  (`reproducao.referencia`, `lauda/reproducao.json`) com os hashes e o sha256 de cada arquivo da Bronze do manifesto;
- `--reproduzir` (`make reproduce`): confere o sha256 de cada arquivo da Bronze contra a referência (se a fonte mudou,
  para **antes de apagar qualquer coisa**), apaga os esquemas `silver` e `gold` do banco, os relatórios das camadas e
  a impressão digital anterior
  (preserva a Bronze, os benchmarks e os logs), roda `python -m src.pipeline --camadas silver gold`, recalcula a
  impressão digital em processo e a compara com a referência, listando as tabelas divergentes.

Códigos de saída: 0 (sucesso; na reprodução, hash global idêntico), 1 (falha ou divergência), 2 (argumentos inválidos).
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import subprocess
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import Decimal
from pathlib import Path
from typing import Any

from src.bronze.manifest import load_manifest, manifest_path, utc_timestamp
from src.config import Config, ConfigError, DatabaseConfig, load_config
from src.utils.db import (
    Connection,
    DatabaseError,
    connect,
    database_exists,
    drop_project_schemas,
    fetch_all,
    scalar,
    table_names,
)
from src.utils.files import atomic_write_json, display_path, sha256_file
from src.utils.logging_setup import setup_logging

# Sob `python -m src.gold.fingerprint`, `__name__` é "__main__"; `__spec__.name` mantém o nome do módulo no log.
logger = logging.getLogger(__spec__.name if __spec__ is not None else __name__)

PROJECT_ROOT: Path = Path(__file__).resolve().parents[2]
"""Raiz do código do projeto (diretório de trabalho do subprocesso do pipeline na reprodução)."""

DEFAULT_CONFIG: Path = PROJECT_ROOT / "config.yaml"
"""`config.yaml` da raiz do projeto, usado quando `--config` não é informado."""

SCHEMA: str = "gold"
"""Esquema cuja impressão digital é calculada."""

TIPOS_CANONICOS: dict[str, str] = {
    "character varying": "VARCHAR",
    "text": "VARCHAR",
    "integer": "INTEGER",
    "smallint": "SMALLINT",
}
"""Tipo do catálogo do PostgreSQL (`format_type`, sem o comprimento) → tipo canônico da serialização."""

PREFIXO_NUMERIC: str = "numeric("
"""Prefixo do tipo `numeric(p,s)` no catálogo do PostgreSQL, canonizado como `DECIMAL(p,s)`."""

TIPOS_INTEIROS: frozenset[str] = frozenset({"INTEGER", "SMALLINT"})
"""Tipos do catálogo serializados como `int`."""

TIPO_TEXTO: str = "VARCHAR"
"""Tipo do catálogo serializado como `str`."""

PREFIXO_DECIMAL: str = "DECIMAL("
"""Prefixo do tipo DECIMAL canônico (ex.: `DECIMAL(5,2)`), serializado como `str(Decimal)`."""

EXIT_OK: int = 0
EXIT_FAILURE: int = 1


class FingerprintError(RuntimeError):
    """A impressão digital não pode ser calculada (tabela sem PK, tipo não suportado, valor inesperado)."""


class ReproducaoError(RuntimeError):
    """A referência de reprodução está ausente ou malformada, ou a Bronze não confere com o manifesto."""


@dataclass(frozen=True)
class TableFingerprint:
    """Impressão digital de uma tabela.

    Attributes:
        tabela: Nome da tabela (sem o esquema).
        sha256: Hash da serialização canônica.
        linhas: Número de linhas (informativo; o conteúdo já está no hash).
    """

    tabela: str
    sha256: str
    linhas: int


@dataclass(frozen=True)
class GoldFingerprint:
    """Impressão digital do esquema `gold`.

    Attributes:
        hash_global: sha256 de `json.dumps([[tabela, hash], …])`.
        tabelas: Uma entrada por tabela, em ordem alfabética.
    """

    hash_global: str
    tabelas: tuple[TableFingerprint, ...]

    def hashes(self) -> dict[str, str]:
        """Hash de cada tabela, em ordem alfabética."""
        return {t.tabela: t.sha256 for t in self.tabelas}

    def linhas(self) -> dict[str, int]:
        """Linhas de cada tabela, em ordem alfabética."""
        return {t.tabela: t.linhas for t in self.tabelas}


# --- Serialização canônica e hashes ------------------------------------------------------------------------------


def gold_tables(con: Connection) -> list[str]:
    """Tabelas do esquema `gold`, em ordem alfabética (de `information_schema.tables`)."""
    return sorted(table_names(con, SCHEMA))


def table_columns(con: Connection, table: str) -> list[tuple[str, str]]:
    """Colunas `(nome, tipo canônico)` da tabela, na ordem de declaração, conferindo que o tipo é suportado.

    Raises:
        FingerprintError: Se alguma coluna tiver tipo fora de {DECIMAL, INTEGER, SMALLINT, VARCHAR}.
    """
    columns = [(str(name), canonical_type(str(kind))) for name, kind in fetch_all(con, """
        SELECT a.attname, format_type(a.atttypid, a.atttypmod)
        FROM pg_attribute AS a
        JOIN pg_class AS c ON c.oid = a.attrelid
        JOIN pg_namespace AS n ON n.oid = c.relnamespace
        WHERE n.nspname = %(s)s AND c.relname = %(t)s AND a.attnum > 0 AND NOT a.attisdropped
        ORDER BY a.attnum
    """, {"s": SCHEMA, "t": table})]
    for name, kind in columns:
        if not _supported(kind):
            raise FingerprintError(
                f"Coluna {SCHEMA}.{table}.{name} tem tipo {kind}, fora dos suportados pela impressão digital "
                "(DECIMAL, INTEGER, SMALLINT, VARCHAR)"
            )
    return columns


def canonical_type(kind: str) -> str:
    """Traduz o tipo do catálogo do PostgreSQL (`format_type`) para o vocabulário canônico da impressão digital.

    `character varying(7)` e `text` → `VARCHAR` (o comprimento máximo é restrição, não conteúdo), `numeric(5,2)` →
    `DECIMAL(5,2)`, `integer` → `INTEGER`, `smallint` → `SMALLINT`; qualquer outro tipo volta inalterado (e
    `table_columns` o recusa).
    """
    base = kind.split("(", 1)[0]
    if base in TIPOS_CANONICOS:
        return TIPOS_CANONICOS[base]
    if kind.startswith(PREFIXO_NUMERIC):
        return PREFIXO_DECIMAL + kind[len(PREFIXO_NUMERIC):]
    return kind


def primary_key(con: Connection, table: str) -> list[str]:
    """Colunas da PK da tabela, na ordem declarada.

    Raises:
        FingerprintError: Se a tabela não tiver PK (a ordem das linhas não seria determinística).
    """
    rows = fetch_all(con, """
        SELECT k.column_name
        FROM information_schema.table_constraints AS t
        JOIN information_schema.key_column_usage AS k
          ON k.constraint_schema = t.constraint_schema AND k.constraint_name = t.constraint_name
        WHERE t.table_schema = %(s)s AND t.table_name = %(t)s AND t.constraint_type = 'PRIMARY KEY'
        ORDER BY k.ordinal_position
    """, {"s": SCHEMA, "t": table})
    if not rows:
        raise FingerprintError(f"Tabela {SCHEMA}.{table} não tem PRIMARY KEY; a impressão digital ordena as linhas pela PK")
    return [str(row[0]) for row in rows]


def serialize_row(values: Sequence[Any], columns: Sequence[tuple[str, str]], table: str) -> str:
    """Uma linha como lista JSON (UTF-8 sem escape de acentos), com cada valor convertido pelo tipo da coluna.

    Raises:
        FingerprintError: Se um valor não for do tipo Python esperado para a coluna.
    """
    return json.dumps(
        [_serialize_value(value, name, kind, table) for value, (name, kind) in zip(values, columns, strict=True)],
        ensure_ascii=False,
    )


def table_fingerprint(con: Connection, table: str) -> TableFingerprint:
    """Calcula o sha256 da serialização canônica de uma tabela do esquema `gold`.

    Args:
        con: Conexão com o banco.
        table: Nome da tabela (sem o esquema).

    Returns:
        O hash e o número de linhas.

    Raises:
        FingerprintError: Tabela sem PK ou coluna de tipo não suportado (a mensagem nomeia o objeto).
    """
    columns = table_columns(con, table)
    order = ", ".join(_quote(column) for column in primary_key(con, table))
    select = ", ".join(_quote(name) for name, _ in columns)
    rows = fetch_all(con, f"SELECT {select} FROM {SCHEMA}.{_quote(table)} ORDER BY {order}")
    header = json.dumps([[name, kind] for name, kind in columns])
    lines = [serialize_row(row, columns, table) for row in rows]
    text = header + "\n" + "\n".join(lines)
    return TableFingerprint(table, hashlib.sha256(text.encode("utf-8")).hexdigest(), len(rows))


def global_hash(hashes: Sequence[tuple[str, str]]) -> str:
    """sha256 de `json.dumps([[tabela, hash], …])` (pares em ordem alfabética de tabela)."""
    return hashlib.sha256(json.dumps([[table, digest] for table, digest in hashes]).encode("utf-8")).hexdigest()


def compute_fingerprint(con: Connection) -> GoldFingerprint:
    """Calcula a impressão digital de todas as tabelas do esquema `gold`.

    Args:
        con: Conexão com o banco (pode ser somente leitura).

    Returns:
        Hashes por tabela (ordem alfabética) e hash global.

    Raises:
        FingerprintError: Tabela sem PK ou coluna de tipo não suportado.
    """
    tables = tuple(table_fingerprint(con, table) for table in gold_tables(con))
    return GoldFingerprint(global_hash([(t.tabela, t.sha256) for t in tables]), tables)


def fingerprint_of_database(db: DatabaseConfig) -> GoldFingerprint:
    """Abre uma sessão somente leitura no banco e calcula a impressão digital da Gold.

    Raises:
        ReproducaoError: Se o banco não existir.
        FingerprintError: Tabela sem PK ou coluna de tipo não suportado.
        DatabaseError: Sem conexão com o servidor.
    """
    if not database_exists(db):
        raise ReproducaoError(f"Banco {db.label} não existe; execute o pipeline antes")
    with connect(db, read_only=True) as con:
        return compute_fingerprint(con)


def server_version(db: DatabaseConfig) -> str | None:
    """Versão do servidor PostgreSQL (`server_version`), informativa; `None` se o banco não existir."""
    if not database_exists(db):
        return None
    with connect(db, read_only=True) as con:
        return str(scalar(con, "SHOW server_version"))


def write_fingerprint(config: Config, fingerprint: GoldFingerprint) -> Path:
    """Grava a impressão digital em `<paths.reports>/<reproducao.impressao_digital>`.

    O hash global e os hashes por tabela ficam no topo; a versão do PostgreSQL, a data/hora e o sha256 do `manifest.json`
    da Bronze ficam em `fora_do_hash` (informativos: não entram no cálculo).

    Args:
        config: Configuração validada.
        fingerprint: Impressão digital calculada.

    Returns:
        O caminho gravado.
    """
    manifest = manifest_path(config.paths.bronze)
    document = {
        **_hash_section(fingerprint),
        "fora_do_hash": {
            "postgresql_versao": server_version(config.database),
            "gerado_em_utc": utc_timestamp(),
            "manifesto_bronze_sha256": sha256_file(manifest) if manifest.is_file() else None,
        },
    }
    atomic_write_json(config.fingerprint_file, document)
    logger.info("Impressão digital da Gold: hash global %s (%d tabelas) gravada em %s", fingerprint.hash_global,
                len(fingerprint.tabelas), display_path(config.fingerprint_file, config.root))
    return config.fingerprint_file


# --- Referência versionada -------------------------------------------------------------------------------------


def bronze_hashes(config: Config) -> dict[str, str]:
    """sha256 de cada arquivo da Bronze listado no manifesto, recalculado do disco e conferido com o manifesto.

    Returns:
        Caminho relativo ao diretório da Bronze (como no manifesto) → sha256, em ordem alfabética.

    Raises:
        ReproducaoError: Se o manifesto estiver vazio ou algum arquivo faltar ou divergir do manifesto.
    """
    entries = load_manifest(manifest_path(config.paths.bronze))
    if not entries:
        raise ReproducaoError("Manifesto da Bronze ausente ou vazio; execute a camada bronze antes")
    hashes: dict[str, str] = {}
    problems: list[str] = []
    for entry in sorted(entries.values(), key=lambda item: item.path):
        file = config.paths.bronze / entry.path
        actual = sha256_file(file) if file.is_file() else None
        if actual != entry.sha256:
            problems.append(f"{entry.path} ({'ausente' if actual is None else 'sha256 diferente do manifesto'})")
        hashes[entry.path] = entry.sha256
    if problems:
        raise ReproducaoError(f"Bronze não confere com o manifesto: {'; '.join(problems)}")
    return hashes


def write_reference(config: Config) -> dict[str, Any]:
    """Grava a referência versionada (`reproducao.referencia`) a partir do banco atual e da Bronze do manifesto.

    Args:
        config: Configuração validada.

    Returns:
        O documento gravado.

    Raises:
        ReproducaoError: Banco ausente ou Bronze que não confere com o manifesto.
        FingerprintError: Tabela sem PK ou coluna de tipo não suportado.
    """
    fingerprint = fingerprint_of_database(config.database)
    document = {
        "descricao": "Referência de reprodução da Gold: hash global e por tabela da impressão digital "
                     "(src/gold/fingerprint.py) e sha256 de cada arquivo da Bronze usado para obtê-los. "
                     "Gerada por `python -m src.gold.fingerprint --gravar-referencia`; conferida por `make reproduce`.",
        **_hash_section(fingerprint),
        "bronze_sha256": bronze_hashes(config),
        "fora_do_hash": {"postgresql_versao": server_version(config.database), "gerado_em_utc": utc_timestamp()},
    }
    atomic_write_json(config.reproducao.referencia, document)
    logger.info("Referência de reprodução gravada em %s: hash global %s",
                display_path(config.reproducao.referencia, config.root), fingerprint.hash_global)
    return document


def load_reference(config: Config) -> dict[str, Any]:
    """Lê e valida a referência versionada.

    Returns:
        O documento, com `hash_global` (texto), `hashes_por_tabela` e `bronze_sha256` (mapas texto → texto).

    Raises:
        ReproducaoError: Arquivo ausente, JSON inválido ou campo obrigatório ausente/malformado.
    """
    path = config.reproducao.referencia
    shown = display_path(path, config.root)
    if not path.is_file():
        raise ReproducaoError(f"Referência de reprodução {shown} não existe; gere-a com --gravar-referencia")
    try:
        document = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise ReproducaoError(f"Referência de reprodução {shown} ilegível ({exc})") from exc
    if not isinstance(document, dict) or not isinstance(document.get("hash_global"), str):
        raise ReproducaoError(f"Referência de reprodução {shown} sem 'hash_global'")
    for key in ("hashes_por_tabela", "bronze_sha256"):
        value = document.get(key)
        if not isinstance(value, dict) or not value or not all(
                isinstance(k, str) and isinstance(v, str) for k, v in value.items()):
            raise ReproducaoError(f"Referência de reprodução {shown}: '{key}' deve ser um mapa não vazio de textos")
    return document


# --- Reprodução ------------------------------------------------------------------------------------------------


def changed_bronze(config: Config, reference: dict[str, Any]) -> list[str]:
    """Arquivos da Bronze cujo sha256 difere do registrado na referência (ou que faltam).

    Args:
        config: Configuração validada.
        reference: Referência lida por `load_reference`.

    Returns:
        Uma descrição por arquivo divergente (caminho relativo e motivo), em ordem alfabética; vazio se tudo confere.
    """
    bronze = config.paths.bronze.resolve()
    changed: list[str] = []
    for relative, expected in sorted(reference["bronze_sha256"].items()):
        file = (bronze / relative).resolve()
        if not file.is_relative_to(bronze):
            changed.append(f"{relative} (caminho fora do diretório da Bronze)")
        elif not file.is_file():
            changed.append(f"{relative} (ausente)")
        elif (actual := sha256_file(file)) != expected:
            changed.append(f"{relative} (sha256 {actual[:12]}…, referência {expected[:12]}…)")
    return changed


def reset_outputs(config: Config) -> list[Path]:
    """Apaga os esquemas `silver` e `gold` do banco, os relatórios das camadas e a impressão digital anterior.

    Preserva a Bronze, os benchmarks, os logs e o próprio banco (que pode ter sido criado por outra pessoa, como o
    administrador do laboratório): só os dois esquemas do projeto são removidos.

    Returns:
        Os arquivos efetivamente removidos.
    """
    drop_project_schemas(config.database)
    targets = (config.silver_report_file, config.gold_report_file, config.fingerprint_file)
    removed = [path for path in targets if path.is_file()]
    for path in removed:
        path.unlink()
        logger.info("Removido: %s", display_path(path, config.root))
    return removed


def run_silver_gold(config_path: Path) -> int:
    """Executa `python -m src.pipeline --camadas silver gold --config <config_path>` num subprocesso.

    Args:
        config_path: Caminho do `config.yaml` usado na reprodução.

    Returns:
        O código de saída do pipeline.
    """
    command = [sys.executable, "-m", "src.pipeline", "--camadas", "silver", "gold", "--config", str(config_path)]
    logger.info("Reconstruindo Silver e Gold do zero: python -m src.pipeline --camadas silver gold")
    return subprocess.run(command, cwd=PROJECT_ROOT, check=False).returncode  # lista fixa, sem shell


def divergent_tables(fingerprint: GoldFingerprint, reference: dict[str, Any]) -> list[str]:
    """Tabelas cujo hash difere do da referência, inclusive as ausentes de um dos lados.

    Returns:
        Uma descrição por tabela divergente, em ordem alfabética.
    """
    expected: dict[str, str] = reference["hashes_por_tabela"]
    obtained = fingerprint.hashes()
    result: list[str] = []
    for table in sorted(set(expected) | set(obtained)):
        if table not in obtained:
            result.append(f"{table} (ausente na Gold reconstruída)")
        elif table not in expected:
            result.append(f"{table} (a mais na Gold reconstruída)")
        elif obtained[table] != expected[table]:
            result.append(f"{table} (sha256 {obtained[table][:12]}…, referência {expected[table][:12]}…)")
    return result


def reproduce(config: Config, config_path: Path) -> int:
    """Reproduz a Gold do zero sobre a Bronze versionada e a compara com a referência.

    Args:
        config: Configuração validada.
        config_path: Caminho do `config.yaml` (repassado ao pipeline).

    Returns:
        `EXIT_OK` se o hash global for idêntico ao da referência; `EXIT_FAILURE` se a fonte mudou (nada é apagado), se
        a reconstrução falhou ou se a Gold diverge (as tabelas divergentes são listadas no log).

    Raises:
        ReproducaoError: Referência ausente ou malformada.
        FingerprintError: Tabela sem PK ou coluna de tipo não suportado na Gold reconstruída.
    """
    reference = load_reference(config)
    changed = changed_bronze(config, reference)
    if changed:
        logger.error(
            "A fonte mudou: %d arquivo(s) da Bronze diferem de %s (possível revisão do IBGE ou do Ministério das "
            "Cidades): %s. A Gold não foi comparada e nada foi apagado",
            len(changed), display_path(config.reproducao.referencia, config.root), "; ".join(changed),
        )
        return EXIT_FAILURE
    logger.info("Bronze confere com a referência (%d arquivos)", len(reference["bronze_sha256"]))
    reset_outputs(config)
    code = run_silver_gold(config_path)
    if code != 0:
        logger.error("Reconstrução de Silver e Gold falhou (código %d); impressão digital não comparada", code)
        return EXIT_FAILURE
    fingerprint = fingerprint_of_database(config.database)
    if fingerprint.hash_global == reference["hash_global"]:
        logger.info("Reprodução idêntica: hash global %s igual ao de referência", fingerprint.hash_global)
        return EXIT_OK
    logger.error("Reprodução divergente: hash global %s, referência %s; tabelas divergentes: %s",
                 fingerprint.hash_global, reference["hash_global"],
                 "; ".join(divergent_tables(fingerprint, reference)) or "nenhuma (conjunto de tabelas igual)")
    return EXIT_FAILURE


# --- Linha de comando ------------------------------------------------------------------------------------------


def build_parser() -> argparse.ArgumentParser:
    """Cria o parser de argumentos (`--gravar-referencia` ou `--reproduzir`, e `--config`)."""
    parser = argparse.ArgumentParser(
        prog="python -m src.gold.fingerprint",
        description="Impressão digital da Gold: grava a referência de reprodução ou reproduz a Gold do zero.",
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--gravar-referencia", action="store_true",
                      help="grava reproducao.referencia a partir do banco atual e da Bronze do manifesto")
    mode.add_argument("--reproduzir", action="store_true",
                      help="reconstrói Silver e Gold do zero e compara a impressão digital com a referência")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG,
                        help="caminho do config.yaml (padrão: o da raiz do projeto)")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Ponto de entrada da linha de comando.

    Args:
        argv: Argumentos (sem o nome do programa); `None` usa `sys.argv[1:]`.

    Returns:
        Código de saída (0 sucesso, 1 falha ou divergência).

    Raises:
        SystemExit: Com código 2, quando os argumentos são inválidos.
    """
    args = build_parser().parse_args(argv)
    try:
        config = load_config(args.config)
    except ConfigError as exc:
        setup_logging("INFO")
        logger.error("Configuração inválida: %s", exc)
        return EXIT_FAILURE
    setup_logging(config.logging.level, config.log_file)
    try:
        if args.gravar_referencia:
            write_reference(config)
            return EXIT_OK
        return reproduce(config, args.config.resolve())
    except (ReproducaoError, FingerprintError, DatabaseError, OSError) as exc:
        logger.error("%s: %s", type(exc).__name__, exc)
        return EXIT_FAILURE


# --- Auxiliares --------------------------------------------------------------------------------------------------


def _supported(kind: str) -> bool:
    """Tipo canônico aceito pela serialização."""
    return kind in TIPOS_INTEIROS or kind == TIPO_TEXTO or kind.startswith(PREFIXO_DECIMAL)


def _serialize_value(value: Any, column: str, kind: str, table: str) -> Any:
    """Converte um valor pelo tipo da coluna: DECIMAL → `str(Decimal)`, inteiros → `int`, VARCHAR → `str`."""
    if value is None:
        return None
    if kind.startswith(PREFIXO_DECIMAL) and isinstance(value, Decimal):
        return str(value)
    if kind in TIPOS_INTEIROS and isinstance(value, int) and not isinstance(value, bool):
        return int(value)
    if kind == TIPO_TEXTO and isinstance(value, str):
        return value
    raise FingerprintError(f"Valor inesperado em {SCHEMA}.{table}.{column} ({kind}): {type(value).__name__}")


def _hash_section(fingerprint: GoldFingerprint) -> dict[str, Any]:
    """Campos de hash comuns à impressão digital e à referência."""
    return {
        "hash_global": fingerprint.hash_global,
        "hashes_por_tabela": fingerprint.hashes(),
        "linhas_por_tabela": fingerprint.linhas(),
    }


def _quote(identifier: str) -> str:
    """Identificador SQL entre aspas duplas (nomes vêm do catálogo, não de dados)."""
    return '"' + identifier.replace('"', '""') + '"'


if __name__ == "__main__":
    sys.exit(main())
