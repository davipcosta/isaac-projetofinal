"""Transformações da Silver: dos DataFrames lidos da Bronze para as linhas das tabelas do esquema `silver`.

Tudo aqui é puro (sem banco e sem disco) e determinístico. As regras vêm da seção `silver` do `config.yaml`:

- **Censo** (água e esgoto): só as categorias-folha configuradas são gravadas; o total é guardado à parte, só para
  validar a soma das folhas; subtotais configurados são descartados; qualquer outra categoria, ou rótulo diferente do
  configurado, interrompe a camada.
- **Registro Civil**: as três faixas de idade (componentes) são gravadas; "Menos de 1 ano" fica à parte, só para
  validar a soma; o ano de cada linha precisa ser o ano do arquivo.
- **SINISA**: natureza, nome e sigla separados por `;` e alinhados pela posição; chave natural do prestador =
  (nome normalizado, município atendido) para naturezas locais e só o nome para as demais; indicador numérico vira
  percentual, texto "Não Calc." vira NULL com o texto no status.
- Todo código de município precisa existir na API de Localidades; senão, erro que lista os códigos desconhecidos.
  Exceção: a malha municipal, cuja cobertura (código a menos, a mais ou repetido) é uma validação bloqueante da camada
  (`src.silver.quality`), com relatório; aqui ela só separa as linhas gravadas das usadas na validação.
"""

from __future__ import annotations

import logging
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import pandas as pd

from src.config import CensoTabelaConfig, ObitosConfig, SinisaConfig
from src.silver.codes import normalize_text

logger = logging.getLogger(__name__)

_MAX_LISTED: int = 20
_PERCENT_MIN, _PERCENT_MAX = 0.0, 100.0
_PERCENT_DECIMALS: int = 2


class SilverDataError(ValueError):
    """Os dados contrariam uma regra da Silver (categoria, rótulo, código, ano, prestador ou indicador)."""


@dataclass(frozen=True)
class CensoTables:
    """Linhas de uma tabela do Censo.

    Attributes:
        categorias: `codigo`, `descricao`, `marcada` (uma linha por categoria-folha configurada).
        domicilios: `cod_municipio`, `codigo`, `domicilios` (só folhas).
        totais: `cod_municipio`, `total` (categoria Total do SIDRA; só para validação).
    """

    categorias: pd.DataFrame
    domicilios: pd.DataFrame
    totais: pd.DataFrame


@dataclass(frozen=True)
class ObitosTables:
    """Linhas da tabela de óbitos infantis.

    Attributes:
        faixas: `codigo`, `descricao`, `componente`, `idade_min_dias`, `idade_max_dias`.
        obitos: `cod_municipio`, `ano`, `codigo`, `obitos`.
        totais: `cod_municipio`, `ano`, `total` (faixa "Menos de 1 ano"; só para validação).
    """

    faixas: pd.DataFrame
    obitos: pd.DataFrame
    totais: pd.DataFrame


@dataclass(frozen=True)
class SinisaTables:
    """Linhas derivadas da planilha do SINISA.

    Attributes:
        naturezas: `descricao` (uma linha por natureza jurídica, ordenada).
        prestadores: `nome`, `sigla`, `natureza`, `cod_municipio_sede` (uma linha por chave natural).
        vinculos: `cod_municipio`, `nome`, `cod_municipio_sede` (chave natural do prestador).
        atendimento: `cod_municipio`, `pct_dom_atendidos` (float ou `None`), `status_calculo`.
        municipios: `cod_municipio`, `nome` (como o SINISA escreve; só para conferência).
    """

    naturezas: pd.DataFrame
    prestadores: pd.DataFrame
    vinculos: pd.DataFrame
    atendimento: pd.DataFrame
    municipios: pd.DataFrame


@dataclass(frozen=True)
class GeometriaTables:
    """Linhas derivadas da malha municipal.

    Attributes:
        geometrias: `cod_municipio`, `geometria_geojson` — primeira feature de cada código de `silver.municipio`,
            ordenada pelo código (o que a carga grava).
        codigos: `cod_municipio` de todas as features, na ordem do arquivo (referência da validação de cobertura).
    """

    geometrias: pd.DataFrame
    codigos: pd.DataFrame


def geometria_tables(frame: pd.DataFrame, *, known: set[str]) -> GeometriaTables:
    """Separa as geometrias a gravar (códigos conhecidos, sem repetição) dos códigos usados na validação.

    Códigos fora de `silver.municipio` ou repetidos não interrompem aqui: a validação bloqueante
    `geometria_uma_por_municipio` os aponta no relatório e a transação é desfeita.

    Args:
        frame: Saída de `read_malha` (`cod_municipio`, `geometria_geojson`).
        known: Códigos de `silver.municipio`.

    Returns:
        As geometrias a gravar e os códigos de todas as features.
    """
    gravaveis = frame[frame["cod_municipio"].isin(known)].drop_duplicates("cod_municipio", keep="first")
    return GeometriaTables(
        geometrias=gravaveis.sort_values("cod_municipio", ignore_index=True),
        codigos=frame[["cod_municipio"]].reset_index(drop=True),
    )


def check_known_municipios(codes: Iterable[str], known: set[str], label: str) -> None:
    """Exige que todo código exista na lista de municípios da API de Localidades.

    Args:
        codes: Códigos de município trazidos por uma fonte.
        known: Códigos de `silver.municipio`.
        label: Fonte, para a mensagem.

    Raises:
        SilverDataError: Com a lista ordenada dos códigos desconhecidos.
    """
    unknown = sorted(set(codes) - known)
    if unknown:
        raise SilverDataError(
            f"{label}: {len(unknown)} código(s) de município fora da API de Localidades: {unknown[:_MAX_LISTED]}"
        )


def censo_tables(frame: pd.DataFrame, config: CensoTabelaConfig, *, label: str, known: set[str]) -> CensoTables:
    """Separa folhas e total de uma tabela do Censo lida pelo leitor do SIDRA.

    Args:
        frame: Saída de `read_sidra` (com categoria e rótulo).
        config: Regras da tabela.
        label: Identificação para mensagens.
        known: Códigos de município válidos.

    Returns:
        Categorias, domicílios das folhas e totais por município.

    Raises:
        SilverDataError: Categoria inesperada ou ausente, rótulo divergente ou município desconhecido.
    """
    leaves = {category.codigo: category for category in config.categorias}
    _check_categories(frame, set(leaves), {config.total}, set(config.subtotais_descartados), label)
    _check_labels(frame, {code: category.descricao for code, category in leaves.items()}, label)
    check_known_municipios(frame["cod_municipio"], known, label)
    leaf_rows = frame[frame["categoria"].isin(list(leaves))]
    total_rows = frame[frame["categoria"] == config.total]
    categorias = pd.DataFrame(
        [(c.codigo, c.descricao, c.marcada) for c in config.categorias], columns=["codigo", "descricao", "marcada"]
    )
    domicilios = leaf_rows.rename(columns={"categoria": "codigo", "valor": "domicilios"})[
        ["cod_municipio", "codigo", "domicilios"]
    ]
    totais = total_rows.rename(columns={"valor": "total"})[["cod_municipio", "total"]]
    logger.info(
        "%s: %d linhas de folhas (%d categorias) e %d totais; descartados %d subtotais",
        label, len(domicilios), len(leaves), len(totais),
        int(frame["categoria"].isin(list(config.subtotais_descartados)).sum()),
    )
    return CensoTables(categorias, _sorted(domicilios), _sorted(totais))


def obitos_tables(
    frames: Sequence[tuple[int, pd.DataFrame]], config: ObitosConfig, *, label: str, known: set[str]
) -> ObitosTables:
    """Junta os arquivos anuais de óbitos e separa as faixas gravadas do total "menos de 1 ano".

    Args:
        frames: Pares (ano do arquivo, saída de `read_sidra`).
        config: Regras da tabela.
        label: Identificação para mensagens.
        known: Códigos de município válidos.

    Returns:
        Faixas, óbitos por (município, ano, faixa) e totais por (município, ano).

    Raises:
        SilverDataError: Ano divergente do arquivo, faixa inesperada ou ausente, rótulo divergente ou município
            desconhecido.
    """
    frame = _concat_years(frames, label)
    faixas_cfg = {faixa.codigo: faixa for faixa in config.faixas}
    _check_categories(frame, set(faixas_cfg), {config.total}, set(), label)
    _check_labels(frame, {code: faixa.descricao for code, faixa in faixas_cfg.items()}, label)
    check_known_municipios(frame["cod_municipio"], known, label)
    faixas = pd.DataFrame(
        [(f.codigo, f.descricao, f.componente, f.idade_min_dias, f.idade_max_dias) for f in config.faixas],
        columns=["codigo", "descricao", "componente", "idade_min_dias", "idade_max_dias"],
    )
    obitos = frame[frame["categoria"].isin(list(faixas_cfg))].rename(columns={"categoria": "codigo", "valor": "obitos"})
    totais = frame[frame["categoria"] == config.total].rename(columns={"valor": "total"})
    logger.info("%s: %d linhas de óbitos por faixa e %d totais (< 1 ano)", label, len(obitos), len(totais))
    return ObitosTables(
        faixas,
        _sorted(obitos[["cod_municipio", "ano", "codigo", "obitos"]]),
        _sorted(totais[["cod_municipio", "ano", "total"]]),
    )


def nascidos_table(frames: Sequence[tuple[int, pd.DataFrame]], *, label: str, known: set[str]) -> pd.DataFrame:
    """Junta os arquivos anuais de nascidos vivos.

    Args:
        frames: Pares (ano do arquivo, saída de `read_sidra` sem categoria).
        label: Identificação para mensagens.
        known: Códigos de município válidos.

    Returns:
        `cod_municipio`, `ano`, `nascidos_vivos`.

    Raises:
        SilverDataError: Ano divergente do arquivo ou município desconhecido.
    """
    frame = _concat_years(frames, label)
    check_known_municipios(frame["cod_municipio"], known, label)
    table = frame.rename(columns={"valor": "nascidos_vivos"})[["cod_municipio", "ano", "nascidos_vivos"]]
    logger.info("%s: %d linhas de nascidos vivos", label, len(table))
    return _sorted(table)


def sidra_names(frame: pd.DataFrame, uf_sigla: str) -> pd.DataFrame:
    """Nomes de município como o SIDRA os escreve (`Abaetetuba - PA` → `Abaetetuba`), só para conferência.

    Args:
        frame: Saída de `read_sidra` (colunas `cod_municipio` e `nome_bruto`).
        uf_sigla: Sigla da UF removida do fim do nome.

    Returns:
        `cod_municipio`, `nome`, sem repetição, ordenado por código.
    """
    suffix = f" - {uf_sigla}"
    names = [normalize_text(str(name)).removesuffix(suffix) for name in frame["nome_bruto"]]
    table = pd.DataFrame({"cod_municipio": frame["cod_municipio"].to_list(), "nome": names}).drop_duplicates()
    return table.sort_values(["cod_municipio", "nome"], ignore_index=True)


def sinisa_tables(frame: pd.DataFrame, config: SinisaConfig, *, label: str, known: set[str]) -> SinisaTables:
    """Separa prestadores múltiplos, monta as chaves naturais e tipa o indicador de atendimento.

    Args:
        frame: Saída de `read_atendimento` (linhas da UF).
        config: Regras do SINISA.
        label: Identificação para mensagens.
        known: Códigos de município válidos.

    Returns:
        Naturezas, prestadores, vínculos, indicador e nomes (para conferência).

    Raises:
        SilverDataError: Município desconhecido, partes desalinhadas, prestador com natureza ou sigla
            conflitante, vínculo repetido ou indicador inválido.
    """
    check_known_municipios(frame["cod_municipio"], known, label)
    locais = {normalize_text(item) for item in config.naturezas_locais}
    parts = [part for row in frame.itertuples(index=False) for part in _split_row(row, config, locais, label)]
    links = pd.DataFrame(parts, columns=["cod_municipio", "nome", "sigla", "natureza", "cod_municipio_sede"])
    prestadores = _unique_providers(links, label)
    vinculos = links[["cod_municipio", "nome", "cod_municipio_sede"]]
    repeated = vinculos[vinculos.duplicated(keep=False)]
    if not repeated.empty:
        raise SilverDataError(f"{label}: prestador repetido no mesmo município: {repeated.to_dict('records')}")
    atendimento = pd.DataFrame(
        [(row.cod_municipio, *_indicator(row, config, label)) for row in frame.itertuples(index=False)],
        columns=["cod_municipio", "pct_dom_atendidos", "status_calculo"],
    )
    naturezas = pd.DataFrame({"descricao": sorted(set(links["natureza"]))})
    municipios = frame[["cod_municipio", "municipio"]].rename(columns={"municipio": "nome"})
    logger.info(
        "%s: %d municípios, %d vínculos, %d prestadores (%d locais, %d regionais), %d naturezas",
        label, len(frame), len(vinculos), len(prestadores),
        int(prestadores["cod_municipio_sede"].notna().sum()), int(prestadores["cod_municipio_sede"].isna().sum()),
        len(naturezas),
    )
    return SinisaTables(naturezas, prestadores, _sorted(vinculos), _sorted(atendimento), _sorted(municipios))


def _split(text: Any, separator: str) -> list[str]:
    """Partes de uma célula separadas por `separator`, normalizadas (vazio, `None` ou `nan` → lista vazia)."""
    if text is None or (not isinstance(text, str) and pd.isna(text)):
        return []
    if not isinstance(text, str):
        text = str(text)
    return [normalize_text(part) for part in text.split(separator)]


def _split_row(row: Any, config: SinisaConfig, locais: set[str], label: str) -> list[tuple[Any, ...]]:
    """Alinha natureza, nome e sigla pela posição; define a sede pela natureza."""
    where = f"{label}, linha {row.linha}, município {row.cod_municipio} ({row.municipio})"
    naturezas = _split(row.natureza, config.separador_prestadores)
    nomes = _split(row.prestador, config.separador_prestadores)
    siglas = _split(row.sigla, config.separador_prestadores)
    if not nomes or not naturezas:
        raise SilverDataError(f"{where}: natureza jurídica ou nome do prestador vazio")
    if len(nomes) != len(naturezas):
        raise SilverDataError(
            f"{where}: {len(nomes)} nome(s) de prestador e {len(naturezas)} natureza(s) jurídica(s) "
            f"separados por {config.separador_prestadores!r} (partes desalinhadas)"
        )
    if siglas and len(siglas) != len(nomes):
        raise SilverDataError(f"{where}: {len(siglas)} sigla(s) para {len(nomes)} prestador(es) (partes desalinhadas)")
    if any(not part for part in (*nomes, *naturezas)):
        raise SilverDataError(f"{where}: parte vazia entre os separadores {config.separador_prestadores!r}")
    siglas = siglas or [""] * len(nomes)
    return [
        (row.cod_municipio, nome, sigla or None, natureza, row.cod_municipio if natureza in locais else None)
        for nome, sigla, natureza in zip(nomes, siglas, naturezas, strict=True)
    ]


def _unique_providers(links: pd.DataFrame, label: str) -> pd.DataFrame:
    """Uma linha por chave natural (nome, sede); natureza e sigla precisam ser as mesmas em todas as ocorrências."""
    key = ["nome", "cod_municipio_sede"]
    grouped = links.groupby(key, dropna=False, sort=True)
    conflicts = [
        f"{nome!r} (sede {sede}): naturezas {sorted(set(group['natureza']))}, siglas "
        f"{sorted(set(group['sigla'].fillna('')))}"
        for (nome, sede), group in grouped
        if group["natureza"].nunique() > 1 or group["sigla"].fillna("").nunique() > 1
    ]
    if conflicts:
        raise SilverDataError(f"{label}: prestador com natureza ou sigla diferente entre municípios: {conflicts}")
    providers = grouped.first().reset_index()[["nome", "sigla", "natureza", "cod_municipio_sede"]]
    providers = providers.astype(object).where(providers.notna(), None)
    return providers.sort_values(["nome", "cod_municipio_sede"], na_position="first", ignore_index=True)


def _indicator(row: Any, config: SinisaConfig, label: str) -> tuple[float | None, str]:
    """Percentual (ou `None`) e status de cálculo do indicador de atendimento."""
    value = row.pct_bruto
    where = f"{label}, linha {row.linha}, município {row.cod_municipio}"
    if isinstance(value, str):
        if value.startswith(config.prefixo_nao_calculado):
            return None, value
        raise SilverDataError(f"{where}: indicador com texto inesperado {value!r}")
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        raise SilverDataError(f"{where}: indicador vazio ou não numérico ({value!r})")
    number = float(value)
    if not _PERCENT_MIN <= number <= _PERCENT_MAX:
        raise SilverDataError(f"{where}: percentual fora de 0–100 ({value!r})")
    if round(number, _PERCENT_DECIMALS) != number:
        raise SilverDataError(f"{where}: percentual com mais de {_PERCENT_DECIMALS} casas decimais ({value!r})")
    return number, config.status_calculado


def _concat_years(frames: Sequence[tuple[int, pd.DataFrame]], label: str) -> pd.DataFrame:
    """Concatena os arquivos anuais, exigindo que cada linha seja do ano do seu arquivo."""
    for year, frame in frames:
        wrong = sorted(set(frame.loc[frame["ano"] != year, "ano"]))
        if wrong:
            raise SilverDataError(f"{label}: o arquivo de {year} traz linhas dos anos {wrong}")
    return pd.concat([frame for _, frame in frames], ignore_index=True)


def _check_categories(
    frame: pd.DataFrame, leaves: set[int], totals: set[int], discarded: set[int], label: str
) -> None:
    """Exige que o arquivo tenha todas as folhas e totais configurados e nenhuma categoria não prevista."""
    present = set(frame["categoria"])
    unexpected = sorted(present - leaves - totals - discarded)
    missing = sorted((leaves | totals) - present)
    if unexpected or missing:
        raise SilverDataError(
            f"{label}: categorias não previstas no config {unexpected}; categorias configuradas ausentes {missing}"
        )


def _check_labels(frame: pd.DataFrame, expected: dict[int, str], label: str) -> None:
    """Exige que o rótulo do SIDRA de cada categoria configurada seja o rótulo do config (após normalização)."""
    pairs = frame.loc[frame["categoria"].isin(list(expected)), ["categoria", "rotulo"]].drop_duplicates()
    divergent = [
        f"{code}: arquivo {rotulo!r} × config {expected[code]!r}"
        for code, rotulo in pairs.itertuples(index=False)
        if normalize_text(str(rotulo)) != normalize_text(expected[code])
    ]
    if divergent:
        raise SilverDataError(f"{label}: rótulo de categoria diferente do configurado: {divergent}")


def _sorted(frame: pd.DataFrame) -> pd.DataFrame:
    """Ordena por todas as colunas-chave presentes (ordem determinística das linhas)."""
    keys = [column for column in ("cod_municipio", "ano", "codigo", "nome") if column in frame.columns]
    return frame.sort_values(keys, ignore_index=True, na_position="first")
