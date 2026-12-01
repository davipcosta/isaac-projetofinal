"""Verificações estáticas do projeto: dependências fixadas, .gitignore, Makefile e convenções de código."""

from __future__ import annotations

import re
import tomllib
from pathlib import Path

import pytest

from tests.conftest import PROJECT_ROOT

SRC = PROJECT_ROOT / "src"


def _dependency_lines() -> list[str]:
    text = (PROJECT_ROOT / "requirements.txt").read_text(encoding="utf-8")
    return [line.strip() for line in text.splitlines() if line.strip() and not line.lstrip().startswith("#")]


def _python_sources() -> list[Path]:
    return sorted(SRC.rglob("*.py"))


def test_requirements_todas_as_linhas_com_versao_exata() -> None:
    lines = _dependency_lines()

    assert lines
    assert [line for line in lines if "==" not in line] == []


def test_requirements_inclui_dependencias_diretas_e_de_teste() -> None:
    names = {line.split("==")[0].lower() for line in _dependency_lines()}

    expected = {"duckdb", "pandas", "openpyxl", "requests", "pyyaml", "matplotlib", "nbformat", "nbclient",
                "ipykernel", "pytest", "pytest-cov"}
    assert expected <= names


def test_python_versao_declarada() -> None:
    assert (PROJECT_ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.12"
    pyproject = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "3.12" in pyproject["project"]["requires-python"]
    assert any(m.startswith("integration:") for m in pyproject["tool"]["pytest"]["ini_options"]["markers"])


def test_gitignore_ignora_data() -> None:
    entries = (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()

    for entry in ["data/", ".venv/", "__pycache__/", ".pytest_cache/", ".ipynb_checkpoints/"]:
        assert entry in entries


def test_makefile_alvos() -> None:
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")

    for target in ["setup", "run", "test", "test-all", "clean"]:
        assert re.search(rf"^{re.escape(target)}:", makefile, re.MULTILINE), target
    assert 'pytest -m "not integration"' in makefile
    assert "-m src.pipeline" in makefile
    assert "uv venv --python 3.12" in makefile


def test_makefile_clean_nunca_remove_bronze() -> None:
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")
    clean_block = makefile.split("\nclean:", 1)[1]

    assert "bronze" not in clean_block


def test_pacotes_tem_init() -> None:
    for package in ["src", "src/bronze", "src/silver", "src/gold", "src/utils", "tests"]:
        assert (PROJECT_ROOT / package / "__init__.py").is_file(), package


def test_src_nao_usa_print() -> None:
    offenders = [str(p) for p in _python_sources() if re.search(r"\bprint\(", p.read_text(encoding="utf-8"))]
    assert offenders == []


def test_src_sem_urls_ou_caminhos_de_dados_fixos() -> None:
    pattern = re.compile(r"https?://|\"data/|'data/")
    offenders = [str(p) for p in _python_sources() if pattern.search(p.read_text(encoding="utf-8"))]
    assert offenders == []


LAUDA = PROJECT_ROOT / "lauda"
LAUDA_DOCS = [
    "01_objetivo_e_recorte.md",
    "02_datasets.md",
    "03_arquitetura.md",
    "04_modelagem_dados.md",
    "05_transformacoes.md",
    "06_paralelismo.md",
    "07_testes.md",
    "08_resultados_gold.md",
    "09_registro_decisoes.md",
]


def test_lauda_documentos_e_auditoria_existem() -> None:
    assert sorted(p.name for p in LAUDA.glob("0*.md")) == LAUDA_DOCS
    assert (LAUDA / "auditoria" / ".gitkeep").is_file()


def test_lauda_readme_mapeia_todos_os_documentos() -> None:
    readme = (LAUDA / "README.md").read_text(encoding="utf-8")

    for doc in [*LAUDA_DOCS, "auditoria/"]:
        assert f"]({doc})" in readme, doc


def test_registro_decisoes_tem_tabela_do_enunciado() -> None:
    text = (LAUDA / "09_registro_decisoes.md").read_text(encoding="utf-8")
    header = ("| Nº | Camada | Ação considerada | Hipótese da ação | Como verificamos | Resultado | "
              "Decisão tomada | Alternativa descartada |")

    assert header in text


def test_arquitetura_tem_diagrama_mermaid_do_fluxo() -> None:
    text = (LAUDA / "03_arquitetura.md").read_text(encoding="utf-8")
    diagram = text.split("```mermaid", 1)[1].split("```", 1)[0]

    for edge in ["B --> S", "S --> G", "G --> N"]:
        assert edge in diagram


# --- Casos adicionados pelo tester (change setup-projeto) ------------------------------------------------

_PIN_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*(\[[A-Za-z0-9,._-]+\])?==[A-Za-z0-9][A-Za-z0-9.+!_-]*$")


def test_execucao_pipeline__versoes_fixas__formato_estrito() -> None:
    """Cada dependência é exatamente `nome==versão` (sem `>=`, `~=`, curingas, marcadores ou URLs)."""
    lines = [line.split("#", 1)[0].strip() for line in _dependency_lines()]

    assert [line for line in lines if not _PIN_RE.match(line)] == []
    assert not any("*" in line for line in lines)
    nomes = [line.split("==")[0].lower() for line in lines]
    assert len(nomes) == len(set(nomes)), "dependência repetida em requirements.txt"


def test_execucao_pipeline__data_ignorado__entrada_exata() -> None:
    linhas = [line.strip() for line in (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()]

    assert "data/" in linhas
    assert not any(line.startswith("!data") for line in linhas), "exceção re-incluindo data/"


def test_paths_do_config_ficam_dentro_de_data() -> None:
    """Brutos, banco e logs configurados no repositório ficam todos sob `data/` (que é ignorado)."""
    from src.config import load_config

    config = load_config(PROJECT_ROOT / "config.yaml")
    data = PROJECT_ROOT / "data"

    assert config.paths.data == data
    for caminho in (config.paths.bronze, config.paths.logs, config.paths.warehouse, config.paths.benchmarks,
                    config.log_file):
        assert data in caminho.parents, caminho


def test_makefile_clean_remove_banco_logs_e_benchmarks() -> None:
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")
    clean_block = makefile.split("\nclean:", 1)[1]

    for alvo in ["$(WAREHOUSE)", "$(LOGS_DIR)", "$(BENCH_DIR)"]:
        assert alvo in clean_block, alvo


def _makefile_variaveis() -> dict[str, str]:
    """Variáveis simples (`NOME := valor` ou `NOME = valor`) declaradas no Makefile."""
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")
    pares = re.findall(r"^([A-Z_]+)\s*:?=\s*(\S.*?)\s*$", makefile, re.MULTILINE)
    return dict(pares)


def test_makefile_caminhos_espelham_config_yaml() -> None:
    """WAREHOUSE, LOGS_DIR e BENCH_DIR do Makefile apontam para os mesmos caminhos de `paths` do config.yaml."""
    from src.config import load_config

    paths = load_config(PROJECT_ROOT / "config.yaml").paths
    variaveis = _makefile_variaveis()

    assert (PROJECT_ROOT / variaveis["WAREHOUSE"]).resolve() == paths.warehouse
    assert (PROJECT_ROOT / variaveis["LOGS_DIR"]).resolve() == paths.logs
    assert Path(variaveis["WAREHOUSE"]).as_posix() == paths.warehouse.relative_to(PROJECT_ROOT).as_posix()
    assert Path(variaveis["LOGS_DIR"]).as_posix() == paths.logs.relative_to(PROJECT_ROOT).as_posix()
    assert Path(variaveis["BENCH_DIR"]).as_posix() == paths.benchmarks.relative_to(PROJECT_ROOT).as_posix()


_IGNORAR_NA_COPIA = (".venv", "data", "__pycache__", ".pytest_cache", ".coverage", "htmlcov", ".ipynb_checkpoints")


@pytest.mark.integration
def test_execucao_pipeline__instalacao_do_zero(tmp_path: Path) -> None:
    """`make setup` numa cópia limpa cria .venv com Python 3.12 e, em seguida, `make test` termina com 0.

    Usa `uv` (e seu cache local, se houver); por isso é de integração e fica fora de `make test`.
    """
    import shutil
    import subprocess

    if shutil.which("uv") is None or shutil.which("make") is None:
        pytest.skip("`uv` ou `make` não encontrados no PATH; instalação do zero não pode ser verificada")
    copia = tmp_path / "repo"
    shutil.copytree(PROJECT_ROOT, copia, ignore=shutil.ignore_patterns(*_IGNORAR_NA_COPIA))
    assert not (copia / ".venv").exists()

    setup = subprocess.run(["make", "setup"], cwd=copia, capture_output=True, text=True, timeout=900, check=False)
    assert setup.returncode == 0, setup.stdout + setup.stderr

    versao = subprocess.run([str(copia / ".venv" / "bin" / "python"), "--version"], capture_output=True, text=True,
                            check=True)
    assert versao.stdout.strip().startswith("Python 3.12."), versao.stdout

    testes = subprocess.run(["make", "test"], cwd=copia, capture_output=True, text=True, timeout=900, check=False)
    assert testes.returncode == 0, testes.stdout[-4000:] + testes.stderr[-2000:]
    assert re.search(r"\d+ passed", testes.stdout)
