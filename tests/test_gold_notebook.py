"""Notebook `notebooks/03_gold.ipynb` e mapa coluna → hipótese de `lauda/08_resultados_gold.md` (inspeção estática).

Cenários da spec `openspec/changes/agregacao-gold/specs/camada-gold/spec.md`: "Somente Gold", "Colunas rastreáveis" e
a parte estática de "Execução sem erro" (o notebook versionado foi salvo com as saídas, sem erro). A execução de uma
cópia do notebook sobre a Gold da Bronze real está em `test_gold_real.py` (integration).
"""

from __future__ import annotations

import re
from functools import cache

import nbformat
import pytest

from src.config import load_config
from src.gold.load import apply_schema
from src.utils.db import fetch_all
from tests.conftest import PROJECT_ROOT
from tests.db_support import abrir, catalogo

NOTEBOOK = PROJECT_ROOT / "notebooks" / "03_gold.ipynb"
LAUDA_08 = PROJECT_ROOT / "lauda" / "08_resultados_gold.md"


@cache
def _nb() -> nbformat.NotebookNode:
    return nbformat.read(NOTEBOOK, as_version=4)


def _code() -> str:
    return "\n".join(c.source for c in _nb().cells if c.cell_type == "code")


def _markdown() -> str:
    return "\n".join(c.source for c in _nb().cells if c.cell_type == "markdown")


def _catalogo() -> set[tuple[str, str]]:
    con = abrir()
    try:
        apply_schema(con)
        return {(r[0], r[1]) for r in fetch_all(con, catalogo("SELECT table_name, column_name FROM {colunas} "
                                                     "WHERE schema_name = 'gold'"))}
    finally:
        con.close()


# --- Cenário "Somente Gold" -------------------------------------------------------------------------------------


def test_agregacao_gold__somente_gold__so_consulta_tabelas_gold() -> None:
    code = _code()
    referencias = re.findall(r"\b(?:FROM|JOIN)\s+([\w.]+)", code)  # SQL em maiúsculas (o `from` do Python não)
    ctes = set(re.findall(r"\b(\w+)\s+AS\s+\(", code))  # nomes de CTE (WITH t AS (…)) não são tabelas
    tabelas = [r for r in referencias if not r.startswith("pg_") and r != "unnest" and r not in ctes]  # catálogo

    assert tabelas, "o notebook deveria consultar o esquema gold"
    assert all(t.startswith("gold.") for t in tabelas), tabelas
    assert set(t for t in tabelas) >= {"gold.fato_saneamento_mortalidade", "gold.dim_municipio",
                                       "gold.dim_tipo_prestador_agua"}
    assert "silver" not in code.lower()
    # f-string com tabela dinâmica só pode montar nomes do esquema gold
    assert all(f.startswith("gold.") for f in re.findall(r"FROM\s+(\S*\{)", code))


def test_agregacao_gold__somente_gold__sem_rede_e_somente_leitura() -> None:
    code = _code()

    for proibido in (r"\bimport\s+requests\b", r"\bfrom\s+requests\b", r"\burllib\b", r"\bhttp\.client\b",
                     r"\bsocket\b", r"https?://", r"\bsrc\.bronze\b", r"\bcollect\b", r"read_csv\(['\"]http",
                     r"\bhttpx\b", r"\baiohttp\b"):
        assert not re.search(proibido, code), proibido
    # palavras-chave SQL em maiúsculas (o notebook escreve SQL assim; `DataFrame.insert` do pandas não conta)
    for proibido in (r"CREATE\s+(OR\s+REPLACE\s+)?(TABLE|VIEW|SCHEMA|INDEX)", r"\bINSERT\s+INTO\b", r"\bUPDATE\s+\w",
                     r"\bDELETE\s+FROM\b", r"\bDROP\b", r"ALTER\s+TABLE", r"\bCOPY\b", r"\bATTACH\b",
                     r"\bsrc\.gold\.run\b", r"\bsrc\.silver\b", r"\bsrc\.pipeline\b"):
        assert not re.search(proibido, code), proibido
    conexoes = re.findall(r"\bconnect\(.*", code)
    assert conexoes and all("read_only=True" in c for c in conexoes), conexoes


def test_notebook_nao_executa_teste_estatistico_nem_modelo() -> None:
    code = _code()

    for proibido in (r"\bscipy\b", r"\bstatsmodels\b", r"\bsklearn\b", r"\bpingouin\b", r"spearmanr", r"pearsonr",
                     r"kruskal", r"ttest", r"mannwhitney", r"\.corr\(", r"\bglm\b", r"\bols\(", r"poisson",
                     r"chi2", r"p_?valor", r"pvalue"):
        assert not re.search(proibido, code, flags=re.IGNORECASE), proibido


def test_notebook_apresenta_o_que_a_spec_exige() -> None:
    markdown, code = _markdown(), _code()

    assert "col_description" in code                        # dicionário de dados lido do banco
    assert "pg_constraint" in code and "pg_index" in code   # tabelas, PK, FK e índices
    assert re.search(r"Mapa hipótese → tabela/colunas", markdown)
    for figura, hipotese in (("Figura 1", "H1"), ("Figura 2", "H1"), ("Figura 3", "H2"), ("Figura 4", "H2"),
                             ("Figura 5", "H3")):
        assert re.search(rf"\*\*{figura} \({hipotese}\)", markdown), figura
        assert figura in code, figura
    assert "Análise seguinte (H1 e H2)" in markdown and "Análise seguinte (H3)" in markdown
    assert "não executada aqui" in markdown
    assert "tx_mort_neonatal_precoce" in code                # contraste neonatal precoce em H1/H2
    assert re.search(r"\(n = \{n\}\)", code)                 # n de cada grupo anotado na Figura 5 (H3)
    assert "Limitações" in markdown and "sub-registro" in markdown.lower()


def test_agregacao_gold__execucao_sem_erro__notebook_versionado_salvo_com_saidas() -> None:
    nb = _nb()
    nbformat.validate(nb)
    celulas = [c for c in nb.cells if c.cell_type == "code"]
    saidas = [o for c in celulas for o in c.get("outputs", [])]

    assert [c.execution_count for c in celulas] == list(range(1, len(celulas) + 1))
    assert not any(o.get("output_type") == "error" for o in saidas)
    assert not any(o.get("name") == "stderr" for o in saidas)
    assert sum("image/png" in o.get("data", {}) for o in saidas) >= 5      # Figuras 1–5
    assert sum("text/html" in o.get("data", {}) for o in saidas) >= 5      # tabelas


def test_notebook_da_gold_esta_nos_notebooks_de_camada_depois_da_silver() -> None:
    camadas = load_config(PROJECT_ROOT / "config.yaml").notebooks.camadas

    assert camadas[-1] == NOTEBOOK
    assert camadas.index(NOTEBOOK) > camadas.index(PROJECT_ROOT / "notebooks" / "02_silver.ipynb")


# --- Cenário "Colunas rastreáveis" -------------------------------------------------------------------------------


def _mapa_lauda() -> list[dict[str, str]]:
    texto = LAUDA_08.read_text(encoding="utf-8")
    secao = texto.split("### Mapa coluna → hipótese → figura/tabela do notebook", 1)[1].split("\n## ", 1)[0]
    linhas = []
    for linha in secao.splitlines():
        m = re.match(r"^\| `(\w+)` \| `(\w+)` \| ([^|]+) \| ([^|]+) \| ([^|]+) \|$", linha)
        if m:
            linhas.append({"tabela": m[1], "coluna": m[2], "hipotese": m[3].strip(), "onde": m[4].strip(),
                           "papel": m[5].strip()})
    return linhas


def _numeros(texto: str) -> list[int]:
    numeros: list[int] = []
    for a, b in re.findall(r"(\d+)(?:–(\d+))?", texto):
        numeros += list(range(int(a), int(b) + 1)) if b else [int(a)]
    return numeros


def _citados(onde: str) -> set[str]:
    """'Figuras 2, 4 e 5, Tabelas 2 e 3 (…)' → {'Figura 2', 'Figura 4', 'Figura 5', 'Tabela 2', 'Tabela 3'}."""
    citados = set()
    for tipo, nums in re.findall(r"(Figura|Tabela)s? ([\d–]+(?:(?:, | e )[\d–]+)*)", onde):
        citados |= {f"{tipo} {n}" for n in _numeros(nums)}
    return citados


def _contexto(rotulo: str) -> str:
    """Texto que produz a figura/tabela: a célula de código que a nomeia, o markdown que a descreve e, por fecho
    transitivo, as células que definem os nomes usados (exceto a carga do fato, que lista todas as colunas)."""
    cells = _nb().cells
    alvo = [c for c in cells if c.cell_type == "code" and re.search(rf"{rotulo}\b", c.source)]
    texto_md = [c.source for c in cells if c.cell_type == "markdown" and re.search(rf"\*\*{rotulo}\b", c.source)]
    assert alvo, f"{rotulo} não existe no notebook"
    defs: dict[str, str] = {}
    for c in cells:
        if c.cell_type != "code" or "FROM gold.fato_saneamento_mortalidade AS f" in c.source:
            continue
        for nome in re.findall(r"^(?:def\s+)?(\w+)\s*(?:=|\()", c.source, flags=re.MULTILINE):
            defs.setdefault(nome, c.source)
    vistos, pilha = set(), [c.source for c in alvo]
    while pilha:
        fonte = pilha.pop()
        if fonte in vistos:
            continue
        vistos.add(fonte)
        pilha += [defs[n] for n in set(re.findall(r"\b\w+\b", fonte)) if n in defs]
    assert texto_md, f"{rotulo} sem descrição em markdown"
    return "\n".join(vistos)  # só código: a figura/tabela precisa *usar* a coluna, não só citá-la


def test_agregacao_gold__colunas_rastreaveis__toda_coluna_no_mapa() -> None:
    mapa = _mapa_lauda()
    pares = [(r["tabela"], r["coluna"]) for r in mapa]

    assert len(pares) == len(set(pares)), "coluna repetida no mapa"
    assert set(pares) == _catalogo()
    for r in mapa:
        assert re.fullmatch(r"H[123](, H[123])*( \(contraste\))?", r["hipotese"]), r
        assert _citados(r["onde"]), r


@pytest.mark.parametrize("linha", _mapa_lauda(), ids=lambda r: f"{r['tabela']}.{r['coluna']}")
def test_agregacao_gold__colunas_rastreaveis__figura_citada_existe_e_usa_a_coluna(linha: dict[str, str]) -> None:
    coluna = linha["coluna"]
    if "chave de junção" in linha["papel"]:  # usada para juntar o fato às dimensões na carga do notebook
        carga = next(c.source for c in _nb().cells if c.cell_type == "code"
                     and "FROM gold.fato_saneamento_mortalidade AS f" in c.source)
        assert f"USING ({coluna})" in carga
        if linha["papel"] == "chave de junção":
            return
    for rotulo in sorted(_citados(linha["onde"])):
        contexto = _contexto(rotulo)
        assert coluna in contexto, f"{rotulo} não usa {linha['tabela']}.{coluna}"


def test_tabelas_da_lauda_08_sao_as_do_catalogo() -> None:
    texto = LAUDA_08.read_text(encoding="utf-8")
    secao = texto.split("## Tabelas da Gold × hipóteses", 1)[1].split("###", 1)[0]
    tabelas = re.findall(r"^\| `(\w+)` \| [^|]+ \| (\d+) \|", secao, flags=re.MULTILINE)

    assert {t for t, _ in tabelas} == {t for t, _ in _catalogo()}
    assert dict(tabelas) == {"fato_saneamento_mortalidade": "144", "dim_municipio": "144",
                             "dim_tipo_prestador_agua": "5"}
