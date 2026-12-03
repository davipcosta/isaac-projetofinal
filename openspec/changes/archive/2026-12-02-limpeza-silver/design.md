# Design

## Context

Entrada: os 10 arquivos da Bronze (`data/bronze/`, manifesto com sha256). A estrutura dos arquivos foi verificada em
2026-12-01 (ver `CLAUDE.md`). Hierarquia das categorias do Censo (metadados da API de agregados do IBGE):

- **6803 (água)**: 72129 Total → 72144 (rede geral, forma principal) [folha]; 72145 (tem ligação, usa outra forma) →
  72146–72152 [folhas]; 72153 (sem ligação) → 72154–72160 [folhas]. Folhas: 15.
- **6805 (esgoto)**: 46292 Total → 46290 (rede geral/pluvial ou fossa ligada) → 72110, 72111 [folhas]; 72112, 72113,
  92858, 72114, 72115, 92861 [folhas]. Folhas: 8.

### Esquema `silver` (coluna a coluna)

| Tabela | Colunas (tipo, restrições) | PK | FKs (todas com `CREATE INDEX` explícito) |
|---|---|---|---|
| `municipio` | `cod_municipio VARCHAR(7)` CHECK `15[0-9]{5}`; `nome_municipio VARCHAR NOT NULL` | `cod_municipio` | — |
| `forma_abastecimento_agua` | `cod_forma INTEGER`; `descricao VARCHAR NOT NULL UNIQUE`; `rede_geral_principal BOOLEAN NOT NULL` | `cod_forma` | — |
| `censo_domicilio_agua` | `cod_municipio VARCHAR(7)`; `cod_forma INTEGER`; `domicilios INTEGER NOT NULL CHECK (>= 0)` | (`cod_municipio`, `cod_forma`) | `cod_municipio` → `municipio`; `cod_forma` → `forma_abastecimento_agua` |
| `tipo_esgotamento` | `cod_tipo INTEGER`; `descricao VARCHAR NOT NULL UNIQUE`; `precario BOOLEAN NOT NULL` | `cod_tipo` | — |
| `censo_domicilio_esgoto` | `cod_municipio VARCHAR(7)`; `cod_tipo INTEGER`; `domicilios INTEGER NOT NULL CHECK (>= 0)` | (`cod_municipio`, `cod_tipo`) | `cod_municipio` → `municipio`; `cod_tipo` → `tipo_esgotamento` |
| `faixa_idade_obito` | `cod_faixa INTEGER`; `descricao VARCHAR NOT NULL UNIQUE`; `componente VARCHAR NOT NULL UNIQUE` CHECK IN (`neonatal_precoce`,`neonatal_tardio`,`pos_neonatal`); `idade_min_dias SMALLINT NOT NULL`; `idade_max_dias SMALLINT NOT NULL` CHECK (min <= max) | `cod_faixa` | — |
| `obito_infantil` | `cod_municipio VARCHAR(7)`; `ano SMALLINT` CHECK 2021–2023; `cod_faixa INTEGER`; `obitos INTEGER NOT NULL CHECK (>= 0)` | (`cod_municipio`, `ano`, `cod_faixa`) | `cod_municipio` → `municipio`; `cod_faixa` → `faixa_idade_obito` |
| `nascido_vivo` | `cod_municipio VARCHAR(7)`; `ano SMALLINT` CHECK 2021–2023; `nascidos_vivos INTEGER NOT NULL CHECK (>= 0)` | (`cod_municipio`, `ano`) | `cod_municipio` → `municipio` |
| `natureza_juridica` | `id_natureza SMALLINT`; `descricao VARCHAR NOT NULL UNIQUE` | `id_natureza` | — |
| `prestador_agua` | `id_prestador INTEGER`; `nome VARCHAR NOT NULL`; `sigla VARCHAR` (nulo permitido); `id_natureza SMALLINT NOT NULL`; `cod_municipio_sede VARCHAR(7)` (preenchido só para natureza Município/Autarquia); chave natural garantida por `CREATE UNIQUE INDEX ux_prestador_chave ON silver.prestador_agua (nome, COALESCE(cod_municipio_sede, ''))` (um `UNIQUE(nome, cod_municipio_sede)` comum aceitaria dois regionais com sede NULL) | `id_prestador` | `id_natureza` → `natureza_juridica`; `cod_municipio_sede` → `municipio` |
| `municipio_prestador_agua` | `cod_municipio VARCHAR(7)`; `id_prestador INTEGER`; `ano_referencia SMALLINT NOT NULL CHECK (= 2023)` | (`cod_municipio`, `id_prestador`, `ano_referencia`) | `cod_municipio` → `municipio`; `id_prestador` → `prestador_agua` |
| `sinisa_atendimento_agua` | `cod_municipio VARCHAR(7)`; `ano_referencia SMALLINT NOT NULL CHECK (= 2023)`; `pct_dom_atendidos DECIMAL(5,2)` CHECK 0–100 (nulo permitido); `status_calculo VARCHAR NOT NULL` | (`cod_municipio`, `ano_referencia`) | `cod_municipio` → `municipio` |

O ano do Censo (2022) não é coluna: as duas tabelas `censo_*` são, por definição, do Censo 2022 (constante
documentada no dicionário). `ano_referencia` fica nas tabelas do SINISA porque a fonte é anual e o ano identifica a
publicação usada.

**Índices:** `duckdb_indexes()` só lista índices criados com `CREATE INDEX`. Por isso o DDL cria um índice explícito
para **toda** coluna de FK, inclusive quando ela já é a primeira coluna de uma PK composta.

## Goals / Non-Goals

**Goals:** 3FN, integridade no banco, regras de limpeza explícitas e falhas ruidosas quando os dados contrariam o que
supomos (cada suposição é uma hipótese operacional verificada).

**Non-Goals:** taxas, percentuais por município, quartis e agrupamento de prestadores. Isso é Gold. Nenhuma imputação
de valores ausentes.

## Decisions

1. **Modelo (3FN)**: entidades de referência (`municipio`, `forma_abastecimento_agua`, `tipo_esgotamento`,
   `faixa_idade_obito`, `natureza_juridica`, `prestador_agua`) separadas dos fatos (`censo_domicilio_agua`,
   `censo_domicilio_esgoto`, `obito_infantil`, `nascido_vivo`, `municipio_prestador_agua`, `sinisa_atendimento_agua`).
   Nenhum atributo derivado é guardado: totais por município saem da soma das folhas, e as classificações
   (`rede_geral_principal`, `precario`, `componente`) ficam na entidade da categoria, não repetidas no fato. Os nomes
   de município vêm só de `municipio`; as fontes que repetem nomes são usadas apenas para conferência.
2. **Chaves**: as categorias usam o código oficial do SIDRA como PK natural (estável, rastreável até a fonte).
   `natureza_juridica.id_natureza` e `prestador_agua.id_prestador` são substitutas determinísticas, geradas por
   `ROW_NUMBER()` sobre a chave natural ordenada, e por isso têm o mesmo id em toda execução.
   **Chave natural do prestador:** o nome sozinho não identifica o prestador. Seis autarquias distintas se chamam
   "Serviço Autônomo de Água e Esgoto" (Baião, Cametá, Canaã dos Carajás, Curuçá, Gurupá, Primavera), e siglas como
   "PMA" e "SAAE" se repetem entre prefeituras. Regra:
   - natureza Município ou Autarquia (prestador local): chave = (nome normalizado, `cod_municipio_sede` = município atendido);
   - demais naturezas (regionais ou empresas): chave = nome normalizado, com `cod_municipio_sede` NULL.
   *Normalizado* significa: Unicode NFC, `strip` e espaços internos colapsados em um. Caixa e acentos são preservados.
   Grafias diferentes do mesmo prestador regional, se existirem, viram prestadores distintos e são listadas no
   relatório de qualidade (alerta) para decisão registrada.
3. **Tipos**: `cod_municipio VARCHAR(7)` com `CHECK (regexp_full_match(cod_municipio, '15[0-9]{5}'))`; contagens
   `INTEGER CHECK (>= 0)`; anos `SMALLINT CHECK (BETWEEN 2021 AND 2023)`; percentuais `DECIMAL(5,2) CHECK (BETWEEN 0 AND 100)`;
   textos `VARCHAR`; flags `BOOLEAN NOT NULL`.
4. **DDL em arquivo SQL versionado** (`src/silver/schema.sql`): `DROP SCHEMA IF EXISTS silver CASCADE` e criação em
   ordem de dependência, numa transação com a carga. Se algo falhar, nada fica pela metade. *Alternativa:* `CREATE OR
   REPLACE` por tabela, descartado por não lidar bem com FKs entre tabelas.
5. **Leitores por fonte** (`src/silver/readers/`): SIDRA JSON → DataFrame longo (ignora a linha 0 de cabeçalho, mapeia
   símbolos conforme `config.silver.sidra_simbolos`, falha em símbolo desconhecido); Localidades JSON → municípios;
   SINISA: abre o membro do zip direto da Bronze com `zipfile` + `openpyxl` (modo somente leitura, sem extrair para
   disco), aba `Atendimento`, cabeçalho na linha 8. Logo abaixo do cabeçalho há uma linha de unidades (código, UF e
   demais colunas vazias; "Percentual" nas colunas de indicador — não é totalmente vazia, ao contrário do que supúnhamos)
   e uma linha de rótulos técnicos (`cod_IBGE` …); na coluna de código há inteiros, um vazio e um texto (nenhum float
   no arquivo de 2026-12-01, mas o conversor aceita int, float integral e texto). O filtro UF = PA descarta essas
   linhas, e o código é normalizado (→ texto de 7 dígitos, sem preencher zeros) só depois do filtro. O conteúdo nunca
   é executado.
6. **Prestadores múltiplos**: `split(';')` em natureza, nome e sigla, com `strip`; se o número de partes divergir entre
   nome e natureza, falha (a sigla pode faltar; nesse caso fica NULL).
7. **Validações** (`src/silver/quality.py`), declaradas como lista de (nome, severidade, função SQL):
   - bloqueantes: 144 municípios; soma das folhas = total (água e esgoto) por município; cobertura 1.296/432 linhas;
     todo município do SINISA existe em `municipio`; nenhum percentual fora de 0–100;
   - bloqueante também: `cod_municipio_sede` preenchido ⇔ natureza ∈ {Município, Autarquia} (o CHECK não alcança outra tabela);
   - bloqueante também: soma dos três componentes = total "menos de 1 ano" em todo município e ano (verificado na
     exploração: diferença 0 em todos os casos);
   - alerta (só registram números, sem limiar): municípios sem prestador no SINISA (esperado: 28); prestadores
     regionais com nomes muito parecidos (possível grafia divergente); concordância entre a cobertura do Censo
     (% de domicílios na categoria 72144, a mesma medida de H1) e `sinisa_atendimento_agua.pct_dom_atendidos`
     (n de pares, Spearman, mediana de SINISA − Censo). É estatística descritiva para o registro de decisões, não um
     teste de aceitação.
   Totais de referência do SIDRA (72129, 46292, 5922) são lidos da Bronze só para validar e não são gravados.
   O relatório vai para `paths.reports` (diretório comum de relatórios do `config.yaml`, `data/reports`) com o nome
   `silver.relatorio_qualidade` (`silver_qualidade.json`): o mesmo arquivo da proposta (decisão 31 em `lauda/09`).
8. **Paralelismo**: nenhum na Silver. A carga total leva poucos segundos e é dominada pela leitura de uma planilha.
   A transformação é vetorizada (pandas/SQL do DuckDB). `ProcessPoolExecutor` foi avaliado e descartado: seria
   necessário dividir uma única planilha, e o custo de serializar os dados entre processos supera o ganho. A decisão e a
   medição do tempo da Silver vão para `lauda/06_paralelismo.md`.

## Risks / Trade-offs

- [Soma das folhas ≠ total em algum município (sigilo ou arredondamento do IBGE)] → validação bloqueante: o pipeline para e a decisão (aceitar diferença, usar total oficial como denominador) é registrada antes de seguir.
- [Faixas etárias não somarem "menos de 1 ano" numa recoleta futura] → validação bloqueante; o pipeline para e a decisão é registrada.
- [Layout do SINISA muda em nova publicação] → a Bronze guarda o zip com sha256; os nomes das colunas usadas estão na config, e a leitura falha com mensagem clara se faltar coluna.
