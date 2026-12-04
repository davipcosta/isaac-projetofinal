"""Plano de coleta da Bronze: expande as fontes do `config.yaml` em tarefas de download.

O plano é puro (não acessa rede nem disco): cada fonte vira uma tarefa, ou uma por ano quando declara
`years` (o marcador `{ano}` é substituído na URL e no nome do arquivo). As tarefas são imutáveis e saem
ordenadas por (`source_id`, `filename`), ordem que também é a do manifesto.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath

from src.config import YEAR_PLACEHOLDER, Config, SourceConfig


@dataclass(frozen=True)
class DownloadTask:
    """Um arquivo a coletar.

    Attributes:
        source_id: Id da fonte (também o subdiretório em `paths.bronze`).
        filename: Nome do arquivo na Bronze.
        url: URL de download (já com o ano substituído).
        format: Formato do arquivo (`sidra_json`, `json`, `geojson` ou `zip`), que define a checagem estrutural.
        expected_member: Membro que o zip deve conter (só para `zip`).
        year: Ano do arquivo, quando a fonte é anual.
    """

    source_id: str
    filename: str
    url: str
    format: str
    expected_member: str | None = None
    year: int | None = None

    @property
    def relative_path(self) -> str:
        """Caminho relativo ao diretório da Bronze, com `/` (ex.: `rc_obitos/rc_obitos_2021.json`)."""
        return str(PurePosixPath(self.source_id, self.filename))

    @property
    def key(self) -> tuple[str, str]:
        """Chave lógica no manifesto: (`source_id`, `filename`)."""
        return (self.source_id, self.filename)


def plan_downloads(config: Config) -> list[DownloadTask]:
    """Expande as fontes da configuração em tarefas de download ordenadas.

    Args:
        config: Configuração validada.

    Returns:
        Tarefas ordenadas por (`source_id`, `filename`), sem repetição.
    """
    tasks = [task for source in config.sources for task in _expand(source)]
    return sorted(tasks, key=lambda task: task.key)


def _expand(source: SourceConfig) -> list[DownloadTask]:
    """Gera as tarefas de uma fonte: uma por ano, ou uma única se a fonte não for anual."""
    if not source.years:
        return [DownloadTask(source.id, source.filename, source.url, source.format, source.expected_member)]
    return [
        DownloadTask(
            source_id=source.id,
            filename=source.filename.replace(YEAR_PLACEHOLDER, str(year)),
            url=source.url.replace(YEAR_PLACEHOLDER, str(year)),
            format=source.format,
            expected_member=source.expected_member,
            year=year,
        )
        for year in source.years
    ]
