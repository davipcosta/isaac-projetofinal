# ingestao-bronze Specification

## Purpose

Coletar, de forma reexecutável e rastreável, os arquivos brutos das fontes oficiais (IBGE e Ministério das Cidades)
usados na pesquisa, preservando os bytes originais e registrando proveniência.

## Requirements

### Requirement: Fontes declaradas em configuração
Cada arquivo a coletar SHALL ser derivado da seção `sources` do `config.yaml` (id, órgão, URL ou modelo com `{ano}`, anos, formato, licença); o código SHALL NOT conter URLs das fontes.

#### Scenario: Expansão por ano
- **WHEN** a fonte `rc_obitos` declara os anos 2021, 2022 e 2023 e um modelo de URL com `{ano}`
- **THEN** a Bronze planeja três arquivos distintos, um por ano, com o ano no nome do arquivo

#### Scenario: Conjunto completo de fontes
- **WHEN** a camada bronze é planejada com o `config.yaml` do repositório
- **THEN** o plano contém exatamente 11 arquivos: municípios do PA, malha municipal do PA, Censo água, Censo esgoto, 3 de óbitos, 3 de nascidos vivos e o zip do SINISA

### Requirement: Bytes preservados e proveniência registrada
A Bronze SHALL gravar cada arquivo exatamente com os bytes recebidos e SHALL registrar no manifesto o id da fonte, o caminho, a URL, a data/hora UTC da coleta, o sha256, o tamanho em bytes e o formato.

#### Scenario: Integridade do arquivo gravado
- **WHEN** um arquivo é baixado e gravado
- **THEN** o sha256 do arquivo em disco é igual ao sha256 registrado no manifesto e igual ao dos bytes recebidos

#### Scenario: Gravação atômica
- **WHEN** o download de um arquivo falha no meio da transferência
- **THEN** nenhum arquivo parcial permanece no caminho final da Bronze e nenhum arquivo `.part` residual permanece no diretório

#### Scenario: Resíduo de execução interrompida
- **WHEN** a Bronze é executada e existe um `<arquivo>.part` deixado por uma execução anterior interrompida durante a gravação, qualquer que seja o desfecho desse arquivo nesta execução (baixado, pulado ou falho)
- **THEN** ao fim da execução nenhum arquivo `.part` permanece no diretório da Bronze, e o log registra a remoção do resíduo

### Requirement: Checagem estrutural na chegada
A Bronze SHALL rejeitar arquivos que não tenham a estrutura mínima esperada para o formato, sem alterar os bytes dos que aceitar; uma resposta reprovada na checagem SHALL contar como tentativa falha sujeita a retry.

#### Scenario: JSON do SIDRA válido
- **WHEN** a resposta do SIDRA é uma lista JSON cujo primeiro elemento é o cabeçalho (contém a chave `V`) e há ao menos uma linha de dados
- **THEN** o arquivo é aceito

#### Scenario: Resposta inválida do SIDRA
- **WHEN** a resposta do SIDRA não é JSON ou é uma lista sem linhas de dados
- **THEN** o arquivo é rejeitado com erro que identifica a fonte e o arquivo, e não é gravado

#### Scenario: Membro configurado confere com o zip real
- **WHEN** o membro esperado do SINISA é lido do `config.yaml` do repositório
- **THEN** ele é o caminho completo `SINISA_Resultados_Ref2023/Água - Base Municipal/SINISA_AGUA_Indicadores_Base Municipal_2023.xlsx`, comparado com os nomes do zip após normalização Unicode NFC

#### Scenario: Zip do SINISA sem o membro esperado
- **WHEN** o zip baixado não contém o membro configurado (planilha de indicadores de água por município)
- **THEN** o arquivo é rejeitado com erro que nomeia o membro ausente

#### Scenario: GeoJSON da malha válido
- **WHEN** a resposta da malha municipal é um JSON com `type` igual a `FeatureCollection` e uma lista `features` não vazia
- **THEN** o arquivo é aceito

#### Scenario: GeoJSON da malha inválido
- **WHEN** a resposta da malha não é JSON, não é uma `FeatureCollection` ou não tem features
- **THEN** o arquivo é rejeitado com erro que identifica a fonte e o arquivo, e não é gravado

### Requirement: Coleta paralela determinística
A Bronze SHALL baixar os arquivos em paralelo com número de workers configurável e SHALL produzir o mesmo conjunto de arquivos e o mesmo manifesto (ordenado por id da fonte e nome do arquivo) que uma execução sequencial.

#### Scenario: Paralelo igual ao sequencial
- **WHEN** a coleta roda com 1 worker e depois com vários workers sobre as mesmas respostas
- **THEN** os arquivos gravados têm os mesmos sha256 e o manifesto lista as mesmas entradas na mesma ordem, sem duplicatas

### Requirement: Retry com backoff e falha isolada
Cada download SHALL usar apenas GET e SHALL ser repetido com backoff exponencial em erro de conexão, timeout, HTTP 429 (respeitando `Retry-After` quando presente), 5xx ou checagem estrutural reprovada, com no máximo `1 + max_retries` tentativas; a falha definitiva de um arquivo SHALL NOT impedir os demais de serem coletados, e a camada SHALL terminar com erro listando todos os arquivos que falharam.

#### Scenario: Falha transitória
- **WHEN** a primeira tentativa de um download retorna HTTP 503 e a segunda retorna 200
- **THEN** o arquivo é gravado e o log registra a nova tentativa com o tempo de espera

#### Scenario: Falha definitiva de um arquivo
- **WHEN** um arquivo falha em todas as tentativas e os outros nove têm sucesso
- **THEN** os nove arquivos são gravados e registrados no manifesto, e a camada termina com erro que nomeia o arquivo que falhou

#### Scenario: Limite de tentativas
- **WHEN** `max_retries` é 3 e todas as respostas são HTTP 500
- **THEN** são feitas exatamente 4 tentativas, com esperas crescentes entre elas, e o arquivo é reportado como falho

#### Scenario: Erro de cliente não é repetido
- **WHEN** um download retorna HTTP 404
- **THEN** não há nova tentativa e o arquivo é reportado como falho

### Requirement: Log por arquivo e resumo
A Bronze SHALL registrar no log, para cada arquivo, o desfecho (baixado, pulado ou falho), o tamanho em bytes e a duração, e SHALL registrar ao final um resumo com as contagens de cada desfecho.

#### Scenario: Log de uma coleta com um arquivo pulado
- **WHEN** a Bronze roda com um arquivo já íntegro em disco e nove a baixar
- **THEN** o log tem uma linha por arquivo com seu desfecho, bytes e duração, e uma linha de resumo com 9 baixados, 1 pulado e 0 falhos

### Requirement: Manifesto consistente
O manifesto SHALL ter exatamente uma entrada por arquivo presente e válido na Bronze, SHALL ser escrito apenas pela thread principal ao fim da camada (gravação atômica) e SHALL preservar a versão anterior válida de um arquivo cuja recoleta falhou. Uma chave (fonte, arquivo) repetida no manifesto lido SHALL ser tratada como manifesto não confiável para aquele arquivo.

#### Scenario: Arquivo sem entrada no manifesto
- **WHEN** existe um arquivo em `data/bronze/` sem entrada correspondente no manifesto
- **THEN** ele é tratado como não coletado: é baixado de novo e passa a ter entrada no manifesto

#### Scenario: Chave repetida no manifesto
- **WHEN** o manifesto existente tem duas entradas com a mesma chave (fonte, arquivo), qualquer que seja a ordem e mesmo que uma delas tenha o sha256 do arquivo em disco
- **THEN** nenhuma das duas é usada: o arquivo é baixado de novo e o manifesto gravado tem uma única entrada para ele

#### Scenario: Recoleta falha com versão anterior válida
- **WHEN** a Bronze roda com `--refresh` e o download de um arquivo que já tinha versão válida falha em todas as tentativas
- **THEN** o arquivo anterior e sua entrada no manifesto são preservados sem alteração, e a camada termina com erro que nomeia o arquivo

### Requirement: Reexecução idempotente
Reexecutar a Bronze SHALL NOT baixar de novo nem duplicar arquivos já coletados e íntegros; a opção `--refresh` SHALL forçar a recoleta.

#### Scenario: Segunda execução
- **WHEN** a Bronze é executada duas vezes seguidas sem `--refresh`
- **THEN** a segunda execução não faz requisições para arquivos cujo sha256 confere com o manifesto, e o manifesto mantém uma entrada por arquivo

#### Scenario: Arquivo corrompido localmente
- **WHEN** um arquivo da Bronze foi alterado em disco e seu sha256 não confere com o manifesto
- **THEN** a Bronze o baixa de novo e atualiza o manifesto

#### Scenario: Recoleta forçada
- **WHEN** a Bronze é executada com `--refresh`
- **THEN** todos os arquivos são baixados de novo e as datas de coleta no manifesto são atualizadas

### Requirement: Ganho do paralelismo medido
O projeto SHALL oferecer um comando que mede o tempo da coleta com 1 worker e com o número configurado de workers e grava o resultado, e o ganho medido SHALL estar documentado em `lauda/06_paralelismo.md`.

#### Scenario: Benchmark de coleta
- **WHEN** o usuário roda o comando de benchmark da Bronze
- **THEN** é gravado um arquivo com os tempos sequencial e paralelo (mediana de 3 repetições), o tempo de cada arquivo, o número de workers e o speedup, baixando em diretório temporário que não altera a Bronze do pipeline

#### Scenario: Benchmark fora da suíte padrão
- **WHEN** o usuário roda `make test`
- **THEN** o benchmark não é executado e nenhuma requisição de rede é feita

### Requirement: Notebook da camada Bronze
O projeto SHALL ter `notebooks/01_bronze.ipynb`, que executa a Bronze chamando o código de `src/` (sem reimplementar coleta, retry ou hash) e mostra as fontes, o manifesto, uma prévia de cada arquivo bruto com seu volume (linhas × colunas) e o resultado do benchmark quando existir; e SHALL haver um comando `make notebooks` que executa os notebooks de camada configurados, em ordem, e os salva com as saídas.

#### Scenario: Notebook da Bronze executa
- **WHEN** o usuário roda `make notebooks` com a Bronze já coletada
- **THEN** `notebooks/01_bronze.ipynb` executa sem erro, sem rebaixar arquivos íntegros, e é salvo com as saídas (manifesto e prévias)

#### Scenario: Sem lógica duplicada no notebook
- **WHEN** o código das células de `notebooks/01_bronze.ipynb` é inspecionado
- **THEN** ele importa a camada de `src` e não usa diretamente `requests`, `ThreadPoolExecutor` nem `hashlib`

#### Scenario: Notebook com erro interrompe a execução
- **WHEN** uma célula de um notebook de camada lança exceção durante `make notebooks`
- **THEN** o comando termina com código diferente de zero e nomeia o notebook que falhou
