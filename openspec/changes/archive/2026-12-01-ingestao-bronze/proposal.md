# Proposal

## Why

A camada Bronze precisa guardar os dados exatamente como vieram das fontes, com fonte, data de coleta e formato
registrados, de forma reexecutável. Sem ela não há como provar que a Silver e a Gold derivam das fontes oficiais nem
refazer o caminho. As três fontes (IBGE Censo 2022, IBGE Registro Civil, SINISA/Ministério das Cidades) somam dez
arquivos independentes, um caso típico de I/O em que o download paralelo traz ganho real.

## What Changes

- Declaração das fontes em `config.yaml` (id, órgão, URL ou modelo de URL com `{ano}`, anos, formato, licença), sem nada fixo no código:
  - `ibge_municipios` (API de Localidades, municípios do PA);
  - `censo2022_agua` (SIDRA 6803) e `censo2022_esgoto` (SIDRA 6805);
  - `rc_obitos` (SIDRA 2654, 2021–2023, um arquivo por ano) e `rc_nascidos` (SIDRA 2612, 2021–2023, um arquivo por ano);
  - `sinisa2023` (zip dos Resultados SINISA ano-ref. 2023).
- Coleta paralela com `ThreadPoolExecutor` (workers configuráveis), retry com backoff exponencial, erro isolado por arquivo e ordem de resultados determinística.
- Gravação atômica dos bytes brutos em `data/bronze/<fonte>/` e manifesto `data/bronze/manifest.json` com URL, data/hora UTC da coleta, sha256, tamanho e formato de cada arquivo.
- Idempotência: arquivo já coletado e íntegro (sha256 confere com o manifesto) não é baixado de novo; `--refresh` força a recoleta.
- Checagem estrutural mínima na chegada (JSON do SIDRA com cabeçalho, zip com o membro esperado), sem alterar os bytes.
- Medição de tempo sequencial × paralelo documentada em `lauda/06_paralelismo.md`.
- Notebook `notebooks/01_bronze.ipynb` (executa a Bronze pelo código de `src/` e mostra manifesto, prévias e volumes) e
  executor genérico de notebooks de camada (`make notebooks`), a pedido da equipe: cada camada é lida em formato de notebook.
- `data/bronze/` (arquivos brutos e manifesto) passa a ser **versionado** no git, exceto `*.part`, para preservar os bytes
  exatos coletados (decisão da equipe); banco, logs e benchmarks continuam fora do git.
- `lauda/02_datasets.md` preenchido (fonte, órgão, link, data de acesso, licença, período, granularidade, volume, limitações) e primeiras entradas do registro de decisões.

## Capabilities

### New Capabilities
- `ingestao-bronze`: coleta reexecutável e rastreável dos arquivos brutos das fontes oficiais para a camada Bronze.

### Modified Capabilities
- `execucao-pipeline`: o requisito "Dados fora do versionamento" passa a "Dados gerados em data/ com a Bronze versionada"
  (`data/bronze/` versionado, exceto `*.part`; banco, logs e benchmarks ignorados).

## Impact

- Novos módulos em `src/bronze/` e `src/utils/` (HTTP com retry, hash, escrita atômica).
- `config.yaml` ganha a seção `sources`.
- `python -m src.pipeline --camadas bronze` passa a acessar a rede (IBGE e gov.br). Testes unitários continuam offline (mocks).
- Volume em disco: ~21 MB (o zip do SINISA domina), também versionado no repositório.
- `.gitignore`: `data/*`, `!data/bronze/`, `data/bronze/**/*.part` (em vez de `data/`).
