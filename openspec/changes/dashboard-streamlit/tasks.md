# Tasks

## 1. Bronze: malha municipal

- [ ] 1.1 Declarar a fonte `ibge_malha_municipal` em `config.yaml` (`sources`, `format: geojson`, URL da API de malhas v3 com `qualidade=intermediaria`, arquivo, órgão, licença, página) e implementar a checagem estrutural `geojson` em `src/bronze/checks.py`; verificar com os testes de "Conjunto completo de fontes" (11 arquivos), "GeoJSON da malha válido" e "GeoJSON da malha inválido".
- [ ] 1.2 Coletar com `make run` (só o arquivo novo é baixado; os 10 existentes são pulados pelo sha256) e versionar `data/bronze/ibge_malha_municipal/` com o manifesto atualizado; verificar com `git status` (só o arquivo novo e o manifesto mudam) e a contagem de 144 features.

## 2. Silver: geometria

- [ ] 2.1 Acrescentar `silver.municipio_geometria` ao `schema.sql` (PK, FK, índice), o leitor da malha (só `json`, serialização canônica), as regras `silver.geometria` no `config.yaml` (campo do código, tipos aceitos, caixa do Pará) e as validações bloqueantes; verificar com os testes de "Uma geometria por município", "Município sem geometria ou código a mais", "Geometria inválida", "Serialização canônica" e "Catálogo de restrições" (13 tabelas).

## 3. Gold: coluna de geometria e mapa no notebook

- [ ] 3.1 Acrescentar `geometria_geojson` a `gold.dim_municipio` (DDL, `COMMENT ON COLUMN`, carga) e o mapa coroplético ao `notebooks/03_gold.ipynb`; atualizar o mapa coluna → hipótese de `lauda/08` e o dicionário de `lauda/04`; verificar com "Tabelas da Gold" (16 colunas), "Mapa no notebook", "Colunas rastreáveis", "Dicionário com fonte única" e `make notebooks`.

## 4. Dashboard

- [ ] 4.1 Acrescentar `streamlit` e `plotly` ao `pyproject.toml` e recompilar `requirements.txt` com versões exatas; criar a seção `dashboard` no `config.yaml` e o alvo `make dashboard`; verificar com `make setup` e o teste de paridade do Makefile.
- [ ] 4.2 Implementar `src/dashboard/data.py` (leitura somente leitura da Gold, KPIs, taxas agregadas por quartil e grupo, filtros, ranking, ficha, FeatureCollection do mapa); verificar com os testes de "KPIs do Pará", "Taxas por quartil e por grupo", "Filtro não altera a Gold", "Mapa com os 144 municípios", "Ficha do município" e "Download da tabela".
- [ ] 4.3 Implementar `src/dashboard/app.py` com o conteúdo do design (aviso, KPIs, filtros, mapa, abas H1–H3 com contraste e "Análise seguinte", ranking, ficha, tabela com CSV, rodapé com fontes e hash); verificar com "Renderização sem erro", "Banco ausente", "Somente Gold", "Contraste neonatal precoce em H1 e H2", "Sem inferência" e "Aviso e análise seguinte" (via `AppTest`), e com uma captura de tela do app rodando localmente.

## 5. Reprodutibilidade e documentação

- [ ] 5.1 Atualizar `lauda/02` (nova fonte com link, data de acesso, licença, volume e limitações), `03` (componente dashboard), `05`, `08` (mapa e dashboard), `09` (hipóteses operacionais da malha e do dashboard), `lauda/README.md` e `README.md` (`make dashboard`); verificar conferindo os números contra a Bronze e o banco.
- [ ] 5.2 Depois da auditoria aprovada, regenerar `lauda/reproducao.json` (11 arquivos da Bronze, novo hash da Gold) e atualizar o hash citado na documentação; verificar com "Clone novo reproduz a referência" (11 pulados) e `make reproduce`.

## Workflow follow-up

- Tester escreve/roda a suíte da change; reviewer audita e grava `lauda/auditoria/AUDITORIA_dashboard-streamlit.md`.
- A tabela de fontes do `CLAUDE.md` é atualizada pelo orquestrador (decisão do usuário de incluir o mapa).
- Archive somente após veredito ✅ ou ⚠️ sem ❌.
