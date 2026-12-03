"""Dados do dashboard: leitura da Gold e cálculos descritivos, em funções puras (sem Streamlit).

A leitura (`load_gold`) abre o banco de `paths.warehouse` com `read_only=True`, lê as três tabelas do esquema `gold`
para DataFrames e **fecha a conexão** em seguida, para não segurar o arquivo do DuckDB enquanto o dashboard está aberto
(um `make run` simultâneo continua possível). O app guarda o resultado em cache (`st.cache_data`).

Tudo o mais trabalha sobre os DataFrames lidos:

- taxas agregadas = Σ óbitos ÷ Σ nascidos vivos × `gold.multiplicador_taxa`, arredondadas só no fim (2 casas, meio
  para cima), como no notebook `03_gold` e em `lauda/08_resultados_gold.md`;
- quartis e grupos de prestador são sempre os gravados na Gold: os filtros só escolhem municípios, nunca recalculam;
- ranking ordenado pela métrica, com desempate pelo código do município;
- FeatureCollection do mapa montada com as geometrias de `dim_municipio.geometria_geojson` (e `orientacao_d3` para
  o Plotly, que inverte só a ordem dos vértices);
- o texto "Análise seguinte" de cada hipótese é lido de `lauda/08_resultados_gold.md`.

Nada aqui é inferencial: só somas, razões, medianas e ordenações dos valores da Gold.
"""

from __future__ import annotations

import json
import logging
import math
import re
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal
from pathlib import Path
from typing import Any

import duckdb
import pandas as pd

from src.config import Config

logger = logging.getLogger(__name__)

TABELAS_GOLD: tuple[str, ...] = ("dim_municipio", "dim_tipo_prestador_agua", "fato_saneamento_mortalidade")
"""Tabelas do esquema `gold` lidas pelo dashboard."""

COLUNAS_DECIMAIS: tuple[str, ...] = (
    "pct_dom_sem_rede_agua", "pct_dom_esgoto_precario", "tx_mort_neonatal_precoce", "tx_mort_pos_neonatal",
)
"""Colunas DECIMAL do fato, convertidas para `float` na leitura."""

COLUNAS_INTEIRAS: tuple[str, ...] = (
    "id_tipo_prestador", "quartil_sem_rede_agua", "quartil_esgoto_precario", "nascidos_vivos",
    "obitos_neonatal_precoce", "obitos_pos_neonatal",
)
"""Colunas inteiras do fato."""

COLUNAS_TABELA: tuple[str, ...] = (
    "cod_municipio", "nome_municipio", "grupo_prestador", "pct_dom_sem_rede_agua", "quartil_sem_rede_agua",
    "pct_dom_esgoto_precario", "quartil_esgoto_precario", "nascidos_vivos", "obitos_pos_neonatal",
    "tx_mort_pos_neonatal", "obitos_neonatal_precoce", "tx_mort_neonatal_precoce",
)
"""Colunas da tabela de municípios exibida e baixada em CSV (sem a geometria), na ordem de exibição."""

_SQL_MUNICIPIOS: str = """
    SELECT f.cod_municipio, m.nome_municipio, f.id_tipo_prestador, d.descricao AS grupo_prestador,
           f.pct_dom_sem_rede_agua, f.pct_dom_esgoto_precario, f.quartil_sem_rede_agua, f.quartil_esgoto_precario,
           f.nascidos_vivos, f.obitos_neonatal_precoce, f.obitos_pos_neonatal,
           f.tx_mort_neonatal_precoce, f.tx_mort_pos_neonatal
    FROM gold.fato_saneamento_mortalidade AS f
    JOIN gold.dim_municipio AS m USING (cod_municipio)
    JOIN gold.dim_tipo_prestador_agua AS d USING (id_tipo_prestador)
    ORDER BY f.cod_municipio
"""

_SQL_GRUPOS: str = "SELECT id_tipo_prestador, descricao FROM gold.dim_tipo_prestador_agua ORDER BY id_tipo_prestador"

_SQL_GEOMETRIAS: str = "SELECT cod_municipio, geometria_geojson FROM gold.dim_municipio ORDER BY cod_municipio"

_SQL_TABELAS: str = "SELECT table_name FROM duckdb_tables() WHERE schema_name = 'gold'"

_ANALISE_SEGUINTE_RE = re.compile(r"\*\*Análise seguinte \((H\d)\):\*\*\s*(.+?)(?:\n[ \t]*\n|\Z)", re.DOTALL)

_CASAS: int = 2


class GoldIndisponivel(RuntimeError):
    """O banco não existe, não tem o esquema `gold` completo ou não pode ser aberto em modo somente leitura."""


@dataclass(frozen=True)
class GoldData:
    """Conteúdo da Gold usado pelo dashboard.

    Attributes:
        municipios: Uma linha por município: colunas do fato, `nome_municipio` e `grupo_prestador` (descrição do
            grupo), ordenadas pelo código. Sem a geometria.
        grupos: `id_tipo_prestador`, `descricao` de todos os grupos da dimensão, na ordem do id.
        geometrias: Código do município → objeto GeoJSON `geometry` (de `dim_municipio.geometria_geojson`).
    """

    municipios: pd.DataFrame
    grupos: pd.DataFrame
    geometrias: dict[str, dict[str, Any]]


# --- Leitura ---------------------------------------------------------------------------------------------------


def load_gold(warehouse: Path) -> GoldData:
    """Lê as tabelas do esquema `gold` em modo somente leitura e fecha a conexão.

    Args:
        warehouse: Arquivo do DuckDB (`paths.warehouse`).

    Returns:
        Municípios, grupos de prestador e geometrias.

    Raises:
        GoldIndisponivel: Se o arquivo não existir, não puder ser aberto (por exemplo, bloqueado por outra escrita) ou
            não tiver as tabelas e colunas esperadas da Gold (a mensagem orienta a rodar `make run`).
    """
    if not warehouse.is_file():
        raise GoldIndisponivel(f"o banco {warehouse} não existe")
    try:
        con = duckdb.connect(str(warehouse), read_only=True)
    except duckdb.Error as exc:
        raise GoldIndisponivel(f"não foi possível abrir {warehouse} em modo somente leitura ({exc})") from exc
    try:
        existentes = {row[0] for row in con.execute(_SQL_TABELAS).fetchall()}
        faltam = [t for t in TABELAS_GOLD if t not in existentes]
        if faltam:
            raise GoldIndisponivel(f"o esquema gold não tem as tabelas {', '.join(faltam)}")
        municipios = con.execute(_SQL_MUNICIPIOS).df()
        grupos = con.execute(_SQL_GRUPOS).df()
        geometrias = con.execute(_SQL_GEOMETRIAS).fetchall()
    except duckdb.Error as exc:
        raise GoldIndisponivel(f"a Gold de {warehouse} não tem o formato esperado ({exc})") from exc
    finally:
        con.close()
    logger.info("Dashboard: Gold lida de %s (%d municípios)", warehouse, len(municipios))
    return GoldData(municipios=_tipos(municipios), grupos=grupos, geometrias=_geometrias(geometrias))


def _tipos(frame: pd.DataFrame) -> pd.DataFrame:
    """Converte DECIMAL em `float` e as contagens em `int` (sem alterar valores)."""
    frame = frame.copy()
    for coluna in COLUNAS_DECIMAIS:
        frame[coluna] = pd.to_numeric(frame[coluna], errors="raise").astype(float)
    for coluna in COLUNAS_INTEIRAS:
        frame[coluna] = frame[coluna].astype(int)
    return frame


def _geometrias(linhas: Iterable[tuple[str, str]]) -> dict[str, dict[str, Any]]:
    """Decodifica o GeoJSON de cada município (texto canônico gravado em `gold.dim_municipio`)."""
    try:
        return {codigo: json.loads(texto) for codigo, texto in linhas}
    except (TypeError, json.JSONDecodeError) as exc:
        raise GoldIndisponivel(f"geometria_geojson ilegível na Gold ({exc})") from exc


# --- Números ---------------------------------------------------------------------------------------------------


def arredondar(valor: float, casas: int = _CASAS) -> float:
    """Arredonda meio para cima (para longe do zero), como o `ROUND` das colunas DECIMAL da Gold.

    Antes tira o erro de representação do `float` na 6.ª casa (2,5949999… → 2,595 → 2,60), a mesma convenção do
    notebook `03_gold` e de `lauda/08_resultados_gold.md`.

    Args:
        valor: Número a arredondar.
        casas: Casas decimais.

    Returns:
        O valor arredondado.
    """
    return float(Decimal(f"{float(valor):.6f}").quantize(Decimal(1).scaleb(-casas), rounding=ROUND_HALF_UP))


def taxa_agregada(obitos: float, nascidos: float, multiplicador: int) -> float | None:
    """Σ óbitos ÷ Σ nascidos vivos × multiplicador, arredondada só no fim; `None` sem nascidos vivos.

    Args:
        obitos: Soma dos óbitos.
        nascidos: Soma dos nascidos vivos.
        multiplicador: `gold.multiplicador_taxa` (1.000).

    Returns:
        A taxa com 2 casas, ou `None` se `nascidos` for 0.
    """
    if nascidos <= 0:
        return None
    return arredondar(float(obitos) * multiplicador / float(nascidos))


def kpis(municipios: pd.DataFrame, multiplicador: int) -> dict[str, Any]:
    """KPIs de um conjunto de municípios (o Pará inteiro, sem filtro).

    Args:
        municipios: Linhas de `GoldData.municipios` (ou um filtro delas).
        multiplicador: `gold.multiplicador_taxa`.

    Returns:
        `municipios`, `nascidos_vivos`, `obitos_pos_neonatal`, `obitos_neonatal_precoce`, `tx_pos_neonatal` e
        `tx_neonatal_precoce` (taxas agregadas).
    """
    nascidos = int(municipios["nascidos_vivos"].sum())
    pos = int(municipios["obitos_pos_neonatal"].sum())
    precoce = int(municipios["obitos_neonatal_precoce"].sum())
    return {
        "municipios": len(municipios),
        "nascidos_vivos": nascidos,
        "obitos_pos_neonatal": pos,
        "obitos_neonatal_precoce": precoce,
        "tx_pos_neonatal": taxa_agregada(pos, nascidos, multiplicador),
        "tx_neonatal_precoce": taxa_agregada(precoce, nascidos, multiplicador),
    }


def taxas_por_quartil(
    municipios: pd.DataFrame, quartil: str, exposicao: str, multiplicador: int, n_quantis: int
) -> pd.DataFrame:
    """Taxas agregadas por quartil da Gold (pós-neonatal e neonatal precoce), sem recalcular os quartis.

    Args:
        municipios: Municípios selecionados.
        quartil: Coluna do quartil gravado na Gold (`quartil_sem_rede_agua` ou `quartil_esgoto_precario`).
        exposicao: Coluna do percentual correspondente (para a faixa exibida de cada quartil).
        multiplicador: `gold.multiplicador_taxa`.
        n_quantis: `gold.n_quantis` (todos os quartis aparecem, mesmo vazios depois de um filtro).

    Returns:
        Uma linha por quartil (1..n_quantis): `quartil`, `municipios`, `nascidos_vivos`, `obitos_pos_neonatal`,
        `obitos_neonatal_precoce`, `tx_pos_neonatal`, `tx_neonatal_precoce`, `exposicao_min`, `exposicao_max`.
    """
    linhas = []
    for q in range(1, n_quantis + 1):
        parte = municipios[municipios[quartil] == q]
        nascidos = int(parte["nascidos_vivos"].sum())
        pos = int(parte["obitos_pos_neonatal"].sum())
        precoce = int(parte["obitos_neonatal_precoce"].sum())
        linhas.append({
            "quartil": q, "municipios": len(parte), "nascidos_vivos": nascidos, "obitos_pos_neonatal": pos,
            "obitos_neonatal_precoce": precoce, "tx_pos_neonatal": taxa_agregada(pos, nascidos, multiplicador),
            "tx_neonatal_precoce": taxa_agregada(precoce, nascidos, multiplicador),
            "exposicao_min": float(parte[exposicao].min()) if len(parte) else None,
            "exposicao_max": float(parte[exposicao].max()) if len(parte) else None,
        })
    return pd.DataFrame(linhas)


def taxas_por_grupo(municipios: pd.DataFrame, grupos: pd.DataFrame, multiplicador: int) -> pd.DataFrame:
    """Por grupo de prestador da Gold: n, nascidos vivos, óbitos pós-neonatais, taxa agregada e mediana do % sem rede.

    A mediana é a média dos dois valores centrais quando n é par, com 2 casas meio para cima (decisão 48).

    Args:
        municipios: Municípios selecionados.
        grupos: `GoldData.grupos` (todos os grupos aparecem, na ordem do id, mesmo vazios).
        multiplicador: `gold.multiplicador_taxa`.

    Returns:
        Uma linha por grupo: `id_tipo_prestador`, `descricao`, `municipios`, `nascidos_vivos`, `obitos_pos_neonatal`,
        `tx_pos_neonatal`, `mediana_pct_sem_rede_agua`.
    """
    linhas = []
    for grupo in grupos.itertuples(index=False):
        parte = municipios[municipios["id_tipo_prestador"] == grupo.id_tipo_prestador]
        nascidos = int(parte["nascidos_vivos"].sum())
        pos = int(parte["obitos_pos_neonatal"].sum())
        mediana = parte["pct_dom_sem_rede_agua"].median()
        linhas.append({
            "id_tipo_prestador": int(grupo.id_tipo_prestador), "descricao": grupo.descricao,
            "municipios": len(parte), "nascidos_vivos": nascidos, "obitos_pos_neonatal": pos,
            "tx_pos_neonatal": taxa_agregada(pos, nascidos, multiplicador),
            "mediana_pct_sem_rede_agua": arredondar(mediana) if len(parte) else None,
        })
    return pd.DataFrame(linhas)


def diferenca_extremos(tabela: pd.DataFrame, obitos: str, multiplicador: int) -> float | None:
    """Diferença descritiva entre a taxa agregada do último e a do primeiro quartil (Q4 − Q1).

    Calculada sobre as taxas exatas (Σ óbitos ÷ Σ nascidos vivos × multiplicador de cada quartil) e arredondada só no
    fim (decisão 47), como no notebook `03_gold`.

    Args:
        tabela: Saída de `taxas_por_quartil`.
        obitos: `obitos_pos_neonatal` ou `obitos_neonatal_precoce`.
        multiplicador: `gold.multiplicador_taxa`.

    Returns:
        Q4 − Q1 por 1.000 nascidos vivos, ou `None` se o primeiro ou o último quartil não tiver nascidos vivos.
    """
    primeiro, ultimo = tabela.iloc[0], tabela.iloc[-1]
    if primeiro["nascidos_vivos"] <= 0 or ultimo["nascidos_vivos"] <= 0:
        return None
    exata = (ultimo[obitos] / ultimo["nascidos_vivos"] - primeiro[obitos] / primeiro["nascidos_vivos"]) * multiplicador
    return arredondar(float(exata))


# --- Filtros, ranking e ficha ----------------------------------------------------------------------------------


def filtrar(municipios: pd.DataFrame, grupos: Iterable[int] | None = None, nv_minimo: int = 0) -> pd.DataFrame:
    """Seleciona municípios por grupo de prestador e mínimo de nascidos vivos, sem recalcular nada.

    Args:
        municipios: `GoldData.municipios`.
        grupos: Ids de grupo aceitos; `None` aceita todos.
        nv_minimo: Mínimo de nascidos vivos no triênio (inclusive).

    Returns:
        Cópia das linhas selecionadas, com os quartis e grupos da Gold.
    """
    mascara = municipios["nascidos_vivos"] >= nv_minimo
    if grupos is not None:
        mascara &= municipios["id_tipo_prestador"].isin(list(grupos))
    return municipios.loc[mascara].copy()


def municipios_por_grupo(municipios: pd.DataFrame) -> dict[int, int]:
    """Número de municípios em cada grupo de prestador da Gold (rótulos do filtro da barra lateral).

    Args:
        municipios: `GoldData.municipios` (os 144, sem filtro).

    Returns:
        `{id_tipo_prestador: número de municípios}`; grupos sem município não aparecem.
    """
    contagem = municipios["id_tipo_prestador"].value_counts()
    return {int(grupo): int(n) for grupo, n in contagem.items()}


def faixa_metrica(municipios: pd.DataFrame, coluna: str) -> tuple[float, float]:
    """Mínimo e máximo da métrica entre os municípios dados (a faixa de cores do mapa e do ranking).

    Args:
        municipios: Municípios selecionados.
        coluna: Métrica (coluna do fato).

    Returns:
        `(mínimo, máximo)`; `(0.0, 1.0)` se não houver valor (seleção vazia ou só ausentes).
    """
    valores = municipios[coluna].dropna()
    if valores.empty:
        return 0.0, 1.0
    return float(valores.min()), float(valores.max())


def diferenca_para(valor: float | None, referencia: float | None) -> float | None:
    """Diferença descritiva entre a taxa de um município e a do Pará (município − Pará), arredondada no fim.

    Args:
        valor: Taxa do município (coluna do fato; pode ser ausente).
        referencia: Taxa agregada do Pará (`kpis`).

    Returns:
        A diferença com 2 casas, ou `None` se algum dos dois valores for ausente.
    """
    if valor is None or referencia is None or pd.isna(valor) or pd.isna(referencia):
        return None
    return arredondar(float(valor) - float(referencia))


def buscar(municipios: pd.DataFrame, texto: str) -> pd.DataFrame:
    """Filtra pelo nome do município, sem diferenciar maiúsculas nem acentos (vazio devolve tudo).

    Args:
        municipios: Municípios.
        texto: Trecho do nome.

    Returns:
        As linhas cujo nome contém o trecho.
    """
    alvo = _sem_acento(texto).strip()
    if not alvo:
        return municipios
    return municipios[municipios["nome_municipio"].map(_sem_acento).str.contains(alvo, regex=False)]


def _sem_acento(texto: str) -> str:
    """Texto em minúsculas e sem diacríticos (para busca)."""
    decomposto = unicodedata.normalize("NFKD", str(texto).casefold())
    return "".join(c for c in decomposto if not unicodedata.combining(c))


def ranking(municipios: pd.DataFrame, coluna: str, n: int, *, crescente: bool = False) -> pd.DataFrame:
    """Municípios ordenados pela métrica, com desempate pelo código (ausentes por último).

    Args:
        municipios: Municípios selecionados.
        coluna: Métrica (coluna do fato).
        n: Número de municípios.
        crescente: `True` para os menores valores primeiro.

    Returns:
        As `n` primeiras linhas, com a posição em `posicao` (1..n).
    """
    ordenado = municipios.sort_values(
        [coluna, "cod_municipio"], ascending=[crescente, True], na_position="last", kind="mergesort", ignore_index=True
    ).head(n)
    return ordenado.assign(posicao=range(1, len(ordenado) + 1))[["posicao", *municipios.columns]]


def ficha(municipios: pd.DataFrame, cod_municipio: str) -> dict[str, Any]:
    """Valores da Gold de um município.

    Args:
        municipios: `GoldData.municipios`.
        cod_municipio: Código IBGE de 7 dígitos.

    Returns:
        Dicionário coluna → valor (nome, exposições, quartis, grupo, nascidos vivos, óbitos e taxas).

    Raises:
        KeyError: Se o código não estiver na Gold.
    """
    linhas = municipios[municipios["cod_municipio"] == cod_municipio]
    if linhas.empty:
        raise KeyError(cod_municipio)
    return {k: (None if isinstance(v, float) and math.isnan(v) else v) for k, v in linhas.iloc[0].to_dict().items()}


def municipio_padrao(municipios: pd.DataFrame) -> str:
    """Código do município com mais nascidos vivos (desempate pelo código), usado como seleção inicial da ficha."""
    return str(ranking(municipios, "nascidos_vivos", 1)["cod_municipio"].iloc[0])


# --- Mapa ------------------------------------------------------------------------------------------------------


def feature_collection(
    municipios: pd.DataFrame, geometrias: Mapping[str, dict[str, Any]], coluna: str
) -> dict[str, Any]:
    """FeatureCollection GeoJSON dos municípios, cada feature com `id` = código e a métrica nas propriedades.

    Args:
        municipios: Municípios a desenhar.
        geometrias: `GoldData.geometrias`.
        coluna: Métrica (coluna do fato) copiada para `properties`.

    Returns:
        A FeatureCollection, na ordem dos municípios recebidos.

    Raises:
        KeyError: Se algum município não tiver geometria na Gold.
    """
    features = [
        {
            "type": "Feature",
            "id": linha.cod_municipio,
            "properties": {"cod_municipio": linha.cod_municipio, "nome_municipio": linha.nome_municipio,
                           coluna: _valor(getattr(linha, coluna))},
            "geometry": geometrias[linha.cod_municipio],
        }
        for linha in municipios.itertuples(index=False)
    ]
    return {"type": "FeatureCollection", "features": features}


def orientacao_d3(colecao: Mapping[str, Any]) -> dict[str, Any]:
    """Cópia da FeatureCollection com os anéis na orientação que o d3-geo (usado pela projeção `geo` do Plotly) exige.

    A malha do IBGE segue a regra da mão direita do GeoJSON (RFC 7946): anel externo anti-horário, buracos horários.
    O d3-geo interpreta a área esférica pelo sentido inverso (anel externo horário); sem inverter, cada município vira
    "o globo menos o município" e o mapa sai preenchido por fora (decisão 62). Só a ordem dos vértices muda; a Gold
    não é alterada.

    Args:
        colecao: Saída de `feature_collection`.

    Returns:
        Nova FeatureCollection com anel externo horário e buracos anti-horários em cada polígono.
    """
    features = [{**feature, "geometry": _orientar_geometria(feature["geometry"])} for feature in colecao["features"]]
    return {**colecao, "features": features}


def _orientar_geometria(geometria: Mapping[str, Any]) -> dict[str, Any]:
    """Aplica `_orientar_poligono` a um Polygon ou a cada polígono de um MultiPolygon."""
    if geometria["type"] == "Polygon":
        return {**geometria, "coordinates": _orientar_poligono(geometria["coordinates"])}
    return {**geometria, "coordinates": [_orientar_poligono(p) for p in geometria["coordinates"]]}


def _orientar_poligono(aneis: list[list[list[float]]]) -> list[list[list[float]]]:
    """Primeiro anel (externo) horário e os demais (buracos) anti-horários, pelo sinal da área (fórmula do laço)."""
    return [anel[::-1] if (_area_assinada(anel) > 0) == (i == 0) else list(anel) for i, anel in enumerate(aneis)]


def _area_assinada(anel: list[list[float]]) -> float:
    """Área assinada no plano lon/lat (positiva = anti-horário)."""
    return sum(x0 * y1 - x1 * y0 for (x0, y0, *_), (x1, y1, *_) in zip(anel, anel[1:], strict=False)) / 2


def _valor(valor: Any) -> Any:
    """Valor serializável em JSON (`NaN` vira `None`; tipos do numpy viram nativos)."""
    if valor is None or (isinstance(valor, float) and math.isnan(valor)):
        return None
    return valor.item() if hasattr(valor, "item") else valor


# --- Tabela ----------------------------------------------------------------------------------------------------


def tabela_municipios(municipios: pd.DataFrame) -> pd.DataFrame:
    """Tabela de municípios exibida e baixada: `COLUNAS_TABELA`, ordenada pelo nome, sem a geometria."""
    return municipios.loc[:, list(COLUNAS_TABELA)].sort_values(["nome_municipio", "cod_municipio"], ignore_index=True)


def csv_bytes(tabela: pd.DataFrame) -> bytes:
    """CSV (UTF-8, vírgula como separador, ponto decimal) de uma tabela, uma linha por município."""
    return tabela.to_csv(index=False).encode("utf-8")


# --- Textos e proveniência -------------------------------------------------------------------------------------


def analise_seguinte(caminho: Path) -> dict[str, str]:
    """Extrai de `lauda/08_resultados_gold.md` o parágrafo "**Análise seguinte (Hn):**" de cada hipótese.

    Args:
        caminho: Arquivo `08_resultados_gold.md` (`dashboard.resultados_gold`).

    Returns:
        Hipótese (`H1`, `H2`, `H3`) → texto do parágrafo (quebras de linha unidas por espaço). Vazio se o arquivo
        não existir ou não puder ser lido.
    """
    try:
        texto = caminho.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as exc:
        logger.warning("Dashboard: não foi possível ler %s (%s)", caminho, exc)
        return {}
    return {h: " ".join(p.split()) for h, p in _ANALISE_SEGUINTE_RE.findall(texto)}


def hashes(config: Config) -> dict[str, str | None]:
    """Hash global da impressão digital atual da Gold e o da referência versionada.

    Args:
        config: Configuração (`paths.reports`/`reproducao.impressao_digital` e `reproducao.referencia`).

    Returns:
        `atual` e `referencia` (cada um `None` se o arquivo não existir ou não tiver `hash_global`).
    """
    return {"atual": _hash_global(config.fingerprint_file), "referencia": _hash_global(config.reproducao.referencia)}


def _hash_global(caminho: Path) -> str | None:
    """Lê `hash_global` de um JSON de impressão digital (ou `None`)."""
    try:
        documento = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError):
        return None
    valor = documento.get("hash_global") if isinstance(documento, dict) else None
    return valor if isinstance(valor, str) else None


def fontes(config: Config) -> list[dict[str, str]]:
    """Fontes declaradas no `config.yaml` (id, órgão, descrição e página pública), para o rodapé."""
    return [{"id": s.id, "orgao": s.agency, "descricao": s.description, "pagina": s.page} for s in config.sources]


# --- Formatação pt-BR ------------------------------------------------------------------------------------------


def fmt_num(valor: Any, casas: int = _CASAS) -> str:
    """Número em pt-BR (vírgula decimal, ponto de milhar); `—` para ausente.

    Args:
        valor: Número (ou `None`/`NaN`).
        casas: Casas decimais.

    Returns:
        O texto formatado (ex.: `2,93`, `371.017`).
    """
    if valor is None or (isinstance(valor, float) and math.isnan(valor)):
        return "—"
    texto = f"{arredondar(valor, casas):,.{casas}f}"
    return texto.replace(",", "\x00").replace(".", ",").replace("\x00", ".")


def fmt_int(valor: Any) -> str:
    """Inteiro em pt-BR com ponto de milhar (ex.: `371.017`); `—` para ausente."""
    return fmt_num(valor, 0)
