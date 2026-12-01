# Tasks

## 1. Configuração e DDL

- [ ] 1.1 Acrescentar a seção `gold` ao `config.yaml` (grupos de prestador com ids 1–5, descrição e regra de natureza jurídica; multiplicador 1.000; número de quantis 4; caminho do relatório) e carregá-la em `src/config.py`; verificar com teste que a config do repositório carrega e que grupo sem id gera `ConfigError`.
- [ ] 1.2 Escrever `src/gold/schema.sql` com as 3 tabelas exatamente como na tabela "Esquema gold" do `design.md` (PK, FKs, NOT NULL, CHECK, `CREATE INDEX` explícito nas duas FKs do fato, `COMMENT ON COLUMN` em toda coluna); verificar com o teste do cenário "Tabelas da Gold".

## 2. Carga e validação

- [ ] 2.1 Implementar a carga da Gold (`run(config, options)`): dimensões, exposições, quartis, contagens/taxas do triênio e grupo de prestador, a partir da Silver; verificar com testes sobre uma Silver sintética pequena para "Percentual de água", "Percentual de esgoto", "Taxa pós-neonatal", "Arredondamento de taxa não exata", "Sem nascidos vivos", "Sociedade de economia mista que não é a COSANPA", "Município sem SINISA", "Município com dois prestadores", "Natureza jurídica não mapeada" e "Quartis balanceados e determinísticos".
- [ ] 2.2 Implementar as validações da Gold e o relatório `data/reports/gold_qualidade.json`; verificar com testes de "Uma linha por município", "Conservação de totais", "Reconstrução idempotente", "Relatório da Gold" e "Contagem por grupo" (este último como teste de integração).
- [ ] 2.3 Rodar `python -m src.pipeline --camadas silver gold` sobre a Bronze real e conferir o relatório e amostras do fato (ordens de grandeza, extremos, distribuição por grupo de prestador); verificar por consulta no DuckDB.

## 3. Notebook

- [ ] 3.1 Criar `notebooks/03_gold.ipynb` (pergunta e hipóteses; tabelas da Gold; dicionário lido de `duckdb_columns()`; mapa hipótese → tabela/colunas; por hipótese, os gráficos do design — inclusive a dispersão neonatal precoce de contraste, a tabela dos 5 municípios extremos com nome e o n por grupo em H3 — e a "Análise seguinte"; escopo do critério de H3; limitações, incluindo sub-registro) e acrescentá-lo a `notebooks.camadas`; verificar com "Execução sem erro" (rodando `make notebooks`) e "Somente Gold" (teste que inspeciona o código das células).

## 4. Documentação

- [ ] 4.1 Preencher `lauda/08_resultados_gold.md` (para cada tabela: pergunta que responde; mapa coluna → hipótese → gráfico/tabela do notebook; o que a Gold mostra descritivamente para H1–H3 com os números reais; análise seguinte por hipótese), acrescentar a Gold ao DER e ao dicionário de `lauda/04_modelagem_dados.md`, preencher a seção Gold de `lauda/05_transformacoes.md` e registrar as hipóteses operacionais da Gold em `lauda/09_registro_decisoes.md` (ex.: soma do triênio; desempate dos quartis; grupo "mais de um prestador"; NV = 0); verificar com os testes dos cenários "Colunas rastreáveis" e "Dicionário com fonte única" e conferindo os números contra o banco.

## Workflow follow-up

- Tester escreve/roda a suíte da change; reviewer audita (inclusive "nada sem uso") e grava `lauda/auditoria/AUDITORIA_agregacao-gold.md`.
- Archive somente após ✅ do reviewer.
