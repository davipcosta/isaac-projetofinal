"""Reprodutibilidade sobre a Bronze real e num clone novo do repositório (integration).

Spec `reprodutibilidade`: "Referência coerente com a execução" (após `make run`), "Reprodução idêntica" (CLI com
`--config` em `tmp_path` e a Bronze versionada), "make all a partir do estado limpo", "Clone novo reproduz a
referência" e "Bronze, benchmarks e logs preservados" (estes três num `git clone` local, com os alvos reais do
`Makefile`: `make setup`, `make clean`, `make all`, `make reproduce`).

Além da implementação (`src.gold.fingerprint`), o hash da referência é recalculado por um **oráculo** escrito aqui a
partir do texto do design (decisões 1 e 75), só com `psycopg`, `json` e `hashlib`.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
from decimal import Decimal
from pathlib import Path
from typing import Any

import psycopg
import pytest
import yaml

from tests.integration import banco_real
from tests.integration import oraculo_bronze as ob

pytestmark = pytest.mark.integration


def _exige(*caminhos: Path) -> None:
    for caminho in caminhos:
        if not caminho.exists():
            pytest.skip(f"{caminho.relative_to(ob.PROJECT_ROOT)} não existe: rode `make run` antes")


def _referencia() -> dict[str, Any]:
    return json.loads(ob.REFERENCIA.read_text(encoding="utf-8"))


_TIPO_CANONICO: dict[str, str] = {"character varying": "VARCHAR", "text": "VARCHAR", "integer": "INTEGER",
                                   "smallint": "SMALLINT"}
"""Vocabulário canônico de tipos do design (decisão 75): `numeric(p,s)` → `DECIMAL(p,s)`, sem comprimento no texto."""


def _tipo(formatado: str) -> str:
    base = formatado.split("(", 1)[0]
    return _TIPO_CANONICO.get(base) or ("DECIMAL" + formatado[len("numeric"):] if base == "numeric" else formatado)


def _impressao_oraculo(dbname: str = banco_real.BANCO) -> tuple[str, dict[str, str]]:
    """Hash global e por tabela da Gold, pela serialização canônica do design (independente de `src`)."""
    with banco_real.conectar(dbname) as con:
        tabelas = sorted(r[0] for r in con.execute(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'gold'").fetchall())
        hashes: dict[str, str] = {}
        for t in tabelas:
            colunas = [(c, _tipo(k)) for c, k in con.execute(
                "SELECT a.attname, format_type(a.atttypid, a.atttypmod) FROM pg_attribute a "
                "WHERE a.attrelid = %s::regclass AND a.attnum > 0 AND NOT a.attisdropped ORDER BY a.attnum",
                [f"gold.{t}"]).fetchall()]
            pk = [r[0] for r in con.execute(
                "SELECT a.attname FROM pg_index x, unnest(x.indkey) WITH ORDINALITY AS u(attnum, ord) "
                "JOIN pg_attribute a ON a.attrelid = %s::regclass AND a.attnum = u.attnum "
                "WHERE x.indrelid = %s::regclass AND x.indisprimary ORDER BY u.ord", [f"gold.{t}"] * 2).fetchall()]
            linhas = con.execute(f"SELECT {', '.join(c for c, _ in colunas)} FROM gold.{t} "
                                 f"ORDER BY {', '.join(pk)}").fetchall()
            texto = json.dumps([[c, k] for c, k in colunas]) + "\n" + "\n".join(
                json.dumps([str(v) if isinstance(v, Decimal) else v for v in linha], ensure_ascii=False)
                for linha in linhas)
            hashes[t] = hashlib.sha256(texto.encode("utf-8")).hexdigest()
        return hashlib.sha256(json.dumps([[t, h] for t, h in hashes.items()]).encode("utf-8")).hexdigest(), hashes


def _manifesto() -> dict[str, str]:
    return {e["path"]: e["sha256"] for e in json.loads((ob.BRONZE / "manifest.json").read_text(encoding="utf-8"))}


# --- Referência × execução ----------------------------------------------------------------------------------------


def test_reprodutibilidade__referencia_coerente_com_a_execucao() -> None:
    impressao_arquivo = ob.PROJECT_ROOT / "data" / "reports" / "gold_fingerprint.json"
    _exige(impressao_arquivo, ob.BRONZE / "manifest.json")
    banco_real.conectar_ou_pular().close()
    referencia = _referencia()
    impressao = json.loads(impressao_arquivo.read_text(encoding="utf-8"))

    assert impressao["hash_global"] == referencia["hash_global"]
    assert impressao["hashes_por_tabela"] == referencia["hashes_por_tabela"]
    assert impressao["linhas_por_tabela"] == referencia["linhas_por_tabela"] == {
        "dim_municipio": 144, "dim_tipo_prestador_agua": 5, "fato_saneamento_mortalidade": 144}
    assert referencia["bronze_sha256"] == _manifesto()
    assert len(referencia["bronze_sha256"]) == 11
    for relativo, sha in referencia["bronze_sha256"].items():
        assert hashlib.sha256((ob.BRONZE / relativo).read_bytes()).hexdigest() == sha, relativo
    assert impressao["fora_do_hash"]["manifesto_bronze_sha256"] == hashlib.sha256(
        (ob.BRONZE / "manifest.json").read_bytes()).hexdigest()


def test_hash_da_referencia_recalculado_pelo_oraculo_do_design() -> None:
    banco_real.conectar_ou_pular().close()
    hash_global, por_tabela = _impressao_oraculo()
    referencia = _referencia()

    assert por_tabela == referencia["hashes_por_tabela"]
    assert hash_global == referencia["hash_global"]


def test_referencia_cita_a_versao_do_postgresql() -> None:
    fora = _referencia()["fora_do_hash"]

    assert set(fora) == {"postgresql_versao", "gerado_em_utc"}
    assert re.match(r"^\d+(\.\d+)?\b", fora["postgresql_versao"]), fora


# --- Reprodução sobre a Bronze real, com --config em tmp_path ----------------------------------------------------


def _config_tmp(destino: Path) -> Path:
    dados = yaml.safe_load((ob.PROJECT_ROOT / "config.yaml").read_text(encoding="utf-8"))
    dados["paths"].update(bronze=str(ob.BRONZE), reports=str(destino / "reports"), logs=str(destino / "logs"),
                          benchmarks=str(destino / "benchmarks"))
    dados["database"]["dbname"] = os.environ["PGDATABASE"]  # banco temporário do teste (conftest)
    dados["reproducao"]["referencia"] = str(ob.REFERENCIA)
    caminho = destino / "config.yaml"
    caminho.write_text(yaml.safe_dump(dados, allow_unicode=True, sort_keys=False), encoding="utf-8")
    return caminho


def test_reprodutibilidade__reproducao_identica__bronze_real(tmp_path: Path) -> None:
    _exige(ob.BRONZE / "manifest.json")
    config = _config_tmp(tmp_path)
    referencia_antes = ob.REFERENCIA.read_bytes()

    resultado = subprocess.run([sys.executable, "-m", "src.gold.fingerprint", "--reproduzir", "--config", str(config)],
                               cwd=ob.PROJECT_ROOT, capture_output=True, text=True, timeout=900, check=False)

    assert resultado.returncode == 0, resultado.stderr[-3000:]
    assert f"Reprodução idêntica: hash global {_referencia()['hash_global']}" in resultado.stderr
    assert _impressao_oraculo(os.environ["PGDATABASE"])[0] == _referencia()["hash_global"]
    assert ob.REFERENCIA.read_bytes() == referencia_antes  # a reprodução nunca regrava a referência


# --- Clone novo: make setup, make clean, make all, make reproduce --------------------------------------------------


def _make(alvo: str, cwd: Path, env: dict[str, str], timeout: int = 1800) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["make", alvo], cwd=cwd, env=env, capture_output=True, text=True, timeout=timeout,
                          check=False)


def _sha_arvore(raiz: Path) -> dict[str, str]:
    return {str(p.relative_to(raiz)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(raiz.rglob("*")) if p.is_file()}


def test_reprodutibilidade__clone_novo_reproduz_a_referencia(tmp_path: Path) -> None:
    """Clona o repositório (HEAD) e roda os alvos reais. As fontes ficam inalcançáveis durante `make all` e
    `make reproduce` (proxy HTTP(S) apontando para uma porta fechada em loopback): se a Bronze não fosse pulada,
    a coleta falharia — a prova de "0 requisições às fontes" não depende só da linha de resumo do log."""
    for programa in ("git", "make", "uv"):
        if shutil.which(programa) is None:
            pytest.skip(f"`{programa}` não está no PATH: o clone novo não pode ser verificado")
    clone = tmp_path / "clone"
    subprocess.run(["git", "clone", "--quiet", "--no-local", str(ob.PROJECT_ROOT), str(clone)], check=True,
                   capture_output=True, text=True, timeout=600)
    assert (clone / "data" / "bronze" / "manifest.json").is_file()  # o clone já traz a Bronze
    assert not (clone / ".env").exists() and not (clone / ".venv").exists()
    assert os.environ["PGDATABASE"] != banco_real.BANCO  # os alvos do make usam o banco temporário do teste
    env_rede = {k: v for k, v in os.environ.items() if k not in ("VIRTUAL_ENV", "PYTHONPATH")}

    setup = _make("setup", clone, env_rede)
    assert setup.returncode == 0, setup.stdout[-2000:] + setup.stderr[-2000:]

    sem_rede = {**env_rede, **{k: "http://127.0.0.1:9" for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy",
                                                                   "https_proxy", "ALL_PROXY", "all_proxy")}}
    sem_rede.pop("NO_PROXY", None)
    sem_rede.pop("no_proxy", None)
    assert _make("clean", clone, sem_rede).returncode == 0
    tudo = _make("all", clone, sem_rede)
    assert tudo.returncode == 0, tudo.stdout[-3000:] + tudo.stderr[-3000:]
    log = (clone / "data" / "logs" / "pipeline.log").read_text(encoding="utf-8")
    # a camada bronze do pipeline e a célula de coleta do notebook 01_bronze: as duas pulam os 11 arquivos
    resumos = re.findall(r"Resumo da coleta Bronze: (\d+) baixados, (\d+) pulados, (\d+) falhos", log)
    assert resumos and set(resumos) == {("0", "11", "0")}, resumos
    assert log.count("[pulado]") == 11 * len(resumos) and "[baixado]" not in log and "[falhou]" not in log
    for camada in ("bronze", "silver", "gold"):
        assert f"Camada {camada}: fim" in log
    saida = tudo.stderr + log
    fins = [saida.find(f"Notebook {n}.ipynb: fim em") for n in ("01_bronze", "02_silver", "03_gold")]
    assert -1 not in fins and fins == sorted(fins), fins  # os três executados, nesta ordem
    assert saida.find("Camada gold: fim") < fins[0]  # pipeline antes dos notebooks
    impressao = json.loads((clone / "data" / "reports" / "gold_fingerprint.json").read_text(encoding="utf-8"))
    assert impressao["hash_global"] == _referencia()["hash_global"]

    # Bronze, benchmarks e logs preservados pelo `make reproduce`
    bench = clone / "data" / "benchmarks"
    bench.mkdir(parents=True, exist_ok=True)
    (bench / "bronze_benchmark.json").write_text('{"mediana_s": 1.0}', encoding="utf-8")
    bronze_antes, bench_antes = _sha_arvore(clone / "data" / "bronze"), _sha_arvore(bench)
    logs_antes = sorted(p.name for p in (clone / "data" / "logs").iterdir())
    log_antes = (clone / "data" / "logs" / "pipeline.log").read_text(encoding="utf-8")

    reproducao = _make("reproduce", clone, sem_rede)

    assert reproducao.returncode == 0, reproducao.stdout[-3000:] + reproducao.stderr[-3000:]
    assert f"Reprodução idêntica: hash global {_referencia()['hash_global']}" in reproducao.stderr
    log_depois = (clone / "data" / "logs" / "pipeline.log").read_text(encoding="utf-8")
    assert log_depois.startswith(log_antes) and len(log_depois) > len(log_antes)
    assert sorted(p.name for p in (clone / "data" / "logs").iterdir()) == logs_antes
    assert _sha_arvore(clone / "data" / "bronze") == bronze_antes
    assert _sha_arvore(bench) == bench_antes
    status = subprocess.run(["git", "status", "--porcelain", "--", "data/bronze"], cwd=clone, capture_output=True,
                            text=True, check=True).stdout
    assert status == ""
    assert _impressao_oraculo(os.environ["PGDATABASE"])[0] == _referencia()["hash_global"]
