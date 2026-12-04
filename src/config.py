"""Carregamento e validação do `config.yaml` do pipeline.

Todos os parâmetros do pipeline (caminhos, HTTP, paralelismo, benchmark, notebooks, fontes, regras de limpeza da
Silver e de agregação da Gold, impressão digital e referência de reprodução, textos do dashboard) vêm de um único arquivo
YAML. Este módulo o converte em dataclasses congeladas, resolve os caminhos relativos contra o diretório do
arquivo (raiz do projeto) e valida as chaves obrigatórias, levantando `ConfigError` com o nome da chave
ausente ou inválida.
"""

from __future__ import annotations

import logging
import math
import os
import re
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import yaml

logger = logging.getLogger(__name__)

_LOG_LEVELS: frozenset[str] = frozenset({"DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"})

REQUIRED_SOURCE_IDS: tuple[str, ...] = (
    "ibge_municipios",
    "ibge_malha_municipal",
    "censo2022_agua",
    "censo2022_esgoto",
    "rc_obitos",
    "rc_nascidos",
    "sinisa2023",
)
"""Ids de fonte que o `config.yaml` deve declarar em `sources` (as camadas dependem deles)."""

SOURCE_FORMATS: frozenset[str] = frozenset({"sidra_json", "json", "geojson", "zip"})
"""Formatos de arquivo bruto aceitos (cada um tem sua checagem estrutural na Bronze)."""

YEAR_PLACEHOLDER: str = "{ano}"
"""Marcador substituído pelo ano na URL e no nome do arquivo das fontes com `years`."""

_SOURCE_ID_RE = re.compile(r"^[a-z0-9_]+$")
_URL_SCHEMES: frozenset[str] = frozenset({"http", "https"})
_MIN_YEAR, _MAX_YEAR = 1000, 9999


class ConfigError(Exception):
    """Configuração ausente, malformada ou com chave obrigatória faltando/inválida."""


@dataclass(frozen=True)
class PathsConfig:
    """Caminhos absolutos usados pelo pipeline.

    Attributes:
        data: Diretório raiz dos dados gerados (fora do versionamento).
        bronze: Diretório dos arquivos brutos da camada Bronze.
        logs: Diretório dos arquivos de log.
        benchmarks: Diretório dos resultados de benchmark (por exemplo, o da coleta da Bronze).
        reports: Diretório dos relatórios gerados pelas camadas (por exemplo, o de qualidade da Silver).
    """

    data: Path
    bronze: Path
    logs: Path
    benchmarks: Path
    reports: Path


@dataclass(frozen=True)
class DatabaseConfig:
    """Conexão com o PostgreSQL que guarda os esquemas `silver` e `gold`.

    A senha nunca fica no `config.yaml`: a libpq a lê de `PGPASSWORD` ou do `~/.pgpass` (`%APPDATA%\\postgresql\\pgpass.conf`
    no Windows). As variáveis `PGHOST`, `PGPORT`, `PGDATABASE` e `PGUSER`, quando definidas e não vazias, têm
    precedência sobre os valores do arquivo (`DATABASE_ENV`).

    Attributes:
        host: Servidor (nome ou IP).
        port: Porta TCP.
        dbname: Banco do projeto (criado pela camada silver se ainda não existir).
        user: Usuário.
        connect_timeout: Segundos de espera pela conexão.
        maintenance_dbname: Banco usado só para criar o banco do projeto (`CREATE DATABASE`).
    """

    host: str
    port: int
    dbname: str
    user: str
    connect_timeout: int
    maintenance_dbname: str

    @property
    def label(self) -> str:
        """Identificação do banco sem senha (`postgresql://usuário@host:porta/banco`), para logs e relatórios."""
        return f"postgresql://{self.user}@{self.host}:{self.port}/{self.dbname}"


DATABASE_ENV: dict[str, str] = {"host": "PGHOST", "port": "PGPORT", "dbname": "PGDATABASE", "user": "PGUSER"}
"""Variáveis de ambiente (as mesmas da libpq) que substituem as chaves da seção `database`."""


@dataclass(frozen=True)
class LoggingConfig:
    """Parâmetros do logging.

    Attributes:
        level: Nível mínimo registrado (`DEBUG`, `INFO`, `WARNING`, `ERROR` ou `CRITICAL`).
        filename: Nome do arquivo de log, gravado dentro de `PathsConfig.logs`.
    """

    level: str
    filename: str


@dataclass(frozen=True)
class HttpConfig:
    """Parâmetros de acesso HTTP e de paralelismo dos downloads.

    Attributes:
        timeout: Tempo máximo por requisição, em segundos.
        max_workers: Número de threads do download paralelo.
        max_retries: Novas tentativas após a primeira falha transitória.
        backoff_base: Base, em segundos, da espera exponencial entre tentativas.
        backoff_max: Teto, em segundos, de qualquer espera entre tentativas (inclusive `Retry-After`).
        user_agent: Valor do cabeçalho `User-Agent` enviado às fontes.
    """

    timeout: float
    max_workers: int
    max_retries: int
    backoff_base: float
    backoff_max: float
    user_agent: str


@dataclass(frozen=True)
class BenchmarkConfig:
    """Parâmetros do benchmark de coleta da Bronze (`python -m src.bronze.benchmark`).

    Attributes:
        repetitions: Repetições de cada configuração de workers; o tempo reportado é a mediana.
    """

    repetitions: int


@dataclass(frozen=True)
class NotebooksConfig:
    """Notebooks de camada executados por `python -m src.utils.notebooks` (`make notebooks`).

    Attributes:
        camadas: Caminhos absolutos dos notebooks, na ordem de execução.
        timeout: Tempo máximo de execução de cada célula, em segundos.
    """

    camadas: tuple[Path, ...]
    timeout: int


@dataclass(frozen=True)
class SourceConfig:
    """Fonte de dados declarada em `sources`.

    Attributes:
        id: Identificador da fonte (chave em `sources`; também o nome do subdiretório na Bronze).
        agency: Órgão produtor.
        description: O que a fonte contém.
        url: URL de download; contém `{ano}` quando a fonte tem `years`.
        format: Formato do arquivo bruto (`sidra_json`, `json`, `geojson` ou `zip`).
        filename: Nome do arquivo na Bronze; contém `{ano}` quando a fonte tem `years`.
        license: Licença ou termos de uso.
        page: Página pública da fonte (documentação/metadados).
        years: Anos coletados (um arquivo por ano); vazio quando a fonte é um arquivo único.
        expected_member: Caminho completo do membro que o zip deve conter (só para `format: zip`).
    """

    id: str
    agency: str
    description: str
    url: str
    format: str
    filename: str
    license: str
    page: str
    years: tuple[int, ...] = ()
    expected_member: str | None = None


COMPONENTES_OBITO: tuple[str, ...] = ("neonatal_precoce", "neonatal_tardio", "pos_neonatal")
"""Componentes da mortalidade infantil aceitos em `silver.obitos.faixas` (os mesmos do CHECK do DDL)."""


@dataclass(frozen=True)
class SidraCampos:
    """Campos das linhas de dados do JSON do SIDRA usados pela Silver.

    Attributes:
        municipio: Campo do código do município (ex.: `D1C`).
        nome_municipio: Campo do nome do município (ex.: `D1N`; usado só para conferir nomes entre fontes).
        ano: Campo do código do ano (ex.: `D3C`).
        valor: Campo do valor (ex.: `V`).
    """

    municipio: str
    nome_municipio: str
    ano: str
    valor: str


@dataclass(frozen=True)
class CensoCategoria:
    """Categoria-folha do Censo gravada na Silver.

    Attributes:
        codigo: Código da categoria no SIDRA.
        descricao: Rótulo oficial (conferido com o rótulo do arquivo).
        marcada: Valor da marcação da tabela (`rede_geral_principal` na água, `precario` no esgoto).
    """

    codigo: int
    descricao: str
    marcada: bool


@dataclass(frozen=True)
class CensoTabelaConfig:
    """Regras de uma tabela do Censo 2022 no SIDRA (água ou esgoto).

    Attributes:
        fonte: Id da fonte em `sources`.
        tabela_sidra: Número da tabela no SIDRA (para mensagens).
        campo_categoria: Campo do código da categoria.
        campo_rotulo: Campo do rótulo da categoria.
        total: Código da categoria "Total" (só valida a soma das folhas; não é gravado).
        subtotais_descartados: Códigos de subtotais descartados.
        marcacao: Nome da marcação booleana de cada categoria (`rede_geral_principal` ou `precario`).
        categorias: Categorias-folha, na ordem do arquivo de configuração.
    """

    fonte: str
    tabela_sidra: int
    campo_categoria: str
    campo_rotulo: str
    total: int
    subtotais_descartados: tuple[int, ...]
    marcacao: str
    categorias: tuple[CensoCategoria, ...]


@dataclass(frozen=True)
class FaixaIdade:
    """Faixa de idade do óbito infantil gravada na Silver.

    Attributes:
        codigo: Código da faixa no SIDRA (classificação 260).
        descricao: Rótulo oficial (conferido com o rótulo do arquivo).
        componente: Componente da mortalidade infantil (um de `COMPONENTES_OBITO`).
        idade_min_dias: Idade mínima, em dias completos.
        idade_max_dias: Idade máxima, em dias completos.
    """

    codigo: int
    descricao: str
    componente: str
    idade_min_dias: int
    idade_max_dias: int


@dataclass(frozen=True)
class ObitosConfig:
    """Regras da tabela de óbitos infantis (SIDRA 2654).

    Attributes:
        fonte: Id da fonte em `sources` (anual).
        tabela_sidra: Número da tabela no SIDRA.
        campo_categoria: Campo do código da faixa de idade.
        campo_rotulo: Campo do rótulo da faixa de idade.
        total: Código da faixa "Menos de 1 ano" (só valida a soma dos componentes; não é gravado).
        faixas: Faixas gravadas (componentes neonatal precoce, neonatal tardio e pós-neonatal).
    """

    fonte: str
    tabela_sidra: int
    campo_categoria: str
    campo_rotulo: str
    total: int
    faixas: tuple[FaixaIdade, ...]


@dataclass(frozen=True)
class NascidosConfig:
    """Regras da tabela de nascidos vivos (SIDRA 2612).

    Attributes:
        fonte: Id da fonte em `sources` (anual).
        tabela_sidra: Número da tabela no SIDRA.
    """

    fonte: str
    tabela_sidra: int


@dataclass(frozen=True)
class SinisaColunas:
    """Nomes, no cabeçalho da planilha do SINISA, das colunas usadas pela Silver."""

    cod_municipio: str
    uf: str
    municipio: str
    natureza: str
    prestador: str
    sigla: str
    pct_dom_atendidos: str


@dataclass(frozen=True)
class SinisaConfig:
    """Regras de leitura do SINISA (membro de água por município do zip da Bronze).

    Attributes:
        fonte: Id da fonte em `sources` (formato `zip`; o membro é `expected_member`).
        ano_referencia: Ano de referência da publicação.
        aba: Nome da aba lida.
        linha_cabecalho: Linha (contada a partir de 1) com os nomes das colunas.
        colunas: Colunas usadas.
        separador_prestadores: Separador de vários prestadores na mesma célula.
        naturezas_locais: Naturezas jurídicas de prestador local (chave natural inclui o município atendido).
        prefixo_nao_calculado: Início do texto que o SINISA usa para indicador não calculado.
        status_calculado: Status gravado quando o indicador é numérico.
        limiar_nomes_parecidos: Similaridade (0–1) a partir da qual dois prestadores regionais entram no alerta.
        max_bytes_membro: Teto do tamanho descompactado do membro lido do zip (defesa contra zip bomb).
    """

    fonte: str
    ano_referencia: int
    aba: str
    linha_cabecalho: int
    colunas: SinisaColunas
    separador_prestadores: str
    naturezas_locais: tuple[str, ...]
    prefixo_nao_calculado: str
    status_calculado: str
    limiar_nomes_parecidos: float
    max_bytes_membro: int


TIPOS_GEOMETRIA_SUPORTADOS: tuple[str, ...] = ("Polygon", "MultiPolygon")
"""Tipos de geometria GeoJSON que o leitor da malha sabe validar (`silver.geometria.tipos_aceitos` ⊆ estes)."""


@dataclass(frozen=True)
class CaixaGeografica:
    """Caixa de longitude/latitude (graus decimais, WGS 84) em que toda coordenada da malha precisa cair.

    Attributes:
        lon_min: Longitude mínima.
        lon_max: Longitude máxima.
        lat_min: Latitude mínima.
        lat_max: Latitude máxima.
    """

    lon_min: float
    lon_max: float
    lat_min: float
    lat_max: float

    def contem(self, lon: float, lat: float) -> bool:
        """Indica se o ponto (lon, lat) está dentro da caixa (bordas incluídas)."""
        return self.lon_min <= lon <= self.lon_max and self.lat_min <= lat <= self.lat_max


@dataclass(frozen=True)
class GeometriaConfig:
    """Regras de leitura e validação da malha municipal (seção `silver.geometria`).

    Attributes:
        fonte: Id da fonte em `sources` (formato `geojson`, arquivo único).
        campo_codigo: Propriedade da feature com o código IBGE do município.
        tipos_aceitos: Tipos de geometria aceitos (subconjunto de `TIPOS_GEOMETRIA_SUPORTADOS`).
        bbox: Caixa em que toda coordenada precisa cair.
        max_bytes: Teto do tamanho do arquivo, conferido antes de decodificar o JSON.
    """

    fonte: str
    campo_codigo: str
    tipos_aceitos: tuple[str, ...]
    bbox: CaixaGeografica
    max_bytes: int


@dataclass(frozen=True)
class SilverConfig:
    """Regras de limpeza e validação da camada Silver (seção `silver` do `config.yaml`).

    Attributes:
        relatorio_qualidade: Nome do arquivo do relatório de qualidade, gravado em `paths.reports`.
        uf_codigo: Prefixo de 2 dígitos do código IBGE dos municípios da UF.
        uf_sigla: Sigla da UF (filtro da planilha do SINISA).
        municipios_esperados: Número de municípios esperado na API de Localidades.
        sidra_simbolos: Símbolos não numéricos aceitos no SIDRA e o valor em que viram.
        sidra_campos: Campos das linhas de dados do SIDRA.
        censo_agua: Regras da tabela de água do Censo.
        censo_esgoto: Regras da tabela de esgotamento do Censo.
        obitos: Regras da tabela de óbitos infantis.
        nascidos: Regras da tabela de nascidos vivos.
        sinisa: Regras da planilha do SINISA.
        geometria: Regras da malha municipal (GeoJSON).
    """

    relatorio_qualidade: str
    uf_codigo: str
    uf_sigla: str
    municipios_esperados: int
    sidra_simbolos: dict[str, int]
    sidra_campos: SidraCampos
    censo_agua: CensoTabelaConfig
    censo_esgoto: CensoTabelaConfig
    obitos: ObitosConfig
    nascidos: NascidosConfig
    sinisa: SinisaConfig
    geometria: GeometriaConfig


REGRA_NATUREZA: str = "natureza"
"""Regra de grupo de prestador: único prestador no município, com natureza jurídica na lista do grupo."""

REGRA_MAIS_DE_UM: str = "mais_de_um"
"""Regra de grupo de prestador: o município tem mais de um prestador de água."""

REGRA_SEM_INFORMACAO: str = "sem_informacao"
"""Regra de grupo de prestador: o município não tem prestador de água no SINISA."""

REGRAS_GRUPO_PRESTADOR: tuple[str, ...] = (REGRA_NATUREZA, REGRA_MAIS_DE_UM, REGRA_SEM_INFORMACAO)
"""Regras aceitas em `gold.grupos_prestador[].regra`."""

N_QUANTIS_DDL_GOLD: int = 4
"""Número de quantis aceito pelo DDL da Gold: `src/gold/schema.sql` restringe `quartil_sem_rede_agua` e
`quartil_esgoto_precario` a 1–4 (CHECK). `gold.n_quantis` precisa ser igual a ele."""

ID_GRUPO_MAX_DDL_GOLD: int = 5
"""Maior id de grupo de prestador aceito pelo DDL da Gold: `src/gold/schema.sql` restringe
`dim_tipo_prestador_agua.id_tipo_prestador` a 1–5 (CHECK). Os ids de `gold.grupos_prestador` ficam nesse intervalo."""


@dataclass(frozen=True)
class GrupoPrestador:
    """Grupo de prestador de água de H3 (linha de `gold.dim_tipo_prestador_agua`).

    Attributes:
        id: Id fixo do grupo (ordem de apresentação).
        descricao: Rótulo do grupo.
        regra: Uma de `REGRAS_GRUPO_PRESTADOR`.
        naturezas: Naturezas jurídicas do grupo (só na regra `natureza`; vazio nas demais).
        sigla_exigida: Sigla que todo prestador com natureza do grupo precisa ter (validação bloqueante), ou `None`.
    """

    id: int
    descricao: str
    regra: str
    naturezas: tuple[str, ...] = ()
    sigla_exigida: str | None = None


@dataclass(frozen=True)
class GoldConfig:
    """Regras de agregação e validação da camada Gold (seção `gold` do `config.yaml`).

    Attributes:
        relatorio_qualidade: Nome do arquivo do relatório da Gold, gravado em `paths.reports`.
        multiplicador_taxa: Multiplicador das taxas de mortalidade (por 1.000 nascidos vivos).
        n_quantis: Número de quantis das exposições (4 = quartis).
        grupos_prestador: Grupos de prestador de água, ordenados por `id`.
    """

    relatorio_qualidade: str
    multiplicador_taxa: int
    n_quantis: int
    grupos_prestador: tuple[GrupoPrestador, ...]

    def grupo_da_regra(self, regra: str) -> GrupoPrestador:
        """Devolve o grupo (único) de uma regra sem natureza (`mais_de_um` ou `sem_informacao`).

        Args:
            regra: `REGRA_MAIS_DE_UM` ou `REGRA_SEM_INFORMACAO`.

        Returns:
            O grupo correspondente.

        Raises:
            KeyError: Se nenhum grupo tiver a regra.
        """
        for grupo in self.grupos_prestador:
            if grupo.regra == regra:
                return grupo
        raise KeyError(regra)


@dataclass(frozen=True)
class ReproducaoConfig:
    """Impressão digital da Gold e referência de reprodução (seção `reproducao` do `config.yaml`).

    Attributes:
        impressao_digital: Nome do arquivo da impressão digital da Gold, gravado em `paths.reports` ao fim da camada.
        referencia: Caminho absoluto da referência versionada (`lauda/reproducao.json`), usada por `make reproduce`.
    """

    impressao_digital: str
    referencia: Path


METRICAS_DASHBOARD: tuple[str, ...] = (
    "tx_mort_pos_neonatal",
    "tx_mort_neonatal_precoce",
    "pct_dom_sem_rede_agua",
    "pct_dom_esgoto_precario",
)
"""Colunas do fato da Gold aceitas como métrica do mapa/ranking do dashboard (`dashboard.metricas`)."""

HIPOTESES: tuple[str, ...] = ("H1", "H2", "H3")
"""Hipóteses do projeto (`lauda/01_objetivo_e_recorte.md`); `dashboard.hipoteses` tem um enunciado para cada uma."""

SECOES_DASHBOARD: tuple[str, ...] = ("intro", "dados", "H1", "H2", "H3", "municipios")
"""Ids das seções da apresentação no dashboard (`dashboard.secoes`), na ordem obrigatória."""

_COR_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")
"""Cor aceita nas chaves de cor do dashboard: `#RRGGBB`."""

_MIN_CORES_ESCALA: int = 2
"""Mínimo de cores de uma escala de métrica dada como lista."""


@dataclass(frozen=True)
class MetricaDashboard:
    """Métrica selecionável no mapa e no ranking do dashboard.

    Attributes:
        coluna: Coluna do fato da Gold (uma de `METRICAS_DASHBOARD`).
        rotulo: Rótulo exibido.
        unidade: Unidade exibida (ex.: "por 1.000 nascidos vivos").
        escala: Nome de uma escala de cores sequencial do Plotly (ex.: `Blues`) **ou** uma tupla de cores `#RRGGBB`
            (pelo menos 2), da mais clara para a mais escura (ex.: a escala rosa do desfecho).
    """

    coluna: str
    rotulo: str
    unidade: str
    escala: str | tuple[str, ...]


@dataclass(frozen=True)
class SecaoDashboard:
    """Seção da apresentação no dashboard (uma aba da navegação).

    Attributes:
        id: Um de `SECOES_DASHBOARD`.
        rotulo: Rótulo exibido na navegação e no cabeçalho da seção.
        apresentador: Integrante da equipe que apresenta a seção, ou `None` (seção sem apresentador).
    """

    id: str
    rotulo: str
    apresentador: str | None = None


@dataclass(frozen=True)
class CoresDashboard:
    """Cores fixas do dashboard (`dashboard.cores`), todas `#RRGGBB`.

    Attributes:
        desfecho: Cor da taxa pós-neonatal nas barras, na dispersão e no destaque da ficha.
        contraste: Cor da taxa neonatal precoce (contraste de H1 e H2).
        agua: Cor da exposição de água nas barras de H3 (mediana do % sem rede).
        fora: Preenchimento dos municípios fora do filtro nos mapas.
        grupos: Uma cor por grupo de prestador de água (na ordem de `gold.grupos_prestador`).
    """

    desfecho: str
    contraste: str
    agua: str
    fora: str
    grupos: tuple[str, ...]


@dataclass(frozen=True)
class DashboardConfig:
    """Textos fixos e parâmetros do dashboard Streamlit (seção `dashboard`).

    Attributes:
        titulo: Título da página.
        subtitulo: Linha de fontes sob o título.
        pergunta: Pergunta central do projeto.
        aviso: Aviso de leitura descritiva e de sub-registro.
        resultados_gold: Caminho absoluto de `lauda/08_resultados_gold.md` (fonte da "Análise seguinte").
        nv_minimo_padrao: Valor inicial do filtro de mínimo de nascidos vivos no triênio.
        nv_minimo_maximo: Limite superior do controle desse filtro.
        nv_minimo_passo: Passo do controle desse filtro.
        ranking_n: Municípios exibidos no ranking.
        topojson_url: Endereço (relativo à página) da topologia-base local do Plotly (`config.topojsonURL`).
        nv_alerta_instavel: Abaixo deste número de nascidos vivos, a ficha avisa que a taxa municipal é instável.
        escala_inicio: Fração (0 a <1) da escala sequencial em que começam as cores do mapa e do ranking; corta o
            trecho quase branco do começo das escalas, que some sobre o fundo e se confunde com o cinza "fora do
            filtro".
        metricas: Métricas do mapa, na ordem do seletor.
        hipoteses: Enunciado de cada hipótese (H1, H2, H3).
        limitacoes: Limitações exibidas no dashboard.
        secoes: Seções da apresentação, na ordem de `SECOES_DASHBOARD`, com rótulo e apresentador.
        conteudo: Caminho absoluto do arquivo de textos longos do dashboard (`src/dashboard/conteudo.yaml`). Só o
            caminho é resolvido aqui: o arquivo **não** é aberto pelo `load_config` (o pipeline não depende dele); o
            dashboard o lê e valida (`src.dashboard.data.carregar_conteudo`).
        cores: Cores fixas (desfecho, contraste, água, fora do filtro e grupos de prestador).
    """

    titulo: str
    subtitulo: str
    pergunta: str
    aviso: str
    resultados_gold: Path
    nv_minimo_padrao: int
    nv_minimo_maximo: int
    nv_minimo_passo: int
    ranking_n: int
    topojson_url: str
    nv_alerta_instavel: int
    escala_inicio: float
    metricas: tuple[MetricaDashboard, ...]
    hipoteses: dict[str, str]
    limitacoes: tuple[str, ...]
    secoes: tuple[SecaoDashboard, ...]
    conteudo: Path
    cores: CoresDashboard

    def secao(self, secao_id: str) -> SecaoDashboard:
        """Devolve a seção com o id dado.

        Args:
            secao_id: Um de `SECOES_DASHBOARD`.

        Returns:
            A seção correspondente.

        Raises:
            KeyError: Se o id não for uma seção configurada.
        """
        for item in self.secoes:
            if item.id == secao_id:
                return item
        raise KeyError(secao_id)

    def metrica(self, coluna: str) -> MetricaDashboard:
        """Devolve a métrica da coluna dada.

        Args:
            coluna: Coluna do fato.

        Returns:
            A métrica correspondente.

        Raises:
            KeyError: Se a coluna não for uma métrica configurada.
        """
        for item in self.metricas:
            if item.coluna == coluna:
                return item
        raise KeyError(coluna)


@dataclass(frozen=True)
class Config:
    """Configuração completa e validada do pipeline.

    Attributes:
        root: Raiz do projeto (diretório do `config.yaml`).
        project_name: Nome do projeto.
        paths: Caminhos absolutos.
        database: Conexão com o PostgreSQL (esquemas `silver` e `gold`).
        logging: Parâmetros de logging.
        http: Parâmetros de HTTP e paralelismo.
        benchmark: Parâmetros do benchmark de coleta.
        notebooks: Notebooks de camada e seu timeout.
        sources: Fontes de dados, na ordem em que aparecem no arquivo.
        silver: Regras de limpeza e validação da camada Silver.
        gold: Regras de agregação e validação da camada Gold.
        reproducao: Arquivo da impressão digital da Gold e referência de reprodução.
        dashboard: Textos e parâmetros do dashboard Streamlit.
    """

    root: Path
    project_name: str
    paths: PathsConfig
    database: DatabaseConfig
    logging: LoggingConfig
    http: HttpConfig
    benchmark: BenchmarkConfig
    notebooks: NotebooksConfig
    sources: tuple[SourceConfig, ...]
    silver: SilverConfig
    gold: GoldConfig
    reproducao: ReproducaoConfig
    dashboard: DashboardConfig

    @property
    def log_file(self) -> Path:
        """Caminho absoluto do arquivo de log."""
        return self.paths.logs / self.logging.filename

    @property
    def silver_report_file(self) -> Path:
        """Caminho absoluto do relatório de qualidade da Silver (`paths.reports` / `silver.relatorio_qualidade`)."""
        return self.paths.reports / self.silver.relatorio_qualidade

    @property
    def gold_report_file(self) -> Path:
        """Caminho absoluto do relatório da Gold (`paths.reports` / `gold.relatorio_qualidade`)."""
        return self.paths.reports / self.gold.relatorio_qualidade

    @property
    def fingerprint_file(self) -> Path:
        """Caminho absoluto da impressão digital da Gold (`paths.reports` / `reproducao.impressao_digital`)."""
        return self.paths.reports / self.reproducao.impressao_digital

    def source(self, source_id: str) -> SourceConfig:
        """Devolve a fonte declarada com o id dado.

        Args:
            source_id: Id da fonte (chave em `sources`).

        Returns:
            A fonte correspondente.

        Raises:
            KeyError: Se a fonte não estiver declarada.
        """
        for item in self.sources:
            if item.id == source_id:
                return item
        raise KeyError(source_id)


def load_config(path: str | Path) -> Config:
    """Lê, valida e converte o `config.yaml` em um objeto `Config`.

    Args:
        path: Caminho do arquivo de configuração.

    Returns:
        A configuração validada, com caminhos absolutos resolvidos contra o diretório do arquivo.

    Raises:
        ConfigError: Se o arquivo não existir, não for YAML válido ou faltar/for inválida alguma chave
            obrigatória (a mensagem nomeia a chave, por exemplo `database.host`). As variáveis `PGHOST`,
            `PGPORT`, `PGDATABASE` e `PGUSER` substituem as chaves da seção `database`.
    """
    config_path = Path(path).resolve()
    raw = _read_yaml(config_path)
    root = config_path.parent
    sources = _parse_sources(_section(raw, "sources"))
    gold = _parse_gold(_section(raw, "gold"))
    config = Config(
        root=root,
        project_name=_str(_section(raw, "project"), "name", "project"),
        paths=_parse_paths(_section(raw, "paths"), root),
        database=_parse_database(_section(raw, "database")),
        logging=_parse_logging(_section(raw, "logging")),
        http=_parse_http(_section(raw, "http")),
        benchmark=_parse_benchmark(_section(raw, "benchmark")),
        notebooks=_parse_notebooks(_section(raw, "notebooks"), root),
        sources=sources,
        silver=_parse_silver(_section(raw, "silver"), sources),
        gold=gold,
        reproducao=_parse_reproducao(_section(raw, "reproducao"), root),
        dashboard=_parse_dashboard(_section(raw, "dashboard"), root, n_grupos=len(gold.grupos_prestador)),
    )
    logger.debug("Configuração carregada de %s", config_path)
    return config


def _read_yaml(config_path: Path) -> Mapping[str, Any]:
    """Lê o arquivo YAML e garante que o topo é um mapeamento."""
    if not config_path.is_file():
        raise ConfigError(f"Arquivo de configuração não encontrado: {config_path}")
    try:
        with config_path.open(encoding="utf-8") as handle:
            raw = yaml.safe_load(handle)
    except UnicodeDecodeError as exc:
        raise ConfigError(f"{config_path} não está codificado em UTF-8 ({exc})") from exc
    except OSError as exc:
        raise ConfigError(f"não foi possível ler {config_path} ({exc})") from exc
    except yaml.YAMLError as exc:
        raise ConfigError(f"YAML inválido em {config_path}: {exc}") from exc
    if not isinstance(raw, Mapping):
        raise ConfigError(f"O topo de {config_path} deve ser um mapeamento de chaves")
    return raw


def _require(mapping: Mapping[str, Any], key: str, prefix: str) -> Any:
    """Devolve `mapping[key]` ou levanta `ConfigError` nomeando a chave completa."""
    full_key = f"{prefix}.{key}" if prefix else key
    if key not in mapping or mapping[key] is None:
        raise ConfigError(f"Chave obrigatória ausente no config: '{full_key}'")
    return mapping[key]


def _section(raw: Mapping[str, Any], name: str) -> Mapping[str, Any]:
    """Devolve a seção `name` do topo, exigindo que seja um mapeamento."""
    value = _require(raw, name, "")
    if not isinstance(value, Mapping):
        raise ConfigError(f"A chave '{name}' deve ser um mapeamento")
    return value


def _str(section: Mapping[str, Any], key: str, prefix: str) -> str:
    """Lê uma string não vazia."""
    value = _require(section, key, prefix)
    if not isinstance(value, str) or not value.strip():
        raise ConfigError(f"A chave '{prefix}.{key}' deve ser um texto não vazio")
    return value.strip()


def _int(section: Mapping[str, Any], key: str, prefix: str, minimum: int) -> int:
    """Lê um inteiro (não booleano) maior ou igual a `minimum`."""
    value = _require(section, key, prefix)
    if isinstance(value, bool) or not isinstance(value, int) or value < minimum:
        raise ConfigError(f"A chave '{prefix}.{key}' deve ser um inteiro >= {minimum}, recebido: {value!r}")
    return value


def _positive_float(section: Mapping[str, Any], key: str, prefix: str) -> float:
    """Lê um número (int ou float, não booleano) finito e estritamente positivo (recusa `.nan` e `.inf`)."""
    value = _require(section, key, prefix)
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value) or value <= 0:
        raise ConfigError(f"A chave '{prefix}.{key}' deve ser um número finito > 0, recebido: {value!r}")
    return float(value)


def _fraction(section: Mapping[str, Any], key: str, prefix: str) -> float:
    """Lê uma fração: número (int ou float, não booleano) finito em [0, 1)."""
    value = _require(section, key, prefix)
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value) or not 0 <= value < 1:
        raise ConfigError(f"A chave '{prefix}.{key}' deve ser um número em [0, 1), recebido: {value!r}")
    return float(value)


def _path(section: Mapping[str, Any], key: str, root: Path) -> Path:
    """Lê um caminho e o resolve contra a raiz do projeto quando relativo."""
    candidate = Path(_str(section, key, "paths"))
    return candidate if candidate.is_absolute() else (root / candidate).resolve()


def _parse_paths(section: Mapping[str, Any], root: Path) -> PathsConfig:
    """Converte a seção `paths`."""
    return PathsConfig(
        data=_path(section, "data", root),
        bronze=_path(section, "bronze", root),
        logs=_path(section, "logs", root),
        benchmarks=_path(section, "benchmarks", root),
        reports=_path(section, "reports", root),
    )


def _parse_database(section: Mapping[str, Any]) -> DatabaseConfig:
    """Converte a seção `database`, aplicando as variáveis `PGHOST`, `PGPORT`, `PGDATABASE` e `PGUSER`."""
    merged: dict[str, Any] = dict(section)
    for key, variable in DATABASE_ENV.items():
        value = os.environ.get(variable, "").strip()
        if value:
            merged[key] = int(value) if key == "port" and value.isdigit() else value
    if "password" in merged:
        raise ConfigError("A chave 'database.password' não é permitida: use PGPASSWORD ou o arquivo ~/.pgpass")
    port = _int(merged, "port", "database", 1)
    if port > 65535:
        raise ConfigError(f"A chave 'database.port' deve estar entre 1 e 65535, recebido: {port}")
    return DatabaseConfig(
        host=_str(merged, "host", "database"),
        port=port,
        dbname=_str(merged, "dbname", "database"),
        user=_str(merged, "user", "database"),
        connect_timeout=_int(merged, "connect_timeout", "database", 1),
        maintenance_dbname=_str(merged, "maintenance_dbname", "database"),
    )


def _parse_logging(section: Mapping[str, Any]) -> LoggingConfig:
    """Converte a seção `logging`, validando o nível."""
    level = _str(section, "level", "logging").upper()
    if level not in _LOG_LEVELS:
        raise ConfigError(f"A chave 'logging.level' deve ser um de {sorted(_LOG_LEVELS)}, recebido: {level!r}")
    filename = _str(section, "filename", "logging")
    if Path(filename).name != filename:
        raise ConfigError(f"A chave 'logging.filename' deve ser só um nome de arquivo, recebido: {filename!r}")
    return LoggingConfig(level=level, filename=filename)


def _parse_http(section: Mapping[str, Any]) -> HttpConfig:
    """Converte a seção `http`, exigindo `backoff_max >= backoff_base`."""
    backoff_base = _positive_float(section, "backoff_base", "http")
    backoff_max = _positive_float(section, "backoff_max", "http")
    if backoff_max < backoff_base:
        raise ConfigError(
            f"A chave 'http.backoff_max' ({backoff_max}) deve ser >= 'http.backoff_base' ({backoff_base})"
        )
    return HttpConfig(
        timeout=_positive_float(section, "timeout", "http"),
        max_workers=_int(section, "max_workers", "http", minimum=1),
        max_retries=_int(section, "max_retries", "http", minimum=0),
        backoff_base=backoff_base,
        backoff_max=backoff_max,
        user_agent=_str(section, "user_agent", "http"),
    )


def _parse_benchmark(section: Mapping[str, Any]) -> BenchmarkConfig:
    """Converte a seção `benchmark`."""
    return BenchmarkConfig(repetitions=_int(section, "repetitions", "benchmark", minimum=1))


def _parse_notebooks(section: Mapping[str, Any], root: Path) -> NotebooksConfig:
    """Converte a seção `notebooks`: lista ordenada de `.ipynb` (sem repetição) e timeout por célula."""
    raw_paths = _require(section, "camadas", "notebooks")
    if not isinstance(raw_paths, list):
        raise ConfigError("A chave 'notebooks.camadas' deve ser uma lista de caminhos de notebooks")
    paths: list[Path] = []
    for item in raw_paths:
        if not isinstance(item, str) or not item.strip().endswith(".ipynb"):
            raise ConfigError(f"A chave 'notebooks.camadas' deve conter só caminhos '.ipynb', recebido: {item!r}")
        candidate = Path(item.strip())
        paths.append(candidate if candidate.is_absolute() else (root / candidate).resolve())
    if len(set(paths)) != len(paths):
        raise ConfigError(f"A chave 'notebooks.camadas' tem notebooks repetidos: {raw_paths!r}")
    return NotebooksConfig(camadas=tuple(paths), timeout=_int(section, "timeout", "notebooks", minimum=1))


def _parse_sources(section: Mapping[str, Any]) -> tuple[SourceConfig, ...]:
    """Converte a seção `sources`, exigindo as fontes de `REQUIRED_SOURCE_IDS`.

    Raises:
        ConfigError: Se faltar uma fonte obrigatória ou se alguma fonte for inválida.
    """
    sources: list[SourceConfig] = []
    for source_id, params in section.items():
        prefix = f"sources.{source_id}"
        if not isinstance(source_id, str) or not _SOURCE_ID_RE.match(source_id):
            raise ConfigError(f"O id de fonte '{prefix}' deve usar só letras minúsculas, dígitos e '_'")
        if not isinstance(params, Mapping):
            raise ConfigError(f"A fonte '{prefix}' deve ser um mapeamento de parâmetros")
        sources.append(_parse_source(source_id, params, prefix))
    declared = {source.id for source in sources}
    for required in REQUIRED_SOURCE_IDS:
        if required not in declared:
            raise ConfigError(f"Fonte obrigatória ausente no config: 'sources.{required}'")
    return tuple(sources)


def _parse_source(source_id: str, params: Mapping[str, Any], prefix: str) -> SourceConfig:
    """Converte e valida uma fonte (URL, formato, anos, nome de arquivo e membro esperado do zip)."""
    source_format = _str(params, "format", prefix)
    if source_format not in SOURCE_FORMATS:
        raise ConfigError(
            f"A chave '{prefix}.format' deve ser um de {sorted(SOURCE_FORMATS)}, recebido: {source_format!r}"
        )
    years = _parse_years(params, prefix)
    url = _url(params, "url", prefix)
    filename = _str(params, "filename", prefix)
    for key, value in (("url", url), ("filename", filename)):
        if bool(years) != (YEAR_PLACEHOLDER in value):
            expected = "deve conter" if years else "só pode conter"
            raise ConfigError(
                f"A chave '{prefix}.{key}' {expected} '{YEAR_PLACEHOLDER}' "
                f"{'quando' if years else 'se'} a fonte declara 'years'"
            )
    _check_filename(filename.replace(YEAR_PLACEHOLDER, "0000"), f"{prefix}.filename")
    return SourceConfig(
        id=source_id,
        agency=_str(params, "agency", prefix),
        description=_str(params, "description", prefix),
        url=url,
        format=source_format,
        filename=filename,
        license=_str(params, "license", prefix),
        page=_url(params, "page", prefix),
        years=years,
        expected_member=_parse_expected_member(params, source_format, prefix),
    )


def _url(section: Mapping[str, Any], key: str, prefix: str) -> str:
    """Lê uma URL HTTP(S) não vazia."""
    value = _str(section, key, prefix)
    parts = urlsplit(value)
    if parts.scheme not in _URL_SCHEMES or not parts.netloc:
        raise ConfigError(f"A chave '{prefix}.{key}' deve ser uma URL http(s), recebido: {value!r}")
    return value


def _parse_years(params: Mapping[str, Any], prefix: str) -> tuple[int, ...]:
    """Lê `years` (opcional): lista não vazia de anos inteiros de 4 dígitos, sem repetição."""
    raw_years = params.get("years")
    if raw_years is None:
        return ()
    key = f"{prefix}.years"
    if not isinstance(raw_years, list) or not raw_years:
        raise ConfigError(f"A chave '{key}' deve ser uma lista não vazia de anos")
    for year in raw_years:
        if isinstance(year, bool) or not isinstance(year, int) or not _MIN_YEAR <= year <= _MAX_YEAR:
            raise ConfigError(f"A chave '{key}' deve conter só anos inteiros de 4 dígitos, recebido: {year!r}")
    if len(set(raw_years)) != len(raw_years):
        raise ConfigError(f"A chave '{key}' tem anos repetidos: {raw_years!r}")
    return tuple(raw_years)


def _check_filename(filename: str, key: str) -> None:
    """Exige um nome de arquivo simples (sem diretórios, sem `..`, sem começar com ponto)."""
    if Path(filename).name != filename or filename.startswith(".") or "\\" in filename:
        raise ConfigError(f"A chave '{key}' deve ser só um nome de arquivo, recebido: {filename!r}")


def _parse_expected_member(params: Mapping[str, Any], source_format: str, prefix: str) -> str | None:
    """Lê `expected_member`: obrigatório para `zip` e proibido nos demais formatos."""
    if source_format == "zip":
        return _str(params, "expected_member", prefix)
    if params.get("expected_member") is not None:
        raise ConfigError(f"A chave '{prefix}.expected_member' só se aplica a fontes com 'format: zip'")
    return None


# --- Seção `silver` --------------------------------------------------------------------------------------------


def _mapping(section: Mapping[str, Any], key: str, prefix: str) -> Mapping[Any, Any]:
    """Lê um mapeamento não vazio."""
    value = _require(section, key, prefix)
    if not isinstance(value, Mapping) or not value:
        raise ConfigError(f"A chave '{prefix}.{key}' deve ser um mapeamento não vazio")
    return value


def _bool(section: Mapping[str, Any], key: str, prefix: str) -> bool:
    """Lê um booleano obrigatório (`true`/`false`)."""
    value = _require(section, key, prefix)
    if not isinstance(value, bool):
        raise ConfigError(f"A chave '{prefix}.{key}' deve ser true ou false, recebido: {value!r}")
    return value


def _code(value: Any, key: str) -> int:
    """Valida um código de categoria do SIDRA (inteiro positivo)."""
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConfigError(f"A chave '{key}' deve ser um código inteiro positivo, recebido: {value!r}")
    return value


def _code_list(section: Mapping[str, Any], key: str, prefix: str) -> tuple[int, ...]:
    """Lê uma lista (possivelmente vazia) de códigos inteiros positivos, sem repetição."""
    value = section.get(key, [])
    if not isinstance(value, list):
        raise ConfigError(f"A chave '{prefix}.{key}' deve ser uma lista de códigos")
    codes = tuple(_code(item, f"{prefix}.{key}") for item in value)
    if len(set(codes)) != len(codes):
        raise ConfigError(f"A chave '{prefix}.{key}' tem códigos repetidos: {value!r}")
    return codes


def _source_ref(
    section: Mapping[str, Any], prefix: str, sources: tuple[SourceConfig, ...], fmt: str, *, annual: bool
) -> str:
    """Lê `fonte` e exige que seja uma fonte declarada em `sources`, com o formato e a periodicidade esperados."""
    source_id = _str(section, "fonte", prefix)
    declared = {source.id: source for source in sources}
    if source_id not in declared:
        raise ConfigError(f"A chave '{prefix}.fonte' cita a fonte '{source_id}', que não está em 'sources'")
    source = declared[source_id]
    if source.format != fmt or bool(source.years) != annual:
        kind = "anual" if annual else "de arquivo único"
        raise ConfigError(f"A chave '{prefix}.fonte' deve citar uma fonte '{fmt}' {kind}; '{source_id}' não é")
    return source_id


def _check_unique(values: list[Any], key: str, what: str) -> None:
    """Exige valores sem repetição."""
    repeated = sorted({value for value in values if values.count(value) > 1}, key=str)
    if repeated:
        raise ConfigError(f"A chave '{key}' tem {what} repetidos: {repeated!r}")


def _parse_silver(section: Mapping[str, Any], sources: tuple[SourceConfig, ...]) -> SilverConfig:
    """Converte a seção `silver`, conferindo as referências às fontes de `sources`."""
    prefix = "silver"
    report = _str(section, "relatorio_qualidade", prefix)
    _check_filename(report, f"{prefix}.relatorio_qualidade")
    uf_codigo = _str(section, "uf_codigo", prefix)
    if not re.fullmatch(r"[0-9]{2}", uf_codigo):
        raise ConfigError(f"A chave '{prefix}.uf_codigo' deve ter 2 dígitos (como texto), recebido: {uf_codigo!r}")
    return SilverConfig(
        relatorio_qualidade=report,
        uf_codigo=uf_codigo,
        uf_sigla=_str(section, "uf_sigla", prefix),
        municipios_esperados=_int(section, "municipios_esperados", prefix, minimum=1),
        sidra_simbolos=_parse_symbols(section, prefix),
        sidra_campos=_parse_sidra_fields(_section_of(section, "sidra_campos", prefix), f"{prefix}.sidra_campos"),
        censo_agua=_parse_censo(section, "censo_agua", "rede_geral_principal", sources),
        censo_esgoto=_parse_censo(section, "censo_esgoto", "precario", sources),
        obitos=_parse_obitos(_section_of(section, "obitos", prefix), f"{prefix}.obitos", sources),
        nascidos=_parse_nascidos(_section_of(section, "nascidos", prefix), f"{prefix}.nascidos", sources),
        sinisa=_parse_sinisa(_section_of(section, "sinisa", prefix), f"{prefix}.sinisa", sources),
        geometria=_parse_geometria(_section_of(section, "geometria", prefix), f"{prefix}.geometria", sources),
    )


def _section_of(section: Mapping[str, Any], key: str, prefix: str) -> Mapping[str, Any]:
    """Devolve a subseção `key`, exigindo que seja um mapeamento."""
    value = _require(section, key, prefix)
    if not isinstance(value, Mapping):
        raise ConfigError(f"A chave '{prefix}.{key}' deve ser um mapeamento")
    return value


def _parse_symbols(section: Mapping[str, Any], prefix: str) -> dict[str, int]:
    """Lê `sidra_simbolos`: símbolo não numérico → inteiro >= 0."""
    raw = _mapping(section, "sidra_simbolos", prefix)
    symbols: dict[str, int] = {}
    for symbol, value in raw.items():
        key = f"{prefix}.sidra_simbolos"
        if not isinstance(symbol, str) or not symbol.strip() or symbol.strip().isdigit():
            raise ConfigError(f"A chave '{key}' deve ter símbolos de texto não numéricos, recebido: {symbol!r}")
        if isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ConfigError(f"A chave '{key}.{symbol}' deve ser um inteiro >= 0, recebido: {value!r}")
        symbols[symbol] = value
    return symbols


def _parse_sidra_fields(section: Mapping[str, Any], prefix: str) -> SidraCampos:
    """Converte `sidra_campos`."""
    return SidraCampos(
        municipio=_str(section, "municipio", prefix),
        nome_municipio=_str(section, "nome_municipio", prefix),
        ano=_str(section, "ano", prefix),
        valor=_str(section, "valor", prefix),
    )


def _parse_censo(
    parent: Mapping[str, Any], name: str, flag: str, sources: tuple[SourceConfig, ...]
) -> CensoTabelaConfig:
    """Converte uma tabela do Censo; toda categoria precisa da marcação `flag` (true/false)."""
    prefix = f"silver.{name}"
    section = _section_of(parent, name, "silver")
    categories: list[CensoCategoria] = []
    for code, params in _mapping(section, "categorias", prefix).items():
        key = f"{prefix}.categorias.{code}"
        _code(code, key)
        if not isinstance(params, Mapping):
            raise ConfigError(f"A chave '{key}' deve ser um mapeamento com 'descricao' e '{flag}'")
        categories.append(CensoCategoria(code, _str(params, "descricao", key), _bool(params, flag, key)))
    total = _code(_require(section, "total", prefix), f"{prefix}.total")
    subtotals = _code_list(section, "subtotais_descartados", prefix)
    leaf_codes = [category.codigo for category in categories]
    _check_unique([category.descricao for category in categories], f"{prefix}.categorias", "rótulos")
    overlap = sorted(set(leaf_codes) & ({total} | set(subtotals)))
    if overlap or total in subtotals:
        raise ConfigError(f"A chave '{prefix}' repete códigos entre folhas, total e subtotais: {overlap or [total]}")
    return CensoTabelaConfig(
        fonte=_source_ref(section, prefix, sources, "sidra_json", annual=False),
        tabela_sidra=_int(section, "tabela_sidra", prefix, minimum=1),
        campo_categoria=_str(section, "campo_categoria", prefix),
        campo_rotulo=_str(section, "campo_rotulo", prefix),
        total=total,
        subtotais_descartados=subtotals,
        marcacao=flag,
        categorias=tuple(categories),
    )


def _parse_obitos(section: Mapping[str, Any], prefix: str, sources: tuple[SourceConfig, ...]) -> ObitosConfig:
    """Converte `silver.obitos`: faixas com componente único e idades coerentes."""
    faixas: list[FaixaIdade] = []
    for code, params in _mapping(section, "faixas", prefix).items():
        key = f"{prefix}.faixas.{code}"
        _code(code, key)
        if not isinstance(params, Mapping):
            raise ConfigError(f"A chave '{key}' deve ser um mapeamento")
        componente = _str(params, "componente", key)
        if componente not in COMPONENTES_OBITO:
            raise ConfigError(f"A chave '{key}.componente' deve ser um de {list(COMPONENTES_OBITO)}, recebido: {componente!r}")
        minimo = _int(params, "idade_min_dias", key, minimum=0)
        maximo = _int(params, "idade_max_dias", key, minimum=0)
        if minimo > maximo:
            raise ConfigError(f"A chave '{key}' tem idade_min_dias ({minimo}) > idade_max_dias ({maximo})")
        faixas.append(FaixaIdade(code, _str(params, "descricao", key), componente, minimo, maximo))
    _check_unique([faixa.componente for faixa in faixas], f"{prefix}.faixas", "componentes")
    _check_unique([faixa.descricao for faixa in faixas], f"{prefix}.faixas", "rótulos")
    total = _code(_require(section, "total", prefix), f"{prefix}.total")
    if total in {faixa.codigo for faixa in faixas}:
        raise ConfigError(f"A chave '{prefix}.total' ({total}) não pode ser também uma faixa")
    return ObitosConfig(
        fonte=_source_ref(section, prefix, sources, "sidra_json", annual=True),
        tabela_sidra=_int(section, "tabela_sidra", prefix, minimum=1),
        campo_categoria=_str(section, "campo_categoria", prefix),
        campo_rotulo=_str(section, "campo_rotulo", prefix),
        total=total,
        faixas=tuple(faixas),
    )


def _parse_nascidos(section: Mapping[str, Any], prefix: str, sources: tuple[SourceConfig, ...]) -> NascidosConfig:
    """Converte `silver.nascidos`."""
    return NascidosConfig(
        fonte=_source_ref(section, prefix, sources, "sidra_json", annual=True),
        tabela_sidra=_int(section, "tabela_sidra", prefix, minimum=1),
    )


def _parse_sinisa(section: Mapping[str, Any], prefix: str, sources: tuple[SourceConfig, ...]) -> SinisaConfig:
    """Converte `silver.sinisa`."""
    columns_prefix = f"{prefix}.colunas"
    columns = _section_of(section, "colunas", prefix)
    colunas = SinisaColunas(**{name: _str(columns, name, columns_prefix) for name in SinisaColunas.__dataclass_fields__})
    _check_unique(list(colunas.__dict__.values()), columns_prefix, "nomes de coluna")
    locais = _require(section, "naturezas_locais", prefix)
    if not isinstance(locais, list) or not locais or not all(isinstance(item, str) and item.strip() for item in locais):
        raise ConfigError(f"A chave '{prefix}.naturezas_locais' deve ser uma lista não vazia de textos")
    limiar = _positive_float(section, "limiar_nomes_parecidos", prefix)
    if limiar > 1:
        raise ConfigError(f"A chave '{prefix}.limiar_nomes_parecidos' deve estar entre 0 e 1, recebido: {limiar}")
    separator = _require(section, "separador_prestadores", prefix)
    if not isinstance(separator, str) or not separator.strip():
        raise ConfigError(f"A chave '{prefix}.separador_prestadores' deve ser um texto não vazio")
    return SinisaConfig(
        fonte=_source_ref(section, prefix, sources, "zip", annual=False),
        ano_referencia=_int(section, "ano_referencia", prefix, minimum=_MIN_YEAR),
        aba=_str(section, "aba", prefix),
        linha_cabecalho=_int(section, "linha_cabecalho", prefix, minimum=1),
        colunas=colunas,
        separador_prestadores=separator,
        naturezas_locais=tuple(item.strip() for item in locais),
        prefixo_nao_calculado=_str(section, "prefixo_nao_calculado", prefix),
        status_calculado=_str(section, "status_calculado", prefix),
        limiar_nomes_parecidos=limiar,
        max_bytes_membro=_int(section, "max_bytes_membro", prefix, minimum=1),
    )


def _parse_geometria(
    section: Mapping[str, Any], prefix: str, sources: tuple[SourceConfig, ...]
) -> GeometriaConfig:
    """Converte `silver.geometria`: fonte GeoJSON, campo do código, tipos aceitos, caixa do Pará e teto de bytes."""
    raw_types = _require(section, "tipos_aceitos", prefix)
    if not isinstance(raw_types, list) or not raw_types or not all(isinstance(t, str) for t in raw_types):
        raise ConfigError(f"A chave '{prefix}.tipos_aceitos' deve ser uma lista não vazia de tipos de geometria")
    unsupported = sorted(set(raw_types) - set(TIPOS_GEOMETRIA_SUPORTADOS))
    if unsupported:
        raise ConfigError(
            f"A chave '{prefix}.tipos_aceitos' só aceita {list(TIPOS_GEOMETRIA_SUPORTADOS)}, recebido: {unsupported}"
        )
    _check_unique(list(raw_types), f"{prefix}.tipos_aceitos", "tipos")
    return GeometriaConfig(
        fonte=_source_ref(section, prefix, sources, "geojson", annual=False),
        campo_codigo=_str(section, "campo_codigo", prefix),
        tipos_aceitos=tuple(raw_types),
        bbox=_parse_bbox(_section_of(section, "bbox", prefix), f"{prefix}.bbox"),
        max_bytes=_int(section, "max_bytes", prefix, minimum=1),
    )


def _parse_bbox(section: Mapping[str, Any], prefix: str) -> CaixaGeografica:
    """Converte a caixa de longitude/latitude, exigindo mínimos < máximos e valores geográficos válidos."""
    values: dict[str, float] = {}
    for key in ("lon_min", "lon_max", "lat_min", "lat_max"):
        value = _require(section, key, prefix)
        if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
            raise ConfigError(f"A chave '{prefix}.{key}' deve ser um número finito, recebido: {value!r}")
        values[key] = float(value)
    if not -180 <= values["lon_min"] < values["lon_max"] <= 180:
        raise ConfigError(f"A chave '{prefix}' exige -180 <= lon_min < lon_max <= 180, recebido: {values}")
    if not -90 <= values["lat_min"] < values["lat_max"] <= 90:
        raise ConfigError(f"A chave '{prefix}' exige -90 <= lat_min < lat_max <= 90, recebido: {values}")
    return CaixaGeografica(**values)


# --- Seção `gold` ----------------------------------------------------------------------------------------------


def _parse_gold(section: Mapping[str, Any]) -> GoldConfig:
    """Converte a seção `gold`: relatório, multiplicador das taxas, número de quantis e grupos de prestador.

    `n_quantis` e os ids dos grupos são conferidos contra os limites fixos do DDL (`N_QUANTIS_DDL_GOLD`,
    `ID_GRUPO_MAX_DDL_GOLD`), para que um valor fora deles pare em `load_config` com `ConfigError` que nomeia a chave,
    em vez de violar um CHECK no meio da carga.
    """
    prefix = "gold"
    report = _str(section, "relatorio_qualidade", prefix)
    _check_filename(report, f"{prefix}.relatorio_qualidade")
    n_quantis = _int(section, "n_quantis", prefix, minimum=2)
    if n_quantis != N_QUANTIS_DDL_GOLD:
        raise ConfigError(
            f"A chave '{prefix}.n_quantis' deve ser {N_QUANTIS_DDL_GOLD}: o DDL da Gold (src/gold/schema.sql) restringe "
            f"os quartis a 1–{N_QUANTIS_DDL_GOLD}; recebido: {n_quantis!r}"
        )
    return GoldConfig(
        relatorio_qualidade=report,
        multiplicador_taxa=_int(section, "multiplicador_taxa", prefix, minimum=1),
        n_quantis=n_quantis,
        grupos_prestador=_parse_grupos(section, f"{prefix}.grupos_prestador"),
    )


def _parse_grupos(section: Mapping[str, Any], key: str) -> tuple[GrupoPrestador, ...]:
    """Lê `gold.grupos_prestador`: ids e rótulos únicos, uma natureza em no máximo um grupo e exatamente um grupo de
    cada regra sem natureza (`mais_de_um`, `sem_informacao`). Devolve os grupos ordenados por `id`."""
    raw = _require(section, "grupos_prestador", "gold")
    if not isinstance(raw, list) or not raw:
        raise ConfigError(f"A chave '{key}' deve ser uma lista não vazia de grupos")
    grupos = [_parse_grupo(item, f"{key}[{index}]") for index, item in enumerate(raw)]
    _check_unique([grupo.id for grupo in grupos], key, "ids")
    _check_unique([grupo.descricao for grupo in grupos], key, "rótulos")
    _check_unique([natureza for grupo in grupos for natureza in grupo.naturezas], key, "nomes de natureza jurídica")
    for regra in REGRAS_GRUPO_PRESTADOR:
        found = sum(grupo.regra == regra for grupo in grupos)
        if regra == REGRA_NATUREZA and found == 0:
            raise ConfigError(f"A chave '{key}' precisa de ao menos um grupo com regra '{REGRA_NATUREZA}'")
        if regra != REGRA_NATUREZA and found != 1:
            raise ConfigError(
                f"A chave '{key}' precisa de exatamente um grupo com regra '{regra}', encontrado: {found}"
            )
    return tuple(sorted(grupos, key=lambda grupo: grupo.id))


def _parse_grupo(item: Any, key: str) -> GrupoPrestador:
    """Converte um grupo de prestador; `naturezas` é obrigatória na regra `natureza` e proibida nas demais."""
    if not isinstance(item, Mapping):
        raise ConfigError(f"A chave '{key}' deve ser um mapeamento com 'id', 'descricao' e 'regra'")
    regra = _str(item, "regra", key)
    if regra not in REGRAS_GRUPO_PRESTADOR:
        raise ConfigError(f"A chave '{key}.regra' deve ser um de {list(REGRAS_GRUPO_PRESTADOR)}, recebido: {regra!r}")
    naturezas: tuple[str, ...] = ()
    sigla: str | None = None
    if regra == REGRA_NATUREZA:
        raw = _require(item, "naturezas", key)
        if not isinstance(raw, list) or not raw or not all(isinstance(n, str) and n.strip() for n in raw):
            raise ConfigError(f"A chave '{key}.naturezas' deve ser uma lista não vazia de textos")
        naturezas = tuple(n.strip() for n in raw)
        _check_unique(list(naturezas), f"{key}.naturezas", "nomes de natureza jurídica")
        if item.get("sigla_exigida") is not None:
            sigla = _str(item, "sigla_exigida", key)
    else:
        for extra in ("naturezas", "sigla_exigida"):
            if item.get(extra) is not None:
                raise ConfigError(f"A chave '{key}.{extra}' só se aplica a grupos com regra '{REGRA_NATUREZA}'")
    grupo_id = _int(item, "id", key, minimum=1)
    if grupo_id > ID_GRUPO_MAX_DDL_GOLD:
        raise ConfigError(
            f"A chave '{key}.id' deve estar entre 1 e {ID_GRUPO_MAX_DDL_GOLD}: o DDL da Gold (src/gold/schema.sql) "
            f"restringe id_tipo_prestador a 1–{ID_GRUPO_MAX_DDL_GOLD}; recebido: {grupo_id!r}"
        )
    return GrupoPrestador(
        id=grupo_id,
        descricao=_str(item, "descricao", key),
        regra=regra,
        naturezas=naturezas,
        sigla_exigida=sigla,
    )


# --- Seção `reproducao` ----------------------------------------------------------------------------------------


def _parse_reproducao(section: Mapping[str, Any], root: Path) -> ReproducaoConfig:
    """Converte a seção `reproducao`: nome do arquivo da impressão digital (em `paths.reports`) e caminho da
    referência versionada (relativo à raiz do projeto quando não absoluto)."""
    prefix = "reproducao"
    fingerprint = _str(section, "impressao_digital", prefix)
    _check_filename(fingerprint, f"{prefix}.impressao_digital")
    reference = Path(_str(section, "referencia", prefix))
    if reference.suffix != ".json":
        raise ConfigError(f"A chave '{prefix}.referencia' deve apontar para um arquivo .json, recebido: {str(reference)!r}")
    return ReproducaoConfig(
        impressao_digital=fingerprint,
        referencia=reference if reference.is_absolute() else (root / reference).resolve(),
    )


# --- Seção `dashboard` -----------------------------------------------------------------------------------------


def _parse_dashboard(section: Mapping[str, Any], root: Path, *, n_grupos: int) -> DashboardConfig:
    """Converte a seção `dashboard`: textos, caminhos (`lauda/08`, conteúdo), filtro, métricas, seções e cores.

    Args:
        section: Seção `dashboard` do YAML.
        root: Raiz do projeto (diretório do `config.yaml`).
        n_grupos: Número de grupos de prestador (`gold.grupos_prestador`); `dashboard.cores.grupos` tem uma cor
            por grupo.

    Returns:
        A configuração do dashboard.
    """
    prefix = "dashboard"
    results = Path(_str(section, "resultados_gold", prefix))
    conteudo = Path(_str(section, "conteudo", prefix))
    hipoteses_raw = _section_of(section, "hipoteses", prefix)
    hipoteses = {h: _str(hipoteses_raw, h, f"{prefix}.hipoteses") for h in HIPOTESES}
    nv_padrao = _int(section, "nv_minimo_padrao", prefix, minimum=0)
    nv_maximo = _int(section, "nv_minimo_maximo", prefix, minimum=1)
    if nv_padrao > nv_maximo:
        raise ConfigError(f"A chave '{prefix}.nv_minimo_padrao' ({nv_padrao}) deve ser <= 'nv_minimo_maximo' ({nv_maximo})")
    extras = sorted(str(k) for k in hipoteses_raw if k not in HIPOTESES)
    if extras:
        raise ConfigError(f"A chave '{prefix}.hipoteses' só aceita {list(HIPOTESES)}, recebido também: {extras}")
    return DashboardConfig(
        titulo=_str(section, "titulo", prefix),
        subtitulo=_str(section, "subtitulo", prefix),
        pergunta=_str(section, "pergunta", prefix),
        aviso=_str(section, "aviso", prefix),
        resultados_gold=results if results.is_absolute() else (root / results).resolve(),
        nv_minimo_padrao=nv_padrao,
        nv_minimo_maximo=nv_maximo,
        nv_minimo_passo=_int(section, "nv_minimo_passo", prefix, minimum=1),
        ranking_n=_int(section, "ranking_n", prefix, minimum=1),
        topojson_url=_str(section, "topojson_url", prefix),
        nv_alerta_instavel=_int(section, "nv_alerta_instavel", prefix, minimum=0),
        escala_inicio=_fraction(section, "escala_inicio", prefix),
        metricas=_parse_metricas(_mapping(section, "metricas", prefix), f"{prefix}.metricas"),
        hipoteses=hipoteses,
        limitacoes=_parse_textos(section, "limitacoes", prefix),
        secoes=_parse_secoes(section, prefix),
        conteudo=conteudo if conteudo.is_absolute() else (root / conteudo).resolve(),
        cores=_parse_cores(_section_of(section, "cores", prefix), f"{prefix}.cores", n_grupos),
    )


def _parse_textos(section: Mapping[str, Any], key: str, prefix: str) -> tuple[str, ...]:
    """Lê uma lista não vazia de textos não vazios."""
    value = _require(section, key, prefix)
    if not isinstance(value, list) or not value or not all(isinstance(t, str) and t.strip() for t in value):
        raise ConfigError(f"A chave '{prefix}.{key}' deve ser uma lista não vazia de textos")
    return tuple(t.strip() for t in value)


def _parse_metricas(section: Mapping[Any, Any], prefix: str) -> tuple[MetricaDashboard, ...]:
    """Lê as métricas do mapa: colunas de `METRICAS_DASHBOARD`, cada uma com rótulo, unidade e escala."""
    metricas: list[MetricaDashboard] = []
    for coluna, params in section.items():
        key = f"{prefix}.{coluna}"
        if coluna not in METRICAS_DASHBOARD:
            raise ConfigError(f"A chave '{key}' não é uma métrica aceita; use uma de {list(METRICAS_DASHBOARD)}")
        if not isinstance(params, Mapping):
            raise ConfigError(f"A chave '{key}' deve ser um mapeamento com 'rotulo', 'unidade' e 'escala'")
        metricas.append(MetricaDashboard(
            coluna=coluna, rotulo=_str(params, "rotulo", key), unidade=_str(params, "unidade", key),
            escala=_parse_escala(params, key),
        ))
    _check_unique([m.rotulo for m in metricas], prefix, "rótulos")
    return tuple(metricas)


def _parse_escala(params: Mapping[str, Any], prefix: str) -> str | tuple[str, ...]:
    """Lê a escala de uma métrica: nome de escala do Plotly (texto) ou lista de pelo menos 2 cores `#RRGGBB`."""
    value = _require(params, "escala", prefix)
    if isinstance(value, list):
        if len(value) < _MIN_CORES_ESCALA:
            raise ConfigError(
                f"A chave '{prefix}.escala' deve ter pelo menos {_MIN_CORES_ESCALA} cores, recebido: {value!r}"
            )
        return tuple(_cor(item, f"{prefix}.escala[{i}]") for i, item in enumerate(value))
    return _str(params, "escala", prefix)


def _cor(value: Any, key: str) -> str:
    """Valida uma cor `#RRGGBB`."""
    if not isinstance(value, str) or not _COR_HEX_RE.match(value):
        raise ConfigError(f"A chave '{key}' deve ser uma cor no formato #RRGGBB, recebido: {value!r}")
    return value


def _parse_cores(section: Mapping[str, Any], prefix: str, n_grupos: int) -> CoresDashboard:
    """Lê `dashboard.cores`: desfecho, contraste, água, fora do filtro e uma cor por grupo de prestador."""
    simples = {nome: _cor(_require(section, nome, prefix), f"{prefix}.{nome}")
               for nome in ("desfecho", "contraste", "agua", "fora")}
    grupos = _require(section, "grupos", prefix)
    if not isinstance(grupos, list) or len(grupos) != n_grupos:
        raise ConfigError(f"A chave '{prefix}.grupos' deve ser uma lista com uma cor por grupo de prestador "
                          f"({n_grupos}), recebido: {grupos!r}")
    return CoresDashboard(**simples, grupos=tuple(_cor(c, f"{prefix}.grupos[{i}]") for i, c in enumerate(grupos)))


def _parse_secoes(section: Mapping[str, Any], prefix: str) -> tuple[SecaoDashboard, ...]:
    """Lê `dashboard.secoes`: exatamente as seções de `SECOES_DASHBOARD`, nesta ordem, cada uma com rótulo.

    Raises:
        ConfigError: Se faltar, sobrar, repetir ou estiver fora de ordem alguma seção, ou se um rótulo ou um
            apresentador informado for vazio (a mensagem nomeia a chave).
    """
    key = f"{prefix}.secoes"
    value = _require(section, "secoes", prefix)
    if not isinstance(value, list) or not all(isinstance(item, Mapping) for item in value):
        raise ConfigError(f"A chave '{key}' deve ser uma lista de mapeamentos com 'id' e 'rotulo'")
    secoes = [_parse_secao(item, f"{key}[{i}]") for i, item in enumerate(value)]
    ids = [s.id for s in secoes]
    _check_unique(ids, key, "ids de seção")
    faltam = [s for s in SECOES_DASHBOARD if s not in ids]
    sobram = [s for s in ids if s not in SECOES_DASHBOARD]
    if faltam or sobram:
        raise ConfigError(f"A chave '{key}' deve ter exatamente as seções {list(SECOES_DASHBOARD)}; "
                          f"faltam {faltam}, sobram {sobram}")
    if tuple(ids) != SECOES_DASHBOARD:
        raise ConfigError(f"A chave '{key}' está fora de ordem: {ids}; a ordem é {list(SECOES_DASHBOARD)}")
    return tuple(secoes)


def _parse_secao(item: Mapping[str, Any], key: str) -> SecaoDashboard:
    """Lê uma seção: `id`, `rotulo` e `apresentador` opcional (se presente, texto não vazio)."""
    apresentador = item.get("apresentador")
    if "apresentador" in item and (not isinstance(apresentador, str) or not apresentador.strip()):
        raise ConfigError(f"A chave '{key}.apresentador' deve ser um texto não vazio (ou ser omitida)")
    return SecaoDashboard(id=_str(item, "id", key), rotulo=_str(item, "rotulo", key),
                          apresentador=apresentador.strip() if isinstance(apresentador, str) else None)
