"""Dados do dashboard: leitura da Gold e cálculos descritivos, em funções puras (sem Streamlit).

A leitura (`load_gold`) abre o banco PostgreSQL da seção `database` numa sessão somente leitura
(`default_transaction_read_only`), lê as três tabelas do esquema `gold` para DataFrames e **fecha a conexão** em
seguida, para não segurar conexões nem bloqueios enquanto o dashboard está aberto (um `make run` simultâneo continua
possível). O app guarda o resultado em cache (`st.cache_data`), com a chave `assinatura_gold` (os OIDs das tabelas da
Gold, que mudam a cada reconstrução do esquema).

Tudo o mais trabalha sobre os DataFrames lidos:

- taxas agregadas = Σ óbitos ÷ Σ nascidos vivos × `gold.multiplicador_taxa`, arredondadas só no fim (2 casas, meio
  para cima), como no notebook `03_gold` e em `lauda/08_resultados_gold.md`;
- quartis e grupos de prestador são sempre os gravados na Gold: os filtros só escolhem municípios, nunca recalculam;
- ranking ordenado pela métrica, com desempate pelo código do município;
- FeatureCollection do mapa montada com as geometrias de `dim_municipio.geometria_geojson` (e `orientacao_d3` para
  o Plotly, que inverte só a ordem dos vértices);
- o texto "Análise seguinte" de cada hipótese é lido de `lauda/08_resultados_gold.md`;
- a parte **descritiva** do critério de cada hipótese (`lauda/01_objetivo_e_recorte.md`) é avaliada sobre os números
  exibidos (`criterio_quartis`, `criterio_prestador`), com frações exatas das contagens;
- a seção "Dados e ligações" lê, só para leitura, o manifesto da Bronze (`arquivos_bronze`, leitor próprio, sem importar
  o coletor) e monta o diagrama fonte → Silver → Gold em DOT (`diagrama_ligacao`);
- os textos longos vêm de `dashboard.conteudo` (`carregar_conteudo`), com marcadores `{nome}` de um conjunto fechado
  (`MARCADORES`) preenchidos por valores calculados da Gold sem filtro (`marcadores`).

Nada aqui é inferencial: só somas, razões, medianas, contagens e ordenações dos valores da Gold.
"""

from __future__ import annotations

import json
import logging
import math
import re
import string
import unicodedata
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import ROUND_HALF_UP, Decimal
from fractions import Fraction
from pathlib import Path
from typing import Any

import pandas as pd
import plotly.express as px
import yaml

from src.config import REGRA_MAIS_DE_UM, REGRA_NATUREZA, REGRA_SEM_INFORMACAO, Config, DatabaseConfig
from src.utils.db import DatabaseError, connect, fetch_all, fetch_frame, table_names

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

_SQL_ASSINATURA: str = """
    SELECT c.oid::BIGINT FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
    WHERE n.nspname = 'gold' AND c.relname = ANY(%(tabelas)s) ORDER BY c.relname
"""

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


def assinatura_gold(db: DatabaseConfig) -> tuple[int, ...]:
    """Identifica a versão da Gold gravada: os OIDs das tabelas lidas (o esquema é recriado a cada `make run`).

    Args:
        db: Seção `database` da configuração.

    Returns:
        Os OIDs, em ordem alfabética de tabela (vazio se o esquema `gold` não existir).

    Raises:
        GoldIndisponivel: Se não for possível conectar ao banco.
    """
    try:
        with connect(db, read_only=True) as con:
            return tuple(int(row[0]) for row in fetch_all(con, _SQL_ASSINATURA, {"tabelas": list(TABELAS_GOLD)}))
    except DatabaseError as exc:
        raise GoldIndisponivel(f"não foi possível conectar ao banco {db.label} ({exc})") from exc


def load_gold(db: DatabaseConfig) -> GoldData:
    """Lê as tabelas do esquema `gold` numa sessão somente leitura e fecha a conexão.

    Args:
        db: Seção `database` da configuração.

    Returns:
        Municípios, grupos de prestador e geometrias.

    Raises:
        GoldIndisponivel: Se o banco não aceitar a conexão (servidor parado, banco inexistente, credenciais erradas)
            ou não tiver as tabelas e colunas esperadas da Gold (a mensagem orienta a rodar `make run`).
    """
    try:
        con = connect(db, read_only=True)
    except DatabaseError as exc:
        raise GoldIndisponivel(f"não foi possível conectar ao banco {db.label} ({exc})") from exc
    try:
        existentes = set(table_names(con, "gold"))
        faltam = [t for t in TABELAS_GOLD if t not in existentes]
        if faltam:
            raise GoldIndisponivel(f"o esquema gold não tem as tabelas {', '.join(faltam)}")
        municipios = fetch_frame(con, _SQL_MUNICIPIOS)
        grupos = fetch_frame(con, _SQL_GRUPOS)
        geometrias = fetch_all(con, _SQL_GEOMETRIAS)
    except DatabaseError as exc:
        raise GoldIndisponivel(f"a Gold de {db.label} não tem o formato esperado ({exc})") from exc
    finally:
        con.close()
    logger.info("Dashboard: Gold lida de %s (%d municípios)", db.label, len(municipios))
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
        `tx_pos_neonatal`, `mediana_pct_sem_rede_agua` (2 casas) e `mediana_pct_sem_rede_agua_exata` (sem arredondar,
        usada pelo critério de H3).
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
            "mediana_pct_sem_rede_agua_exata": float(mediana) if len(parte) else None,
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
    """Número de municípios em cada grupo de prestador da Gold (rótulos do filtro de grupos).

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


# --- Escala de cores -------------------------------------------------------------------------------------------


def escala_cores(escala: str | tuple[str, ...], inicio: float, pontos: int) -> list[list[Any]]:
    """Escala de cores do Plotly (`[[posição, cor], ...]`) de uma métrica.

    Escala **nomeada** do Plotly: amostrada em `pontos` cores de `inicio` a 1 (corta o começo quase branco;
    `dashboard.escala_inicio`). Escala dada como **lista** de cores (`#RRGGBB`): usada inteira, com as cores igualmente
    espaçadas — ela já começa numa cor visível (ex.: o rosa-claro do desfecho), e o recorte apagaria essa cor.

    Args:
        escala: `MetricaDashboard.escala` (nome ou tupla de cores).
        inicio: Fração inicial do recorte (só para escalas nomeadas).
        pontos: Número de cores amostradas de uma escala nomeada (≥ 2).

    Returns:
        A escala, da posição 0 à 1.
    """
    if isinstance(escala, str):
        passos = max(pontos, 2) - 1
        cores = px.colors.sample_colorscale(escala, [inicio + (1 - inicio) * i / passos for i in range(passos + 1)])
        return [[i / passos, cor] for i, cor in enumerate(cores)]
    passos = len(escala) - 1
    return [[i / passos, cor] for i, cor in enumerate(escala)]


# --- Critério descritivo de cada hipótese ----------------------------------------------------------------------

ATENDIDO: str = "atendido"
"""Parte descritiva do critério de `lauda/01` atendida (sem teste: é só a comparação de números exibidos)."""

NAO_ATENDIDO: str = "nao_atendido"
"""Parte descritiva do critério não atendida (hipótese não sustentada descritivamente; empate conta aqui)."""

INDISPONIVEL: str = "indisponivel"
"""Critério indisponível na seleção (falta quartil ou grupo necessário, ou não há nascidos vivos nele)."""


@dataclass(frozen=True)
class Criterio:
    """Resultado da parte descritiva do critério de uma hipótese.

    Attributes:
        estado: `ATENDIDO`, `NAO_ATENDIDO` ou `INDISPONIVEL`.
        valores: Números usados na comparação, já arredondados a 2 casas (meio para cima) para exibição; as
            comparações foram feitas com os valores exatos.
        motivo: Por que o critério ficou indisponível (vazio nos demais estados).
    """

    estado: str
    valores: dict[str, Any] = field(default_factory=dict)
    motivo: str = ""


def _taxa_exata(obitos: int, nascidos: int) -> Fraction:
    """Σ óbitos ÷ Σ nascidos vivos como fração exata (sem multiplicador; a comparação não depende dele)."""
    return Fraction(int(obitos), int(nascidos))


def criterio_quartis(tabela: pd.DataFrame, multiplicador: int) -> Criterio:
    """Parte descritiva do critério de H1/H2: Q4 − Q1 pós-neonatal > 0 **e** maior que Q4 − Q1 neonatal precoce.

    As diferenças saem das contagens (frações exatas), sem arredondar no meio (decisão 47); empate conta como não
    atendido. A parte inferencial do critério de `lauda/01` fica na "Análise seguinte" e não é calculada aqui.

    Args:
        tabela: Saída de `taxas_por_quartil` (primeira linha = quartil de melhor saneamento; última = pior).
        multiplicador: `gold.multiplicador_taxa` (só para os valores exibidos).

    Returns:
        O critério, com `dif_pos` e `dif_precoce` (por 1.000 NV, 2 casas) em `valores`.
    """
    if tabela.empty:
        return Criterio(INDISPONIVEL, motivo="não há quartis na seleção")
    primeiro, ultimo = tabela.iloc[0], tabela.iloc[-1]
    vazios = [f"Q{int(q['quartil'])}" for q in (primeiro, ultimo) if int(q["nascidos_vivos"]) <= 0]
    if vazios:
        return Criterio(INDISPONIVEL, motivo=f"sem municípios (ou sem nascidos vivos) em {' e '.join(vazios)}")
    dif_pos = (_taxa_exata(ultimo["obitos_pos_neonatal"], ultimo["nascidos_vivos"])
               - _taxa_exata(primeiro["obitos_pos_neonatal"], primeiro["nascidos_vivos"]))
    dif_pre = (_taxa_exata(ultimo["obitos_neonatal_precoce"], ultimo["nascidos_vivos"])
               - _taxa_exata(primeiro["obitos_neonatal_precoce"], primeiro["nascidos_vivos"]))
    estado = ATENDIDO if dif_pos > 0 and dif_pos > dif_pre else NAO_ATENDIDO
    return Criterio(estado, valores={"dif_pos": arredondar(float(dif_pos * multiplicador)),
                                     "dif_precoce": arredondar(float(dif_pre * multiplicador))})


def ids_criterio_prestador(config: Config) -> tuple[int, ...]:
    """Ids dos grupos comparados no critério de H3, lidos de `gold.grupos_prestador`.

    O primeiro é o grupo da hipótese (o da companhia estadual: regra `natureza` com `sigla_exigida`); os demais são os
    outros grupos de regra `natureza` (serviço municipal e empresa privada), na ordem do id. "Mais de um prestador" e
    "Sem informação" ficam fora do critério (só transparência).

    Args:
        config: Configuração.

    Returns:
        `(id do grupo da hipótese, *ids dos grupos de comparação)`.

    Raises:
        ValueError: Se não houver exatamente um grupo de natureza com sigla exigida, ou nenhum grupo de comparação.
    """
    por_natureza = [g for g in config.gold.grupos_prestador if g.regra == REGRA_NATUREZA]
    alvos = [g.id for g in por_natureza if g.sigla_exigida]
    outros = [g.id for g in por_natureza if not g.sigla_exigida]
    if len(alvos) != 1 or not outros:
        raise ValueError("gold.grupos_prestador precisa de um grupo de natureza com sigla_exigida e ao menos outro")
    return (alvos[0], *outros)


def criterio_prestador(tabela: pd.DataFrame, ids: tuple[int, ...], multiplicador: int) -> Criterio:
    """Parte descritiva do critério de H3: mediana do % sem rede **e** taxa agregada pós-neonatal do grupo da hipótese
    (COSANPA) estritamente acima do **maior** valor entre os grupos de comparação (serviço municipal e empresa privada).

    Compara valores não arredondados (taxa = fração exata das contagens; mediana em DOUBLE); empate = não atendido.

    Args:
        tabela: Saída de `taxas_por_grupo` (com `mediana_pct_sem_rede_agua_exata`).
        ids: `ids_criterio_prestador(config)`: o grupo da hipótese primeiro.
        multiplicador: `gold.multiplicador_taxa` (só para os valores exibidos).

    Returns:
        O critério; `valores` traz, para cada grupo, `taxa` e `mediana` (2 casas) e, à parte, o maior dos grupos de
        comparação (`maior_taxa`, `maior_taxa_grupo`, `maior_mediana`, `maior_mediana_grupo`).
    """
    linhas = {int(r["id_tipo_prestador"]): r for _, r in tabela.iterrows()}
    faltam = [i for i in ids if i not in linhas or int(linhas[i]["nascidos_vivos"]) <= 0]
    if faltam:
        nomes = [str(linhas[i]["descricao"]) if i in linhas else f"grupo {i}" for i in faltam]
        return Criterio(INDISPONIVEL, motivo=f"sem municípios (ou sem nascidos vivos) em: {', '.join(nomes)}")
    taxa = {i: _taxa_exata(linhas[i]["obitos_pos_neonatal"], linhas[i]["nascidos_vivos"]) for i in ids}
    mediana = {i: float(linhas[i]["mediana_pct_sem_rede_agua_exata"]) for i in ids}
    alvo, outros = ids[0], ids[1:]
    maior_taxa = max(outros, key=lambda i: (taxa[i], -i))
    maior_mediana = max(outros, key=lambda i: (mediana[i], -i))
    atendido = mediana[alvo] > mediana[maior_mediana] and taxa[alvo] > taxa[maior_taxa]
    valores: dict[str, Any] = {
        "grupos": {i: {"descricao": str(linhas[i]["descricao"]), "taxa": arredondar(float(taxa[i] * multiplicador)),
                       "mediana": arredondar(mediana[i])} for i in ids},
        "maior_taxa": arredondar(float(taxa[maior_taxa] * multiplicador)),
        "maior_taxa_grupo": str(linhas[maior_taxa]["descricao"]),
        "maior_mediana": arredondar(mediana[maior_mediana]),
        "maior_mediana_grupo": str(linhas[maior_mediana]["descricao"]),
    }
    return Criterio(ATENDIDO if atendido else NAO_ATENDIDO, valores=valores)


# --- "Como medimos": categorias e tabelas lidas do config -------------------------------------------------------


def como_medimos(config: Config, hipotese: str) -> dict[str, Any]:
    """Fonte, tabela do SIDRA e categorias da exposição de uma hipótese, lidas do `config.yaml` (nada digitado).

    Args:
        config: Configuração.
        hipotese: `H1` (água), `H2` (esgoto) ou `H3` (prestador de água).

    Returns:
        H1/H2: `fonte`, `tabela_sidra`, `total` (código do Total) e `categorias` (`[(código, rótulo), ...]`): em H1 a
        categoria que **conta como acesso** (o % sem rede é o complemento), em H2 as categorias precárias.
        H3: `fonte`, `coluna_natureza`, `separador` e `grupos` (`[{id, descricao, regra, naturezas}, ...]`).

    Raises:
        KeyError: Se a hipótese não for H1, H2 nem H3.
    """
    regras = config.silver
    if hipotese in ("H1", "H2"):
        tabela = regras.censo_agua if hipotese == "H1" else regras.censo_esgoto
        return {"fonte": tabela.fonte, "tabela_sidra": tabela.tabela_sidra, "total": tabela.total,
                "categorias": [(c.codigo, c.descricao) for c in tabela.categorias if c.marcada]}
    if hipotese == "H3":
        grupos = [{"id": g.id, "descricao": g.descricao, "regra": g.regra, "naturezas": list(g.naturezas)}
                  for g in config.gold.grupos_prestador]
        return {"fonte": regras.sinisa.fonte, "coluna_natureza": regras.sinisa.colunas.natureza,
                "separador": regras.sinisa.separador_prestadores, "grupos": grupos}
    raise KeyError(hipotese)


def desfecho(config: Config) -> dict[str, Any]:
    """Tabelas do SIDRA e faixas de idade do desfecho (pós-neonatal) e do contraste (neonatal precoce), do config.

    Args:
        config: Configuração.

    Returns:
        `tabela_obitos`, `tabela_nascidos`, `anos` (anos do triênio somado) e `pos` e `precoce` (cada um
        `{codigo, descricao, idade_min, idade_max}`).
    """
    regras = config.silver
    faixas = {f.componente: f for f in regras.obitos.faixas}

    def _faixa(componente: str) -> dict[str, Any]:
        f = faixas[componente]
        return {"codigo": f.codigo, "descricao": f.descricao, "idade_min": f.idade_min_dias,
                "idade_max": f.idade_max_dias}

    return {"tabela_obitos": regras.obitos.tabela_sidra, "tabela_nascidos": regras.nascidos.tabela_sidra,
            "anos": tuple(config.source(regras.obitos.fonte).years),
            "pos": _faixa("pos_neonatal"), "precoce": _faixa("neonatal_precoce")}


def campos_codigo(config: Config) -> dict[str, str | None]:
    """Campo de cada fonte que traz o código IBGE do município, lido do `config.yaml`.

    Da seção de regras da Silver no config: SIDRA (Censo e Registro Civil) → `sidra_campos.municipio`; malha →
    `properties.<geometria.campo_codigo>`; SINISA → `sinisa.colunas.cod_municipio`. A API de Localidades não tem o
    campo no config (é fixo no leitor) e fica `None` (o texto vem de `conteudo.yaml`, `campo_codigo`).

    Args:
        config: Configuração.

    Returns:
        Id da fonte → nome do campo (ou `None`).
    """
    regras = config.silver
    campos: dict[str, str | None] = {s.id: None for s in config.sources}
    for fonte in (regras.censo_agua.fonte, regras.censo_esgoto.fonte, regras.obitos.fonte, regras.nascidos.fonte):
        campos[fonte] = regras.sidra_campos.municipio
    campos[regras.geometria.fonte] = f"properties.{regras.geometria.campo_codigo}"
    campos[regras.sinisa.fonte] = regras.sinisa.colunas.cod_municipio
    return campos


def cobertura_fontes(gold: GoldData, config: Config) -> dict[str, int]:
    """Municípios da Gold cobertos por cada fonte (o SINISA cobre os que não estão no grupo "sem informação").

    Args:
        gold: Gold lida.
        config: Configuração (fonte do SINISA nas regras da Silver e o grupo de regra `sem_informacao`).

    Returns:
        Id da fonte → número de municípios.
    """
    total = len(gold.municipios)
    sem_info = config.gold.grupo_da_regra(REGRA_SEM_INFORMACAO).id
    cobertura = {s.id: total for s in config.sources}
    regras = config.silver
    cobertura[regras.sinisa.fonte] = int((gold.municipios["id_tipo_prestador"] != sem_info).sum())
    return cobertura


def municipios_por_quartil(municipios: pd.DataFrame, quartil: str, n_quantis: int) -> list[int]:
    """Número de municípios em cada quartil gravado na Gold (1..n_quantis).

    Args:
        municipios: Municípios (o Pará inteiro ou uma seleção).
        quartil: Coluna do quartil.
        n_quantis: `gold.n_quantis`.

    Returns:
        Contagens na ordem dos quartis.
    """
    return [int((municipios[quartil] == q).sum()) for q in range(1, n_quantis + 1)]


# --- Manifesto da Bronze ---------------------------------------------------------------------------------------

MANIFESTO_BRONZE: str = "manifest.json"
"""Nome do manifesto em `paths.bronze` (o mesmo de `src.bronze.manifest.MANIFEST_FILENAME`; o dashboard tem leitor
próprio para não importar o coletor, que traz bibliotecas de rede)."""

CAMPOS_MANIFESTO: tuple[str, ...] = (
    "source_id", "filename", "format", "size_bytes", "collected_at_utc", "sha256", "url",
)
"""Campos de cada entrada do manifesto exibidos na seção "Dados e ligações" (todos obrigatórios)."""


def arquivos_bronze(config: Config) -> tuple[pd.DataFrame, list[str]]:
    """Arquivos brutos da Bronze listados no manifesto, só para leitura (`read_text` + `json.loads`).

    Entradas sem um dos `CAMPOS_MANIFESTO`, com texto vazio ou com `size_bytes` não inteiro são omitidas com um aviso
    que cita a posição da entrada (e o `filename`, quando houver); entradas de fonte fora do `config.yaml` também.
    Fontes do config sem arquivo geram aviso. Manifesto ausente, ilegível ou que não seja uma lista JSON vira tabela
    vazia e aviso, sem exceção.

    Args:
        config: Configuração (`paths.bronze` e `sources`).

    Returns:
        `(arquivos, avisos)`: um `DataFrame` com `CAMPOS_MANIFESTO`, ordenado por fonte e arquivo, e os avisos (pt-BR).
    """
    caminho = config.paths.bronze / MANIFESTO_BRONZE
    vazio = pd.DataFrame(columns=list(CAMPOS_MANIFESTO))
    try:
        documento = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        logger.warning("Dashboard: manifesto da Bronze ilegível em %s (%s)", caminho, exc)
        return vazio, [f"O manifesto da Bronze ({caminho.name}) não pôde ser lido: {exc}."]
    if not isinstance(documento, list):
        logger.warning("Dashboard: manifesto da Bronze em %s não é uma lista JSON", caminho)
        return vazio, [f"O manifesto da Bronze ({caminho.name}) não pôde ser lido: não é uma lista de arquivos."]
    fontes_config = [s.id for s in config.sources]
    linhas: list[dict[str, Any]] = []
    avisos: list[str] = []
    for indice, entrada in enumerate(documento):
        problema = _problema_entrada(entrada, fontes_config)
        if problema:
            nome = entrada.get("filename") if isinstance(entrada, Mapping) else None
            rotulo = f"entrada nº {indice + 1} (índice {indice})" + (f", '{nome}'" if isinstance(nome, str) else "")
            avisos.append(f"Manifesto da Bronze: {rotulo} omitida — {problema}.")
            continue
        linhas.append({c: entrada[c] for c in CAMPOS_MANIFESTO})
    presentes = {linha["source_id"] for linha in linhas}
    avisos += [f"Fonte '{f}' sem arquivo no manifesto da Bronze." for f in fontes_config if f not in presentes]
    for aviso in avisos:
        logger.warning("Dashboard: %s", aviso)
    if not linhas:
        return vazio, avisos
    tabela = pd.DataFrame(linhas, columns=list(CAMPOS_MANIFESTO))
    return tabela.sort_values(["source_id", "filename"], ignore_index=True, kind="mergesort"), avisos


def _problema_entrada(entrada: Any, fontes: list[str]) -> str | None:
    """Descreve o que torna uma entrada do manifesto inválida (ou `None` se ela estiver boa)."""
    if not isinstance(entrada, Mapping):
        return "não é um objeto JSON"
    faltam = [c for c in CAMPOS_MANIFESTO if c not in entrada]
    if faltam:
        return f"faltam os campos {', '.join(faltam)}"
    tamanho = entrada["size_bytes"]
    if isinstance(tamanho, bool) or not isinstance(tamanho, int) or tamanho < 0:
        return f"size_bytes não é um inteiro ≥ 0 ({tamanho!r})"
    textos = [c for c in CAMPOS_MANIFESTO if c != "size_bytes" and not (isinstance(entrada[c], str) and entrada[c])]
    if textos:
        return f"campos sem texto: {', '.join(textos)}"
    if entrada["source_id"] not in fontes:
        return f"fonte '{entrada['source_id']}' não está no config.yaml"
    return None


def sha_abreviado(sha256: str, lados: int = 8) -> str:
    """sha256 abreviado para exibição: começo e fim com reticências (ex.: `ce53dd86…ed1f2025`)."""
    return sha256 if len(sha256) <= 2 * lados + 1 else f"{sha256[:lados]}…{sha256[-lados:]}"


def fmt_bytes(tamanho: int) -> str:
    """Tamanho em bytes com ponto de milhar e, ao lado, em MiB/KiB (pt-BR), ex.: `23.219.849 bytes (22,14 MiB)`."""
    for unidade, divisor in (("MiB", 1 << 20), ("KiB", 1 << 10)):
        if tamanho >= divisor:
            return f"{fmt_int(tamanho)} bytes ({fmt_num(tamanho / divisor)} {unidade})"
    return f"{fmt_int(tamanho)} bytes"


# --- Diagrama de ligação ---------------------------------------------------------------------------------------


def _dot(texto: str) -> str:
    """Texto entre aspas para o DOT, com barra invertida, aspas e quebras de linha escapadas."""
    return '"' + texto.replace("\\", "\\\\").replace('"', '\\"').replace("\n", "\\n") + '"'


def diagrama_ligacao(config: Config, ligacoes: Mapping[str, Any], campos: Mapping[str, str | None] | None = None,
                     chave: str = "cod_municipio") -> str:
    """Diagrama (DOT) de como as fontes se ligam: fontes da Bronze → tabelas da Silver → tabelas da Gold.

    Toda fonte do `config.yaml` vira um nó (mesmo sem ligação declarada). Arestas:

    - fonte → tabela da Silver gravada a partir dela; se a tabela tem o grão do município (está em `ligacoes.silver`),
      a aresta é rotulada com o campo do código IBGE na fonte e a chave (ex.: `D1C → cod_municipio`);
    - tabela da Silver (grão município) → tabelas da Gold que ela alimenta, rotulada com a chave;
    - tabela de domínio → tabelas que a referenciam por chave estrangeira (tracejada, rótulo `FK`).

    Args:
        config: Configuração (`sources`).
        ligacoes: `dados.ligacoes` de `conteudo.yaml`: `fontes` (fonte → tabelas da Silver), `silver` (tabela da Silver
            → tabelas da Gold) e, opcional, `dominios` (tabela de domínio → tabelas que a referenciam). Nomes
            qualificados pelo esquema (`gold.x` vai para a camada Gold; os demais, para a Silver).
        campos: Fonte → campo do código IBGE (padrão: `campos_codigo(config)`).
        chave: Nome da chave comum (coluna `cod_municipio` da Silver e da Gold).

    Returns:
        O texto DOT (`digraph`), pronto para `st.graphviz_chart`.
    """
    campos = campos_codigo(config) if campos is None else campos
    fonte_tabelas: Mapping[str, list[str]] = ligacoes.get("fontes") or {}
    tabela_gold: Mapping[str, list[str]] = ligacoes.get("silver") or {}
    dominios: Mapping[str, list[str]] = ligacoes.get("dominios") or {}
    citadas = [*(t for ts in fonte_tabelas.values() for t in ts), *tabela_gold,
               *(t for ts in tabela_gold.values() for t in ts), *dominios, *(t for ts in dominios.values() for t in ts)]
    tabelas = list(dict.fromkeys(citadas))
    gold_tabs = [t for t in tabelas if t.startswith("gold.")]
    linhas = [
        "digraph ligacao {",
        '  rankdir=LR; nodesep=0.12; ranksep=1.2; bgcolor="transparent"; newrank=true;',
        '  node [shape=box, style="rounded,filled", fontname="Helvetica", fontsize=11, color="#3A404B", '
        'fillcolor="#1D212A", fontcolor="#E6E8EB", margin="0.12,0.05", height=0.3];',
        '  edge [color="#7D8696", fontname="Helvetica", fontsize=9, fontcolor="#9AA3B2", arrowsize=0.6];',
    ]
    linhas += _cluster("bronze", "Bronze — arquivos brutos (fontes)", "#14233B",
                       [(f"f_{s.id}", f"{s.id}\n({s.format})") for s in config.sources])
    linhas += _cluster("silver", "Silver — 3FN", "#1A1E26", [(f"t_{t}", t) for t in tabelas if t not in gold_tabs])
    linhas += _cluster("gold", "Gold — análise", "#2E2714", [(f"t_{t}", t) for t in gold_tabs])
    for fonte, destinos in fonte_tabelas.items():
        rotulo = f"{campos.get(fonte) or '?'} → {chave}"
        linhas += [f"  {_dot('f_' + fonte)} -> {_dot('t_' + t)}"
                   + (f" [label={_dot(rotulo)}];" if t in tabela_gold else ' [style=dotted];') for t in destinos]
    for tabela, destinos in tabela_gold.items():
        linhas += [f"  {_dot('t_' + tabela)} -> {_dot('t_' + t)} [label={_dot(chave)}, color=\"#3FB950\", "
                   'fontcolor="#3FB950", penwidth=1.4];' for t in destinos]
    for tabela, destinos in dominios.items():
        linhas += [f"  {_dot('t_' + tabela)} -> {_dot('t_' + t)} [label=\"FK\", style=dashed, constraint=false];"
                   for t in destinos]
    linhas.append("}")
    return "\n".join(linhas)


def _cluster(nome: str, titulo: str, fundo: str, nos: list[tuple[str, str]]) -> list[str]:
    """Subgrafo DOT de uma camada, com os nós `(id, rótulo)`."""
    return [
        f"  subgraph cluster_{nome} {{",
        f'    label={_dot(titulo)}; style="rounded,filled"; color="#262B35"; fillcolor={_dot(fundo)}; '
        'fontname="Helvetica"; fontsize=12; fontcolor="#E6E8EB";',
        *[f"    {_dot(no)} [label={_dot(rotulo)}];" for no, rotulo in nos],
        "    {rank=same; " + " ".join(_dot(no) + ";" for no, _ in nos) + "}",
        "  }",
    ]


# --- Conteúdo textual (conteudo.yaml) e marcadores -------------------------------------------------------------

MARCADORES: tuple[str, ...] = (
    "municipios", "municipios_por_quartil", "n_quantis", "multiplicador",
    "idade_pos_min", "idade_pos_max", "idade_precoce_min", "idade_precoce_max",
    "nascidos_vivos", "obitos_pos_neonatal", "obitos_neonatal_precoce", "taxa_pos_para", "taxa_precoce_para",
    "nv_min", "nv_max", "nv_alerta", "municipios_abaixo_alerta", "municipios_sem_obito_pos",
    "maior_municipio", "maior_municipio_nv", "maior_municipio_pct_nv", "maior_municipio_taxa_pos",
    "agua_quartil_maior", "agua_taxa_quartil_maior", "agua_taxa_quartil_maior_sem_ele", "agua_taxa_melhor_quartil",
    "esgoto_quartil_maior", "esgoto_pct_maior", "esgoto_taxa_quartil_maior", "esgoto_taxa_quartil_maior_sem_ele",
    "quartis_coincidem_melhor", "quartis_coincidem_pior",
    "sinisa_cobertos", "sem_informacao", "mais_de_um", "mais_de_um_nomes",
    "grupo_alvo", "grupo_alvo_n", "grupo_alvo_nv",
)
"""Conjunto fechado de marcadores `{nome}` aceitos nos textos de `conteudo.yaml` (valores de `marcadores`)."""

ESQUEMA_CONTEUDO: dict[str, Any] = {
    "introducao": {"lead": str, "contexto": list, "recorte": list},
    "dados": {"lead": str, "chave": str, "regras_ligacao": list, "fontes": dict, "ligacoes": dict},
    "hipoteses": {h: {"mecanismo": str, "sustentaria": str, "refutaria": str, "como_medimos": str, "onde": str,
                      "leitura": list, "limitacao": str} for h in ("H1", "H2", "H3")},
    "criterio": {"quartis": str, "prestador": str, "nota": str},
}
"""Chaves obrigatórias de `conteudo.yaml` e o tipo de cada valor (`str` = texto não vazio; `list` = lista não vazia de
textos não vazios; `dict` = mapeamento, validado à parte)."""

_NOME_MARCADOR_RE = re.compile(r"^[a-z_]+$")


class ConteudoInvalido(ValueError):
    """`conteudo.yaml` ausente, ilegível ou fora do esquema (a mensagem nomeia o arquivo e a chave)."""


def carregar_conteudo(caminho: Path) -> tuple[dict[str, Any] | None, str | None]:
    """Lê e valida os textos longos do dashboard (`dashboard.conteudo`), só para leitura (`yaml.safe_load`).

    Valida as chaves de `ESQUEMA_CONTEUDO`, os textos não vazios, `fontes` (fonte → `{uso}`), `ligacoes` (`fontes` e
    `silver`: mapeamentos de nome → lista de nomes) e todo marcador `{nome}`: só nomes simples de `MARCADORES`, sem
    atributo, índice, conversão nem formato (`string.Formatter().parse`).

    Args:
        caminho: Arquivo `conteudo.yaml`.

    Returns:
        `(conteúdo, None)` se válido; `(None, mensagem)` se ausente ou inválido (a mensagem nomeia o arquivo e a chave).
        Nunca levanta exceção.
    """
    try:
        documento = yaml.safe_load(caminho.read_text(encoding="utf-8"))
        _validar_conteudo(documento)
    except (OSError, UnicodeDecodeError) as exc:
        mensagem = f"{caminho.name}: o arquivo não pôde ser lido ({exc})"
    except yaml.YAMLError as exc:
        mensagem = f"{caminho.name}: não é um YAML válido ({' '.join(str(exc).split())})"
    except ConteudoInvalido as exc:
        mensagem = f"{caminho.name}: {exc}"
    else:
        return documento, None
    logger.warning("Dashboard: conteúdo textual indisponível — %s", mensagem)
    return None, mensagem


def _validar_conteudo(documento: Any) -> None:
    """Aplica `ESQUEMA_CONTEUDO`, valida `fontes`/`ligacoes` e os marcadores de todos os textos."""
    _validar_esquema(documento, ESQUEMA_CONTEUDO, "")
    for fonte, params in documento["dados"]["fontes"].items():
        if not isinstance(params, Mapping):
            raise ConteudoInvalido(f"a chave 'dados.fontes.{fonte}' deve ser um mapeamento com 'uso'")
        _validar_esquema(params, {"uso": str}, f"dados.fontes.{fonte}")
        if "campo_codigo" in params:
            _validar_esquema(params, {"campo_codigo": str}, f"dados.fontes.{fonte}")
    ligacoes = documento["dados"]["ligacoes"]
    for parte in ("fontes", "silver", "dominios"):
        mapa = ligacoes.get(parte, {}) if parte == "dominios" else ligacoes.get(parte)
        if not isinstance(mapa, Mapping) or (parte != "dominios" and not mapa):
            raise ConteudoInvalido(f"a chave 'dados.ligacoes.{parte}' deve ser um mapeamento não vazio")
        for nome, destinos in mapa.items():
            if not isinstance(destinos, list) or not all(isinstance(d, str) and d for d in destinos):
                raise ConteudoInvalido(f"a chave 'dados.ligacoes.{parte}.{nome}' deve ser uma lista de nomes")
    _validar_marcadores(documento, "")


def _validar_esquema(valor: Any, esquema: Mapping[str, Any], prefixo: str) -> None:
    """Exige as chaves do esquema com o tipo certo (textos e listas de textos não vazios)."""
    if not isinstance(valor, Mapping):
        raise ConteudoInvalido(f"a chave '{prefixo or 'raiz'}' deve ser um mapeamento")
    for chave, tipo in esquema.items():
        nome = f"{prefixo}.{chave}" if prefixo else chave
        if chave not in valor or valor[chave] is None:
            raise ConteudoInvalido(f"falta a chave obrigatória '{nome}'")
        item = valor[chave]
        if isinstance(tipo, Mapping):
            _validar_esquema(item, tipo, nome)
        elif tipo is str and not (isinstance(item, str) and item.strip()):
            raise ConteudoInvalido(f"a chave '{nome}' deve ser um texto não vazio")
        elif tipo is list and not (isinstance(item, list) and item
                                   and all(isinstance(t, str) and t.strip() for t in item)):
            raise ConteudoInvalido(f"a chave '{nome}' deve ser uma lista não vazia de textos não vazios")
        elif tipo is dict and not (isinstance(item, Mapping) and item):
            raise ConteudoInvalido(f"a chave '{nome}' deve ser um mapeamento não vazio")


def _validar_marcadores(valor: Any, caminho: str) -> None:
    """Percorre o documento e valida os campos `{...}` de cada texto contra `MARCADORES`."""
    if isinstance(valor, Mapping):
        for chave, item in valor.items():
            _validar_marcadores(item, f"{caminho}.{chave}" if caminho else str(chave))
    elif isinstance(valor, list):
        for i, item in enumerate(valor):
            _validar_marcadores(item, f"{caminho}[{i}]")
    elif isinstance(valor, str):
        try:
            campos = list(string.Formatter().parse(valor))
        except ValueError as exc:
            raise ConteudoInvalido(f"a chave '{caminho}' tem chaves {{}} malformadas ({exc})") from exc
        for _, nome, especificador, conversao in campos:
            if nome is None:
                continue
            if not _NOME_MARCADOR_RE.match(nome) or nome not in MARCADORES or especificador or conversao:
                raise ConteudoInvalido(f"a chave '{caminho}' usa o marcador desconhecido ou inválido '{{{nome}}}'")


def preencher(texto: str, valores: Mapping[str, str]) -> str:
    """Substitui os marcadores `{nome}` de um texto de `conteudo.yaml` já validado (ver `carregar_conteudo`)."""
    return texto.format_map(valores)


def marcadores(gold: GoldData, config: Config) -> dict[str, str]:
    """Valores dos `MARCADORES`, formatados em pt-BR, calculados sobre a Gold **sem filtro** (Pará inteiro) e o config.

    Args:
        gold: Gold lida.
        config: Configuração (multiplicador, quantis, faixas de idade, limiar de taxa instável, grupos).

    Returns:
        Nome do marcador → texto (todos os nomes de `MARCADORES`).
    """
    mun = gold.municipios
    mult = config.gold.multiplicador_taxa
    para = kpis(mun, mult)
    faixas = desfecho(config)
    maior = ficha(mun, municipio_padrao(mun))
    n_q = config.gold.n_quantis
    por_quartil = set(municipios_por_quartil(mun, "quartil_sem_rede_agua", n_q))
    valores: dict[str, Any] = {
        "municipios": fmt_int(len(mun)),
        "municipios_por_quartil": " a ".join(fmt_int(n) for n in sorted({min(por_quartil), max(por_quartil)})),
        "n_quantis": fmt_int(n_q), "multiplicador": fmt_int(mult),
        "idade_pos_min": fmt_int(faixas["pos"]["idade_min"]), "idade_pos_max": fmt_int(faixas["pos"]["idade_max"]),
        "idade_precoce_min": fmt_int(faixas["precoce"]["idade_min"]),
        "idade_precoce_max": fmt_int(faixas["precoce"]["idade_max"]),
        "nascidos_vivos": fmt_int(para["nascidos_vivos"]), "obitos_pos_neonatal": fmt_int(para["obitos_pos_neonatal"]),
        "obitos_neonatal_precoce": fmt_int(para["obitos_neonatal_precoce"]),
        "taxa_pos_para": fmt_num(para["tx_pos_neonatal"]), "taxa_precoce_para": fmt_num(para["tx_neonatal_precoce"]),
        "nv_min": fmt_int(mun["nascidos_vivos"].min()), "nv_max": fmt_int(mun["nascidos_vivos"].max()),
        "nv_alerta": fmt_int(config.dashboard.nv_alerta_instavel),
        "municipios_abaixo_alerta": fmt_int((mun["nascidos_vivos"] < config.dashboard.nv_alerta_instavel).sum()),
        "municipios_sem_obito_pos": fmt_int((mun["obitos_pos_neonatal"] == 0).sum()),
        "maior_municipio": str(maior["nome_municipio"]), "maior_municipio_nv": fmt_int(maior["nascidos_vivos"]),
        "maior_municipio_pct_nv": fmt_num(100 * maior["nascidos_vivos"] / max(para["nascidos_vivos"], 1), 1),
        "maior_municipio_taxa_pos": fmt_num(maior["tx_mort_pos_neonatal"]),
        "esgoto_pct_maior": fmt_num(maior["pct_dom_esgoto_precario"]),
    }
    valores |= _marcadores_quartil(mun, maior, "agua", "quartil_sem_rede_agua", mult)
    valores |= _marcadores_quartil(mun, maior, "esgoto", "quartil_esgoto_precario", mult)
    valores["agua_taxa_melhor_quartil"] = fmt_num(_taxa_do_quartil(mun, "quartil_sem_rede_agua", 1, mult))
    ambos = mun[["quartil_sem_rede_agua", "quartil_esgoto_precario"]]
    valores["quartis_coincidem_melhor"] = fmt_int((ambos == 1).all(axis=1).sum())
    valores["quartis_coincidem_pior"] = fmt_int((ambos == n_q).all(axis=1).sum())
    valores |= _marcadores_grupos(gold, config)
    return {nome: str(valores[nome]) for nome in MARCADORES}


def _taxa_do_quartil(mun: pd.DataFrame, quartil: str, q: int, mult: int, sem: str | None = None) -> float | None:
    """Taxa agregada pós-neonatal de um quartil da Gold, opcionalmente sem um município (código `sem`)."""
    parte = mun[(mun[quartil] == q) & (mun["cod_municipio"] != sem)]
    return taxa_agregada(parte["obitos_pos_neonatal"].sum(), parte["nascidos_vivos"].sum(), mult)


def _marcadores_quartil(mun: pd.DataFrame, maior: Mapping[str, Any], prefixo: str, quartil: str,
                        mult: int) -> dict[str, str]:
    """Quartil do maior município (por nascidos vivos) numa exposição e a taxa desse quartil com e sem ele."""
    q = int(maior[quartil])
    return {
        f"{prefixo}_quartil_maior": fmt_int(q),
        f"{prefixo}_taxa_quartil_maior": fmt_num(_taxa_do_quartil(mun, quartil, q, mult)),
        f"{prefixo}_taxa_quartil_maior_sem_ele": fmt_num(_taxa_do_quartil(mun, quartil, q, mult,
                                                                          sem=maior["cod_municipio"])),
    }


def _marcadores_grupos(gold: GoldData, config: Config) -> dict[str, str]:
    """Cobertura do SINISA, n dos grupos "sem informação" e "mais de um", e o grupo da hipótese de H3."""
    mun = gold.municipios
    sem_info = config.gold.grupo_da_regra(REGRA_SEM_INFORMACAO).id
    mais_de_um = config.gold.grupo_da_regra(REGRA_MAIS_DE_UM).id
    alvo = next(g for g in config.gold.grupos_prestador if g.id == ids_criterio_prestador(config)[0])
    do_alvo = mun[mun["id_tipo_prestador"] == alvo.id]
    nomes = sorted(mun.loc[mun["id_tipo_prestador"] == mais_de_um, "nome_municipio"])
    return {
        "sinisa_cobertos": fmt_int((mun["id_tipo_prestador"] != sem_info).sum()),
        "sem_informacao": fmt_int((mun["id_tipo_prestador"] == sem_info).sum()),
        "mais_de_um": fmt_int(len(nomes)), "mais_de_um_nomes": ", ".join(nomes) or "—",
        "grupo_alvo": alvo.descricao, "grupo_alvo_n": fmt_int(len(do_alvo)),
        "grupo_alvo_nv": fmt_int(do_alvo["nascidos_vivos"].sum()),
    }
