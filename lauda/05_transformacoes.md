# 05 — Transformações

**Objetivo do documento:** registrar o que cada camada faz — e o que deliberadamente não faz — com os dados, passo a
passo, de modo que alguém de fora consiga refazer o caminho das fontes até a Gold.

> Esqueleto criado na change `setup-projeto`.

## Bronze

A Bronze (`src/bronze/`, executada por `make run` ou `python -m src.pipeline --camadas bronze`) **não transforma
dados**: ela coleta, confere e guarda. Passo a passo:

0. **Limpa resíduos**: apaga qualquer `*.part` sob `data/bronze/` deixado por uma execução anterior interrompida no
   meio da gravação (processo morto, queda de energia), com um aviso no log por arquivo. O caminho final nunca é afetado
   por um `.part`; a limpeza só garante que a Bronze saia de qualquer execução sem arquivos parciais.
1. **Planeja** os arquivos a partir de `sources` do `config.yaml` (`plan_downloads`): uma tarefa por fonte e, nas fontes
   anuais (`rc_obitos`, `rc_nascidos`), uma por ano, com `{ano}` substituído na URL e no nome do arquivo. Resultado: 10
   arquivos, ordenados por (fonte, nome do arquivo).
2. **Pula** o que já está íntegro: arquivo em `data/bronze/<fonte>/<arquivo>` **e** entrada no manifesto com a mesma
   URL, o mesmo formato e o mesmo sha256 do arquivo em disco. Arquivo alterado, sem entrada ou com URL diferente é
   baixado de novo. Entrada malformada é ignorada; chave (fonte, arquivo) **repetida** no manifesto torna-o ambíguo para
   aquele arquivo, e todas as entradas dessa chave são descartadas (o arquivo é recoletado). `--refresh` baixa tudo.
3. **Baixa** os demais em paralelo (`ThreadPoolExecutor`, `http.max_workers` threads, só GET, retry com backoff
   exponencial; detalhes em `06_paralelismo.md`).
4. **Confere a estrutura** na chegada, sem alterar os bytes: JSON do SIDRA = lista cujo item 0 é o cabeçalho (chave `V`)
   e com ao menos uma linha de dados; Localidades = lista JSON não vazia; SINISA = zip válido que contém o membro
   `SINISA_Resultados_Ref2023/Água - Base Municipal/SINISA_AGUA_Indicadores_Base Municipal_2023.xlsx` (nomes comparados em
   Unicode NFC). Resposta reprovada (por exemplo, HTML de erro com status 200) conta como tentativa falha e é repetida.
5. **Grava de forma atômica**: os bytes vão para `<arquivo>.part`, o sha256 do que foi escrito é conferido com o dos
   bytes recebidos e só então `os.replace` coloca o arquivo no lugar. Em erro, o `.part` é apagado e a versão anterior
   (se havia) fica intacta.
6. **Registra a proveniência** em `data/bronze/manifest.json` (só a thread principal escreve, ao fim, de forma atômica):
   fonte, caminho, URL, data/hora UTC da coleta, sha256, tamanho e formato. Se a recoleta de um arquivo falhar, a versão
   anterior e a sua entrada são mantidas.
7. **Termina com erro** se algum arquivo falhar em todas as tentativas, nomeando todos os que falharam — depois de gravar
   os demais e o manifesto.

O que a Bronze **não** faz (fica para a Silver): converter tipos; interpretar os símbolos do SIDRA (`-` = zero absoluto;
`..`, `...`, `X` = não disponível); descartar a linha 0 (cabeçalho) dos JSON do SIDRA; filtrar categorias, idades ou
municípios; somar os anos do triênio; extrair o zip ou ler a planilha do SINISA; tratar os textos "Não Calc." do SINISA.
O conteúdo baixado nunca é executado: é lido só como dados (JSON e metadados do zip).

Volumes medidos nos arquivos brutos e limitações de cada fonte: `02_datasets.md`. Vitrine da camada:
`notebooks/01_bronze.ipynb` (`make notebooks`).

## Silver

_A preencher na change `limpeza-silver`: limpeza, tipagem, tratamento de símbolos do SIDRA, junções e validações._

## Gold

_A preencher na change `agregacao-gold`: agregações, cálculo das taxas e indicadores, e verificações de consistência._
