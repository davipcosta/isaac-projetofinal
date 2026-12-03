# Design

## Context

As cinco changes anteriores estão arquivadas. A Gold tem 3 tabelas no grão município (`dim_municipio`,
`dim_tipo_prestador_agua`, `fato_saneamento_mortalidade`), com impressão digital versionada em `lauda/reproducao.json`.
O notebook `03_gold` apresenta os resultados de forma descritiva. Esta change acrescenta a geometria municipal ao
pipeline e um dashboard Streamlit que lê a Gold.

Fato verificado em 2026-12-03 (GET em diretório isolado):
`https://servicodados.ibge.gov.br/api/v3/malhas/estados/15?formato=application/vnd.geo%2Bjson&intrarregiao=municipio&qualidade=intermediaria`
responde 200, `application/vnd.geo+json`, 755.558 bytes, `FeatureCollection` com 144 features, cada uma com
`properties.codarea` de 7 dígitos (ex.: `1500107`) e geometria `Polygon`. A qualidade `minima` tem 201.826 bytes.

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
     coordenada é par numérico dentro de uma caixa do Pará configurável (`silver.geometria.bbox`, aprox. lon −59,0 a
     −46,0 e lat −10,0 a 2,7, com folga). O código vem de `properties.codarea` (nome do campo no config).
4. **Gold `dim_municipio.geometria_geojson`** (`VARCHAR NOT NULL`), copiada da Silver, com `COMMENT ON COLUMN`.
   É atributo do município, por isso fica na dimensão, sem tabela nova. O tipo VARCHAR já é aceito pela impressão
   digital. Uso no notebook: mapa coroplético da taxa pós-neonatal e das duas exposições (H1/H2).
5. **Dashboard** em `src/dashboard/`:
   - `data.py`: funções puras sobre a Gold (leitura em `read_only=True`, KPIs, taxas agregadas por quartil e por grupo
     como Σóbitos/ΣNV × 1.000 arredondadas no fim, filtros, ranking, ficha do município, FeatureCollection do mapa).
     Nenhum cálculo no `app.py`.
   - `app.py`: só monta a tela com Streamlit e Plotly. Consulta apenas `gold.*`, sem rede e sem escrita.
   - `make dashboard` = `.venv/bin/streamlit run src/dashboard/app.py` (caminho do banco vem do `config.yaml`,
     `paths.warehouse`). Sem banco ou sem esquema `gold`: mensagem orientando `make run`, sem stack trace.
   - Conteúdo: (a) cabeçalho com a pergunta e aviso "taxas registradas, leitura descritiva" com a limitação do
     sub-registro; (b) KPIs do Pará (nascidos vivos, óbitos pós-neonatais, taxa pós-neonatal agregada, taxa neonatal
     precoce agregada); (c) filtros na barra lateral: grupo de prestador e mínimo de nascidos vivos (oculta municípios
     com denominador pequeno, sem alterar a Gold); (d) mapa coroplético com métrica selecionável (taxa pós-neonatal,
     taxa neonatal precoce, % sem rede de água, % esgoto precário) e tooltip com nome, valores e NV; (e) abas H1, H2 e
     H3: barras das taxas agregadas por quartil (pós-neonatal e neonatal precoce lado a lado) ou por grupo, dispersão
     exposição × taxa com tamanho = NV e o texto "Análise seguinte" de `lauda/08`; (f) ranking dos municípios por
     taxa; (g) ficha do município selecionado; (h) tabela filtrável com download CSV; (i) rodapé com fontes e hash
     da Gold de `lauda/reproducao.json`.
   - Textos fixos (rótulos das métricas, título, mínimo de NV padrão) ficam na seção `dashboard` do `config.yaml`.
6. **Testes do dashboard**: funções de `data.py` com pytest sobre Golds sintéticas; a tela com
   `streamlit.testing.v1.AppTest` (sem servidor nem navegador), conferindo que o app renderiza sem exceção, mostra
   os KPIs e responde aos filtros.
7. **Reprodutibilidade**: a nova coluna muda o hash da Gold. `lauda/reproducao.json` é regenerado depois da auditoria
   desta change e passa a listar os 11 arquivos da Bronze.

## Risks / Trade-offs

- [GeoJSON é dado não confiável] → só `json.loads`, validação de tipo e de coordenadas, nenhuma execução; tamanho
  limitado pelo teto de leitura já existente.
- [Mapa pesado no navegador] → qualidade intermediária (0,75 MB para 144 polígonos) e uma figura por vez.
- [Números do dashboard divergirem do notebook] → mesmas fórmulas em `data.py`, com teste comparando com o relatório
  da Gold e com os números de `lauda/08`.
- [Municípios pequenos com taxas extremas] → filtro de NV mínimo e tamanho do ponto proporcional ao NV; a Gold não é
  alterada.
- [Revisão da malha pelo IBGE] → como as outras fontes: Bronze versionada, `--refresh` explícito, `reproduce` acusa a
  mudança.
