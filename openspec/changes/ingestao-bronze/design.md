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
   tentativas; repete em `ConnectionError`, `Timeout`, 429, 5xx e checagem estrutural reprovada (ex.: HTML ou texto de
   erro com status 200); espera `min(backoff_max, backoff_base * 2**(tentativa-1))`, ou `Retry-After` no 429 quando
   presente (limitado a `backoff_max`); 4xx (exceto 429) falha na hora. Função de espera injetável para os testes.
4. **Escrita atômica**: grava em `<arquivo>.part` no mesmo diretório e faz `os.replace` só depois da checagem estrutural
   e do hash. Em erro, o `.part` é removido.
5. **Checagem estrutural** por formato: `sidra_json` (lista, primeiro item com chave `V`, ≥ 1 linha de dados),
   `json` (lista não vazia, para Localidades), `zip` (`zipfile.is_zipfile` + presença de `expected_member`). O conteúdo
   baixado nunca é executado; o zip não é extraído na Bronze.
6. **Paralelismo**: `ThreadPoolExecutor(max_workers=config.http.max_workers)` com `submit` por tarefa;
   `as_completed` coleta resultados/erros por tarefa; o resultado final é reordenado pela ordem do plano, o que torna o
   manifesto determinístico. Escolhido porque o trabalho é I/O (espera de rede); o GIL não limita. *Alternativa:*
   `asyncio`/`aiohttp`, descartada por acrescentar dependência sem ganho para 10 arquivos.
7. **Idempotência e manifesto**: antes de baixar, se o arquivo existe **e** tem entrada no manifesto com sha256 igual, a
   tarefa é marcada `skipped`; arquivo sem entrada ou com hash divergente é rebaixado. `--refresh` (`options.refresh`)
   força todos. As threads só devolvem resultados; **apenas a thread principal** monta e grava o manifesto (atômico, ao
   fim). Se a recoleta de um arquivo que já tinha versão válida falhar, o arquivo e a entrada antigos são mantidos e a
   falha é reportada. Membros de zip são comparados após normalização NFC. Cada arquivo gera uma linha de log
   (desfecho, bytes, duração) e há um resumo final.
8. **Benchmark**: `python -m src.bronze.benchmark` roda o plano completo em diretório temporário com 1 worker e com N
   workers (3 repetições cada, mediana), grava `data/benchmarks/bronze_download.json` (tempos totais, tempo de cada
   arquivo, workers, speedup) e loga o speedup. Faz ~60 requisições (~120 MB), então não roda em `make test`. O zip
   do SINISA (~20 MB) domina o tempo e limita o speedup (Lei de Amdahl): o teto teórico é tempo_total / tempo_do_zip,
   e `06_paralelismo.md` compara o ganho medido com esse teto.

9. **Notebooks de camada** (pedido da equipe): `notebooks/01_bronze.ipynb` é a "vitrine" da camada. Ele chama
   `src.bronze.run` e as funções de leitura do manifesto, e só exibe resultados. Toda a lógica fica em `src/`, onde é
   testada. O executor genérico `python -m src.utils.notebooks` (alvo `make notebooks`) lê a lista ordenada
   `notebooks.camadas` do `config.yaml`, executa cada um com `nbclient` (kernel do `.venv`, diretório de trabalho na
   raiz do projeto, timeout configurável), grava o notebook com as saídas e para no primeiro erro, com código ≠ 0.
   As changes seguintes só acrescentam `02_silver` e `03_gold` à lista.

## Risks / Trade-offs

- [Portal gov.br lento ou fora do ar] → retry com backoff; falha isolada não perde os demais arquivos; reexecução só busca o que falta.
- [IBGE revisar a série do Registro Civil] → o manifesto guarda sha256 e data de coleta; `--refresh` é explícito, nunca automático.
- [Benchmark sensível à rede do momento] → mediana de 3 repetições e registro de data/hora; o documento apresenta o número como medição, não como garantia.
- [Muitos workers contra a API do IBGE] → padrão de 6 workers para 10 arquivos; configurável.
