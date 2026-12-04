"""Ressalvas R2 e R3 da auditoria da `ingestao-bronze` (`lauda/auditoria/AUDITORIA_ingestao-bronze.md`).

- **R2**: `data/bronze/**` com o atributo `text` desligado (`.gitattributes`), avaliado pelo próprio git
  (`git check-attr`), para que nenhuma configuração de fim de linha altere os bytes (e o sha256) da Bronze.
- **R3**: código de log sem teste — remoção de ANSI em `_first_line`, `quiet_jupyter_logs`, `KERNEL_ARGUMENTS`
  repassado ao `NotebookClient` e `display_path` dentro e fora da raiz (mutantes M5–M8).
"""

from __future__ import annotations

import logging
import shutil
import subprocess
from pathlib import Path
from typing import Any

import pytest
from nbclient.exceptions import CellExecutionError

from src.utils import notebooks
from src.utils.files import display_path
from tests.conftest import PROJECT_ROOT

# --- R2 -----------------------------------------------------------------------------------------------------------


def _check_attr(*paths: str) -> dict[str, str]:
    if shutil.which("git") is None:
        pytest.skip("git não encontrado no PATH")
    saida = subprocess.run(["git", "-C", str(PROJECT_ROOT), "check-attr", "text", "--", *paths],
                           capture_output=True, text=True, check=False)
    if saida.returncode != 0:
        pytest.skip(f"git check-attr indisponível aqui: {saida.stderr.strip()}")
    resultado = {}
    for linha in saida.stdout.splitlines():
        caminho, _, valor = linha.rpartition(": ")
        resultado[caminho.removesuffix(": text")] = valor
    return resultado


def test_r2_bronze_com_text_unset_no_gitattributes() -> None:
    bronze = ["data/bronze/manifest.json", "data/bronze/rc_obitos/rc_obitos_2022.json",
              "data/bronze/censo2022_agua/censo2022_agua.json", "data/bronze/sinisa2023/SINISA_Resultados_Ref2023.zip",
              "data/bronze/fonte_nova/sub/arquivo_futuro.json"]  # caminho ainda inexistente: a regra vale para **

    attrs = _check_attr(*bronze)

    assert attrs == {p: "unset" for p in bronze}


def test_r2_regra_nao_vaza_para_fora_da_bronze() -> None:
    fora = ["src/pipeline.py", "config.yaml", "data/reports/gold_qualidade.json", "tests/fixtures/bronze/sidra_bom_acentos_crlf.json"]

    attrs = _check_attr(*fora)

    assert attrs == {p: "unspecified" for p in fora}


def test_r2_gitattributes_declara_a_regra() -> None:
    linhas = [l.strip() for l in (PROJECT_ROOT / ".gitattributes").read_text(encoding="utf-8").splitlines()
              if l.strip() and not l.lstrip().startswith("#")]

    assert "data/bronze/** -text" in linhas


def test_r2_arquivos_crlf_da_bronze_versionados_sem_normalizacao() -> None:
    """O blob no índice do git é byte a byte o arquivo em disco (com CRLF), logo o sha256 do manifesto vale num clone."""
    if shutil.which("git") is None:
        pytest.skip("git não encontrado no PATH")
    caminho = "data/bronze/rc_obitos/rc_obitos_2022.json"
    if not (PROJECT_ROOT / caminho).is_file():
        pytest.skip("Bronze real ausente nesta cópia")
    blob = subprocess.run(["git", "-C", str(PROJECT_ROOT), "show", f":{caminho}"], capture_output=True, check=False)
    if blob.returncode != 0:
        pytest.skip(f"arquivo fora do índice do git: {blob.stderr.decode(errors='replace').strip()}")

    disco = (PROJECT_ROOT / caminho).read_bytes()
    assert b"\r\n" in disco
    assert blob.stdout == disco


# --- R3: _first_line ----------------------------------------------------------------------------------------------


def test_r3_first_line_remove_cores_ansi() -> None:
    erro = CellExecutionError(
        traceback="\x1b[31m---------\x1b[39m\n\x1b[31mValueError\x1b[39m: falha \x1b[1;32mverde\x1b[0m\n\n",
        ename="ValueError", evalue="falha verde",
    )

    resumo = notebooks._first_line(erro)

    assert "\x1b" not in resumo
    assert resumo == "CellExecutionError: ValueError: falha verde"


@pytest.mark.parametrize(
    "mensagem, esperado",
    [("linha 1\n\n  \x1b[0;31mKeyError\x1b[0m: 'x'  \n\n", "RuntimeError: KeyError: 'x'"),
     ("", "RuntimeError: sem mensagem"),
     ("\x1b[31m\x1b[39m\n", "RuntimeError: sem mensagem"),
     ("sem cor", "RuntimeError: sem cor")],
)
def test_r3_first_line_ultima_linha_nao_vazia(mensagem: str, esperado: str) -> None:
    assert notebooks._first_line(RuntimeError(mensagem)) == esperado


# --- R3: quiet_jupyter_logs -----------------------------------------------------------------------------------------


@pytest.fixture
def jupyter_logger() -> Any:
    logger = logging.getLogger(notebooks.JUPYTER_LOGGER)
    nivel, filtros = logger.level, list(logger.filters)
    yield logger
    logger.setLevel(nivel)
    logger.filters[:] = filtros


def test_r3_quiet_jupyter_logs_nivel_warning_e_filtro_idempotente(jupyter_logger: logging.Logger) -> None:
    jupyter_logger.setLevel(logging.DEBUG)
    jupyter_logger.filters.clear()

    notebooks.quiet_jupyter_logs()
    notebooks.quiet_jupyter_logs()

    assert notebooks.JUPYTER_LOGGER == "traitlets"
    assert jupyter_logger.level == logging.WARNING
    assert not jupyter_logger.isEnabledFor(logging.INFO)
    assert sum(isinstance(f, notebooks._BenignJupyterFilter) for f in jupyter_logger.filters) == 1


def test_r3_quiet_jupyter_logs_descarta_so_o_aviso_benigno(jupyter_logger: logging.Logger,
                                                          caplog: pytest.LogCaptureFixture) -> None:
    notebooks.quiet_jupyter_logs()

    with caplog.at_level(logging.WARNING, logger=notebooks.JUPYTER_LOGGER):
        jupyter_logger.warning("Could not destroy zmq context for %s", "<ctx>")
        jupyter_logger.warning("Kernel died unexpectedly")
        jupyter_logger.error("Erro real do Jupyter")
        jupyter_logger.info("ruído informativo")

    mensagens = [r.getMessage() for r in caplog.records if r.name == notebooks.JUPYTER_LOGGER]
    assert mensagens == ["Kernel died unexpectedly", "Erro real do Jupyter"]


def test_r3_execute_all_silencia_o_jupyter(jupyter_logger: logging.Logger, monkeypatch: pytest.MonkeyPatch,
                                            base_config: dict[str, Any], write_config: Any) -> None:
    from src.config import load_config

    jupyter_logger.setLevel(logging.DEBUG)
    jupyter_logger.filters.clear()
    base_config["notebooks"]["camadas"] = []

    notebooks.execute_all(load_config(write_config(base_config)))

    assert jupyter_logger.level == logging.WARNING
    assert any(isinstance(f, notebooks._BenignJupyterFilter) for f in jupyter_logger.filters)


# --- R3: KERNEL_ARGUMENTS -------------------------------------------------------------------------------------------


def test_r3_kernel_arguments_repassados_ao_notebook_client(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import nbformat
    from nbformat.v4 import new_code_cell, new_notebook

    path = tmp_path / "n.ipynb"
    nbformat.write(new_notebook(cells=[new_code_cell("1")]), path)
    recebidos: dict[str, Any] = {}

    class ClienteFalso:
        def __init__(self, nb: Any, **kwargs: Any) -> None:
            recebidos.update(kwargs)

        def execute(self) -> None:
            return None

    monkeypatch.setattr(notebooks, "NotebookClient", ClienteFalso)
    monkeypatch.setattr(notebooks, "project_kernel_manager", lambda: "km")

    notebooks.execute_notebook(path, timeout=7, cwd=tmp_path)

    assert notebooks.KERNEL_ARGUMENTS == ("--IPKernelApp.log_level=ERROR",)
    assert recebidos["extra_arguments"] == ["--IPKernelApp.log_level=ERROR"]
    assert recebidos["timeout"] == 7 and recebidos["km"] == "km"
    assert recebidos["resources"] == {"metadata": {"path": str(tmp_path)}}


# --- R3: display_path ------------------------------------------------------------------------------------------------


@pytest.mark.parametrize(
    "caminho, esperado",
    [("/proj/data/bronze/x.json", "data/bronze/x.json"), ("/proj", "."), ("/outro/data/x.json", "/outro/data/x.json"),
     ("/projeto2/x", "/projeto2/x")],  # prefixo de texto igual mas fora da raiz
)
def test_r3_display_path_dentro_e_fora_da_raiz(caminho: str, esperado: str) -> None:
    resultado = display_path(Path(caminho), Path("/proj"))

    assert resultado == Path(esperado)
    assert resultado.is_absolute() == esperado.startswith("/")
