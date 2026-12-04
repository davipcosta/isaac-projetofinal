# Saneamento e mortalidade pós-neonatal no Pará

Projeto final de Ciência de Dados: pesquisa orientada a dados paraenses.
**Equipe:** Davi Pimentel Costa · Rafael da Cruz Diniz · Ramon Silva de Souza · Thiago Gomes Beltrão Pamplona
**Tema designado:** 3 — Saúde e saneamento

O projeto vai da pergunta de pesquisa até uma camada **Gold** pronta para análise, por um pipeline reexecutável
Bronze → Silver → Gold (Python 3.12 + PostgreSQL). Testes estatísticos e modelos ficam fora do escopo: a Gold mostra os
dados de cada hipótese de forma descritiva e indica qual análise viria em seguida.

## Pergunta

> Nos 144 municípios do Pará, municípios com menor acesso domiciliar à rede geral de água e maior proporção de
> esgotamento sanitário precário (Censo 2022) apresentam maior taxa de mortalidade pós-neonatal (óbitos de 28 a 364
> dias por 1.000 nascidos vivos, triênio 2021–2023)?

O componente pós-neonatal da mortalidade infantil é o mais sensível às condições ambientais (água, esgoto, diarreias);
o neonatal precoce (0 a 6 dias), que depende mais do pré-natal e do parto, serve de contraste.

## Hipóteses (v1, formuladas antes de cruzar os dados)

| | Hipótese | Variáveis |
|---|---|---|
| **H1** | Quanto maior a proporção de domicílios sem rede geral de água, maior a taxa de mortalidade pós-neonatal. | `pct_dom_sem_rede_agua` → `tx_mort_pos_neonatal` |
| **H2** | Quanto maior a proporção de domicílios com esgotamento precário, maior a taxa de mortalidade pós-neonatal. | `pct_dom_esgoto_precario` → `tx_mort_pos_neonatal` |
| **H3** | Municípios atendidos pela companhia estadual (COSANPA) têm pior acesso à água e maior mortalidade pós-neonatal que os de serviço municipal ou privado. | `tipo_prestador_agua` → `pct_dom_sem_rede_agua`, `tx_mort_pos_neonatal` |

O que sustentaria e o que refutaria cada uma: [`lauda/01_objetivo_e_recorte.md`](lauda/01_objetivo_e_recorte.md).

## Datasets

Fontes públicas do IBGE e do Ministério das Cidades (nenhuma do DATASUS, por decisão da equipe), ligadas pelo código
IBGE de 7 dígitos do município. Os 11 arquivos brutos (23,2 MB, coletados em 2026-12-01; a malha municipal, em 2026-12-03) estão versionados em
`data/bronze/` com o manifesto de proveniência (URL, data de coleta, sha256).

| Dataset | Órgão | Uso |
|---|---|---|
| API de Localidades — municípios do PA | IBGE | Cadastro dos 144 municípios |
| API de Malhas v3 — malha municipal do PA (qualidade intermediária) | IBGE | Só para desenhar os mapas (notebook e dashboard) |
| SIDRA 6803 — Censo 2022, abastecimento de água | IBGE | Exposição de H1 e H3 |
| SIDRA 6805 — Censo 2022, esgotamento sanitário | IBGE | Exposição de H2 |
| SIDRA 2654 e 2612 — Registro Civil 2021–2023, óbitos infantis e nascidos vivos por residência | IBGE | Desfecho (taxas) |
| SINISA 2023 — indicadores de água, base municipal | Ministério das Cidades | Tipo de prestador (H3) |

Detalhes (link, licença, período, granularidade, volume e limitações): [`lauda/02_datasets.md`](lauda/02_datasets.md).

## Resultado descritivo da Gold

Pará no triênio: 371.017 nascidos vivos, 1.087 óbitos pós-neonatais (2,93‰) e 1.472 neonatais precoces (3,97‰).
Taxa pós-neonatal agregada por grupo:

| Hipótese | Grupos (taxa pós-neonatal, ‰) | Leitura |
|---|---|---|
| **H1 — água** | Q1 melhor acesso 3,03 · Q2 3,50 · Q3 2,52 · Q4 pior acesso 2,56 (Q4 − Q1 = −0,48) | sem o gradiente esperado |
| **H2 — esgoto** | Q1 menos precário 3,34 · Q2 2,50 · Q3 2,66 · Q4 mais precário 2,24 (Q4 − Q1 = −1,10) | gradiente invertido |
| **H3 — prestador** | COSANPA 2,91 · serviço municipal 2,99 · empresa privada 3,13 | COSANPA com a menor taxa |

Nenhuma hipótese é sustentada descritivamente. O padrão é compatível com **sub-registro** de óbitos maior onde o
saneamento é pior: o Registro Civil conta só eventos registrados em cartório, e o sub-registro é relevante no Norte.
Essa é a limitação central do projeto; sem um indicador de cobertura do registro, a Gold não separa as duas
explicações. A análise que viria em seguida (Spearman com contraste neonatal precoce, razão de taxas Q4/Q1 com IC 95 %,
Poisson ou binomial negativa com offset de nascidos vivos, Kruskal-Wallis entre prestadores, suavização bayesiana
empírica, covariáveis socioeconômicas) está em [`lauda/08_resultados_gold.md`](lauda/08_resultados_gold.md) e no
notebook [`notebooks/03_gold.ipynb`](notebooks/03_gold.ipynb).

## Pipeline

| Camada | O que guarda | Onde |
|---|---|---|
| **Bronze** | Arquivos brutos byte a byte + manifesto; coleta paralela com retry | `data/bronze/`, `src/bronze/`, `notebooks/01_bronze.ipynb` |
| **Silver** | 13 tabelas em 3FN, com PK, FK, índices e validações de qualidade | schema `silver`, `src/silver/`, `notebooks/02_silver.ipynb` |
| **Gold** | `dim_municipio` (com o contorno do município), `dim_tipo_prestador_agua`, `fato_saneamento_mortalidade` (1 linha por município) | schema `gold`, `src/gold/`, `notebooks/03_gold.ipynb` |
| **Dashboard** | Apresentação interativa e só descritiva da Gold, em seis seções com apresentador (Introdução, Dados e ligações, H1, H2, H3 com o critério descritivo de cada hipótese, Municípios com ficha e tabela CSV) e filtros numa barra no topo | `src/dashboard/`, `make dashboard` |

## Como reproduzir

Requisitos: `make`, [`uv`](https://docs.astral.sh/uv/) (o `uv` instala o Python 3.12) e um servidor PostgreSQL
(padrão `localhost:5432`, usuário `postgres`; ver "Banco de dados" em [`lauda/README.md`](lauda/README.md)).

```bash
make setup      # cria .venv/ com as versões exatas de requirements.txt
cp .env.example .env  # preencha PGPASSWORD (a senha nunca vai para o código)
make db         # cria o banco saneamento_para no PostgreSQL
make all        # Bronze → Silver → Gold e os 3 notebooks (a Bronze versionada é pulada pelo sha256)
make reproduce  # refaz Silver e Gold do zero e compara com lauda/reproducao.json
make dashboard  # abre o dashboard em http://localhost:8501 (somente leitura da Gold; Ctrl+C encerra)
make test-all   # todos os testes
```

`make reproduce` deve terminar com "Reprodução idêntica" (hash global da Gold `f9bc7e65…b014f`). Instalação sem `uv`,
recoleta das fontes e como interpretar cada falha: [`lauda/README.md`](lauda/README.md).

## Qualidade

- `make test-all`: 1.727 testes passando, 0 falhas (2 pulados: testes de permissão que não se reproduzem como root), com um
  servidor PostgreSQL acessível (cada teste usa um banco temporário próprio).
- Cobertura de `src/`: 99 %. Testes de ponta a ponta recalculam tudo da Bronze com um oráculo independente do código.
- Cada camada foi especificada com OpenSpec e auditada por um revisor:
  [`lauda/auditoria/AUDITORIA_FINAL.md`](lauda/auditoria/AUDITORIA_FINAL.md) (aprovada, com ressalvas opcionais).

## Documentação

| Documento | Conteúdo |
|---|---|
| [`lauda/README.md`](lauda/README.md) | Instalação, comandos, estrutura do projeto e mapa dos documentos |
| [`lauda/01_objetivo_e_recorte.md`](lauda/01_objetivo_e_recorte.md) | Tema, justificativa, pergunta, hipóteses, limitação central e referências |
| [`lauda/02_datasets.md`](lauda/02_datasets.md) | Fontes de dados |
| [`lauda/03_arquitetura.md`](lauda/03_arquitetura.md) | Arquitetura do pipeline |
| [`lauda/04_modelagem_dados.md`](lauda/04_modelagem_dados.md) | Modelo e dicionário de dados da Silver e da Gold |
| [`lauda/05_transformacoes.md`](lauda/05_transformacoes.md) | O que cada camada faz com os dados |
| [`lauda/06_paralelismo.md`](lauda/06_paralelismo.md) | Paralelismo da coleta e ganho medido |
| [`lauda/07_testes.md`](lauda/07_testes.md) | Estratégia e resultados dos testes |
| [`lauda/08_resultados_gold.md`](lauda/08_resultados_gold.md) | Gold mapeada às hipóteses e análise seguinte |
| [`lauda/09_registro_decisoes.md`](lauda/09_registro_decisoes.md) | Registro de decisões (hipóteses operacionais) |
