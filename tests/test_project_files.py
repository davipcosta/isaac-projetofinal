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

    expected = {"psycopg", "psycopg-binary", "pandas", "openpyxl", "requests", "pyyaml", "matplotlib", "nbformat", "nbclient",
                "ipykernel", "pytest", "pytest-cov"}
    assert expected <= names


def test_python_versao_declarada() -> None:
    assert (PROJECT_ROOT / ".python-version").read_text(encoding="utf-8").strip() == "3.12"
    pyproject = tomllib.loads((PROJECT_ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    assert "3.12" in pyproject["project"]["requires-python"]
    assert any(m.startswith("integration:") for m in pyproject["tool"]["pytest"]["ini_options"]["markers"])


def _gitignore_entries() -> list[str]:
    return [line.strip() for line in (PROJECT_ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()]


def _git_ignorados(caminhos: list[str]) -> set[str]:
    """Subconjunto de `caminhos` (relativos à raiz) que o `.gitignore` do projeto ignora.

    Usa `git check-ignore --no-index`, que aplica as regras do `.gitignore` como o git as aplica (inclusive a
    re-inclusão `!data/bronze/`) e ignora se o arquivo já está versionado. Os caminhos não precisam existir."""
    import shutil
    import subprocess

    if shutil.which("git") is None:
        pytest.skip("git não encontrado no PATH; as regras do .gitignore não podem ser avaliadas")
    saida = subprocess.run(
        ["git", "-C", str(PROJECT_ROOT), "-c", "core.excludesFile=/dev/null", "check-ignore", "--no-index",
         "--stdin", "-z"],
        input="\0".join(caminhos) + "\0", capture_output=True, text=True, check=False,
    )
    if saida.returncode not in (0, 1):  # 128 = fora de um repositório git
        pytest.skip(f"git check-ignore indisponível aqui: {saida.stderr.strip()}")
    return {c for c in saida.stdout.split("\0") if c}


def _caminho_relativo(path: Path) -> str:
    return path.relative_to(PROJECT_ROOT).as_posix()


def test_gitignore_ignora_ambiente_e_caches() -> None:
    entries = _gitignore_entries()

    for entry in [".venv/", "__pycache__/", ".pytest_cache/", ".ipynb_checkpoints/"]:
        assert entry in entries
    assert _git_ignorados([".venv/bin/python", "src/__pycache__/x.pyc", ".pytest_cache/v/x"]) == {
        ".venv/bin/python", "src/__pycache__/x.pyc", ".pytest_cache/v/x"}


def test_makefile_alvos() -> None:
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")

    for target in ["setup", "db", "run", "test", "test-all", "clean"]:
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


def test_execucao_pipeline__data_ignorado__entradas() -> None:
    """Cenário "data/ ignorado" (delta MODIFIED desta change): o `.gitignore` ignora o **conteúdo** de `data/`
    (`data/*`), reinclui `data/bronze/` e ignora `data/bronze/**/*.part`. A entrada antiga `data/` (o diretório
    inteiro) não pode voltar: com ela o git não consegue reincluir nada abaixo de `data/`."""
    entries = _gitignore_entries()

    for entry in ["data/*", "!data/bronze/", "data/bronze/**/*.part"]:
        assert entry in entries, entry
    assert "data/" not in entries and "/data/" not in entries and "data" not in entries
    assert entries.index("data/*") < entries.index("!data/bronze/") < entries.index("data/bronze/**/*.part")


def test_execucao_pipeline__bronze_versionada_sem_arquivos_temporarios__banco_logs_benchmarks_ignorados() -> None:
    """Relatórios, logs, benchmarks e qualquer outro arquivo novo sob `data/` (fora da Bronze) são ignorados pelo git
    (o banco fica no servidor PostgreSQL). Caminhos tirados do `config.yaml` (não fixados no teste)."""
    from src.config import load_config

    config = load_config(PROJECT_ROOT / "config.yaml")
    gerados = [
        _caminho_relativo(config.gold_report_file),
        _caminho_relativo(config.fingerprint_file),
        _caminho_relativo(config.log_file),
        _caminho_relativo(config.paths.benchmarks / "bronze_download.json"),
        _caminho_relativo(config.paths.data / "silver_rascunho.parquet"),
    ]

    assert _git_ignorados(gerados) == set(gerados)


def test_execucao_pipeline__bronze_versionada_sem_arquivos_temporarios__manifesto_e_brutos_nao_ignorados() -> None:
    """Decisão do usuário (2026-12-01): a Bronze (arquivos brutos + manifesto) é versionada, porque o IBGE pode
    revisar as séries e mudar o sha256. Nenhum arquivo do plano real nem o manifesto pode ser ignorado."""
    from src.bronze.manifest import MANIFEST_FILENAME
    from src.bronze.plan import plan_downloads
    from src.config import load_config

    config = load_config(PROJECT_ROOT / "config.yaml")
    bronze = config.paths.bronze
    caminhos = [_caminho_relativo(bronze / MANIFEST_FILENAME)]
    caminhos += [_caminho_relativo(bronze / task.source_id / task.filename) for task in plan_downloads(config)]
    assert len(caminhos) == 12

    assert _git_ignorados(caminhos) == set()


def test_execucao_pipeline__bronze_versionada_sem_arquivos_temporarios__part_ignorado() -> None:
    """Arquivos temporários `.part` da gravação atômica nunca são versionados, em qualquer profundidade da Bronze;
    um `.part` fora da Bronze continua ignorado por estar em `data/`."""
    from src.config import load_config

    bronze = _caminho_relativo(load_config(PROJECT_ROOT / "config.yaml").paths.bronze)
    parts = [f"{bronze}/x.json.part", f"{bronze}/rc_obitos/rc_obitos_2021.json.part",
             f"{bronze}/sinisa2023/SINISA_Resultados_Ref2023.zip.part", "data/outro.part"]
    nao_part = [f"{bronze}/rc_obitos/rc_obitos_2021.json", f"{bronze}/rc_obitos/part.json"]

    assert _git_ignorados(parts + nao_part) == set(parts)


def test_execucao_pipeline__bronze_versionada_sem_arquivos_temporarios__arquivos_reais_rastreados() -> None:
    """Os arquivos da Bronze presentes em disco estão no índice do git (versionados de fato), exceto `.part`."""
    import shutil
    import subprocess

    from src.config import load_config

    bronze = load_config(PROJECT_ROOT / "config.yaml").paths.bronze
    em_disco = sorted(_caminho_relativo(p) for p in bronze.rglob("*") if p.is_file() and p.suffix != ".part")
    if not em_disco:
        pytest.skip("data/bronze/ vazia nesta cópia; nada a conferir")
    if shutil.which("git") is None:
        pytest.skip("git não encontrado no PATH")
    saida = subprocess.run(["git", "-C", str(PROJECT_ROOT), "ls-files", "-z", "--", _caminho_relativo(bronze)],
                           capture_output=True, text=True, check=False)
    if saida.returncode != 0:
        pytest.skip(f"git ls-files indisponível aqui: {saida.stderr.strip()}")
    rastreados = {c for c in saida.stdout.split("\0") if c}

    assert [c for c in em_disco if c not in rastreados] == []
    assert not any(c.endswith(".part") for c in rastreados)


def test_paths_do_config_ficam_dentro_de_data() -> None:
    """Brutos, banco e logs configurados no repositório ficam todos sob `data/` (que é ignorado)."""
    from src.config import load_config

    config = load_config(PROJECT_ROOT / "config.yaml")
    data = PROJECT_ROOT / "data"

    assert config.paths.data == data
    for caminho in (config.paths.bronze, config.paths.logs, config.paths.benchmarks,
                    config.paths.reports, config.log_file, config.silver_report_file):
        assert data in caminho.parents, caminho


def test_makefile_clean_remove_banco_logs_e_benchmarks() -> None:
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")
    clean_block = makefile.split("\nclean:", 1)[1]

    assert "-m src.utils.db --limpar" in clean_block  # apaga os esquemas silver e gold (o banco é mantido)
    for alvo in ["$(LOGS_DIR)", "$(BENCH_DIR)", "$(REPORTS_DIR)"]:
        assert alvo in clean_block, alvo
    # o relatório da Silver (paths.reports) é apagado por `make clean`, a Bronze nunca
    assert re.search(r"rm -rf [^\n]*\$\(REPORTS_DIR\)", clean_block)


def _makefile_variaveis() -> dict[str, str]:
    """Variáveis simples (`NOME := valor` ou `NOME = valor`) declaradas no Makefile."""
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")
    pares = re.findall(r"^([A-Z_]+)\s*:?=\s*(\S.*?)\s*$", makefile, re.MULTILINE)
    return dict(pares)


def test_makefile_caminhos_espelham_config_yaml() -> None:
    """LOGS_DIR, BENCH_DIR e REPORTS_DIR do Makefile apontam para os mesmos caminhos de `paths` do config.yaml."""
    from src.config import load_config

    paths = load_config(PROJECT_ROOT / "config.yaml").paths
    variaveis = _makefile_variaveis()

    assert (PROJECT_ROOT / variaveis["LOGS_DIR"]).resolve() == paths.logs
    assert Path(variaveis["LOGS_DIR"]).as_posix() == paths.logs.relative_to(PROJECT_ROOT).as_posix()
    assert Path(variaveis["BENCH_DIR"]).as_posix() == paths.benchmarks.relative_to(PROJECT_ROOT).as_posix()
    # ressalva R5 da auditoria da limpeza-silver: REPORTS_DIR também espelha paths.reports
    assert Path(variaveis["REPORTS_DIR"]).as_posix() == paths.reports.relative_to(PROJECT_ROOT).as_posix()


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


# --- PostgreSQL: credenciais fora do código ----------------------------------------------------------------------


def test_env_e_ignorado_e_env_example_e_versionado() -> None:
    assert ".env" in _gitignore_entries()
    assert _git_ignorados([".env", ".env.example"]) == {".env"}


def test_env_example_lista_as_variaveis_sem_senha() -> None:
    linhas = [li for li in (PROJECT_ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
              if li and not li.startswith("#")]
    valores = dict(li.split("=", 1) for li in linhas)

    assert set(valores) == {"PGHOST", "PGPORT", "PGDATABASE", "PGUSER", "PGPASSWORD"}
    assert valores["PGPASSWORD"] == ""  # a senha nunca vem preenchida no modelo


def test_makefile_le_o_env_e_exporta_as_variaveis_pg() -> None:
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")

    assert re.search(r"^-include \.env$", makefile, re.MULTILINE)
    assert re.search(r"^PG_VARS := PGHOST PGPORT PGDATABASE PGUSER PGPASSWORD$", makefile, re.MULTILINE)
    assert "$(if $(value $(v)),$(eval export $(v)),$(eval unexport $(v)))" in makefile


def test_codigo_nao_tem_senha_do_banco() -> None:
    """Nenhuma senha em src/, config.yaml ou Makefile: a conexão recebe host, porta, banco e usuário, nunca senha."""
    arquivos = [*_python_sources(), PROJECT_ROOT / "config.yaml", PROJECT_ROOT / "Makefile"]
    suspeitos = [str(p) for p in arquivos
                 if re.search(r"password\s*[=:]\s*['\"]?\w|PGPASSWORD\s*[:=]\s*\S", p.read_text(encoding="utf-8"))]

    assert suspeitos == []
