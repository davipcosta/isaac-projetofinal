"""Testes do executor de notebooks (task 5.1) e do notebook da Bronze (task 5.2)."""

from __future__ import annotations

import ast
import json
import shutil
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import nbformat
import pytest
from nbformat.v4 import new_code_cell, new_notebook

from src.config import ConfigError, load_config
from src.utils import notebooks
from tests.conftest import PROJECT_ROOT

BRONZE_NOTEBOOK = PROJECT_ROOT / "notebooks" / "01_bronze.ipynb"
WriteConfig = Callable[[dict[str, Any]], Path]


def _notebook(path: Path, *sources: str) -> Path:
    nb = new_notebook(cells=[new_code_cell(source) for source in sources])
    nb.metadata["kernelspec"] = {"name": "python3", "display_name": "Python 3", "language": "python"}
    nbformat.write(nb, path)
    return path


def _outputs(path: Path) -> list[Any]:
    return [output for cell in nbformat.read(path, as_version=4).cells for output in cell.get("outputs", [])]


# --- 5.1 Executor -----------------------------------------------------------------------------------------


def test_config_notebooks_do_repositorio() -> None:
    config = load_config(PROJECT_ROOT / "config.yaml")

    assert config.notebooks.camadas[0] == BRONZE_NOTEBOOK
    assert config.notebooks.timeout >= 1


@pytest.mark.parametrize(
    "valor",
    [["notebooks/x.py"], "notebooks/01_bronze.ipynb", [3], ["a.ipynb", "a.ipynb"]],
)
def test_config_notebooks_invalido(write_config: WriteConfig, base_config: dict[str, Any], valor: Any) -> None:
    base_config["notebooks"]["camadas"] = valor

    with pytest.raises(ConfigError, match=r"'notebooks\.camadas'"):
        load_config(write_config(base_config))


def test_kernel_usa_o_interpretador_atual() -> None:
    manager = notebooks.project_kernel_manager()

    assert manager.kernel_spec is not None
    assert manager.kernel_spec.argv[0] == sys.executable


def test_executa_em_ordem_e_salva_com_saidas(
    write_config: WriteConfig, base_config: dict[str, Any], tmp_path: Path
) -> None:
    first = _notebook(tmp_path / "a.ipynb", "import os\nos.getcwd()")
    second = _notebook(tmp_path / "b.ipynb", "from pathlib import Path\nPath('marca.txt').write_text('ok')")
    base_config["notebooks"]["camadas"] = [first.name, second.name]
    config = load_config(write_config(base_config))

    notebooks.execute_all(config)

    outputs = _outputs(first)
    assert outputs and str(tmp_path) in json.dumps(outputs[0]["data"])  # cwd do kernel = raiz (dir. do config)
    assert (tmp_path / "marca.txt").read_text() == "ok"


def test_notebook_com_erro_interrompe_a_execucao(
    write_config: WriteConfig, base_config: dict[str, Any], tmp_path: Path
) -> None:
    ok = _notebook(tmp_path / "01_ok.ipynb", "1 + 1")
    bad = _notebook(tmp_path / "02_erro.ipynb", "raise ValueError('falha de teste no notebook')")
    after = _notebook(tmp_path / "03_depois.ipynb", "2 + 2")
    bad_before = bad.read_bytes()
    base_config["notebooks"]["camadas"] = [ok.name, bad.name, after.name]
    config_path = write_config(base_config)

    result = subprocess.run(
        [sys.executable, "-m", "src.utils.notebooks", "--config", str(config_path)],
        cwd=PROJECT_ROOT, capture_output=True, text=True, timeout=300, check=False,
    )

    assert result.returncode != 0
    assert "02_erro.ipynb" in result.stderr and "ValueError" in result.stderr
    assert "03_depois.ipynb" in result.stderr  # listado como não executado
    assert _outputs(ok)  # executado e salvo antes da falha
    assert bad.read_bytes() == bad_before  # notebook com erro não é regravado
    assert _outputs(after) == []  # não executado


def test_notebook_inexistente_e_nomeado(write_config: WriteConfig, base_config: dict[str, Any]) -> None:
    base_config["notebooks"]["camadas"] = ["nao_existe.ipynb"]

    assert notebooks.main(["--config", str(write_config(base_config))]) == notebooks.EXIT_FAILURE


def test_makefile_tem_alvo_notebooks() -> None:
    makefile = (PROJECT_ROOT / "Makefile").read_text(encoding="utf-8")

    assert "\nnotebooks:\n\t$(PYTHON) -m src.utils.notebooks" in makefile


# --- 5.2 Notebook da Bronze -------------------------------------------------------------------------------


def _code_cells() -> list[str]:
    return [cell.source for cell in nbformat.read(BRONZE_NOTEBOOK, as_version=4).cells if cell.cell_type == "code"]


def test_ingestao_bronze__sem_logica_duplicada_no_notebook() -> None:
    code = "\n".join(_code_cells())
    tree = ast.parse(code)
    imported = {
        alias.name.split(".")[0] if isinstance(node, ast.Import) else (node.module or "").split(".")[0]
        for node in ast.walk(tree) if isinstance(node, ast.Import | ast.ImportFrom)
        for alias in node.names
    }

    assert "import src.bronze" in code and "src.bronze.run(" in code
    for proibido in ("requests", "ThreadPoolExecutor", "hashlib", "concurrent", "urllib", "zipfile"):
        assert proibido not in code, proibido
    assert imported <= {"pandas", "IPython", "src"}


def test_notebook_da_bronze_explica_fontes_e_hipoteses() -> None:
    nb = nbformat.read(BRONZE_NOTEBOOK, as_version=4)
    markdown = "\n".join(cell.source for cell in nb.cells if cell.cell_type == "markdown")

    for termo in ("H1", "H2", "H3", "ibge_municipios", "censo2022_agua", "censo2022_esgoto", "rc_obitos",
                  "rc_nascidos", "sinisa2023", "manifest"):
        assert termo in markdown, termo


@pytest.mark.integration
def test_ingestao_bronze__notebook_da_bronze_executa(tmp_path: Path) -> None:
    """Com a Bronze real coletada, o notebook executa sem baixar nada e fica com as saídas."""
    config = load_config(PROJECT_ROOT / "config.yaml")
    if not (config.paths.bronze / "manifest.json").is_file():
        pytest.skip("Bronze real ainda não coletada (rode `make run`)")
    copy = tmp_path / BRONZE_NOTEBOOK.name
    shutil.copy(BRONZE_NOTEBOOK, copy)

    notebooks.execute_notebook(copy, timeout=config.notebooks.timeout, cwd=PROJECT_ROOT)

    text = json.dumps(_outputs(copy), ensure_ascii=False)
    assert "0 baixados, 10 pulados, 0 falhos" in text
    assert "sha256" in text and "SINISA_Resultados_Ref2023.zip" in text
