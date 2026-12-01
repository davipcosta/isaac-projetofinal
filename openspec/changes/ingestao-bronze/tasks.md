# Tasks

## 1. Configuração das fontes

- [ ] 1.1 Acrescentar ao `config.yaml` a seção `sources` com as 6 fontes (id, órgão, descrição, URL ou modelo com `{ano}`, anos, formato `sidra_json`/`json`/`zip`, membro esperado do zip com o caminho completo, licença/termos, link da página da fonte) `http.user_agent`/`http.backoff_max` e `paths.benchmarks` (passando o `Makefile` a usar o mesmo caminho); validar que os 6 ids de fonte exigidos existem; estender `src/config.py` para carregá-las e validá-las; verificar com teste que a config do repositório carrega, que fonte sem URL gera `ConfigError` e o cenário "Membro configurado confere com o zip real".
- [ ] 1.2 Implementar `plan_downloads(config)` (tarefas imutáveis, ordenadas, expansão por ano); verificar com testes dos cenários "Expansão por ano" e "Conjunto completo de fontes".

## 2. Utilitários de I/O

- [ ] 2.1 Implementar em `src/utils/` o download com retry e backoff (sessão por thread, timeout, 429/5xx/conexão repetem, 4xx não, espera injetável) e logging de cada nova tentativa; verificar com testes com respostas simuladas para "Falha transitória", "Limite de tentativas", "Erro de cliente não é repetido", 429 com `Retry-After` e resposta 200 reprovada na checagem estrutural (repetida).
- [ ] 2.2 Implementar sha256 de arquivo/bytes e escrita atômica (`.part` + `os.replace`); verificar com testes de "Integridade do arquivo gravado" e "Gravação atômica".
- [ ] 2.3 Implementar as checagens estruturais `sidra_json`, `json` e `zip`; verificar com fixtures pequenas para "JSON do SIDRA válido", "Resposta inválida do SIDRA" e "Zip do SINISA sem o membro esperado".

## 3. Camada Bronze

- [ ] 3.1 Implementar a coleta paralela (`ThreadPoolExecutor`, erro isolado por tarefa, resultado reordenado pelo plano), o manifesto ordenado e o `run(config, options)` da camada, honrando `options.refresh` (flag já existente no orquestrador); verificar com testes de "Paralelo igual ao sequencial", "Falha definitiva de um arquivo", "Segunda execução", "Arquivo corrompido localmente", "Recoleta forçada", "Arquivo sem entrada no manifesto", "Recoleta falha com versão anterior válida" e "Log de uma coleta com um arquivo pulado" (com `caplog` e servidor/sessão simulados, sem rede).
- [ ] 3.2 Rodar `python -m src.pipeline --camadas bronze` de verdade, conferir os 10 arquivos e o manifesto, e rodar de novo para confirmar que nada é rebaixado; verificar pelo log e por `data/bronze/manifest.json`.

## 4. Paralelismo medido e documentação

- [ ] 4.1 Implementar `python -m src.bronze.benchmark` (1 worker × N workers, 3 repetições, mediana, diretório temporário, resultado em `data/benchmarks/bronze_download.json` com tempo por arquivo); verificar rodando o comando, conferindo o arquivo gerado e que `make test` não o executa.
- [ ] 4.2 Preencher `lauda/06_paralelismo.md` (onde há paralelismo, por que threads e não processos, workers, retry/backoff, garantia de ordem e não duplicação, tabela com os tempos medidos e speedup, tempo de cada arquivo, discussão do teto pela Lei de Amdahl dado o zip do SINISA, data/hora da medição) com os números reais do benchmark; verificar que os números batem com `data/benchmarks/bronze_download.json`.
- [ ] 4.3 Preencher `lauda/02_datasets.md` para cada fonte (fonte e órgão, link, data de acesso do manifesto, licença/termos, período, granularidade, volume em linhas × colunas medido nos arquivos brutos — por arquivo/ano no SIDRA e, no SINISA, a aba `Atendimento` inteira (Brasil) e as linhas do PA —, onde os dados ficam (`data/bronze/<fonte>/`, manifesto, URL), como as fontes se conectam pelo código IBGE de 7 dígitos, o que cada uma não mostra, limitações, incluindo sub-registro do Registro Civil e a decisão de não usar DATASUS e o módulo de esgoto do SINISA); preencher a seção Bronze de `lauda/05_transformacoes.md` (o que a Bronze faz e não faz); acrescentar ao `lauda/09_registro_decisoes.md` as decisões da Bronze (ex.: lugar de residência × ocorrência; triênio 2021–2023; um arquivo por ano); verificar que os números citados batem com os arquivos.

## 5. Notebook da camada

- [ ] 5.1 Criar `src/utils/notebooks.py` (executor nbclient com lista `notebooks.camadas` e `notebooks.timeout` no `config.yaml`, para no primeiro erro com código ≠ 0) e o alvo `make notebooks`; verificar com testes de "Notebook com erro interrompe a execução" (notebook sintético em `tmp_path`).
- [ ] 5.2 Criar `notebooks/01_bronze.ipynb` (markdown explicando cada fonte e a ligação com as hipóteses; execução da Bronze via `src`; manifesto como tabela; prévia e volume de cada arquivo; resultado do benchmark se existir) e acrescentá-lo a `notebooks.camadas`; verificar com "Notebook da Bronze executa" (rodando `make notebooks`) e "Sem lógica duplicada no notebook" (teste que inspeciona as células).

## 6. Correções da auditoria e Bronze versionada

- [ ] 6.1 Remover `.part` residuais no início de `collect` e tratar chave repetida no manifesto como não confiável (recoleta do arquivo); verificar com os cenários "Resíduo de execução interrompida" e "Chave repetida no manifesto".
- [ ] 6.2 Não reexportar a função `collect` em `src/bronze/__init__.py`; declarar `jupyter-client` em `pyproject.toml` (com `requirements.txt` recompilado e idêntico nas versões); tirar o ruído dos logs do executor de notebooks (ANSI, `traitlets`, kernel) e logar o caminho do benchmark relativo à raiz; verificar com `make test` e `make notebooks`.
- [ ] 6.3 Versionar `data/bronze/` (exceto `*.part`) com o delta de `execucao-pipeline` ("Dados gerados em data/ com a Bronze versionada"), registrar a decisão em `lauda/09_registro_decisoes.md` e alinhar a documentação (`lauda/02`, `03`, `05`, `06`, `09`, README); verificar com os cenários "data/ ignorado" e "Bronze versionada sem arquivos temporários" e com `openspec validate ingestao-bronze --strict`.

## Workflow follow-up

- Tester escreve/roda a suíte da change; reviewer audita e grava `lauda/auditoria/AUDITORIA_ingestao-bronze.md`.
- Archive somente após ✅ do reviewer.
