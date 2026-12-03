"""Primitivas comuns das validações de qualidade das camadas Silver e Gold.

Cada camada declara as próprias validações (`src.silver.quality`, `src.gold.quality`); este módulo guarda só o que é
genérico: o formato do resultado de uma validação (`CheckResult`), as constantes de severidade e de status, a lista das
bloqueantes que falharam (com o resumo de cada uma) e a gravação atômica do relatório JSON em `paths.reports`.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from src.utils.files import atomic_write_json

BLOQUEANTE: str = "bloqueante"
"""Severidade de validação que, se falhar, interrompe a camada (a transação é desfeita)."""

ALERTA: str = "alerta"
"""Severidade de validação que só registra números no relatório; nunca interrompe a camada."""

STATUS_OK: str = "ok"
"""Status de uma validação que passou."""

STATUS_FALHOU: str = "falhou"
"""Status de uma validação que falhou (ou de um alerta que encontrou ocorrências)."""


@dataclass(frozen=True)
class CheckResult:
    """Resultado de uma validação.

    Attributes:
        nome: Nome da validação.
        severidade: `bloqueante` ou `alerta`.
        descricao: O que a validação confere.
        status: `ok` ou `falhou`.
        detalhe: Números que sustentam o status.
    """

    nome: str
    severidade: str
    descricao: str
    status: str
    detalhe: dict[str, Any] = field(default_factory=dict)


def blocking_failures(results: list[CheckResult]) -> list[str]:
    """Nomes das validações bloqueantes que falharam.

    Args:
        results: Resultados das validações de uma camada.

    Returns:
        Os nomes, na ordem em que as validações foram executadas.
    """
    return [r.nome for r in results if r.severidade == BLOQUEANTE and r.status == STATUS_FALHOU]


def failure_summary(results: list[CheckResult]) -> list[str]:
    """Nome e resumo (`detalhe["resumo"]`, quando houver) de cada validação bloqueante que falhou, para a mensagem de erro.

    Args:
        results: Resultados das validações de uma camada.

    Returns:
        Um texto por validação bloqueante que falhou, na ordem de execução.
    """
    return [
        f"{r.nome} ({r.detalhe['resumo']})" if r.detalhe.get("resumo") else r.nome
        for r in results if r.severidade == BLOQUEANTE and r.status == STATUS_FALHOU
    ]


def write_report(path: Path, report: dict[str, Any]) -> None:
    """Grava o relatório de qualidade (JSON UTF-8, de forma atômica).

    Args:
        path: Caminho do relatório.
        report: Conteúdo serializável.
    """
    atomic_write_json(path, report)
