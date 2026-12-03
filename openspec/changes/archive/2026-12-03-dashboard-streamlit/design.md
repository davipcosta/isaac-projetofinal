# Design

## Context

As cinco changes anteriores estão arquivadas. A Gold tem 3 tabelas no grão município (`dim_municipio`,
`dim_tipo_prestador_agua`, `fato_saneamento_mortalidade`), com impressão digital versionada em `lauda/reproducao.json`.
O notebook `03_gold` apresenta os resultados de forma descritiva. Esta change acrescenta a geometria municipal ao
pipeline e um dashboard Streamlit que lê a Gold.

Fato verificado em 2026-12-03 (GET em diretório isolado):
`https://servicodados.ibge.gov.br/api/v3/malhas/estados/15?formato=application/vnd.geo%2Bjson&intrarregiao=municipio&qualidade=intermediaria`
responde 200, `application/vnd.geo+json`, 755.558 bytes, `FeatureCollection` com 144 features, cada uma com
`properties.codarea` de 7 dígitos (ex.: `1500107`); 137 geometrias `Polygon` e 7 `MultiPolygon`, coordenadas 2D,
anéis externos em sentido anti-horário (RFC 7946); extensão lon −58,898 a −46,062 e lat −9,841 a 2,591. A qualidade
`minima` tem 201.826 bytes.

## Goals / Non-Goals

**Goals:**
- Mapa coroplético dos 144 municípios no notebook e no dashboard, com a geometria passando por Bronze → Silver → Gold.
- Dashboard interativo, reexecutável com um comando, que mostra os mesmos números da Gold e do notebook.

**Non-Goals:**
- Testes estatísticos, modelos, linhas de tendência ou regressão (fora do escopo do enunciado).
- Novas métricas, agregações ou colunas analíticas na Gold além da geometria.
- Deploy público do dashboard (roda localmente com `make dashboard`).
- Bibliotecas geoespaciais pesadas (`geopandas`, `shapely`): o GeoJSON vai direto ao Plotly.

## Decisions

1. **Fonte `ibge_malha_municipal`** em `config.yaml` (`sources`), com `format: geojson`, `filename:
   ibge_malha_municipal.geojson`, agência, licença e página de documentação, como as demais. Qualidade
   `intermediaria`: o contorno fica legível no mapa do estado inteiro e o arquivo continua pequeno (~0,75 MB).
   *Alternativa:* `minima` (0,2 MB), descartada porque deforma os municípios pequenos da Região Metropolitana.
2. **Checagem estrutural `geojson`** (`src/bronze/checks.py`): JSON válido com `type = FeatureCollection` e lista
   `features` não vazia; caso contrário o arquivo é rejeitado e entra no retry, como os outros formatos.
3. **Silver `municipio_geometria`**:

   | Coluna | Tipo / restrição | Chave |
   |---|---|---|
   | `cod_municipio` | `VARCHAR(7)` | PK, FK → `municipio` (índice explícito) |
   | `geometria_geojson` | `VARCHAR NOT NULL` | |

   - O leitor usa só `json` da biblioteca padrão. `geometria_geojson` é o objeto `geometry` reserializado de forma
     canônica (`json.dumps(..., sort_keys=True, separators=(",", ":"))`), para a Gold e a impressão digital serem
     determinísticas.
   - Validações bloqueantes (com relatório e rollback, como as demais): exatamente uma feature por município de
     `silver.municipio` (nenhum código a mais, a menos ou repetido); tipo `Polygon` ou `MultiPolygon`; toda
     coordenada é par numérico finito dentro de uma caixa do Pará configurável (`silver.geometria.bbox`, lon −59,5 a
     −45,5 e lat −10,5 a 3,0, com folga). O código vem de `properties.codarea` (nome do campo no config).
   - Antes do `json.loads`, o tamanho do arquivo é conferido contra `silver.geometria.max_bytes` (10 MiB); o
     `json.loads` usa `parse_constant` que decodifica `NaN`/`Infinity`/`-Infinity` como `float` não finito, recusado
     depois pela validação de coordenadas nomeando a feature e o município (como `1e400`); a serialização canônica usa
     `allow_nan=False`. JSON aninhado a ponto de estourar a recursão do decodificador também é erro de formato.
   - A tabela separada (1:1 com `municipio`) se justifica em 3FN por ter fonte e proveniência próprias (registrar
     em `lauda/09`).
4. **Gold `dim_municipio.geometria_geojson`** (`VARCHAR NOT NULL`), copiada da Silver, com `COMMENT ON COLUMN`.
   É atributo do município, por isso fica na dimensão, sem tabela nova. O tipo VARCHAR já é aceito pela impressão
   digital. Uso no notebook: mapa coroplético da taxa pós-neonatal e das duas exposições (H1/H2).
5. **Dashboard** em `src/dashboard/`:
   - `data.py`: funções puras sobre a Gold (leitura em `read_only=True`, KPIs, taxas agregadas por quartil e por grupo
     como Σóbitos/ΣNV × 1.000 arredondadas no fim, filtros, ranking com desempate por `cod_municipio`, ficha do
     município, FeatureCollection do mapa). Abre a conexão, lê a Gold para DataFrames e fecha (cache com
     `st.cache_data` no app), para não segurar o lock do DuckDB e não impedir um `make run` com o dashboard aberto.
     Quartis e grupos são sempre os da Gold, mesmo com filtros: nada é recalculado. Nenhum cálculo no `app.py`.
   - Configuração trocável: `app.main(config_path)` recebe o caminho do `config.yaml` (padrão: o da raiz), usado
     pelos testes com `AppTest.from_function`; o script do Streamlit chama `main()` com o padrão ou com o caminho da
     variável de ambiente cujo nome é constante em `src/dashboard/`.
   - Mapa com `plotly` `go.Choropleth`/`px.choropleth` em projeção `geo` (`fitbounds="locations"`, fundo
     invisível), nunca `choropleth_map`/`mapbox`, que baixam tiles da internet. Com filtro ativo, municípios fora do
     filtro ficam em cinza, com contorno.
   - `.streamlit/config.toml` versionado: `browser.gatherUsageStats = false`, `server.address = "localhost"`,
     `server.headless = true` (sem telemetria e sem escutar em outras interfaces).
   - `app.py`: só monta a tela com Streamlit e Plotly. Consulta apenas `gold.*`, sem rede e sem escrita.
   - `make dashboard` = `.venv/bin/streamlit run src/dashboard/app.py` (caminho do banco vem do `config.yaml`,
     `paths.warehouse`). Sem banco ou sem esquema `gold`: mensagem orientando `make run`, sem stack trace.
   - Conteúdo: (a) cabeçalho com a pergunta e aviso "taxas registradas, leitura descritiva" com a limitação do
     sub-registro; (b) KPIs do Pará (nascidos vivos, óbitos pós-neonatais, taxa pós-neonatal agregada, taxa neonatal
     precoce agregada); (c) filtros na barra lateral: grupo de prestador e mínimo de nascidos vivos (oculta municípios
     com denominador pequeno, sem alterar a Gold); (d) mapa coroplético com métrica selecionável (taxa pós-neonatal,
     taxa neonatal precoce, % sem rede de água, % esgoto precário) e tooltip com nome, valores e NV; (e) abas H1, H2 e
     H3: barras das taxas agregadas por quartil (pós-neonatal e neonatal precoce lado a lado) ou por grupo (com o n
     de cada grupo em H3), dispersão exposição × taxa com tamanho = NV e o texto "Análise seguinte" extraído em
     tempo de execução dos parágrafos `**Análise seguinte (Hn):**` de `lauda/08_resultados_gold.md` (caminho no
     config); (f) ranking dos municípios por
     taxa; (g) ficha do município selecionado; (h) tabela filtrável com download CSV (sem a coluna de geometria); (i) rodapé com fontes,
     hash da impressão digital atual (`paths.reports`) e hash de referência de `lauda/reproducao.json`.
   - Textos fixos (rótulos das métricas, título, mínimo de NV padrão) ficam na seção `dashboard` do `config.yaml`.
6. **Testes do dashboard**: funções de `data.py` com pytest sobre Golds sintéticas; a tela com
   `streamlit.testing.v1.AppTest` (sem servidor nem navegador), conferindo que o app renderiza sem exceção, mostra
   os KPIs e responde aos filtros. Em `make test`, sobre um warehouse sintético; sobre a Gold real, marcado
   `integration`.
7. **Reprodutibilidade**: a nova coluna muda o hash da Gold. `lauda/reproducao.json` é regenerado **depois da
   implementação e antes de tester/reviewer**, a partir da execução sobre a Bronze versionada (11 arquivos, novo
   hash), e a troca de hash é registrada em `lauda/09`. Assim a referência nova também é auditada.

## Risks / Trade-offs

- [GeoJSON é dado não confiável] → só `json.loads`, teto de tamanho `silver.geometria.max_bytes` antes de ler,
  validação de tipo e de coordenadas (`NaN`/`Infinity` recusados nela, nomeando o município), nenhuma execução.
- [Mapa pesado no navegador] → qualidade intermediária (0,75 MB para 144 polígonos) e uma figura por vez.
- [Números do dashboard divergirem do notebook] → mesmas fórmulas em `data.py`, com teste comparando com o relatório
  da Gold e com os números de `lauda/08`.
- [Municípios pequenos com taxas extremas] → filtro de NV mínimo e tamanho do ponto proporcional ao NV; a Gold não é
  alterada.
- [Revisão da malha pelo IBGE] → como as outras fontes: Bronze versionada, `--refresh` explícito, `reproduce` acusa a
  mudança.
