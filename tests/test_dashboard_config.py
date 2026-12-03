"""Seção `dashboard` do `config.yaml` (changes `dashboard-streamlit` e `dashboard-apresentacao`), offline.

Cobre a leitura da seção (caminhos resolvidos contra a raiz, métricas restritas às colunas do fato, hipóteses H1–H3,
topologia local), a chave `escala_inicio` (ressalva R4 do reviewer da `dashboard-streamlit`: fração em [0, 1)) e, da
spec `openspec/changes/dashboard-apresentacao/specs/dashboard/spec.md`:

- "Configuração inválida das seções" (`test_dashboard__configuracao_invalida_das_secoes__*`): seção ausente, repetida,
  fora de ordem ou com apresentador vazio → `ConfigError` nomeando a chave;
- "Pipeline independente dos textos do dashboard" (`test_dashboard__pipeline_independente_dos_textos_do_dashboard__*`):
  `load_config` só resolve o caminho de `dashboard.conteudo` (não abre o arquivo), e `pipeline` + `--gravar-referencia`
  + `--reproduzir` funcionam com o arquivo ausente ou inválido, sem abri-lo;
- a validação de `dashboard.cores` e da escala em lista (design D8; base dos cenários "Escala rosa do mapa" e "Mesma cor
  nas barras", cujas verificações de matiz estão em `test_dashboard_app.py`).
"""

from __future__ import annotations

import builtins
import hashlib
import io
import re
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

import pytest

from src import pipeline
from src.config import METRICAS_DASHBOARD, SECOES_DASHBOARD, ConfigError, load_config
from src.gold import fingerprint as fp
from tests.conftest import PROJECT_ROOT

Writer = Callable[[dict[str, Any]], Path]

SECOES_DO_PROJETO: list[tuple[str, str, str | None]] = [
    ("intro", "Introdução", "Rafael da Cruz Diniz"),
    ("dados", "Dados e ligações", "Rafael da Cruz Diniz"),
    ("H1", "H1 — Água", "Ramon Silva de Souza"),
    ("H2", "H2 — Esgoto", "Thiago Gomes Beltrão Pamplona"),
    ("H3", "H3 — Prestador de água", "Davi Pimentel Costa"),
    ("municipios", "Municípios", None),
]
"""Seções esperadas no `config.yaml` do projeto (spec: "Ordem e rótulos das seções" e "Apresentador no cabeçalho")."""

ESCALA_ROSA: tuple[str, ...] = ("#F7D6E6", "#EFADCE", "#E685B5", "#DE5C9D", "#D63384")
"""Escala da taxa pós-neonatal fixada no design D8 (pink-100 → pink-500 do Bootstrap)."""


def test_secao_dashboard_do_repositorio() -> None:
    config = load_config(PROJECT_ROOT / "config.yaml")
    painel = config.dashboard

    assert painel.resultados_gold == PROJECT_ROOT / "lauda" / "08_resultados_gold.md" and painel.resultados_gold.is_file()
    assert [m.coluna for m in painel.metricas] == ["tx_mort_pos_neonatal", "tx_mort_neonatal_precoce",
                                                   "pct_dom_sem_rede_agua", "pct_dom_esgoto_precario"]
    assert set(painel.hipoteses) == {"H1", "H2", "H3"} and all(painel.hipoteses.values())
    assert painel.topojson_url == "app/static/" and not painel.topojson_url.startswith(("http", "//"))
    assert 0 <= painel.escala_inicio < 1 and painel.escala_inicio == 0.3
    assert "sub-registro" in painel.aviso and painel.limitacoes
    assert 0 <= painel.nv_minimo_padrao <= painel.nv_minimo_maximo and painel.nv_minimo_passo > 0
    assert painel.metrica("pct_dom_sem_rede_agua").rotulo


def test_secoes_cores_e_conteudo_do_repositorio() -> None:
    """Tasks 1.1/1.2: seções na ordem, com rótulos e apresentadores; cores do D8; escala rosa como tupla; conteúdo."""
    painel = load_config(PROJECT_ROOT / "config.yaml").dashboard

    assert [(s.id, s.rotulo, s.apresentador) for s in painel.secoes] == SECOES_DO_PROJETO
    assert tuple(s.id for s in painel.secoes) == SECOES_DASHBOARD
    assert painel.secao("H2").apresentador == "Thiago Gomes Beltrão Pamplona"
    with pytest.raises(KeyError):
        painel.secao("H4")
    assert painel.conteudo == PROJECT_ROOT / "src" / "dashboard" / "conteudo.yaml" and painel.conteudo.is_file()
    cores = painel.cores
    assert (cores.desfecho, cores.contraste, cores.agua, cores.fora) == ("#D63384", "#6C757D", "#0D6EFD", "#D3D3D3")
    assert len(cores.grupos) == 5 and len(set(cores.grupos)) == 5
    assert painel.metrica("tx_mort_pos_neonatal").escala == ESCALA_ROSA  # lista do YAML vira tupla (imutável)
    assert painel.metrica("pct_dom_sem_rede_agua").escala == "Blues"  # escala nomeada continua texto


def test_resultados_gold_relativo_a_raiz_do_config(base_config: dict[str, Any], write_config: Writer) -> None:
    config = load_config(write_config(base_config))
    assert config.dashboard.resultados_gold == (config.root / "lauda" / "08_resultados_gold.md").resolve()


@pytest.mark.parametrize("valor", [0, 0.0, 0.3, 0.999])
def test_escala_inicio_aceita_fracao_em_0_1(base_config: dict[str, Any], write_config: Writer, valor: float) -> None:
    base_config["dashboard"]["escala_inicio"] = valor
    assert load_config(write_config(base_config)).dashboard.escala_inicio == float(valor)


@pytest.mark.parametrize("valor", [1, 1.0, -0.1, 2, True, False, "0.3", None, float("nan"), float("inf"), [0.3]])
def test_escala_inicio_fora_de_0_1_e_recusada(base_config: dict[str, Any], write_config: Writer, valor: Any) -> None:
    base_config["dashboard"]["escala_inicio"] = valor
    with pytest.raises(ConfigError, match=r"dashboard\.escala_inicio"):
        load_config(write_config(base_config))


@pytest.mark.parametrize("chave", ["escala_inicio", "topojson_url", "resultados_gold", "aviso", "metricas", "hipoteses",
                                   "secoes", "conteudo", "cores"])
def test_chave_obrigatoria_ausente(base_config: dict[str, Any], write_config: Writer, chave: str) -> None:
    del base_config["dashboard"][chave]
    with pytest.raises(ConfigError, match=chave):
        load_config(write_config(base_config))


def test_metrica_fora_do_fato_e_recusada(base_config: dict[str, Any], write_config: Writer) -> None:
    base_config["dashboard"]["metricas"]["geometria_geojson"] = {"rotulo": "x", "unidade": "x", "escala": "Blues"}
    with pytest.raises(ConfigError, match="geometria_geojson"):
        load_config(write_config(base_config))
    assert "geometria_geojson" not in METRICAS_DASHBOARD


def test_hipotese_a_mais_e_recusada(base_config: dict[str, Any], write_config: Writer) -> None:
    base_config["dashboard"]["hipoteses"]["H4"] = "nova"
    with pytest.raises(ConfigError, match="H4"):
        load_config(write_config(base_config))


# --- Configuração inválida das seções ---------------------------------------------------------------------------


@pytest.mark.parametrize("secao", list(SECOES_DASHBOARD))
def test_dashboard__configuracao_invalida_das_secoes__secao_ausente(base_config: dict[str, Any], write_config: Writer,
                                                                    secao: str) -> None:
    base_config["dashboard"]["secoes"] = [s for s in base_config["dashboard"]["secoes"] if s["id"] != secao]
    with pytest.raises(ConfigError, match=r"dashboard\.secoes") as info:
        load_config(write_config(base_config))
    assert repr(secao) in str(info.value)  # a mensagem diz qual falta


@pytest.mark.parametrize("modo", ["sete_com_repetida", "seis_com_repetida_no_lugar_de_outra"])
def test_dashboard__configuracao_invalida_das_secoes__secao_repetida(base_config: dict[str, Any], write_config: Writer,
                                                                     modo: str) -> None:
    secoes = base_config["dashboard"]["secoes"]
    h1 = next(s for s in secoes if s["id"] == "H1")
    if modo == "sete_com_repetida":
        secoes.insert(3, dict(h1))
    else:
        secoes[3] = dict(h1)  # H2 some, H1 aparece duas vezes
    with pytest.raises(ConfigError, match=r"dashboard\.secoes") as info:
        load_config(write_config(base_config))
    assert "H1" in str(info.value)


@pytest.mark.parametrize("troca", [(2, 3), (0, 1), (0, 5), (4, 5)], ids=["H1_H2", "intro_dados", "intro_municipios",
                                                                         "H3_municipios"])
def test_dashboard__configuracao_invalida_das_secoes__fora_de_ordem(base_config: dict[str, Any], write_config: Writer,
                                                                    troca: tuple[int, int]) -> None:
    secoes = base_config["dashboard"]["secoes"]
    i, j = troca
    secoes[i], secoes[j] = secoes[j], secoes[i]
    with pytest.raises(ConfigError, match=r"dashboard\.secoes.*fora de ordem"):
        load_config(write_config(base_config))


@pytest.mark.parametrize("valor", ["", "   ", "\n", None, 0, [], {"nome": "x"}],
                         ids=["vazio", "espacos", "quebra", "nulo", "numero", "lista", "objeto"])
@pytest.mark.parametrize("indice", [0, 2, 5])
def test_dashboard__configuracao_invalida_das_secoes__apresentador_vazio(base_config: dict[str, Any],
                                                                         write_config: Writer, valor: Any,
                                                                         indice: int) -> None:
    base_config["dashboard"]["secoes"][indice]["apresentador"] = valor
    with pytest.raises(ConfigError, match=re.escape(f"dashboard.secoes[{indice}].apresentador")):
        load_config(write_config(base_config))


@pytest.mark.parametrize(
    "alteracao, chave",
    [(lambda s: s[2].update(id="H4"), "dashboard.secoes"),
     (lambda s: s[1].update(rotulo=""), "dashboard.secoes[1].rotulo"),
     (lambda s: s[1].pop("rotulo"), "dashboard.secoes[1]"),
     (lambda s: s[4].pop("id"), "dashboard.secoes[4]"),
     (lambda s: s.append({"id": "extra", "rotulo": "Extra"}), "dashboard.secoes"),
     (lambda s: s.clear(), "dashboard.secoes")],
    ids=["id_desconhecido", "rotulo_vazio", "sem_rotulo", "sem_id", "secao_a_mais", "lista_vazia"],
)
def test_secoes_com_id_ou_rotulo_invalidos(base_config: dict[str, Any], write_config: Writer,
                                           alteracao: Callable[[list[dict[str, Any]]], Any], chave: str) -> None:
    alteracao(base_config["dashboard"]["secoes"])
    with pytest.raises(ConfigError, match=re.escape(chave)):
        load_config(write_config(base_config))


@pytest.mark.parametrize("valor", ["intro, dados", {"intro": "Introdução"}, ["intro", "dados"], None])
def test_secoes_que_nao_sao_lista_de_mapeamentos(base_config: dict[str, Any], write_config: Writer,
                                                 valor: Any) -> None:
    base_config["dashboard"]["secoes"] = valor
    with pytest.raises(ConfigError, match=r"dashboard\.secoes"):
        load_config(write_config(base_config))


def test_apresentador_opcional_e_aparado(base_config: dict[str, Any], write_config: Writer) -> None:
    base_config["dashboard"]["secoes"][1]["apresentador"] = "  Fulana de Tal  "
    del base_config["dashboard"]["secoes"][2]["apresentador"]
    secoes = load_config(write_config(base_config)).dashboard.secoes
    assert secoes[1].apresentador == "Fulana de Tal" and secoes[2].apresentador is None
    assert secoes[5].apresentador is None  # Municípios: sem apresentador no config do projeto


# --- Cores e escala em lista (design D8) ------------------------------------------------------------------------


@pytest.mark.parametrize("nome", ["desfecho", "contraste", "agua", "fora"])
@pytest.mark.parametrize("valor", ["#D6338", "D63384", "#GGGGGG", "pink", "#D633840", 123, None, ""])
def test_cor_invalida_e_recusada_nomeando_a_chave(base_config: dict[str, Any], write_config: Writer, nome: str,
                                                  valor: Any) -> None:
    base_config["dashboard"]["cores"][nome] = valor
    with pytest.raises(ConfigError, match=re.escape(f"dashboard.cores.{nome}")):
        load_config(write_config(base_config))


@pytest.mark.parametrize("grupos", [["#6610F2"] * 4, ["#6610F2"] * 6, "#6610F2", []])
def test_cores_dos_grupos_uma_por_grupo_de_prestador(base_config: dict[str, Any], write_config: Writer,
                                                     grupos: Any) -> None:
    base_config["dashboard"]["cores"]["grupos"] = grupos
    with pytest.raises(ConfigError, match=r"dashboard\.cores\.grupos"):
        load_config(write_config(base_config))


def test_cor_de_grupo_invalida_nomeia_o_indice(base_config: dict[str, Any], write_config: Writer) -> None:
    base_config["dashboard"]["cores"]["grupos"][2] = "laranja"
    with pytest.raises(ConfigError, match=re.escape("dashboard.cores.grupos[2]")):
        load_config(write_config(base_config))


@pytest.mark.parametrize(
    "escala, chave",
    [(["#F7D6E6"], "escala"), ([], "escala"), (["#F7D6E6", "rosa"], "escala[1]"), (["#F7D6E6", None], "escala[1]"),
     (["F7D6E6", "#D63384"], "escala[0]"), ("", "escala"), (None, "escala"), (12, "escala")],
    ids=["uma_cor", "vazia", "nome_na_lista", "nulo_na_lista", "sem_cerquilha", "texto_vazio", "nulo", "numero"],
)
def test_escala_em_lista_invalida(base_config: dict[str, Any], write_config: Writer, escala: Any, chave: str) -> None:
    base_config["dashboard"]["metricas"]["tx_mort_pos_neonatal"]["escala"] = escala
    with pytest.raises(ConfigError, match=re.escape(f"dashboard.metricas.tx_mort_pos_neonatal.{chave}")):
        load_config(write_config(base_config))


def test_escala_em_lista_com_duas_cores_e_aceita(base_config: dict[str, Any], write_config: Writer) -> None:
    base_config["dashboard"]["metricas"]["pct_dom_sem_rede_agua"]["escala"] = ["#ffffff", "#0D6EFD"]
    painel = load_config(write_config(base_config)).dashboard
    assert painel.metrica("pct_dom_sem_rede_agua").escala == ("#ffffff", "#0D6EFD")


# --- Pipeline independente dos textos do dashboard ---------------------------------------------------------------


@pytest.fixture
def aberturas(monkeypatch: pytest.MonkeyPatch) -> Iterator[list[str]]:
    """Registra todo arquivo aberto no processo (`open`/`io.open`, usados também por `Path.read_text`)."""
    abertos: list[str] = []
    real = io.open

    def espia(arquivo: Any, *args: Any, **kwargs: Any) -> Any:
        abertos.append(str(arquivo))
        return real(arquivo, *args, **kwargs)

    monkeypatch.setattr(io, "open", espia)
    monkeypatch.setattr(builtins, "open", espia)
    yield abertos


@pytest.mark.parametrize("caso", ["inexistente", "yaml_invalido", "diretorio"])
def test_dashboard__pipeline_independente_dos_textos_do_dashboard__load_config(
    base_config: dict[str, Any], write_config: Writer, tmp_path: Path, aberturas: list[str], caso: str,
) -> None:
    alvo = {"inexistente": tmp_path / "nao" / "existe.yaml", "yaml_invalido": tmp_path / "conteudo.yaml",
            "diretorio": tmp_path / "pasta"}[caso]
    if caso == "yaml_invalido":
        alvo.write_text("introducao: [sem fechar\n  : : :\n", encoding="utf-8")
    elif caso == "diretorio":
        alvo.mkdir()
    base_config["dashboard"]["conteudo"] = str(alvo)
    caminho = write_config(base_config)
    aberturas.clear()  # só o que load_config abre

    config = load_config(caminho)

    assert config.dashboard.conteudo == alvo
    assert str(alvo) not in aberturas  # só o caminho é resolvido: o arquivo não é aberto
    assert aberturas == [str(caminho)]  # o espião funciona: só o config.yaml foi aberto


def test_conteudo_relativo_resolvido_contra_a_raiz_do_config(base_config: dict[str, Any], write_config: Writer) -> None:
    base_config["dashboard"]["conteudo"] = "textos/../textos/meu.yaml"
    config = load_config(write_config(base_config))
    assert config.dashboard.conteudo == (config.root / "textos" / "meu.yaml").resolve()
    assert not config.dashboard.conteudo.exists()


@pytest.mark.parametrize("valor", ["", "   ", None, 3, ["a.yaml"]])
def test_conteudo_precisa_ser_texto(base_config: dict[str, Any], write_config: Writer, valor: Any) -> None:
    base_config["dashboard"]["conteudo"] = valor
    with pytest.raises(ConfigError, match=r"dashboard\.conteudo"):
        load_config(write_config(base_config))


def _sha_mtime(path: Path) -> tuple[str, int]:
    return hashlib.sha256(path.read_bytes()).hexdigest(), path.stat().st_mtime_ns


@pytest.mark.parametrize("caso", ["inexistente", "yaml_invalido"])
def test_dashboard__pipeline_independente_dos_textos_do_dashboard__run_e_reproduce(
    base_config: dict[str, Any], write_config: Writer, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caso: str,
) -> None:
    """`make run` (Silver + Gold no mesmo processo, com espião de `open`), `--gravar-referencia` e `make reproduce`
    (Silver + Gold num subprocesso) funcionam com `dashboard.conteudo` ausente ou inválido, sem abri-lo."""
    from tests.silver_support import mini_silver_config, populate_silver_bronze

    data = mini_silver_config(base_config)
    alvo = tmp_path / "textos" / "conteudo.yaml"
    if caso == "yaml_invalido":
        alvo.parent.mkdir()
        alvo.write_text("{ isto: nao fecha\n", encoding="utf-8")
        antes = _sha_mtime(alvo)
    data["dashboard"]["conteudo"] = str(alvo)
    path = write_config(data)
    populate_silver_bronze(load_config(path))
    abertos: list[str] = []
    real = io.open

    def espia(arquivo: Any, *args: Any, **kwargs: Any) -> Any:
        abertos.append(str(arquivo))
        return real(arquivo, *args, **kwargs)

    monkeypatch.setattr(io, "open", espia)
    monkeypatch.setattr(builtins, "open", espia)

    assert pipeline.main(["--camadas", "silver", "gold", "--config", str(path)]) == 0
    assert fp.main(["--gravar-referencia", "--config", str(path)]) == 0
    assert fp.main(["--reproduzir", "--config", str(path)]) == 0

    assert abertos and str(path) in abertos  # o espião registrou as leituras do pipeline
    assert not [a for a in abertos if "conteudo" in a], abertos
    log = (load_config(path).log_file).read_text(encoding="utf-8")
    assert "Reprodução idêntica" in log
    if caso == "yaml_invalido":
        assert _sha_mtime(alvo) == antes
    else:
        assert not alvo.exists() and not alvo.parent.exists()


def test_pipeline_nao_referencia_o_conteudo_do_dashboard() -> None:
    """Fora de `src/dashboard/` (e da leitura do caminho em `src/config.py`), nenhum módulo usa `dashboard.conteudo`
    nem `carregar_conteudo`; nenhum módulo do pipeline importa `src.dashboard`."""
    for arquivo in sorted((PROJECT_ROOT / "src").rglob("*.py")):
        if "dashboard" in arquivo.relative_to(PROJECT_ROOT / "src").parts or arquivo.name == "config.py":
            continue
        texto = arquivo.read_text(encoding="utf-8")
        assert not re.search(r"\.conteudo\b|carregar_conteudo|conteudo\.yaml", texto), arquivo
        assert not re.search(r"^\s*(from|import)\s+src\.dashboard", texto, re.MULTILINE), arquivo
