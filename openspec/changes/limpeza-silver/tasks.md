# Tasks

## 1. Configuração e DDL

- [ ] 1.1 Acrescentar a seção `silver` ao `config.yaml` (mapa de símbolos SIDRA, categorias-folha de água e esgoto com descrição oficial e marcações `rede_geral_principal`/`precario`, códigos dos totais para validação, faixas etárias com componente e dias mín./máx., UF, aba/linha de cabeçalho/colunas usadas do SINISA, caminho do relatório) e carregá-la em `src/config.py`; verificar com teste que a config do repositório carrega e que categoria sem marcação gera `ConfigError`.
- [ ] 1.2 Escrever `src/silver/schema.sql` com as 12 tabelas exatamente como na tabela "Esquema silver" do `design.md` (PK, FK, NOT NULL, CHECK, `CREATE INDEX` explícito em toda coluna de FK); verificar com teste que aplica o DDL num banco temporário e confere `duckdb_constraints()`/`duckdb_indexes()` (cenário "Catálogo de restrições"), "FK órfã rejeitada" e "PK duplicada rejeitada".

## 2. Leitores e limpeza

- [ ] 2.1 Implementar a verificação da Bronze (existência + sha256 do manifesto) e o leitor de Localidades → `municipio`; verificar com testes de "Bronze ausente" e de normalização do código ("Código numérico sem zero à esquerda ou como inteiro").
- [ ] 2.2 Implementar o leitor SIDRA genérico (cabeçalho, símbolos, tipos) e as transformações do Censo (só folhas) e do Registro Civil (componentes e nascidos); verificar com fixtures para "Traço vira zero", "Símbolo inesperado", "Subtotal não é gravado" e "Município desconhecido".
- [ ] 2.3 Implementar o leitor do SINISA (membro do zip, aba, cabeçalho, filtro PA, separação de prestadores, ids determinísticos, indicador com status); verificar com uma planilha de fixture pequena (gerada no teste com openpyxl e zipada) para "Município fora do PA no SINISA", "Linhas técnicas abaixo do cabeçalho do SINISA", "Município com dois prestadores", "Partes desalinhadas", "Prestador regional atende vários municípios", "Autarquias homônimas são prestadores distintos", "Prestador regional repetido rejeitado", "Sede coerente com a natureza", "Normalização do nome", "Indicador não calculado" e "Indicador numérico".

## 3. Carga, validação e execução

- [ ] 3.1 Implementar `run(config, options)` da Silver (transação única: DDL + cargas em ordem de dependência) e `src/silver/quality.py` com as validações bloqueantes e de alerta do design e o relatório `data/reports/silver_qualidade.json`; verificar com testes de "Relatório gravado", "Validação bloqueante falha" e "Duas execuções seguidas".
- [ ] 3.2 Rodar `python -m src.pipeline --camadas silver` sobre a Bronze real e conferir o relatório: 144 municípios, 1.296 linhas de óbitos, 432 de nascidos, soma das folhas = total em água e esgoto, 116 municípios com prestador no SINISA, 56 prestadores (47 locais + 9 regionais) e 117 vínculos município–prestador; registrar no log o tempo da camada; verificar pelo relatório e por consultas no DuckDB.

## 4. Documentação

- [ ] 4.1 Preencher `lauda/04_modelagem_dados.md` (DER mermaid da Silver, dicionário de dados com tabela, coluna, tipo, descrição, chave PK/FK e restrições, justificativa da 3FN); verificar que cada tabela/coluna do dicionário existe no banco (consulta a `information_schema.columns`) e vice-versa.
- [ ] 4.2 Preencher a seção Silver de `lauda/05_transformacoes.md` (regras por fonte, incluindo as linhas técnicas do SINISA abaixo do cabeçalho, tratamento de símbolos e textos, o que foi descartado e por quê) e acrescentar a `lauda/09_registro_decisoes.md` as hipóteses operacionais da Silver com o resultado real verificado (no mínimo: traço = zero; folhas somam o total; componentes somam "menos de 1 ano"; prestadores múltiplos alinhados por posição; chave do prestador por nome não basta (autarquias homônimas) → chave com município-sede para prestadores locais; SEM no PA = COSANPA; concordância Censo (72144) × SINISA na cobertura de água, com os números do relatório; 28 municípios sem SINISA); registrar o tempo da Silver e a decisão de não paralelizar em `lauda/06_paralelismo.md`; verificar que os números citados batem com `data/reports/silver_qualidade.json`.

## 5. Notebook da camada

- [ ] 5.1 Criar `notebooks/02_silver.ipynb` (DER mermaid em markdown; execução da Silver via `src`; amostra e contagem de cada tabela; relatório de qualidade; para cada hipótese operacional da Silver, a consulta que a verifica e o resultado) e acrescentá-lo a `notebooks.camadas`; verificar com "Notebook da Silver executa" (`make notebooks`) e "Sem lógica de limpeza duplicada" (teste que inspeciona as células).

## Workflow follow-up

- Tester escreve/roda a suíte da change; reviewer audita e grava `lauda/auditoria/AUDITORIA_limpeza-silver.md`.
- Archive somente após ✅ do reviewer.
