"""Apoio aos testes da Silver: uma Bronze sintética pequena, **coerente** com as regras da seção `silver`.

`populate_silver_bronze(config)` grava, para os municípios de `MINI_MUNICIPIOS`, arquivos no formato real de cada
fonte (JSON do SIDRA com cabeçalho na linha 0, lista da API de Localidades e um zip com a planilha do SINISA gerada
com openpyxl) e o manifesto correspondente, de modo que a camada Silver roda de ponta a ponta sem rede. A config
de teste precisa declarar `silver.municipios_esperados = len(MINI_MUNICIPIOS)` (ver `mini_silver_config`).
"""

from __future__ import annotations

import io
import json
import zipfile
from collections.abc import Mapping
from typing import Any

import openpyxl

from src.bronze.manifest import ManifestEntry, manifest_path, write_manifest
from src.bronze.plan import plan_downloads
from src.config import Config
from src.utils.files import atomic_write_bytes

MINI_MUNICIPIOS: tuple[tuple[str, str], ...] = (
    ("1500107", "Abaetetuba"),
    ("1501782", "Breu Branco"),
    ("1504208", "Marabá"),
)
"""Municípios da Bronze sintética (código, nome)."""

_ZIP_DATE_TIME: tuple[int, int, int, int, int, int] = (2024, 1, 1, 0, 0, 0)


def mini_silver_config(base_config: dict[str, Any]) -> dict[str, Any]:
    """Ajusta a config de teste para a Bronze sintética (número de municípios esperado)."""
    base_config["silver"]["municipios_esperados"] = len(MINI_MUNICIPIOS)
    return base_config


def _sidra(header_extra: Mapping[str, str], rows: list[dict[str, str]]) -> bytes:
    header = {"NC": "Nível Territorial (Código)", "D1C": "Município (Código)", "D1N": "Município",
              "D3C": "Ano (Código)", "V": "Valor", **header_extra}
    return json.dumps([header, *rows], ensure_ascii=False).encode("utf-8")


def _row(code: str, name: str, year: int, value: int | str, extra: Mapping[str, str]) -> dict[str, str]:
    text = value if isinstance(value, str) else ("-" if value == 0 else str(value))
    return {"NC": "6", "D1C": code, "D1N": f"{name} - PA", "D3C": str(year), "V": text, **extra}


def _censo(table: Any, year: int) -> bytes:
    """Folhas com valores 0..n (0 vira "-"), total = soma, subtotais com qualquer valor."""
    rows: list[dict[str, str]] = []
    for index, (code, name) in enumerate(MINI_MUNICIPIOS):
        values = {c.codigo: (index + position) % 4 * 10 for position, c in enumerate(table.categorias)}
        rows.append(_row(code, name, year, sum(values.values()),
                         {table.campo_categoria: str(table.total), table.campo_rotulo: "Total"}))
        for subtotal in table.subtotais_descartados:
            rows.append(_row(code, name, year, 7, {table.campo_categoria: str(subtotal), table.campo_rotulo: "Sub"}))
        for category in table.categorias:
            rows.append(_row(code, name, year, values[category.codigo],
                             {table.campo_categoria: str(category.codigo), table.campo_rotulo: category.descricao}))
    return _sidra({table.campo_categoria: "Categoria (Código)", table.campo_rotulo: "Categoria"}, rows)


def _obitos(config: Config, year: int) -> bytes:
    obitos = config.silver.obitos
    rows: list[dict[str, str]] = []
    for index, (code, name) in enumerate(MINI_MUNICIPIOS):
        values = {f.codigo: (index + position + year) % 3 for position, f in enumerate(obitos.faixas)}
        rows.append(_row(code, name, year, sum(values.values()),
                         {obitos.campo_categoria: str(obitos.total), obitos.campo_rotulo: "Menos de 1 ano"}))
        for faixa in obitos.faixas:
            rows.append(_row(code, name, year, values[faixa.codigo],
                             {obitos.campo_categoria: str(faixa.codigo), obitos.campo_rotulo: faixa.descricao}))
    return _sidra({obitos.campo_categoria: "Idade (Código)", obitos.campo_rotulo: "Idade"}, rows)


def _nascidos(year: int) -> bytes:
    rows = [_row(code, name, year, 100 + index, {}) for index, (code, name) in enumerate(MINI_MUNICIPIOS)]
    return _sidra({}, rows)


def _localidades() -> bytes:
    return json.dumps([{"id": int(code), "nome": name} for code, name in MINI_MUNICIPIOS], ensure_ascii=False).encode()


def mini_geometry(index: int) -> dict[str, Any]:
    """Geometria GeoJSON sintética (quadrado anti-horário dentro do Pará) do município de posição `index`."""
    lon, lat = -50.0 + index, -3.0
    ring = [[lon, lat], [lon + 0.5, lat], [lon + 0.5, lat + 0.5], [lon, lat + 0.5], [lon, lat]]
    return {"type": "Polygon", "coordinates": [ring]}


def malha_bytes(features: list[dict[str, Any]] | None = None) -> bytes:
    """GeoJSON no formato da API de Malhas (`properties.codarea`) com um polígono por município de `MINI_MUNICIPIOS`."""
    if features is None:
        features = [{"type": "Feature", "geometry": mini_geometry(index), "properties": {"codarea": code}}
                    for index, (code, _) in enumerate(MINI_MUNICIPIOS)]
    return json.dumps({"type": "FeatureCollection", "features": features}).encode("utf-8")


SINISA_ROWS: tuple[tuple[Any, ...], ...] = (
    # (código, município, UF, natureza, prestador, sigla, % domicílios atendidos)
    (1100023, "Ariquemes", "RO", "Empresa privada", "Águas de Ariquemes", "AA", 46.8),
    (1500107, "Abaetetuba", "PA", "Sociedade de economia mista", "Companhia de Saneamento do Pará", "COSANPA", 18.09),
    (1501782, "Breu Branco", "PA", "Município;Sociedade de economia mista",
     "Prefeitura Municipal de Breu Branco; Companhia de Saneamento do Pará", "PMBB; COSANPA", "Não Calc.- Dados Não Inf."),
)
"""Linhas de dados da planilha sintética (Marabá fica sem prestador; Ariquemes é de outra UF)."""


def sinisa_xlsx(config: Config, rows: tuple[tuple[Any, ...], ...] = SINISA_ROWS) -> bytes:
    """Planilha no layout da aba de atendimento do SINISA (título, cabeçalho, unidades, rótulos técnicos, dados)."""
    sinisa = config.silver.sinisa
    columns = sinisa.colunas
    header = [columns.cod_municipio, "Macrorregião", columns.municipio, columns.uf, columns.natureza,
              columns.prestador, columns.sigla, columns.pct_dom_atendidos]
    workbook = openpyxl.Workbook()
    sheet = workbook.active
    sheet.title = sinisa.aba
    for line in range(1, sinisa.linha_cabecalho):
        sheet.cell(row=line, column=3, value=f"Título {line}" if line < sinisa.linha_cabecalho - 1 else None)
    sheet.append(header)
    sheet.append([None] * 7 + ["Percentual"])
    sheet.append(["cod_IBGE", "Macrorregião", "Município", "UF", "CAD0002", "CAD0005", "CAD0006", "IAG0004"])
    for code, name, uf, natureza, prestador, sigla, pct in rows:
        sheet.append([code, "Norte", name, uf, natureza, prestador, sigla, pct])
    buffer = io.BytesIO()
    workbook.save(buffer)
    return buffer.getvalue()


def sinisa_zip(config: Config, member: str, rows: tuple[tuple[Any, ...], ...] = SINISA_ROWS) -> bytes:
    """Zip com a planilha sintética no caminho do membro esperado."""
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr(zipfile.ZipInfo(member, date_time=_ZIP_DATE_TIME), sinisa_xlsx(config, rows))
    return buffer.getvalue()


def silver_content(config: Config, source_id: str, year: int | None, member: str | None) -> bytes:
    """Conteúdo sintético coerente de um arquivo da Bronze."""
    silver = config.silver
    if source_id == "ibge_municipios":
        return _localidades()
    if source_id == silver.geometria.fonte:
        return malha_bytes()
    if source_id == silver.censo_agua.fonte:
        return _censo(silver.censo_agua, 2022)
    if source_id == silver.censo_esgoto.fonte:
        return _censo(silver.censo_esgoto, 2022)
    if source_id == silver.obitos.fonte:
        return _obitos(config, year or 0)
    if source_id == silver.nascidos.fonte:
        return _nascidos(year or 0)
    if source_id == silver.sinisa.fonte:
        return sinisa_zip(config, member or "")
    raise KeyError(source_id)


def populate_silver_bronze(config: Config, overrides: Mapping[str, bytes] | None = None) -> list[ManifestEntry]:
    """Grava a Bronze sintética coerente e o manifesto.

    Args:
        config: Configuração de teste (com `silver.municipios_esperados = len(MINI_MUNICIPIOS)`).
        overrides: Conteúdo a usar no lugar do sintético, por caminho relativo (`<fonte>/<arquivo>`).

    Returns:
        As entradas gravadas no manifesto.
    """
    entries = []
    for task in plan_downloads(config):
        content = (overrides or {}).get(task.relative_path) or silver_content(
            config, task.source_id, task.year, task.expected_member
        )
        digest = atomic_write_bytes(config.paths.bronze / task.source_id / task.filename, content)
        entries.append(ManifestEntry(task.source_id, task.filename, task.relative_path, task.url,
                                     "2026-01-01T00:00:00Z", digest, len(content), task.format))
    return write_manifest(manifest_path(config.paths.bronze), entries)
