"""Primitivas comuns de qualidade (`src/utils/quality.py`), extraídas da Silver na ressalva C5.

Confere o contrato (`CheckResult`, severidades, status, `blocking_failures`, `write_report`) e que Silver e Gold usam
**os mesmos objetos** (nenhuma cópia local que possa divergir).
"""

from __future__ import annotations

import ast
import dataclasses
import json
from pathlib import Path

import pytest

import src.gold
import src.gold.quality
import src.silver
import src.silver.quality
from src.utils import quality
from src.utils.quality import ALERTA, BLOQUEANTE, STATUS_FALHOU, STATUS_OK, CheckResult, blocking_failures, write_report
from tests.conftest import PROJECT_ROOT


def _r(nome: str, severidade: str, status: str) -> CheckResult:
    return CheckResult(nome=nome, severidade=severidade, descricao=f"descrição de {nome}", status=status)


def test_constantes_de_severidade_e_status() -> None:
    # os valores vão para os relatórios JSON já publicados (silver_qualidade.json, gold_qualidade.json)
    assert (BLOQUEANTE, ALERTA, STATUS_OK, STATUS_FALHOU) == ("bloqueante", "alerta", "ok", "falhou")


def test_blocking_failures_so_bloqueantes_que_falharam_na_ordem() -> None:
    resultados = [
        _r("c", BLOQUEANTE, STATUS_FALHOU),
        _r("a", BLOQUEANTE, STATUS_OK),
        _r("alerta_com_ocorrencias", ALERTA, STATUS_FALHOU),
        _r("b", BLOQUEANTE, STATUS_FALHOU),
        _r("alerta_ok", ALERTA, STATUS_OK),
    ]

    assert blocking_failures(resultados) == ["c", "b"]  # ordem de execução, não alfabética


def test_blocking_failures_vazio() -> None:
    assert blocking_failures([]) == []
    assert blocking_failures([_r("x", ALERTA, STATUS_FALHOU), _r("y", BLOQUEANTE, STATUS_OK)]) == []


def test_blocking_failures_compara_valores_exatos() -> None:
    # severidade/status com outra grafia não são "bloqueante"/"falhou"
    resultados = [_r("maiuscula", "Bloqueante", STATUS_FALHOU), _r("status", BLOQUEANTE, "FALHOU")]

    assert blocking_failures(resultados) == []


def test_check_result_congelado_e_detalhe_independente() -> None:
    a, b = _r("a", BLOQUEANTE, STATUS_OK), _r("b", BLOQUEANTE, STATUS_OK)
    a.detalhe["n"] = 1

    assert b.detalhe == {}  # default_factory: um dicionário por instância
    assert [f.name for f in dataclasses.fields(CheckResult)] == ["nome", "severidade", "descricao", "status", "detalhe"]
    with pytest.raises(dataclasses.FrozenInstanceError):
        a.status = STATUS_FALHOU  # type: ignore[misc]


def test_write_report_grava_json_utf8_atomico(tmp_path: Path) -> None:
    destino = tmp_path / "reports" / "sub" / "rel.json"
    relatorio = {"status": "ok", "município": "Belém", "validacoes": [dataclasses.asdict(_r("ç", ALERTA, STATUS_OK))]}

    write_report(destino, relatorio)

    bruto = destino.read_bytes()
    assert json.loads(bruto.decode("utf-8")) == relatorio
    assert "Belém".encode() in bruto  # sem escape \\u00e9
    assert bruto.endswith(b"\n")
    assert [p.name for p in destino.parent.iterdir()] == ["rel.json"]  # nenhum temporário sobrando


def test_write_report_sobrescreve_por_inteiro(tmp_path: Path) -> None:
    destino = tmp_path / "rel.json"
    write_report(destino, {"a": "x" * 1000})
    write_report(destino, {"b": 1})

    assert json.loads(destino.read_text(encoding="utf-8")) == {"b": 1}


def test_write_report_com_objeto_nao_serializavel_nao_cria_arquivo(tmp_path: Path) -> None:
    destino = tmp_path / "rel.json"

    with pytest.raises(TypeError):
        write_report(destino, {"x": object()})
    assert list(tmp_path.iterdir()) == []


@pytest.mark.parametrize("modulo", [src.silver.quality, src.gold.quality, src.silver, src.gold])
def test_silver_e_gold_usam_os_mesmos_objetos(modulo: object) -> None:
    for nome in ("CheckResult", "BLOQUEANTE", "STATUS_OK", "STATUS_FALHOU", "blocking_failures", "write_report",
                 "ALERTA"):
        if hasattr(modulo, nome):
            assert getattr(modulo, nome) is getattr(quality, nome), (modulo, nome)
    assert getattr(modulo, "CheckResult", quality.CheckResult) is quality.CheckResult


def _definicoes(arquivo: Path) -> set[str]:
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    nomes: set[str] = set()
    for no in arvore.body:
        if isinstance(no, (ast.FunctionDef, ast.ClassDef)):
            nomes.add(no.name)
        elif isinstance(no, (ast.Assign, ast.AnnAssign)):
            alvos = no.targets if isinstance(no, ast.Assign) else [no.target]
            nomes.update(t.id for t in alvos if isinstance(t, ast.Name))
    return nomes


@pytest.mark.parametrize("arquivo", ["silver/quality.py", "gold/quality.py", "silver/__init__.py", "gold/__init__.py"])
def test_nenhuma_camada_redefine_as_primitivas(arquivo: str) -> None:
    definidas = _definicoes(PROJECT_ROOT / "src" / arquivo)

    assert definidas.isdisjoint({"CheckResult", "BLOQUEANTE", "ALERTA", "STATUS_OK", "STATUS_FALHOU",
                                 "blocking_failures", "write_report"}), definidas
