"""Impressão digital da Gold e reprodução do zero (`src/gold/fingerprint.py`) — testes unitários, offline.

Spec `openspec/changes/testes-e-auditoria-final/specs/reprodutibilidade/spec.md`, cenários cobertos aqui (os da Bronze
real e do clone estão em `tests/integration/`):

- "Mesmo conteúdo, mesma impressão digital", "Ordem de inserção não importa", "Conteúdo diferente, impressão digital
  diferente", "NULL distinto de texto", "Tabela ou coluna a mais", "Tabela sem PK", "Tipo não suportado" — sobre Golds
  sintéticas (banco temporário por teste) e sobre a Gold real construída de uma Silver sintética (`tests/gold_support.py`);
- "Reprodução idêntica", "Reprodução divergente", "Bronze diferente da referência", "Falha da Gold durante a
  reprodução", "Bronze, benchmarks e logs preservados" — com `--config` em `tmp_path` e a Bronze sintética coerente de
  `tests/silver_support.py` (a Silver e a Gold rodam de verdade, num subprocesso, sem rede).

**Oráculo independente da serialização**: `_hash_oraculo` reimplementa aqui, a partir do texto do design (decisão 1), o
cabeçalho `json.dumps([[nome, tipo], …])`, as linhas `json.dumps([...], ensure_ascii=False)` ordenadas pela PK, DECIMAL
como `str(Decimal)` na escala do tipo, inteiros como `int`, NULL como `null`, e o hash global sobre
`json.dumps([[tabela, hash], …])`; nenhum desses passos é importado de `src`.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import re
import subprocess
import sys
from collections.abc import Callable, Iterable, Sequence
from decimal import Decimal
from pathlib import Path
from typing import Any

import pytest
import yaml

import src.gold
from src import pipeline
from src.config import Config, ConfigError, DatabaseConfig, load_config
from src.gold import fingerprint as fp
from src.gold.fingerprint import FingerprintError, GoldFingerprint, ReproducaoError, compute_fingerprint
from src.utils.db import database_exists, fetch_all
from src.utils.run_options import RunOptions
from tests.conftest import PROJECT_ROOT
from tests.db_support import abrir, banco_do_teste, catalogo
from tests.gold_support import AGUA_POCO, AGUA_REDE, Mun, build_silver, cod, gold_config

# --- Gold sintética ------------------------------------------------------------------------------------------------

DDL = """
CREATE SCHEMA IF NOT EXISTS gold;
CREATE TABLE gold.dim (id SMALLINT PRIMARY KEY, nome VARCHAR NOT NULL);
CREATE TABLE gold.fato (
    cod VARCHAR(7) PRIMARY KEY,
    id SMALLINT NOT NULL REFERENCES gold.dim (id),
    pct DECIMAL(5,2),
    n INTEGER,
    rotulo VARCHAR
);
"""

DIM: list[tuple[Any, ...]] = [(1, "Belém"), (2, 'Aspas "duplas", vírgula; e\nquebra'), (3, "Açaí \\N")]
FATO: list[tuple[Any, ...]] = [
    ("1500107", 1, Decimal("12.30"), 10, "a"),
    ("1501782", 2, Decimal("0.00"), 0, None),
    ("1504208", 3, Decimal("100.00"), 123456, ""),
    ("1500206", 1, None, None, "ç"),
]


def _cria(path: DatabaseConfig, dim: Iterable[tuple[Any, ...]] = DIM, fato: Iterable[tuple[Any, ...]] = FATO,
          extra_sql: str = "") -> DatabaseConfig:
    """Cria um banco com a Gold sintética (linhas inseridas na ordem dada) e devolve a sua configuração."""
    con = abrir(path)
    try:
        con.execute(DDL)
        con.cursor().executemany("INSERT INTO gold.dim VALUES (%s, %s)", [list(r) for r in dim])
        con.cursor().executemany("INSERT INTO gold.fato VALUES (%s, %s, %s, %s, %s)", [list(r) for r in fato])
        if extra_sql:
            con.execute(extra_sql)
    finally:
        con.close()
    return path


def _fp(path: DatabaseConfig) -> GoldFingerprint:
    return fp.fingerprint_of_database(path)


def _serializa(valor: Any) -> Any:
    if isinstance(valor, Decimal):
        return str(valor)
    return valor


def _hash_tabela_oraculo(colunas: Sequence[tuple[str, str]], linhas_ordenadas: Iterable[Sequence[Any]]) -> str:
    cabecalho = json.dumps([[n, t] for n, t in colunas])
    linhas = [json.dumps([_serializa(v) for v in linha], ensure_ascii=False) for linha in linhas_ordenadas]
    return hashlib.sha256((cabecalho + "\n" + "\n".join(linhas)).encode("utf-8")).hexdigest()


def _hash_global_oraculo(pares: Sequence[tuple[str, str]]) -> str:
    return hashlib.sha256(json.dumps([[t, h] for t, h in pares]).encode("utf-8")).hexdigest()


def _decimal_na_escala(valor: Decimal | None, casas: int) -> Decimal | None:
    return None if valor is None else valor.quantize(Decimal(1).scaleb(-casas))


# --- Serialização canônica ------------------------------------------------------------------------------------


def test_serializacao_canonica_igual_ao_oraculo_do_design(tmp_path: Path) -> None:
    obtido = _fp(_cria(banco_do_teste("g")))

    dim = _hash_tabela_oraculo([("id", "SMALLINT"), ("nome", "VARCHAR")], sorted(DIM))
    fato = _hash_tabela_oraculo(
        [("cod", "VARCHAR"), ("id", "SMALLINT"), ("pct", "DECIMAL(5,2)"), ("n", "INTEGER"), ("rotulo", "VARCHAR")],
        [(c, i, _decimal_na_escala(p, 2), n, r) for c, i, p, n, r in sorted(FATO)],
    )
    assert obtido.hashes() == {"dim": dim, "fato": fato}  # ordem alfabética das tabelas
    assert list(obtido.hashes()) == ["dim", "fato"]
    assert obtido.hash_global == _hash_global_oraculo([("dim", dim), ("fato", fato)])
    assert obtido.linhas() == {"dim": 3, "fato": 4}


def test_decimal_serializado_na_escala_do_tipo(tmp_path: Path) -> None:
    # 12.3 gravado em DECIMAL(5,2) vira "12.30"; DECIMAL(7,3) vira "12.300" (e o cabeçalho também muda)
    con = abrir(banco_do_teste("g"))
    con.execute("CREATE SCHEMA gold; CREATE TABLE gold.t (k INTEGER PRIMARY KEY, d DECIMAL(7,3));"
                "INSERT INTO gold.t VALUES (1, 12.3), (2, 0), (3, -1.5)")
    con.close()

    esperado = _hash_tabela_oraculo([("k", "INTEGER"), ("d", "DECIMAL(7,3)")],
                                    [(1, Decimal("12.300")), (2, Decimal("0.000")), (3, Decimal("-1.500"))])
    assert _fp(banco_do_teste("g")).hashes() == {"t": esperado}
    assert '"12.300"' in json.dumps([str(Decimal("12.300"))])


def test_linhas_ordenadas_pela_pk_composta_na_ordem_declarada(tmp_path: Path) -> None:
    # PK (b, a): a ordem pela PK difere da ordem por (a, b), da ordem de inserção e de ORDER BY ALL
    con = abrir(banco_do_teste("g"))
    con.execute("CREATE SCHEMA gold; CREATE TABLE gold.t (a INTEGER, b VARCHAR, c INTEGER, PRIMARY KEY (b, a));"
                "INSERT INTO gold.t VALUES (1, 'z', 0), (2, 'a', 1), (3, 'm', 2), (0, 'm', 3)")
    con.close()

    pela_pk = sorted([(1, "z", 0), (2, "a", 1), (3, "m", 2), (0, "m", 3)], key=lambda r: (r[1], r[0]))
    cols = [("a", "INTEGER"), ("b", "VARCHAR"), ("c", "INTEGER")]
    assert _fp(banco_do_teste("g")).hashes()["t"] == _hash_tabela_oraculo(cols, pela_pk)
    assert _hash_tabela_oraculo(cols, pela_pk) != _hash_tabela_oraculo(cols, sorted(pela_pk))


def test_tabela_vazia_e_esquema_sem_tabelas(tmp_path: Path) -> None:
    con = abrir(banco_do_teste("g"))
    con.execute("CREATE SCHEMA gold; CREATE TABLE gold.t (k INTEGER PRIMARY KEY)")
    con.close()
    vazio = abrir(banco_do_teste("v"))
    vazio.close()

    assert _fp(banco_do_teste("g")).hashes() == {"t": _hash_tabela_oraculo([("k", "INTEGER")], [])}
    sem_gold = _fp(banco_do_teste("v"))
    assert sem_gold.tabelas == () and sem_gold.hash_global == _hash_global_oraculo([])


def test_serializacao_inequivoca_com_separadores_no_texto(tmp_path: Path) -> None:
    # concatenar valores com separador colidiria: ('a", "b', 'c') × ('a', 'b", "c'); o JSON não colide
    def banco(nome: str, linha: tuple[str, str]) -> DatabaseConfig:
        con = abrir(banco_do_teste(nome))
        con.execute("CREATE SCHEMA gold; CREATE TABLE gold.t (k INTEGER PRIMARY KEY, x VARCHAR, y VARCHAR)")
        con.execute("INSERT INTO gold.t VALUES (1, %s, %s)", list(linha))
        con.close()
        return banco_do_teste(nome)

    a = _fp(banco("a", ('a", "b', "c")))
    b = _fp(banco("b", ("a", 'b", "c')))
    c = _fp(banco("c", ("a\n[1]", "c")))
    d = _fp(banco("d", ("a", "\n[1]c")))
    assert len({a.hash_global, b.hash_global, c.hash_global, d.hash_global}) == 4


# --- Cenários da spec sobre Golds sintéticas --------------------------------------------------------------------


def test_reprodutibilidade__mesmo_conteudo_mesma_impressao_digital__golds_sinteticas(tmp_path: Path) -> None:
    a = _fp(_cria(banco_do_teste("a")))
    b = _fp(_cria(banco_do_teste("b")))

    assert a == b
    assert a.hash_global == b.hash_global and a.hashes() == b.hashes()


def test_reprodutibilidade__mesmo_conteudo_mesma_impressao_digital__duas_execucoes_da_gold(
    base_config: dict[str, Any], write_config: Callable[[dict[str, Any]], Path],
) -> None:
    muns = [Mun(cod(i), f"Município {i}", agua={AGUA_REDE: 100 - 7 * i, AGUA_POCO: 7 * i}) for i in range(1, 9)]
    muns[3] = Mun(cod(4), "Sem prestador", prestadores=())
    config = gold_config(base_config, write_config, len(muns))
    build_silver(config.database, muns)

    src.gold.run(config, RunOptions())
    primeira = json.loads(config.fingerprint_file.read_text(encoding="utf-8"))
    src.gold.run(config, RunOptions())
    segunda = json.loads(config.fingerprint_file.read_text(encoding="utf-8"))

    for chave in ("hash_global", "hashes_por_tabela", "linhas_por_tabela"):
        assert primeira[chave] == segunda[chave], chave
    assert primeira["linhas_por_tabela"] == {"dim_municipio": 8, "dim_tipo_prestador_agua": 5,
                                             "fato_saneamento_mortalidade": 8}
    assert segunda["hash_global"] == _fp(config.database).hash_global


def test_reprodutibilidade__ordem_de_insercao_nao_importa(tmp_path: Path) -> None:
    a = _fp(_cria(banco_do_teste("a")))
    b = _fp(_cria(banco_do_teste("b"), dim=list(reversed(DIM)), fato=[FATO[2], FATO[0], FATO[3], FATO[1]]))

    assert a == b


ALTERACOES: list[tuple[str, str, str]] = [
    ("decimal_uma_casa", "fato", "UPDATE gold.fato SET pct = 12.31 WHERE cod = '1500107'"),
    ("inteiro", "fato", "UPDATE gold.fato SET n = 11 WHERE cod = '1500107'"),
    ("null_para_valor", "fato", "UPDATE gold.fato SET pct = 0 WHERE cod = '1500206'"),
    ("valor_para_null", "fato", "UPDATE gold.fato SET n = NULL WHERE cod = '1500107'"),
    ("texto_vazio_para_null", "fato", "UPDATE gold.fato SET rotulo = NULL WHERE cod = '1504208'"),
    ("acento", "dim", "UPDATE gold.dim SET nome = 'Belem' WHERE id = 1"),
    ("espaco_final", "dim", "UPDATE gold.dim SET nome = 'Belém ' WHERE id = 1"),
    ("linha_a_menos", "fato", "DELETE FROM gold.fato WHERE cod = '1501782'"),
    ("linha_a_mais", "dim", "INSERT INTO gold.dim VALUES (4, 'Novo')"),
]


@pytest.mark.parametrize(("caso", "tabela", "sql"), ALTERACOES, ids=[a[0] for a in ALTERACOES])
def test_reprodutibilidade__conteudo_diferente_impressao_digital_diferente(tmp_path: Path, caso: str, tabela: str,
                                                                         sql: str) -> None:
    base = _fp(_cria(banco_do_teste("a")))
    alterada = _fp(_cria(banco_do_teste("b"), extra_sql=sql))

    assert alterada.hash_global != base.hash_global
    assert alterada.hashes()[tabela] != base.hashes()[tabela]
    outras = set(base.hashes()) - {tabela}
    assert outras and all(alterada.hashes()[t] == base.hashes()[t] for t in outras)


@pytest.mark.parametrize("texto", ["\\N", "null", "None", "", "NULL"])
def test_reprodutibilidade__null_distinto_de_texto(tmp_path: Path, texto: str) -> None:
    com_null = _fp(_cria(banco_do_teste("a")))  # FATO[1] tem rotulo NULL
    fato = [(*r[:4], texto) if r[0] == "1501782" else r for r in FATO]
    com_texto = _fp(_cria(banco_do_teste("b"), fato=fato))

    assert com_null.hashes()["fato"] != com_texto.hashes()["fato"]
    assert com_null.hash_global != com_texto.hash_global


def test_null_e_textos_parecidos_dao_hashes_distintos_entre_si(tmp_path: Path) -> None:
    hashes = set()
    for i, valor in enumerate([None, "\\N", "null", "None", "", "NULL"]):
        fato = [(*r[:4], valor) if r[0] == "1501782" else r for r in FATO]
        hashes.add(_fp(_cria(banco_do_teste(str(i)), fato=fato)).hash_global)
    assert len(hashes) == 6


@pytest.mark.parametrize("sql", [
    "CREATE TABLE gold.extra (k INTEGER PRIMARY KEY)",
    "CREATE TABLE gold.extra (k INTEGER PRIMARY KEY); INSERT INTO gold.extra VALUES (1)",
], ids=["tabela_vazia", "tabela_com_linha"])
def test_reprodutibilidade__tabela_a_mais(tmp_path: Path, sql: str) -> None:
    base = _fp(_cria(banco_do_teste("a")))
    com_extra = _fp(_cria(banco_do_teste("b"), extra_sql=sql))

    assert com_extra.hash_global != base.hash_global
    assert set(com_extra.hashes()) == {"dim", "extra", "fato"}
    assert {t: com_extra.hashes()[t] for t in ("dim", "fato")} == base.hashes()


@pytest.mark.parametrize("sql", [
    "ALTER TABLE gold.fato ADD COLUMN extra INTEGER",
    "ALTER TABLE gold.fato ADD COLUMN extra VARCHAR DEFAULT 'x'",
    "ALTER TABLE gold.fato RENAME COLUMN rotulo TO rotulo2",
], ids=["coluna_nula", "coluna_com_valor", "coluna_renomeada"])
def test_reprodutibilidade__coluna_a_mais(tmp_path: Path, sql: str) -> None:
    base = _fp(_cria(banco_do_teste("a")))
    alterada = _fp(_cria(banco_do_teste("b"), extra_sql=sql))

    assert alterada.hash_global != base.hash_global
    assert alterada.hashes()["fato"] != base.hashes()["fato"]
    assert alterada.hashes()["dim"] == base.hashes()["dim"]


def test_tipo_da_coluna_entra_no_hash_mesmo_com_valores_iguais(tmp_path: Path) -> None:
    def banco(nome: str, tipo: str) -> GoldFingerprint:
        con = abrir(banco_do_teste(nome))
        con.execute(f"CREATE SCHEMA gold; CREATE TABLE gold.t (k {tipo} PRIMARY KEY); INSERT INTO gold.t VALUES (1)")
        con.close()
        return _fp(banco_do_teste(nome))

    assert banco("a", "INTEGER").hash_global != banco("b", "SMALLINT").hash_global


def test_objetos_fora_do_esquema_gold_nao_entram(tmp_path: Path) -> None:
    base = _fp(_cria(banco_do_teste("a")))
    com_outros = _fp(_cria(banco_do_teste("b"), extra_sql=(
        "CREATE SCHEMA silver; CREATE TABLE silver.x (v DOUBLE PRECISION); INSERT INTO silver.x VALUES (1.5);"
        "CREATE TABLE public.y (k INTEGER); CREATE VIEW gold.v AS SELECT * FROM gold.dim")))

    assert com_outros == base


@pytest.mark.parametrize("ddl", [
    "CREATE TABLE gold.sem_pk (k INTEGER, v VARCHAR)",
    "CREATE TABLE gold.sem_pk (k INTEGER UNIQUE NOT NULL, v VARCHAR)",
], ids=["sem_restricao", "so_unique"])
def test_reprodutibilidade__tabela_sem_pk(tmp_path: Path, ddl: str) -> None:
    path = _cria(banco_do_teste("g"), extra_sql=ddl)

    with pytest.raises(FingerprintError, match=r"gold\.sem_pk.*PRIMARY KEY"):
        _fp(path)


@pytest.mark.parametrize("tipo", ["DOUBLE PRECISION", "REAL", "BIGINT", "BOOLEAN", "DATE", "TIMESTAMP", "BYTEA",
                                  "VARCHAR[]", "INTEGER[]", "NUMERIC", "CHAR(7)", "JSON", "UUID"])
def test_reprodutibilidade__tipo_nao_suportado(tmp_path: Path, tipo: str) -> None:
    path = _cria(banco_do_teste("g"), extra_sql=f"ALTER TABLE gold.fato ADD COLUMN coluna_ruim {tipo}")

    with pytest.raises(FingerprintError, match=r"gold\.fato\.coluna_ruim.*DECIMAL, INTEGER, SMALLINT, VARCHAR"):
        _fp(path)


def test_tipos_suportados_incluem_decimais_de_qualquer_precisao(tmp_path: Path) -> None:
    con = abrir(banco_do_teste("g"))
    con.execute("CREATE SCHEMA gold; CREATE TABLE gold.t (k SMALLINT PRIMARY KEY, a DECIMAL(18,4), b DECIMAL(3,0), "
                "c VARCHAR(7), d INTEGER); INSERT INTO gold.t VALUES (1, 1.5, 7, 'x', -2)")
    con.close()

    esperado = _hash_tabela_oraculo(
        [("k", "SMALLINT"), ("a", "DECIMAL(18,4)"), ("b", "DECIMAL(3,0)"), ("c", "VARCHAR"), ("d", "INTEGER")],
        [(1, Decimal("1.5000"), Decimal("7"), "x", -2)])
    assert _fp(banco_do_teste("g")).hashes() == {"t": esperado}


def test_valor_de_tipo_python_inesperado_falha_nomeando_a_coluna() -> None:
    with pytest.raises(FingerprintError, match=r"gold\.t\.c \(INTEGER\): float"):
        fp.serialize_row([1.0], [("c", "INTEGER")], "t")
    with pytest.raises(FingerprintError, match=r"gold\.t\.c \(INTEGER\): bool"):
        fp.serialize_row([True], [("c", "INTEGER")], "t")
    with pytest.raises(FingerprintError, match=r"gold\.t\.c \(DECIMAL\(5,2\)\): float"):
        fp.serialize_row([1.5], [("c", "DECIMAL(5,2)")], "t")
    with pytest.raises(FingerprintError, match=r"gold\.t\.c \(VARCHAR\): int"):
        fp.serialize_row([1], [("c", "VARCHAR")], "t")
    assert fp.serialize_row([None, Decimal("1.50"), 3, "é"],
                            [("a", "VARCHAR"), ("b", "DECIMAL(5,2)"), ("c", "SMALLINT"), ("d", "VARCHAR")], "t") == \
        '[null, "1.50", 3, "é"]'


def test_nomes_com_aspas_e_palavras_reservadas(tmp_path: Path) -> None:
    con = abrir(banco_do_teste("g"))
    con.execute('CREATE SCHEMA gold; CREATE TABLE gold."order" ("select" INTEGER PRIMARY KEY, "col ""x""" VARCHAR);'
                "INSERT INTO gold.\"order\" VALUES (2, 'b'), (1, 'a')")
    con.close()

    esperado = _hash_tabela_oraculo([("select", "INTEGER"), ('col "x"', "VARCHAR")], [(1, "a"), (2, "b")])
    assert _fp(banco_do_teste("g")).hashes() == {"order": esperado}


# --- Abertura do banco e arquivo da impressão digital --------------------------------------------------------------


def test_banco_inexistente_falha_sem_criar_o_banco(tmp_path: Path) -> None:
    with pytest.raises(ReproducaoError, match="não existe"):
        _fp(banco_do_teste("nada"))
    assert not database_exists(banco_do_teste("nada"))


def _estado_do_banco(db: DatabaseConfig) -> tuple[Any, ...]:
    """Contadores de escrita do servidor para as tabelas da Gold e o conteúdo delas."""
    con = abrir(db, read_only=True)
    try:
        return (fetch_all(con, "SELECT relname, n_tup_ins, n_tup_upd, n_tup_del FROM pg_stat_user_tables "
                               "WHERE schemaname = 'gold' ORDER BY relname"),
                fetch_all(con, "SELECT * FROM gold.fato AS f ORDER BY f"),
                fetch_all(con, "SELECT * FROM gold.dim AS d ORDER BY d"))
    finally:
        con.close()


def test_calculo_nao_altera_o_banco(tmp_path: Path) -> None:
    path = _cria(banco_do_teste("g"))
    antes = _estado_do_banco(path)
    _fp(path)
    assert _estado_do_banco(path) == antes


def test_calculo_usa_sessao_somente_leitura(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    # a impressão digital abre o banco numa sessão somente leitura (default_transaction_read_only): nenhuma escrita
    # é possível por ela, e ela convive com outras conexões abertas (ex.: o notebook da Gold e o dashboard)
    path = _cria(banco_do_teste("g"))
    chamadas: list[dict[str, Any]] = []
    real = fp.connect

    def espiao(db: DatabaseConfig, **kwargs: Any) -> Any:
        chamadas.append(kwargs)
        return real(db, **kwargs)

    monkeypatch.setattr(fp, "connect", espiao)
    leitor = abrir(path, read_only=True)
    try:
        assert set(_fp(path).hashes()) == {"dim", "fato"}
    finally:
        leitor.close()
    assert chamadas and all(c.get("read_only") is True for c in chamadas)


def test_calculo_com_o_banco_aberto_em_leitura_por_outro_leitor(tmp_path: Path) -> None:
    # o banco é aberto em sessão somente leitura e convive com outra conexão de leitura aberta (ex.: o notebook da
    # Gold, que também abre uma sessão somente leitura)
    path = _cria(banco_do_teste("g"))
    leitor = abrir(path, read_only=True)
    try:
        assert set(_fp(path).hashes()) == {"dim", "fato"}
    finally:
        leitor.close()


def test_compute_fingerprint_aceita_conexao_em_memoria() -> None:
    con = abrir()
    con.execute(DDL)
    con.cursor().executemany("INSERT INTO gold.dim VALUES (%s, %s)", [list(r) for r in DIM])
    try:
        assert set(compute_fingerprint(con).hashes()) == {"dim", "fato"}
    finally:
        con.close()


def test_impressao_digital_gravada_pela_camada_gold(base_config: dict[str, Any],
                                                   write_config: Callable[[dict[str, Any]], Path]) -> None:
    muns = [Mun(cod(i), f"M{i}") for i in range(1, 5)]
    config = gold_config(base_config, write_config, len(muns))
    build_silver(config.database, muns)

    src.gold.run(config, RunOptions())

    assert config.fingerprint_file == config.paths.reports / "gold_fingerprint.json"
    doc = json.loads(config.fingerprint_file.read_text(encoding="utf-8"))
    calculada = _fp(config.database)
    assert list(doc) == ["hash_global", "hashes_por_tabela", "linhas_por_tabela", "fora_do_hash"]
    assert doc["hash_global"] == calculada.hash_global
    assert doc["hashes_por_tabela"] == calculada.hashes()
    assert doc["linhas_por_tabela"] == {"dim_municipio": 4, "dim_tipo_prestador_agua": 5,
                                        "fato_saneamento_mortalidade": 4}
    assert set(doc["fora_do_hash"]) == {"postgresql_versao", "gerado_em_utc", "manifesto_bronze_sha256"}
    assert re.match(r"^\d+(\.\d+)?\b", doc["fora_do_hash"]["postgresql_versao"])
    assert doc["fora_do_hash"]["manifesto_bronze_sha256"] is None  # Silver sintética: não há manifesto
    assert re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", doc["fora_do_hash"]["gerado_em_utc"])


def test_impressao_digital_registra_sha256_do_manifesto_fora_do_hash(silver_config_file: Path) -> None:
    config = load_config(silver_config_file)
    assert pipeline.main(["--camadas", "silver", "gold", "--config", str(silver_config_file)]) == 0
    doc = json.loads(config.fingerprint_file.read_text(encoding="utf-8"))
    manifesto = config.paths.bronze / "manifest.json"

    assert doc["fora_do_hash"]["manifesto_bronze_sha256"] == hashlib.sha256(manifesto.read_bytes()).hexdigest()
    # mudar o manifesto (fora do hash) não muda o hash global de uma nova gravação
    manifesto.write_bytes(manifesto.read_bytes() + b"\n")
    fp.write_fingerprint(config, _fp(config.database))
    novo = json.loads(config.fingerprint_file.read_text(encoding="utf-8"))
    assert novo["hash_global"] == doc["hash_global"]
    assert novo["fora_do_hash"]["manifesto_bronze_sha256"] != doc["fora_do_hash"]["manifesto_bronze_sha256"]


def test_falha_da_gold_nao_grava_impressao_digital(base_config: dict[str, Any],
                                                   write_config: Callable[[dict[str, Any]], Path]) -> None:
    # 3 municípios na Silver, 4 esperados: validação bloqueante falha → nada de impressão digital nova
    config = gold_config(base_config, write_config, 4)
    build_silver(config.database, [Mun(cod(i), f"M{i}") for i in range(1, 4)])

    with pytest.raises(Exception, match="municipio"):
        src.gold.run(config, RunOptions())
    assert not config.fingerprint_file.exists()


# --- Configuração ---------------------------------------------------------------------------------------------


def test_secao_reproducao_do_repositorio() -> None:
    config = load_config(PROJECT_ROOT / "config.yaml")

    assert config.reproducao.impressao_digital == "gold_fingerprint.json"
    assert config.reproducao.referencia == PROJECT_ROOT / "lauda" / "reproducao.json"
    assert config.fingerprint_file == PROJECT_ROOT / "data" / "reports" / "gold_fingerprint.json"


def test_referencia_relativa_ao_config_e_absoluta_preservada(base_config: dict[str, Any],
                                                            write_config: Callable[[dict[str, Any]], Path],
                                                            tmp_path: Path) -> None:
    base_config["reproducao"]["referencia"] = "sub/../ref.json"
    assert load_config(write_config(base_config)).reproducao.referencia == tmp_path / "ref.json"
    absoluta = tmp_path / "outro" / "r.json"
    base_config["reproducao"]["referencia"] = str(absoluta)
    assert load_config(write_config(base_config)).reproducao.referencia == absoluta


REPRODUCAO_INVALIDA: list[tuple[str, Callable[[dict[str, Any]], None]]] = [
    ("seção ausente", lambda d: d.pop("reproducao")),
    ("seção não é mapeamento", lambda d: d.update(reproducao=["x"])),
    ("impressão digital ausente", lambda d: d["reproducao"].pop("impressao_digital")),
    ("impressão digital com diretório", lambda d: d["reproducao"].update(impressao_digital="sub/fp.json")),
    ("impressão digital com ..", lambda d: d["reproducao"].update(impressao_digital="../fp.json")),
    ("impressão digital não é texto", lambda d: d["reproducao"].update(impressao_digital=1)),
    ("referência ausente", lambda d: d["reproducao"].pop("referencia")),
    ("referência não .json", lambda d: d["reproducao"].update(referencia="lauda/reproducao.txt")),
    ("referência vazia", lambda d: d["reproducao"].update(referencia="")),
]


@pytest.mark.parametrize(("descricao", "mutacao"), REPRODUCAO_INVALIDA, ids=[c[0] for c in REPRODUCAO_INVALIDA])
def test_secao_reproducao_invalida_gera_config_error(base_config: dict[str, Any],
                                                    write_config: Callable[[dict[str, Any]], Path], descricao: str,
                                                    mutacao: Callable[[dict[str, Any]], None]) -> None:
    data = copy.deepcopy(base_config)
    mutacao(data)

    with pytest.raises(ConfigError, match="reproducao"):
        load_config(write_config(data))


# --- Makefile -------------------------------------------------------------------------------------------------


def _bloco(alvo: str) -> list[str]:
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")
    corpo = re.search(rf"^{re.escape(alvo)}:[^\n]*\n((?:\t[^\n]*\n)+)", makefile, re.MULTILINE)
    assert corpo, alvo
    return [linha.strip() for linha in corpo.group(1).splitlines()]


def test_makefile_all_e_reproduce() -> None:
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")
    phony = re.search(r"^\.PHONY:(.*)$", makefile, re.MULTILINE)

    assert phony and {"all", "reproduce"} <= set(phony.group(1).split())
    assert _bloco("all") == ["$(MAKE) run", "$(MAKE) notebooks"]  # pipeline e depois os notebooks
    assert _bloco("reproduce") == ["$(PYTHON) -m src.gold.fingerprint --reproduzir"]


# --- Reprodução (CLI) com --config em tmp_path, Bronze sintética ---------------------------------------------------


def _log(config: Config) -> str:
    return config.log_file.read_text(encoding="utf-8") if config.log_file.is_file() else ""


def _sha_arvore(raiz: Path) -> dict[str, str]:
    return {str(p.relative_to(raiz)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(raiz.rglob("*")) if p.is_file()}


@pytest.fixture
def repro(silver_config_file: Path) -> tuple[Path, Config]:
    """Bronze sintética + Silver/Gold construídas + referência gravada, tudo em `tmp_path`."""
    config = load_config(silver_config_file)
    assert pipeline.main(["--camadas", "silver", "gold", "--config", str(silver_config_file)]) == 0
    assert fp.main(["--gravar-referencia", "--config", str(silver_config_file)]) == 0
    return silver_config_file, config


def _referencia(config: Config) -> dict[str, Any]:
    return json.loads(config.reproducao.referencia.read_text(encoding="utf-8"))


def _grava_referencia(config: Config, doc: dict[str, Any]) -> None:
    config.reproducao.referencia.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")


def test_gravar_referencia_registra_hashes_e_bronze(repro: tuple[Path, Config]) -> None:
    _, config = repro
    ref = _referencia(config)
    impressao = json.loads(config.fingerprint_file.read_text(encoding="utf-8"))
    manifesto = json.loads((config.paths.bronze / "manifest.json").read_text(encoding="utf-8"))
    entradas = manifesto if isinstance(manifesto, list) else manifesto.get("files", manifesto.get("entries"))

    assert config.reproducao.referencia == config.root / "lauda" / "reproducao.json"
    assert ref["hash_global"] == impressao["hash_global"] == _fp(config.database).hash_global
    assert ref["hashes_por_tabela"] == impressao["hashes_por_tabela"]
    assert ref["bronze_sha256"] == {e["path"]: e["sha256"] for e in entradas}
    assert len(ref["bronze_sha256"]) == 11
    for relativo, sha in ref["bronze_sha256"].items():
        assert hashlib.sha256((config.paths.bronze / relativo).read_bytes()).hexdigest() == sha
    assert set(ref["fora_do_hash"]) == {"postgresql_versao", "gerado_em_utc"}


def test_gravar_referencia_sem_banco_falha(silver_config_file: Path) -> None:
    config = load_config(silver_config_file)

    assert fp.main(["--gravar-referencia", "--config", str(silver_config_file)]) == 1
    assert not config.reproducao.referencia.exists()
    assert "não existe" in _log(config)


def test_gravar_referencia_com_bronze_que_nao_confere_com_o_manifesto_falha(repro: tuple[Path, Config]) -> None:
    path, config = repro
    config.reproducao.referencia.unlink()
    alvo = config.paths.bronze / "rc_nascidos" / "rc_nascidos_2022.json"
    alvo.write_bytes(alvo.read_bytes() + b" ")

    assert fp.main(["--gravar-referencia", "--config", str(path)]) == 1
    assert not config.reproducao.referencia.exists()
    assert "rc_nascidos/rc_nascidos_2022.json (sha256 diferente do manifesto)" in _log(config)


def test_reprodutibilidade__reproducao_identica(repro: tuple[Path, Config], monkeypatch: pytest.MonkeyPatch) -> None:
    path, config = repro
    con = abrir(config.database)
    con.execute("CREATE TABLE gold.marcador_antigo (x INTEGER)")  # prova de que os esquemas foram apagados e refeitos
    con.close()
    existentes_na_reconstrucao: list[str] = []
    real = fp.run_silver_gold

    def espia(config_path: Path) -> int:
        existentes_na_reconstrucao.extend(_esquemas_do_projeto(config.database))
        existentes_na_reconstrucao.extend(
            p.name for p in (config.silver_report_file, config.gold_report_file, config.fingerprint_file)
            if p.exists())
        return real(config_path)

    monkeypatch.setattr(fp, "run_silver_gold", espia)

    assert fp.main(["--reproduzir", "--config", str(path)]) == 0
    assert existentes_na_reconstrucao == []  # esquemas, relatórios e impressão anterior apagados antes de reconstruir
    log = _log(config)
    assert f"Reprodução idêntica: hash global {_referencia(config)['hash_global']} igual ao de referência" in log
    assert "Bronze confere com a referência (11 arquivos)" in log
    tabelas = abrir(config.database, read_only=True)
    try:
        assert tabelas.execute(catalogo("SELECT COUNT(*) FROM {tabelas} WHERE table_name = 'marcador_antigo'")
                               ).fetchone() == (0,)
    finally:
        tabelas.close()
    assert config.fingerprint_file.is_file() and config.silver_report_file.is_file()


def test_reprodutibilidade__reproducao_identica__subprocesso(repro: tuple[Path, Config]) -> None:
    path, config = repro
    resultado = subprocess.run([sys.executable, "-m", "src.gold.fingerprint", "--reproduzir", "--config", str(path)],
                               cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=300, check=False)

    assert resultado.returncode == 0, resultado.stderr[-3000:]
    assert "Reprodução idêntica" in resultado.stderr
    assert "RuntimeWarning" not in resultado.stderr  # runpy não reclama de módulo já importado


def test_reprodutibilidade__bronze_benchmarks_e_logs_preservados(repro: tuple[Path, Config]) -> None:
    path, config = repro
    config.paths.benchmarks.mkdir(parents=True, exist_ok=True)
    (config.paths.benchmarks / "bench.json").write_text('{"x": 1}', encoding="utf-8")
    (config.paths.logs / "outro.log").write_text("outro\n", encoding="utf-8")
    (config.paths.reports / "anotacao.txt").write_text("fica\n", encoding="utf-8")
    bronze, bench = _sha_arvore(config.paths.bronze), _sha_arvore(config.paths.benchmarks)
    log_antes = _log(config)
    logs_antes = sorted(p.name for p in config.paths.logs.iterdir())

    assert fp.main(["--reproduzir", "--config", str(path)]) == 0

    assert _sha_arvore(config.paths.bronze) == bronze
    assert _sha_arvore(config.paths.benchmarks) == bench
    assert sorted(p.name for p in config.paths.logs.iterdir()) == logs_antes
    log_depois = _log(config)
    assert log_depois.startswith(log_antes) and len(log_depois) > len(log_antes)  # ganha linhas, não perde
    assert (config.paths.reports / "anotacao.txt").read_text(encoding="utf-8") == "fica\n"


def _divergencia(ref: dict[str, Any], log: str) -> str:
    linha = next(li for li in log.splitlines() if "Reprodução divergente" in li)
    assert ref["hash_global"] in linha
    return linha


def test_reprodutibilidade__reproducao_divergente(repro: tuple[Path, Config]) -> None:
    path, config = repro
    ref = _referencia(config)
    ref["hash_global"] = "0" * 64
    ref["hashes_por_tabela"]["dim_municipio"] = "f" * 64
    _grava_referencia(config, ref)

    assert fp.main(["--reproduzir", "--config", str(path)]) == 1
    linha = _divergencia(ref, _log(config))
    assert "dim_municipio (sha256" in linha and "referência ffffffffffff…" in linha
    assert "fato_saneamento_mortalidade" not in linha and "dim_tipo_prestador_agua" not in linha
    assert "Reprodução idêntica" not in _log(config)


def test_reproducao_divergente_lista_tabelas_ausentes_e_a_mais(repro: tuple[Path, Config]) -> None:
    path, config = repro
    ref = _referencia(config)
    ref["hash_global"] = "1" * 64
    del ref["hashes_por_tabela"]["dim_tipo_prestador_agua"]
    ref["hashes_por_tabela"]["tabela_fantasma"] = "2" * 64
    _grava_referencia(config, ref)

    assert fp.main(["--reproduzir", "--config", str(path)]) == 1
    linha = _divergencia(ref, _log(config))
    assert "dim_tipo_prestador_agua (a mais na Gold reconstruída)" in linha
    assert "tabela_fantasma (ausente na Gold reconstruída)" in linha
    assert "dim_municipio" not in linha


def test_reproducao_divergente_so_no_hash_global(repro: tuple[Path, Config]) -> None:
    path, config = repro
    ref = _referencia(config)
    ref["hash_global"] = "3" * 64
    _grava_referencia(config, ref)

    assert fp.main(["--reproduzir", "--config", str(path)]) == 1
    assert "nenhuma (conjunto de tabelas igual)" in _divergencia(ref, _log(config))


def _proibe_reconstrucao(monkeypatch: pytest.MonkeyPatch) -> None:
    def falha(_: Path) -> int:
        raise AssertionError("a reconstrução não podia ter começado")

    monkeypatch.setattr(fp, "run_silver_gold", falha)


def _estado(config: Config) -> dict[str, Any]:
    """Arquivos gerados (sha256 e mtime) e a identidade das tabelas da Gold e da Silver (OIDs mudam se recriadas)."""
    arquivos = (config.silver_report_file, config.gold_report_file, config.fingerprint_file)
    estado: dict[str, Any] = {p.name: (hashlib.sha256(p.read_bytes()).hexdigest(), p.stat().st_mtime_ns)
                              for p in arquivos}
    con = abrir(config.database, read_only=True)
    try:
        estado["tabelas"] = fetch_all(con, "SELECT n.nspname, c.relname, c.oid::BIGINT FROM pg_class c "
                                           "JOIN pg_namespace n ON n.oid = c.relnamespace "
                                           "WHERE n.nspname IN ('silver', 'gold') AND c.relkind = 'r' ORDER BY 1, 2")
    finally:
        con.close()
    return estado


@pytest.mark.parametrize("modo", ["byte_alterado", "arquivo_ausente", "sha_da_referencia_alterado"])
def test_reprodutibilidade__bronze_diferente_da_referencia(repro: tuple[Path, Config],
                                                          monkeypatch: pytest.MonkeyPatch, modo: str) -> None:
    path, config = repro
    relativo = "rc_obitos/rc_obitos_2023.json"
    alvo = config.paths.bronze / relativo
    if modo == "byte_alterado":
        alvo.write_bytes(alvo.read_bytes().replace(b'"V"', b'"v"', 1))
    elif modo == "arquivo_ausente":
        alvo.unlink()
    else:
        ref = _referencia(config)
        ref["bronze_sha256"][relativo] = "a" * 64
        _grava_referencia(config, ref)
    antes = _estado(config)
    _proibe_reconstrucao(monkeypatch)

    assert fp.main(["--reproduzir", "--config", str(path)]) == 1

    assert _estado(config) == antes  # nada apagado nem reescrito
    linha = next(li for li in _log(config).splitlines() if "A fonte mudou" in li)
    assert "1 arquivo(s)" in linha and relativo in linha and "possível revisão do IBGE" in linha
    assert ("(ausente)" in linha) == (modo == "arquivo_ausente")
    assert "Reprodução" not in _log(config).split("A fonte mudou")[-1]


def test_reproducao_com_caminho_fora_da_bronze_na_referencia(repro: tuple[Path, Config],
                                                            monkeypatch: pytest.MonkeyPatch) -> None:
    path, config = repro
    ref = _referencia(config)
    ref["bronze_sha256"]["../config.yaml"] = hashlib.sha256(path.read_bytes()).hexdigest()  # sha certo, fora da Bronze
    _grava_referencia(config, ref)
    antes = _estado(config)
    _proibe_reconstrucao(monkeypatch)

    assert fp.main(["--reproduzir", "--config", str(path)]) == 1
    assert _estado(config) == antes
    assert "../config.yaml (caminho fora do diretório da Bronze)" in _log(config)


REFERENCIAS_INVALIDAS: list[tuple[str, Callable[[Path], None], str]] = [
    ("ausente", lambda p: p.unlink(), "não existe"),
    ("json_invalido", lambda p: p.write_text("{", encoding="utf-8"), "ilegível"),
    ("latin1", lambda p: p.write_bytes('{"hash_global": "é"}'.encode("latin-1")), "ilegível"),
    ("lista", lambda p: p.write_text("[]", encoding="utf-8"), "sem 'hash_global'"),
    ("sem_hash_global", lambda p: _edita(p, lambda d: d.pop("hash_global")), "sem 'hash_global'"),
    ("hash_global_numero", lambda p: _edita(p, lambda d: d.update(hash_global=1)), "sem 'hash_global'"),
    ("sem_bronze", lambda p: _edita(p, lambda d: d.pop("bronze_sha256")), "'bronze_sha256'"),
    ("bronze_vazia", lambda p: _edita(p, lambda d: d.update(bronze_sha256={})), "'bronze_sha256'"),
    ("tabelas_lista", lambda p: _edita(p, lambda d: d.update(hashes_por_tabela=["x"])), "'hashes_por_tabela'"),
    ("tabela_hash_numero", lambda p: _edita(p, lambda d: d["hashes_por_tabela"].update(x=1)), "'hashes_por_tabela'"),
]


def _edita(path: Path, mudanca: Callable[[dict[str, Any]], Any]) -> None:
    doc = json.loads(path.read_text(encoding="utf-8"))
    mudanca(doc)
    path.write_text(json.dumps(doc), encoding="utf-8")


@pytest.mark.parametrize(("caso", "mutacao", "mensagem"), REFERENCIAS_INVALIDAS, ids=[r[0] for r in REFERENCIAS_INVALIDAS])
def test_referencia_ausente_ou_malformada_falha_sem_apagar_nada(repro: tuple[Path, Config],
                                                               monkeypatch: pytest.MonkeyPatch, caso: str,
                                                               mutacao: Callable[[Path], None], mensagem: str) -> None:
    path, config = repro
    mutacao(config.reproducao.referencia)
    antes = _estado(config)
    _proibe_reconstrucao(monkeypatch)

    assert fp.main(["--reproduzir", "--config", str(path)]) == 1
    assert _estado(config) == antes
    linha = next(li for li in _log(config).splitlines() if "ReproducaoError" in li)
    assert mensagem in linha and "Reprodução idêntica" not in _log(config)


_SITECUSTOMIZE_GOLD_FALHA = '''
import src.gold as _gold


def _boom(config, options):
    raise RuntimeError("falha injetada na gold (reprodução)")


_gold.run = _boom
'''


def test_reprodutibilidade__falha_da_gold_durante_a_reproducao(repro: tuple[Path, Config], tmp_path: Path) -> None:
    # subprocesso de verdade: `python -m src.gold.fingerprint --reproduzir --config <tmp>`, que por sua vez chama
    # `python -m src.pipeline --camadas silver gold`; a gold do neto levanta exceção (sitecustomize no PYTHONPATH)
    path, config = repro
    hook = tmp_path / "hook"
    hook.mkdir()
    (hook / "sitecustomize.py").write_text(_SITECUSTOMIZE_GOLD_FALHA, encoding="utf-8")
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([str(hook), str(PROJECT_ROOT)])}

    resultado = subprocess.run([sys.executable, "-m", "src.gold.fingerprint", "--reproduzir", "--config", str(path)],
                               cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=300, check=False, env=env)

    assert resultado.returncode != 0
    log = _log(config)
    assert "falha injetada na gold (reprodução)" in log
    assert "Reconstrução de Silver e Gold falhou (código 1); impressão digital não comparada" in log
    assert "Reprodução idêntica" not in log and "Reprodução idêntica" not in resultado.stderr
    assert "Camada silver: fim" in log  # a silver foi refeita; só a gold falhou
    assert not config.fingerprint_file.exists()  # a impressão anterior foi apagada e nenhuma nova foi gravada


def test_falha_ao_calcular_a_impressao_digital_apos_reconstruir(repro: tuple[Path, Config],
                                                               monkeypatch: pytest.MonkeyPatch) -> None:
    path, config = repro

    def falha(_: Path) -> GoldFingerprint:
        raise FingerprintError("Tabela gold.x não tem PRIMARY KEY")

    monkeypatch.setattr(fp, "fingerprint_of_database", falha)

    assert fp.main(["--reproduzir", "--config", str(path)]) == 1
    assert "FingerprintError: Tabela gold.x não tem PRIMARY KEY" in _log(config)
    assert "Reprodução idêntica" not in _log(config)


def test_reconstrucao_com_codigo_diferente_de_zero_nao_compara(repro: tuple[Path, Config],
                                                              monkeypatch: pytest.MonkeyPatch) -> None:
    path, config = repro
    monkeypatch.setattr(fp, "run_silver_gold", lambda _: 3)

    def nao_chamar(_: Path) -> GoldFingerprint:
        raise AssertionError("não devia comparar")

    monkeypatch.setattr(fp, "fingerprint_of_database", nao_chamar)

    assert fp.main(["--reproduzir", "--config", str(path)]) == 1
    assert "(código 3)" in _log(config)


def test_run_silver_gold_chama_o_pipeline_com_a_config(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    chamadas: list[tuple[list[str], Path]] = []

    class Resultado:
        returncode = 7

    def falso(cmd: list[str], cwd: Path, check: bool) -> Resultado:
        chamadas.append((cmd, cwd))
        assert check is False
        return Resultado()

    monkeypatch.setattr(fp.subprocess, "run", falso)

    assert fp.run_silver_gold(tmp_path / "c.yaml") == 7
    assert chamadas == [([sys.executable, "-m", "src.pipeline", "--camadas", "silver", "gold", "--config",
                          str(tmp_path / "c.yaml")], PROJECT_ROOT)]


@pytest.mark.parametrize("argv", [[], ["--gravar-referencia", "--reproduzir"], ["--reproduzir", "--xyz"]])
def test_cli_argumentos_invalidos_saem_com_2(argv: list[str]) -> None:
    with pytest.raises(SystemExit) as erro:
        fp.main(argv)
    assert erro.value.code == 2


def test_cli_config_invalida_sai_com_1(tmp_path: Path, caplog: pytest.LogCaptureFixture) -> None:
    (tmp_path / "c.yaml").write_text("paths: [", encoding="utf-8")

    assert fp.main(["--reproduzir", "--config", str(tmp_path / "c.yaml")]) == 1
    assert "Configuração inválida" in caplog.text


def _esquemas_do_projeto(db: DatabaseConfig) -> list[str]:
    """Esquemas `silver`/`gold` existentes no banco (vazio se o banco não existir)."""
    if not database_exists(db):
        return []
    con = abrir(db, read_only=True)
    try:
        return [r[0] for r in fetch_all(con, "SELECT nspname FROM pg_namespace WHERE nspname IN ('silver', 'gold') "
                                             "ORDER BY 1")]
    finally:
        con.close()


def test_reset_outputs_remove_so_os_arquivos_e_esquemas_da_reproducao(repro: tuple[Path, Config]) -> None:
    _, config = repro
    (config.paths.reports / "outro.json").write_text("{}", encoding="utf-8")
    con = abrir(config.database)
    con.execute("CREATE TABLE public.outra_tabela (x INTEGER)")  # fora dos esquemas do projeto: preservada
    con.close()
    assert _esquemas_do_projeto(config.database) == ["gold", "silver"]

    removidos = fp.reset_outputs(config)

    assert sorted(p.name for p in removidos) == sorted(
        ["silver_qualidade.json", "gold_qualidade.json", "gold_fingerprint.json"])
    assert not any(p.exists() for p in removidos)
    assert _esquemas_do_projeto(config.database) == []
    con = abrir(config.database, read_only=True)
    assert fetch_all(con, "SELECT to_regclass('public.outra_tabela') IS NOT NULL") == [(True,)]
    con.close()
    assert (config.paths.reports / "outro.json").exists() and (config.paths.bronze / "manifest.json").exists()
    assert fp.reset_outputs(config) == []  # idempotente


def test_bronze_hashes_com_manifesto_vazio(silver_config_file: Path) -> None:
    config = load_config(silver_config_file)
    (config.paths.bronze / "manifest.json").unlink()

    with pytest.raises(ReproducaoError, match="Manifesto da Bronze ausente ou vazio"):
        fp.bronze_hashes(config)


def test_reference_yaml_da_config_de_teste_aponta_para_tmp(silver_config_file: Path) -> None:
    # guarda contra um teste que regrave a referência versionada do repositório
    config = load_config(silver_config_file)
    dados = yaml.safe_load(silver_config_file.read_text(encoding="utf-8"))

    assert dados["reproducao"]["referencia"] == "lauda/reproducao.json"
    assert config.reproducao.referencia.is_relative_to(silver_config_file.parent)
    assert config.reproducao.referencia != PROJECT_ROOT / "lauda" / "reproducao.json"
