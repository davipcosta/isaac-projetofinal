# Tasks

## 1. Bronze: malha municipal

- [x] 1.1 Declarar a fonte `ibge_malha_municipal` em `config.yaml` (`sources`, `format: geojson`, URL da API de malhas v3 com `qualidade=intermediaria`, arquivo, órgão, licença, página) e implementar a checagem estrutural `geojson` em `src/bronze/checks.py`; verificar com os testes de "Conjunto completo de fontes" (11 arquivos), "GeoJSON da malha válido" e "GeoJSON da malha inválido".
- [x] 1.2 Coletar com `.venv/bin/python -m src.pipeline --camadas bronze` (só o arquivo novo é baixado; os 10 existentes são pulados pelo sha256) e versionar `data/bronze/ibge_malha_municipal/` com o manifesto atualizado; verificar com `git status` (só o arquivo novo e o manifesto mudam) e a contagem de 144 features.
- [x] 1.3 Atualizar `notebooks/01_bronze.ipynb` (prévia do GeoJSON como features × propriedades, sem imprimir coordenadas); verificar com "Notebook da Bronze executa" e `make notebooks`.

## 2. Silver: geometria

- [x] 2.1 Acrescentar `silver.municipio_geometria` ao `schema.sql` (PK, FK, índice), o leitor da malha (só `json`, teto de bytes antes de ler, `NaN`/`Infinity` rejeitados, serialização canônica), as regras `silver.geometria` no `config.yaml` (campo do código, tipos aceitos, caixa do Pará, `max_bytes`) e as validações bloqueantes; verificar com os testes de "Uma geometria por município", "Município sem geometria ou código a mais", "Geometria inválida", "Malha acima do teto", "Serialização canônica" e "Catálogo de restrições" (13 tabelas).
- [x] 2.2 Atualizar `notebooks/02_silver.ipynb` (DER com `municipio_geometria`, amostra com a geometria truncada, evidência das hipóteses da malha em `lauda/09`, contagens de tabelas e arquivos corretas); verificar com "Notebook da Silver executa" e `make notebooks`.

## 3. Gold: coluna de geometria e mapa no notebook

- [x] 3.1 Acrescentar `geometria_geojson` a `gold.dim_municipio` (DDL, `COMMENT ON COLUMN`, carga) e o mapa coroplético ao `notebooks/03_gold.ipynb`; atualizar o mapa coluna → hipótese de `lauda/08` e o dicionário de `lauda/04`; verificar com "Tabelas da Gold" (16 colunas), "Mapa no notebook", "Colunas rastreáveis", "Dicionário com fonte única" e `make notebooks`.

## 4. Dashboard

- [x] 4.1 Acrescentar `streamlit` e `plotly` ao `pyproject.toml` e recompilar `requirements.txt` com versões exatas; criar a seção `dashboard` no `config.yaml`, o `.streamlit/config.toml` (sem telemetria, só `localhost`, headless) e o alvo `make dashboard`; verificar com `make setup` e o teste de paridade do Makefile.
- [x] 4.2 Implementar `src/dashboard/data.py` (leitura somente leitura da Gold com conexão fechada após a leitura, KPIs, taxas agregadas por quartil e grupo, filtros sem recalcular quartis/grupos, ranking com desempate por código, ficha, FeatureCollection do mapa, extração da "Análise seguinte" de `lauda/08`); verificar com os testes de "KPIs do Pará", "Taxas por quartil e por grupo", "Filtro não altera a Gold", "Mapa com os 144 municípios", "Ficha do município" e "Download da tabela".
- [x] 4.3 Implementar `src/dashboard/app.py` (`main(config_path)`) com o conteúdo do design (aviso, KPIs, filtros, mapa em projeção `geo`, abas H1–H3 com contraste, n por grupo e "Análise seguinte", ranking, ficha, tabela com CSV, rodapé com fontes e hashes); verificar com "Renderização sem erro", "Banco ausente", "Somente Gold", "Contraste neonatal precoce em H1 e H2", "Sem inferência" e "Aviso e análise seguinte" via `AppTest.from_function` (warehouse sintético em `make test`; Gold real marcado `integration`), e com uma captura de tela do app rodando localmente (conferindo que o preenchimento do mapa não sai invertido).

## 5. Reprodutibilidade e documentação

- [x] 5.1 Atualizar `lauda/02` (nova fonte com link, data de acesso, licença, volume e limitações), `03` (componente dashboard), `05`, `06` (contagem de arquivos), `07`, `08` (mapa e dashboard), `09` (hipóteses operacionais da malha, da tabela 1:1 e do dashboard; nota de que o "Resumo final" da auditoria final citava 10 arquivos), `lauda/README.md`, `README.md` (`make dashboard`) e os comentários do `config.yaml` que citam "10 arquivos"; verificar conferindo os números contra a Bronze e o banco.
- [x] 5.2 Depois da implementação e antes de tester/reviewer, regenerar `lauda/reproducao.json` a partir da execução sobre a Bronze versionada (11 arquivos, novo hash da Gold), registrar a troca de hash em `lauda/09` e atualizar o hash citado na documentação; verificar com "Referência coerente com a execução", "Clone novo reproduz a referência" (11 pulados) e `make reproduce`.

## Workflow follow-up

- Tester escreve/roda a suíte da change, inclusive ajustando os testes existentes que fixam 10 arquivos, 6 fontes, 12 tabelas, 15 colunas ou "10 pulados"; reviewer audita e grava `lauda/auditoria/AUDITORIA_dashboard-streamlit.md`.
- A tabela de fontes do `CLAUDE.md` é atualizada pelo orquestrador (decisão do usuário de incluir o mapa).
- Archive somente após veredito ✅ ou ⚠️ sem ❌; conferir no archive que o `## Purpose` da spec `dashboard` não fica "TBD".
