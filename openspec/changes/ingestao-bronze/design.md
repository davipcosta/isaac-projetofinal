# Design

## Context

A estrutura, o `config.yaml` e o orquestrador vêm da change `setup-projeto`. As URLs e os códigos de tabela/categoria
foram verificados manualmente em 2026-12-01 (ver `CLAUDE.md`, seção Fontes). A maior requisição SIDRA (6803) tem 2.592 linhas de dados
(144 municípios × 18 categorias), muito abaixo do limite de 50 mil valores da API.

## Goals / Non-Goals

**Goals:** proveniência completa; reexecução barata (não rebaixar); paralelismo com ganho medido e sem efeito na saída.

**Non-Goals:** interpretar o conteúdo (tipos, símbolos `-`/`..`, textos "Não Calc."), descompactar o zip para a Silver
ou filtrar linhas. Tudo isso é da Silver. A Bronze não altera bytes.

## Decisions

1. **Plano de coleta como dados**: `plan_downloads(config) -> list[DownloadTask]` expande cada fonte (e cada `{ano}`) em
   tarefas imutáveis (`source_id`, `filename`, `url`, `format`, `expected_member`), ordenadas por (`source_id`, `filename`).
   O plano é puro e testável sem rede.
2. **Layout**: `data/bronze/<source_id>/<filename>` com nomes estáveis (`rc_obitos_2021.json`, `censo2022_agua.json`,
   `SINISA_Resultados_Ref2023.zip`, …). Manifesto único `data/bronze/manifest.json` (lista ordenada; chave lógica
   `source_id`+`filename`), regravado atomicamente ao fim da camada. *Alternativa:* partições por data de coleta
   (`.../coleta=2026-12-01/`), descartada porque a pergunta usa um corte fixo dos dados e reexecuções não devem
   multiplicar cópias; a data de coleta fica no manifesto.
3. **HTTP**: `requests.Session` por thread (sessões não são garantidamente thread-safe), `timeout` e `User-Agent`
   genérico do projeto vindos da config. Só GET (o gov.br responde 403 a HEAD). Retry próprio (sem dependência extra): no máximo `1 + max_retries`
   tentativas; repete em `ConnectionError`, `Timeout`, `ChunkedEncodingError` (transferência interrompida no meio: sem
   ela, uma resposta truncada seria tratada como erro permanente), 429, 5xx e checagem estrutural reprovada (ex.: HTML
   ou texto de erro com status 200); espera `min(backoff_max, backoff_base * 2**(tentativa-1))`, ou `Retry-After` no 429 quando
   presente (limitado a `backoff_max`); 4xx (exceto 429) falha na hora. Função de espera injetável para os testes.
4. **Escrita atômica**: grava em `<arquivo>.part` no mesmo diretório e faz `os.replace` só depois da checagem estrutural
   e do hash. Em erro, o `.part` é removido. Um `.part` deixado por uma execução anterior morta no meio da escrita
   (SIGKILL, queda de energia) é apagado pela thread principal no início de `collect`, antes do plano de pulos, com um
   `WARNING` por arquivo: assim nenhum `.part` sobra mesmo quando o arquivo é pulado ou falha nesta execução.
5. **Checagem estrutural** por formato: `sidra_json` (lista, primeiro item com chave `V`, ≥ 1 linha de dados),
   `json` (lista não vazia, para Localidades), `zip` (`zipfile.is_zipfile` + presença de `expected_member`). O conteúdo
   baixado nunca é executado; o zip não é extraído na Bronze.
6. **Paralelismo**: `ThreadPoolExecutor(max_workers=config.http.max_workers)` com `submit` por tarefa;
   `as_completed` coleta resultados/erros por tarefa; o resultado final é reordenado pela ordem do plano, o que torna o
   manifesto determinístico. Escolhido porque o trabalho é I/O (espera de rede); o GIL não limita. *Alternativa:*
   `asyncio`/`aiohttp`, descartada por acrescentar dependência sem ganho para 10 arquivos.
7. **Idempotência e manifesto**: antes de baixar, se o arquivo existe **e** tem entrada no manifesto com a mesma URL, o
   mesmo formato e sha256 igual ao do disco, a tarefa é marcada `skipped`; arquivo sem entrada, com hash divergente ou
   cuja URL/formato no `config.yaml` mudou é rebaixado (um arquivo de outra URL não é o arquivo que o config pede).
   Na leitura do manifesto, entrada malformada é ignorada e chave (`source_id`, `filename`) **repetida** descarta todas
   as entradas daquela chave (manifesto ambíguo → o arquivo é recoletado; valer a primeira ou a última seria
   arbitrário). Entradas antigas de arquivos fora do plano atual são mantidas se o arquivo continuar íntegro em disco. `--refresh` (`options.refresh`)
   força todos. As threads só devolvem resultados; **apenas a thread principal** monta e grava o manifesto (atômico, ao
   fim). Se a recoleta de um arquivo que já tinha versão válida falhar, o arquivo e a entrada antigos são mantidos e a
   falha é reportada. Membros de zip são comparados após normalização NFC. Cada arquivo gera uma linha de log
   (desfecho, bytes, duração) e há um resumo final.
8. **Benchmark**: `python -m src.bronze.benchmark` roda o plano completo em diretório temporário novo a cada execução
   (`TemporaryDirectory`, `refresh`), com 1 worker e com N workers, `benchmark.repetitions` (3) vezes cada,
   **alternando** sequencial e paralelo a cada repetição para que a variação da rede no tempo afete os dois modos; grava
   `data/benchmarks/bronze_download.json` (tempos de cada execução, medianas, tempo de cada arquivo, workers, speedup
   = razão das medianas, e o bloco `amdahl`: `slowest_file`, `slowest_file_median_s`, `other_files_sequential_median_s`,
   `serial_fraction`, `theoretical_max_speedup`, `parallel_time_over_slowest_file`) e loga o speedup com o caminho do
   JSON relativo à raiz. Faz ~60 requisições (6 coletas × 22,46 MB ≈ 135 MB), então não roda em `make test`. O zip do
   SINISA (~20 MB) domina o tempo e limita o speedup (Lei de Amdahl): o teto teórico é (Z + S) / Z (Z = zip, S = soma
   dos demais no sequencial). Como o tempo do zip varia entre execuções, `06_paralelismo.md` usa como ganho medido a
   mediana do tempo **fora do zip** (T − Z) em cada modo, com Z fixo na mediana, e compara com o teto.

9. **Notebooks de camada** (pedido da equipe): `notebooks/01_bronze.ipynb` é a "vitrine" da camada. Ele chama
   `src.bronze.run` e as funções de leitura do manifesto, e só exibe resultados. Toda a lógica fica em `src/`, onde é
   testada. O executor genérico `python -m src.utils.notebooks` (alvo `make notebooks`) lê a lista ordenada
   `notebooks.camadas` do `config.yaml`, executa cada um com `nbclient` (diretório de trabalho na raiz do projeto,
   timeout configurável), grava o notebook com as saídas e para no primeiro erro, com código ≠ 0. O kernel é o do
   `.venv`: o `KernelManager` usa um `KernelSpecManager(kernel_dirs=[])`, que só oferece o kernel nativo do `ipykernel`
   do interpretador atual (nenhum kernelspec global é usado nem registrado). Logs do Jupyter sem ruído: logger
   `traitlets` só a partir de `WARNING` (sem o aviso benigno "Could not destroy zmq context"), kernel lançado com
   `--IPKernelApp.log_level=ERROR` e erro de célula sem códigos de cor ANSI. As changes seguintes só acrescentam
   `02_silver.ipynb` e `03_gold.ipynb` à lista (nomes definidos: `notebooks/02_silver.ipynb`, `notebooks/03_gold.ipynb`).

10. **API do pacote**: `src/bronze/__init__.py` expõe só `run(config, options)` e **não** reexporta a função `collect`,
    para que `src.bronze.collect` seja sempre o submódulo (`import src.bronze.collect` devolve o módulo; a função é
    `src.bronze.collect.collect`).

11. **Bronze versionada** (decisão da equipe, registrada em `lauda/09_registro_decisoes.md`): `data/bronze/` (arquivos
    brutos e manifesto) entra no git; banco, logs, benchmarks e `*.part` continuam ignorados (`.gitignore`: `data/*`,
    `!data/bronze/`, `data/bronze/**/*.part`). Motivo: o IBGE pode revisar as séries e o gov.br republicar o zip; o
    repositório preserva os bytes exatos usados (reprodutibilidade byte a byte), e num clone novo `make run` só confere
    o sha256. Isso modifica o requisito "Dados fora do versionamento" da spec `execucao-pipeline` (delta nesta change).
    *Alternativa:* Git LFS, descartada por acrescentar dependência para ~21 MiB.

## Risks / Trade-offs

- [Portal gov.br lento ou fora do ar] → retry com backoff; falha isolada não perde os demais arquivos; reexecução só busca o que falta.
- [IBGE revisar a série do Registro Civil] → o manifesto guarda sha256 e data de coleta, os bytes ficam versionados no git; `--refresh` é explícito, nunca automático, e uma recoleta aparece como diff revisável.
- [Benchmark sensível à rede do momento] → mediana de 3 repetições e registro de data/hora; o documento apresenta o número como medição, não como garantia.
- [Muitos workers contra a API do IBGE] → padrão de 6 workers para 10 arquivos; configurável.
