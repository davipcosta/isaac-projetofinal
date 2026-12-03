"""Teste estático (offline, roda também em `make test`): o oráculo da conservação de totais não depende do pipeline.

Spec `reprodutibilidade`, "Exposições recalculadas da fonte" / requisito "Conservação de totais de ponta a ponta":
os testes leem a Bronze só com a biblioteca padrão, com os códigos SIDRA como constantes do próprio teste, e não
importam `src.silver` nem `src.gold`. Conferido pela AST dos módulos (imports em qualquer nível, inclusive dentro de
funções, e `importlib`/`__import__` dinâmicos).
"""

from __future__ import annotations

import ast
import sys
from pathlib import Path

import pytest

AQUI = Path(__file__).resolve().parent
ORACULO = AQUI / "oraculo_bronze.py"
CONSERVACAO = AQUI / "test_conservacao.py"
BANCO_REAL = AQUI / "banco_real.py"


def _imports(arquivo: Path) -> set[str]:
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    nomes: set[str] = set()
    for no in ast.walk(arvore):
        if isinstance(no, ast.Import):
            nomes.update(a.name for a in no.names)
        elif isinstance(no, ast.ImportFrom):
            base = ("." * no.level) + (no.module or "")
            nomes.add(base)
            nomes.update(f"{base}.{a.name}" for a in no.names)
        elif isinstance(no, ast.Call):
            alvo = no.func
            nome = alvo.attr if isinstance(alvo, ast.Attribute) else alvo.id if isinstance(alvo, ast.Name) else ""
            if nome in ("import_module", "__import__") and no.args and isinstance(no.args[0], ast.Constant):
                nomes.add(str(no.args[0].value))
    return nomes


def _raiz(modulo: str) -> str:
    return modulo.split(".")[0]


@pytest.mark.parametrize("arquivo", [ORACULO, CONSERVACAO, BANCO_REAL], ids=lambda p: p.name)
def test_oraculo_nao_importa_o_pipeline(arquivo: Path) -> None:
    importados = _imports(arquivo)

    assert importados, arquivo
    proibidos = {m for m in importados if _raiz(m) == "src" or m.startswith(".")}
    assert proibidos == set(), proibidos


def test_oraculo_da_bronze_usa_so_a_biblioteca_padrao() -> None:
    raizes = {_raiz(m) for m in _imports(ORACULO)} - {"__future__"}

    assert raizes <= set(sys.stdlib_module_names), raizes - set(sys.stdlib_module_names)


def test_testes_de_conservacao_usam_so_stdlib_psycopg_pytest_e_o_oraculo() -> None:
    externos = {m for m in _imports(CONSERVACAO) if _raiz(m) not in sys.stdlib_module_names}

    assert externos <= {"psycopg", "pytest", "tests.integration", "tests.integration.oraculo_bronze",
                        "tests.integration.banco_real"}, externos


@pytest.mark.parametrize("arquivo", [ORACULO, CONSERVACAO], ids=lambda p: p.name)
def test_codigos_sidra_sao_constantes_e_nao_vem_do_config(arquivo: Path) -> None:
    arvore = ast.parse(arquivo.read_text(encoding="utf-8"))
    docstrings = {id(no.body[0].value) for no in ast.walk(arvore)
                  if isinstance(no, (ast.Module, ast.FunctionDef, ast.ClassDef)) and no.body
                  and isinstance(no.body[0], ast.Expr) and isinstance(no.body[0].value, ast.Constant)}
    textos = {no.value for no in ast.walk(arvore)
              if isinstance(no, ast.Constant) and isinstance(no.value, str) and id(no) not in docstrings}

    assert not any("config" in t for t in textos), [t for t in textos if "config" in t]
    assert "yaml" not in {_raiz(m) for m in _imports(arquivo)}
    if arquivo == ORACULO:
        for codigo in ("5922", "5923", "5931", "5935", "72129", "72144", "46292", "46290", "72113", "92858", "72114",
                       "72115", "92861"):
            assert codigo in textos, codigo


def test_detector_de_imports_pega_import_proibido(tmp_path: Path) -> None:
    # controle do próprio detector: um módulo que importa o pipeline de várias formas é reprovado
    falso = tmp_path / "falso.py"
    falso.write_text("import json\n"
                     "def f():\n    from src.silver import load\n"
                     "import importlib\nimportlib.import_module('src.gold')\n", encoding="utf-8")

    assert {"src.silver", "src.gold"} <= _imports(falso)
