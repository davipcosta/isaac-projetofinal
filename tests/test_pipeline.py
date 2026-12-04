"""Testes do orquestrador `src.pipeline` (cenários da spec `execucao-pipeline`)."""

from __future__ import annotations

import importlib
import re
import subprocess
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

import pytest

from src import pipeline
from src.config import Config, load_config
from src.utils.run_options import RunOptions
from tests.conftest import PROJECT_ROOT

Calls = list[tuple[str, RunOptions]]


@pytest.fixture
def calls(monkeypatch: pytest.MonkeyPatch) -> Calls:
    """Substitui o `run` de cada camada por um registrador de chamadas (ordem e opções)."""
    recorded: Calls = []

    def make_runner(name: str) -> Callable[[Config, RunOptions], None]:
        def runner(config: Config, options: RunOptions) -> None:
            assert isinstance(config, Config)
            recorded.append((name, options))

        return runner

    for name in pipeline.LAYERS:
        monkeypatch.setattr(importlib.import_module(f"src.{name}"), "run", make_runner(name))
    return recorded


def _names(calls: Calls) -> list[str]:
    return [name for name, _ in calls]


def _log_text(config_file: Path) -> str:
    return load_config(config_file).log_file.read_text(encoding="utf-8")


# --- Comando único de execução ---------------------------------------------------------------------------


def test_execucao_completa(config_file: Path, calls: Calls) -> None:
    code = pipeline.main(["--config", str(config_file)])

    assert code == 0
    assert _names(calls) == ["bronze", "silver", "gold"]


def test_execucao_completa_com_camadas_reais(silver_config_file: Path) -> None:
    """Camadas reais sobre a Bronze sintética coerente (Silver e Gold rodam de ponta a ponta; changes limpeza-silver
    e agregacao-gold)."""
    config_file = silver_config_file
    assert pipeline.main(["--config", str(config_file)]) == 0
    assert "Gold: 3 tabelas" in _log_text(config_file)


def test_execucao_parcial(config_file: Path, calls: Calls) -> None:
    assert pipeline.main(["--config", str(config_file), "--camadas", "silver", "gold"]) == 0
    assert _names(calls) == ["silver", "gold"]


def test_execucao_parcial_respeita_ordem_canonica(config_file: Path, calls: Calls) -> None:
    assert pipeline.main(["--config", str(config_file), "--camadas", "gold", "bronze", "gold"]) == 0
    assert _names(calls) == ["bronze", "gold"]


def test_camada_invalida(config_file: Path, calls: Calls, capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        pipeline.main(["--config", str(config_file), "--camadas", "platina"])

    assert exc_info.value.code != 0
    err = capsys.readouterr().err
    assert "usage:" in err
    assert "platina" in err
    assert calls == []


def test_refresh_repassado_as_camadas(config_file: Path, calls: Calls) -> None:
    pipeline.main(["--config", str(config_file), "--refresh"])
    assert all(options.refresh for _, options in calls)

    calls.clear()
    pipeline.main(["--config", str(config_file)])
    assert calls and not any(options.refresh for _, options in calls)


# --- Falha interrompe o pipeline -------------------------------------------------------------------------


def test_erro_na_camada_silver(config_file: Path, calls: Calls, monkeypatch: pytest.MonkeyPatch) -> None:
    def boom(config: Config, options: RunOptions) -> None:
        calls.append(("silver", options))
        raise RuntimeError("falha simulada na silver")

    monkeypatch.setattr(importlib.import_module("src.silver"), "run", boom)

    code = pipeline.main(["--config", str(config_file)])

    assert code != 0
    assert _names(calls) == ["bronze", "silver"]
    log = _log_text(config_file)
    assert re.search(r"\| ERROR \| src\.pipeline \| Camada silver: falhou", log)
    assert "RuntimeError: falha simulada na silver" in log
    assert "Camada gold: início" not in log


# --- Configuração centralizada e validada ----------------------------------------------------------------


def test_chave_obrigatoria_ausente_via_pipeline(
    write_config: Callable[[dict[str, Any]], Path],
    base_config: dict[str, Any],
    calls: Calls,
    capsys: pytest.CaptureFixture[str],
) -> None:
    del base_config["database"]["maintenance_dbname"]
    config_file = write_config(base_config)

    code = pipeline.main(["--config", str(config_file)])

    assert code != 0
    assert calls == []
    assert "'database.maintenance_dbname'" in capsys.readouterr().err


def test_config_inexistente_via_pipeline(tmp_path: Path, calls: Calls) -> None:
    assert pipeline.main(["--config", str(tmp_path / "nao_existe.yaml")]) != 0
    assert calls == []


# --- Logging padronizado ---------------------------------------------------------------------------------


def test_log_em_arquivo_inicio_e_fim_de_cada_camada(config_file: Path, calls: Calls) -> None:
    pipeline.main(["--config", str(config_file)])

    log = _log_text(config_file)
    for layer in pipeline.LAYERS:
        assert re.search(rf"\| INFO \| src\.pipeline \| Camada {layer}: início$", log, re.MULTILINE)
        assert re.search(rf"\| INFO \| src\.pipeline \| Camada {layer}: fim em \d+\.\d{{3}} s$", log, re.MULTILINE)
    assert re.search(r"Pipeline concluído em \d+\.\d{3} s", log)


def test_log_so_das_camadas_executadas(config_file: Path, calls: Calls) -> None:
    pipeline.main(["--config", str(config_file), "--camadas", "gold"])

    log = _log_text(config_file)
    assert "Camada gold: início" in log
    assert "Camada bronze: início" not in log
    assert "Camada silver: início" not in log


# --- Funções auxiliares ----------------------------------------------------------------------------------


def test_canonical_order() -> None:
    assert pipeline.canonical_order(["gold", "silver"]) == ["silver", "gold"]
    assert pipeline.canonical_order([]) == []


def test_config_padrao_e_o_da_raiz() -> None:
    assert pipeline.DEFAULT_CONFIG == PROJECT_ROOT / "config.yaml"
    assert pipeline.build_parser().parse_args([]).config == PROJECT_ROOT / "config.yaml"


# --- Linha de comando real (subprocesso) -----------------------------------------------------------------


def _run_module(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, "-m", "src.pipeline", *args],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
    )


def test_cli_execucao_completa(silver_config_file: Path) -> None:
    """Camadas reais sobre a Bronze sintética coerente (a Silver roda de ponta a ponta; change limpeza-silver)."""
    config_file = silver_config_file
    result = _run_module("--config", str(config_file))

    assert result.returncode == 0, result.stderr
    assert result.stdout == ""
    assert "| INFO | src.pipeline | Pipeline concluído" in result.stderr
    assert "__main__" not in result.stderr


def test_cli_camada_invalida() -> None:
    result = _run_module("--camadas", "platina")

    assert result.returncode != 0
    assert "usage:" in result.stderr


# --- Casos adicionados pelo tester (change setup-projeto) ------------------------------------------------


def _fail(layer: str, calls: Calls) -> Callable[[Config, RunOptions], None]:
    def boom(config: Config, options: RunOptions) -> None:
        calls.append((layer, options))
        raise ValueError(f"falha simulada na {layer}")

    return boom


def test_execucao_pipeline__configuracao_valida__sem_config_usa_o_do_repositorio(
    config_file: Path, calls: Calls, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Sem `--config`, o orquestrador carrega o config.yaml da raiz (redirecionado aqui para tmp_path)."""
    lidos: list[Path] = []

    def spy(path: Path) -> Config:
        lidos.append(Path(path))
        return load_config(config_file)

    monkeypatch.setattr(pipeline, "load_config", spy)

    assert pipeline.main([]) == 0
    assert lidos == [PROJECT_ROOT / "config.yaml"]
    assert _names(calls) == ["bronze", "silver", "gold"]


def test_erro_na_camada_bronze_impede_silver_e_gold(
    config_file: Path, calls: Calls, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(importlib.import_module("src.bronze"), "run", _fail("bronze", calls))

    code = pipeline.main(["--config", str(config_file)])

    assert code == pipeline.EXIT_FAILURE
    assert _names(calls) == ["bronze"]
    log = _log_text(config_file)
    assert re.search(r"\| ERROR \| src\.pipeline \| Camada bronze: falhou após \d+\.\d{3} s", log)
    assert "camadas não executadas: silver, gold" in log
    assert "Camada silver: início" not in log
    assert "Pipeline concluído" not in log


def test_erro_na_camada_gold_retorna_falha(config_file: Path, calls: Calls, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(importlib.import_module("src.gold"), "run", _fail("gold", calls))

    assert pipeline.main(["--config", str(config_file)]) == pipeline.EXIT_FAILURE
    assert _names(calls) == ["bronze", "silver", "gold"]
    log = _log_text(config_file)
    assert "Camada gold: falhou" in log
    assert "Pipeline terminou com erro" in log
    assert "camadas não executadas" not in log


def test_execucao_pipeline__erro_na_camada_silver__registra_camadas_puladas(
    config_file: Path, calls: Calls, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(importlib.import_module("src.silver"), "run", _fail("silver", calls))

    assert pipeline.main(["--config", str(config_file), "--camadas", "silver", "gold"]) == pipeline.EXIT_FAILURE
    assert _names(calls) == ["silver"]
    log = _log_text(config_file)
    assert "camadas não executadas: gold" in log
    assert "ValueError: falha simulada na silver" in log  # traceback registrado


@pytest.mark.parametrize(
    "camadas, esperado",
    [
        (["silver", "silver"], ["silver"]),
        (["gold", "gold", "gold"], ["gold"]),
        (["gold", "silver", "bronze"], ["bronze", "silver", "gold"]),
        (["silver", "bronze", "silver", "bronze"], ["bronze", "silver"]),
    ],
)
def test_execucao_pipeline__execucao_parcial__repetidas_e_fora_de_ordem(
    config_file: Path, calls: Calls, camadas: list[str], esperado: list[str]
) -> None:
    assert pipeline.main(["--config", str(config_file), "--camadas", *camadas]) == 0
    assert _names(calls) == esperado


@pytest.mark.parametrize(
    "argumentos",
    [
        ["--camadas"],  # sem valores
        ["--camadas", "silver", "platina"],  # uma válida e uma inválida
        ["--camadas", "Silver"],  # nomes são sensíveis a maiúsculas
        ["--camadas", "bronze,silver"],  # separador errado
        ["--opcao-inexistente"],
    ],
)
def test_execucao_pipeline__camada_invalida__variantes(
    config_file: Path, calls: Calls, capsys: pytest.CaptureFixture[str], argumentos: list[str]
) -> None:
    with pytest.raises(SystemExit) as exc_info:
        pipeline.main(["--config", str(config_file), *argumentos])

    assert exc_info.value.code == 2
    assert "usage:" in capsys.readouterr().err
    assert calls == []
    assert not load_config(config_file).log_file.exists()


def test_execucao_pipeline__log_em_arquivo__local_e_nome_do_config(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any], tmp_path: Path, calls: Calls
) -> None:
    base_config["paths"]["logs"] = "registros/execuções"
    base_config["logging"]["filename"] = "execucao.log"

    assert pipeline.main(["--config", str(write_config(base_config))]) == 0

    log_file = tmp_path / "registros" / "execuções" / "execucao.log"
    assert log_file.is_file()
    assert "Camada gold: fim em" in log_file.read_text(encoding="utf-8")
    assert not (tmp_path / "data" / "logs" / "pipeline.log").exists()


def test_execucao_pipeline__log_em_arquivo__inicio_antes_do_fim_em_ordem(config_file: Path, calls: Calls) -> None:
    pipeline.main(["--config", str(config_file)])

    eventos = re.findall(r"Camada (\w+): (início|fim em \d+\.\d{3} s)$", _log_text(config_file), re.MULTILINE)
    assert [(camada, evento.split(" ")[0]) for camada, evento in eventos] == [
        ("bronze", "início"), ("bronze", "fim"),
        ("silver", "início"), ("silver", "fim"),
        ("gold", "início"), ("gold", "fim"),
    ]


def test_execucao_pipeline__log_em_arquivo__tempo_decorrido_reflete_a_camada(
    config_file: Path, calls: Calls, monkeypatch: pytest.MonkeyPatch
) -> None:
    def lenta(config: Config, options: RunOptions) -> None:
        import time

        time.sleep(0.05)

    monkeypatch.setattr(importlib.import_module("src.silver"), "run", lenta)
    pipeline.main(["--config", str(config_file)])

    match = re.search(r"Camada silver: fim em (\d+\.\d{3}) s", _log_text(config_file))
    assert match is not None
    assert float(match.group(1)) >= 0.05


def test_log_em_arquivo_acumula_entre_execucoes(config_file: Path, calls: Calls) -> None:
    pipeline.main(["--config", str(config_file)])
    pipeline.main(["--config", str(config_file), "--camadas", "gold"])

    log = _log_text(config_file)
    assert log.count("Camada gold: início") == 2
    assert log.count("Camada bronze: início") == 1


def test_configuracao_invalida_nao_cria_arquivo_de_log(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any], tmp_path: Path, calls: Calls
) -> None:
    del base_config["http"]["timeout"]

    assert pipeline.main(["--config", str(write_config(base_config))]) == pipeline.EXIT_FAILURE
    assert calls == []
    assert not (tmp_path / "data").exists()


# --- Código de saída real via subprocesso (`python -m src.pipeline`) -------------------------------------


def _run_module_env(*args: str, env_extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    import os

    env = {**os.environ, **(env_extra or {})}
    return subprocess.run(
        [sys.executable, "-m", "src.pipeline", *args],
        cwd=PROJECT_ROOT,
        capture_output=True,
        text=True,
        timeout=120,
        check=False,
        env=env,
    )


def test_execucao_pipeline__execucao_completa__subprocesso_ordem_no_log(silver_config_file: Path) -> None:
    """Camadas reais sobre a Bronze sintética coerente (a Silver roda de ponta a ponta; change limpeza-silver)."""
    config_file = silver_config_file
    result = _run_module("--config", str(config_file))

    assert result.returncode == 0, result.stderr
    inicios = re.findall(r"Camada (\w+): início", _log_text(config_file))
    assert inicios == ["bronze", "silver", "gold"]


def test_execucao_pipeline__execucao_parcial__subprocesso(silver_config_file: Path) -> None:
    """Camadas reais sobre a Bronze sintética coerente (a Silver roda de ponta a ponta; change limpeza-silver)."""
    config_file = silver_config_file
    result = _run_module("--config", str(config_file), "--camadas", "gold", "silver")

    assert result.returncode == 0, result.stderr
    assert re.findall(r"Camada (\w+): início", _log_text(config_file)) == ["silver", "gold"]


def test_execucao_pipeline__camada_invalida__subprocesso_codigo_2(config_file: Path) -> None:
    result = _run_module("--config", str(config_file), "--camadas", "silver", "diamante")

    assert result.returncode == 2
    assert "usage:" in result.stderr
    assert "diamante" in result.stderr
    assert not load_config(config_file).log_file.exists()


def test_execucao_pipeline__chave_obrigatoria_ausente__subprocesso(
    write_config: Callable[[dict[str, Any]], Path], base_config: dict[str, Any], tmp_path: Path
) -> None:
    del base_config["database"]["maintenance_dbname"]

    result = _run_module("--config", str(write_config(base_config)))

    assert result.returncode == 1
    assert "'database.maintenance_dbname'" in result.stderr
    assert "Camada" not in result.stderr  # nenhuma camada começou
    assert "Traceback" not in result.stderr
    assert not (tmp_path / "data").exists()


_SITECUSTOMIZE_FALHA = '''
import src.{camada} as _camada


def _boom(config, options):
    raise RuntimeError("falha injetada na {camada} (subprocesso)")


_camada.run = _boom
'''


def _injeta_falha(tmp_path: Path, camada: str) -> dict[str, str]:
    """Cria um `sitecustomize` que troca `src.<camada>.run` por uma função que levanta exceção."""
    import os

    hook = tmp_path / "hook"
    hook.mkdir()
    (hook / "sitecustomize.py").write_text(_SITECUSTOMIZE_FALHA.format(camada=camada), encoding="utf-8")
    return {"PYTHONPATH": os.pathsep.join([str(hook), str(PROJECT_ROOT)])}


def test_execucao_pipeline__erro_na_camada_silver__subprocesso(config_file: Path, tmp_path: Path) -> None:
    result = _run_module_env("--config", str(config_file), env_extra=_injeta_falha(tmp_path, "silver"))

    assert result.returncode == 1, result.stderr
    log = _log_text(config_file)
    assert re.search(r"\| ERROR \| src\.pipeline \| Camada silver: falhou após \d+\.\d{3} s", log)
    assert "RuntimeError: falha injetada na silver (subprocesso)" in log
    assert "Camada bronze: fim em" in log
    assert "Camada gold: início" not in log


def test_erro_na_camada_bronze__subprocesso(config_file: Path, tmp_path: Path) -> None:
    result = _run_module_env("--config", str(config_file), env_extra=_injeta_falha(tmp_path, "bronze"))

    assert result.returncode == 1, result.stderr
    log = _log_text(config_file)
    assert "Camada bronze: falhou" in log
    assert "Camada silver: início" not in log
    assert "Camada gold: início" not in log
