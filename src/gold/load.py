"""Carga do esquema `gold` a partir do esquema `silver`: DDL versionado (`schema.sql`) e `INSERT … SELECT`.

Tudo roda na transação aberta pelo chamador (`src.gold.run`): o DDL começa com `DROP SCHEMA IF EXISTS gold CASCADE`,
então cada execução reconstrói o esquema do zero e, se algo falhar, o `ROLLBACK` devolve o esquema anterior intacto.

Regras (parâmetros na seção `gold` do `config.yaml`; hipóteses em `lauda/09_registro_decisoes.md`):

- dimensão de município: código e nome de `silver.municipio` e a geometria de `silver.municipio_geometria` (1:1; um
  município sem geometria faz a contagem de linhas divergir e interrompe a carga);

- exposições: 100 × domicílios das categorias-folha **sem** a marcação `rede_geral_principal` (água) ou **com** a
  marcação `precario` (esgoto) ÷ soma das folhas do município, calculadas em DOUBLE e gravadas com
  `CAST(ROUND(valor, 2) AS DECIMAL(5,2))`; sem nenhuma linha das categorias contadas o numerador é 0 (`COALESCE`), não
  NULL (decisão 46);
- quartis: `NTILE(n_quantis) OVER (ORDER BY percentual exato, cod_municipio)`;
- desfecho: soma de todos os anos da Silver (o triênio 2021–2023) dos nascidos vivos e dos óbitos dos componentes
  neonatal precoce e pós-neonatal; taxa = óbitos × `multiplicador_taxa` ÷ nascidos vivos, NULL sem nascidos vivos;
- grupo de prestador: nenhum vínculo no SINISA → grupo `sem_informacao`; mais de um prestador → `mais_de_um`;
  um prestador → grupo cuja lista `naturezas` contém a natureza jurídica dele.
"""

from __future__ import annotations

import logging
from pathlib import Path

import duckdb
import pandas as pd

from src.config import REGRA_MAIS_DE_UM, REGRA_SEM_INFORMACAO, GoldConfig
from src.utils.db import execute, fetch_dicts, scalar

logger = logging.getLogger(__name__)

SCHEMA_FILE: Path = Path(__file__).resolve().with_name("schema.sql")
"""DDL versionado do esquema `gold` (código do projeto, não dado)."""

GOLD_TABLES: tuple[str, ...] = ("dim_municipio", "dim_tipo_prestador_agua", "fato_saneamento_mortalidade")
"""As 3 tabelas da Gold, em ordem de dependência (dimensões antes do fato)."""

FATO: str = "fato_saneamento_mortalidade"
"""Nome da tabela de fatos."""

COMPONENTE_NEONATAL_PRECOCE: str = "neonatal_precoce"
"""Componente da Silver (`faixa_idade_obito.componente`) somado em `obitos_neonatal_precoce`."""

COMPONENTE_POS_NEONATAL: str = "pos_neonatal"
"""Componente da Silver (`faixa_idade_obito.componente`) somado em `obitos_pos_neonatal`."""

COMPONENTES_LIDOS: tuple[str, ...] = (COMPONENTE_NEONATAL_PRECOCE, COMPONENTE_POS_NEONATAL)
"""Componentes da Silver usados pela Gold (o neonatal tardio fica só na Silver: nenhuma hipótese o usa). São valores
do domínio `COMPONENTES_OBITO` (CHECK de `silver.faixa_idade_obito`); `check_inputs` confere que existem nos dados."""

SILVER_TABLES_LIDAS: tuple[str, ...] = (
    "municipio",
    "municipio_geometria",
    "forma_abastecimento_agua",
    "censo_domicilio_agua",
    "tipo_esgotamento",
    "censo_domicilio_esgoto",
    "faixa_idade_obito",
    "obito_infantil",
    "nascido_vivo",
    "natureza_juridica",
    "prestador_agua",
    "municipio_prestador_agua",
)
"""Tabelas da Silver lidas pela Gold (a `sinisa_atendimento_agua` não é usada: decisão 26)."""

_MAX_LISTED: int = 30


class GoldInputError(RuntimeError):
    """O esquema `silver` não existe ou está incompleto (a camada silver precisa rodar antes)."""


class GoldDataError(RuntimeError):
    """Os dados da Silver contrariam uma regra da Gold (ex.: natureza jurídica não mapeada a nenhum grupo)."""


class GoldLoadError(RuntimeError):
    """Uma inserção gravou um número de linhas diferente do esperado."""


def check_silver(con: duckdb.DuckDBPyConnection) -> None:
    """Confere que todas as tabelas da Silver lidas pela Gold existem.

    Args:
        con: Conexão com o banco.

    Raises:
        GoldInputError: Se faltar alguma tabela (a mensagem lista as que faltam).
    """
    existing = {row["table_name"] for row in fetch_dicts(
        con, "SELECT table_name FROM duckdb_tables() WHERE schema_name = 'silver'")}
    missing = [table for table in SILVER_TABLES_LIDAS if table not in existing]
    if missing:
        raise GoldInputError(
            f"Esquema silver incompleto (faltam: {', '.join('silver.' + t for t in missing)}); "
            "execute a camada silver antes da gold"
        )


def check_inputs(con: duckdb.DuckDBPyConnection, gold: GoldConfig) -> None:
    """Confere, antes da carga, as regras da Gold que não podem ser expressas como restrição do banco.

    - os componentes usados (`COMPONENTES_LIDOS`) existem em `silver.faixa_idade_obito`;
    - todo município da Silver tem domicílios (> 0) no Censo de água e no de esgoto (denominador dos percentuais);
    - todo município com um único prestador tem natureza jurídica mapeada a um grupo de `gold.grupos_prestador`.

    Args:
        con: Conexão com o esquema `silver` carregado.
        gold: Regras da Gold.

    Raises:
        GoldDataError: Com a lista de municípios (código e nome) e o valor que viola a regra.
    """
    present = {row["componente"] for row in fetch_dicts(con, "SELECT componente FROM silver.faixa_idade_obito")}
    absent = [c for c in COMPONENTES_LIDOS if c not in present]
    if absent:
        raise GoldDataError(f"Componente(s) de óbito ausente(s) em silver.faixa_idade_obito: {', '.join(absent)}")
    for fact in ("censo_domicilio_agua", "censo_domicilio_esgoto"):
        empty = fetch_dicts(con, f"""
            SELECT m.cod_municipio, m.nome_municipio, COALESCE(SUM(c.domicilios), 0) AS domicilios
            FROM silver.municipio AS m LEFT JOIN silver.{fact} AS c USING (cod_municipio)
            GROUP BY ALL HAVING COALESCE(SUM(c.domicilios), 0) = 0 ORDER BY 1
        """)
        if empty:
            names = "; ".join(f"{r['cod_municipio']} {r['nome_municipio']}" for r in empty[:_MAX_LISTED])
            raise GoldDataError(f"Município(s) sem domicílios em silver.{fact} (percentual indefinido): {names}")
    mapped = [natureza for grupo in gold.grupos_prestador for natureza in grupo.naturezas]
    unmapped = fetch_dicts(con, """
        SELECT v.cod_municipio, m.nome_municipio, MIN(n.descricao) AS natureza
        FROM silver.municipio_prestador_agua AS v
        JOIN silver.municipio AS m USING (cod_municipio)
        JOIN silver.prestador_agua AS p USING (id_prestador)
        JOIN silver.natureza_juridica AS n USING (id_natureza)
        GROUP BY v.cod_municipio, m.nome_municipio
        HAVING COUNT(DISTINCT v.id_prestador) = 1 AND NOT list_contains($mapped, MIN(n.descricao))
        ORDER BY 1
    """, {"mapped": mapped})
    if unmapped:
        items = "; ".join(f"{r['cod_municipio']} {r['nome_municipio']}: natureza '{r['natureza']}'"
                          for r in unmapped[:_MAX_LISTED])
        raise GoldDataError(
            f"Natureza jurídica de prestador único sem grupo em gold.grupos_prestador ({len(unmapped)} município(s)): "
            f"{items}"
        )


def apply_schema(con: duckdb.DuckDBPyConnection) -> None:
    """Executa o DDL do esquema `gold` (apaga e recria o esquema, com os comentários das colunas).

    Args:
        con: Conexão com transação aberta.
    """
    execute(con, SCHEMA_FILE.read_text(encoding="utf-8"))


def load_tables(con: duckdb.DuckDBPyConnection, gold: GoldConfig) -> dict[str, int]:
    """Insere as dimensões e o fato a partir da Silver.

    Args:
        con: Conexão com transação aberta, esquema `gold` recém-criado e esquema `silver` carregado.
        gold: Regras da Gold.

    Returns:
        Linhas inseridas por tabela, na ordem de `GOLD_TABLES`.

    Raises:
        GoldLoadError: Se uma inserção gravar um número de linhas diferente do esperado.
        duckdb.Error: Se uma restrição (PK, FK, CHECK, NOT NULL) for violada.
    """
    municipios = int(scalar(con, "SELECT COUNT(*) FROM silver.municipio"))
    counts = {
        "dim_municipio": _insert(con, "dim_municipio", municipios, """
            INSERT INTO gold.dim_municipio
            SELECT m.cod_municipio, m.nome_municipio, g.geometria_geojson
            FROM silver.municipio AS m JOIN silver.municipio_geometria AS g USING (cod_municipio)
            ORDER BY m.cod_municipio
        """),
        "dim_tipo_prestador_agua": _insert_groups(con, gold),
    }
    # Sem `finally` no unregister: se o INSERT violar uma restrição, a transação fica abortada e o `unregister`
    # levantaria outra exceção, escondendo a causa (mesma regra da carga da Silver).
    con.register("ref_natureza_grupo", _natureza_grupo(gold))
    counts[FATO] = _insert(con, FATO, municipios, _fato_sql(), {
        "multiplicador": gold.multiplicador_taxa,
        "n_quantis": gold.n_quantis,
        "precoce": COMPONENTE_NEONATAL_PRECOCE,
        "pos": COMPONENTE_POS_NEONATAL,
        "grupo_mais_de_um": gold.grupo_da_regra(REGRA_MAIS_DE_UM).id,
        "grupo_sem_informacao": gold.grupo_da_regra(REGRA_SEM_INFORMACAO).id,
    })
    con.unregister("ref_natureza_grupo")
    return counts


def _insert_groups(con: duckdb.DuckDBPyConnection, gold: GoldConfig) -> int:
    """Insere os grupos de prestador do config (ids fixos, na ordem do id)."""
    groups = pd.DataFrame(
        [(grupo.id, grupo.descricao) for grupo in gold.grupos_prestador], columns=["id", "descricao"]
    )
    con.register("src_grupos", groups)
    inserted = _insert(con, "dim_tipo_prestador_agua", len(groups), """
        INSERT INTO gold.dim_tipo_prestador_agua SELECT id, descricao FROM src_grupos ORDER BY id
    """)
    con.unregister("src_grupos")
    return inserted


def _natureza_grupo(gold: GoldConfig) -> pd.DataFrame:
    """Tabela auxiliar natureza jurídica → id do grupo (só grupos com regra `natureza`)."""
    return pd.DataFrame(
        [(natureza, grupo.id) for grupo in gold.grupos_prestador for natureza in grupo.naturezas],
        columns=["natureza", "id_tipo_prestador"],
    )


def _fato_sql() -> str:
    """`INSERT … SELECT` do fato (parâmetros nomeados: multiplicador, n_quantis, componentes e grupos sem natureza)."""
    return """
        INSERT INTO gold.fato_saneamento_mortalidade
        WITH agua AS (
            SELECT a.cod_municipio,
                   100.0 * CAST(COALESCE(SUM(a.domicilios) FILTER (WHERE NOT f.rede_geral_principal), 0) AS DOUBLE)
                       / CAST(SUM(a.domicilios) AS DOUBLE) AS pct
            FROM silver.censo_domicilio_agua AS a JOIN silver.forma_abastecimento_agua AS f USING (cod_forma)
            GROUP BY a.cod_municipio
        ), esgoto AS (
            SELECT e.cod_municipio,
                   100.0 * CAST(COALESCE(SUM(e.domicilios) FILTER (WHERE t.precario), 0) AS DOUBLE)
                       / CAST(SUM(e.domicilios) AS DOUBLE) AS pct
            FROM silver.censo_domicilio_esgoto AS e JOIN silver.tipo_esgotamento AS t USING (cod_tipo)
            GROUP BY e.cod_municipio
        ), nascidos AS (
            SELECT cod_municipio, SUM(nascidos_vivos) AS nv FROM silver.nascido_vivo GROUP BY cod_municipio
        ), obitos AS (
            SELECT o.cod_municipio,
                   SUM(o.obitos) FILTER (WHERE f.componente = $precoce) AS precoce,
                   SUM(o.obitos) FILTER (WHERE f.componente = $pos) AS pos
            FROM silver.obito_infantil AS o JOIN silver.faixa_idade_obito AS f USING (cod_faixa)
            GROUP BY o.cod_municipio
        ), prestadores AS (
            SELECT v.cod_municipio, COUNT(DISTINCT v.id_prestador) AS n, MIN(n.descricao) AS natureza
            FROM silver.municipio_prestador_agua AS v
            JOIN silver.prestador_agua AS p USING (id_prestador)
            JOIN silver.natureza_juridica AS n USING (id_natureza)
            GROUP BY v.cod_municipio
        ), base AS (
            SELECT m.cod_municipio,
                   CASE WHEN p.n IS NULL THEN $grupo_sem_informacao
                        WHEN p.n > 1 THEN $grupo_mais_de_um
                        ELSE r.id_tipo_prestador END AS id_tipo_prestador,
                   agua.pct AS pct_agua,
                   esgoto.pct AS pct_esgoto,
                   COALESCE(nascidos.nv, 0) AS nv,
                   COALESCE(obitos.precoce, 0) AS precoce,
                   COALESCE(obitos.pos, 0) AS pos
            FROM silver.municipio AS m
            LEFT JOIN agua USING (cod_municipio)
            LEFT JOIN esgoto USING (cod_municipio)
            LEFT JOIN nascidos USING (cod_municipio)
            LEFT JOIN obitos USING (cod_municipio)
            LEFT JOIN prestadores AS p USING (cod_municipio)
            LEFT JOIN ref_natureza_grupo AS r ON r.natureza = p.natureza AND p.n = 1
        )
        SELECT cod_municipio,
               id_tipo_prestador,
               CAST(ROUND(pct_agua, 2) AS DECIMAL(5,2)),
               CAST(ROUND(pct_esgoto, 2) AS DECIMAL(5,2)),
               NTILE($n_quantis) OVER (ORDER BY pct_agua, cod_municipio),
               NTILE($n_quantis) OVER (ORDER BY pct_esgoto, cod_municipio),
               nv,
               precoce,
               pos,
               CASE WHEN nv > 0 THEN CAST(ROUND(CAST(precoce AS DOUBLE) * $multiplicador / nv, 2) AS DECIMAL(7,2)) END,
               CASE WHEN nv > 0 THEN CAST(ROUND(CAST(pos AS DOUBLE) * $multiplicador / nv, 2) AS DECIMAL(7,2)) END
        FROM base
        ORDER BY cod_municipio
    """


def _insert(
    con: duckdb.DuckDBPyConnection, table: str, expected: int, sql: str, params: dict[str, object] | None = None
) -> int:
    """Executa o `INSERT` em `gold.<table>` e confere o número de linhas gravadas."""
    execute(con, sql, params)
    inserted = int(scalar(con, f"SELECT COUNT(*) FROM gold.{table}"))
    if inserted != expected:
        raise GoldLoadError(f"gold.{table}: {inserted} linhas gravadas, {expected} esperadas")
    logger.info("gold.%s: %d linhas", table, inserted)
    return inserted
