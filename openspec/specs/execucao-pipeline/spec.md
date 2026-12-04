# execucao-pipeline Specification

## Purpose

Garante que o pipeline Bronze → Silver → Gold seja configurado em um único lugar, executado por um único comando,
reprodutível em outra máquina e auditável pelos logs que produz.

## Requirements

### Requirement: Configuração centralizada e validada
O pipeline SHALL ler todos os parâmetros (URLs, tabelas, anos, caminhos, workers, retries) de um único `config.yaml` e SHALL validar as chaves obrigatórias antes de executar qualquer etapa.

#### Scenario: Configuração válida
- **WHEN** o pipeline é iniciado com o `config.yaml` do repositório
- **THEN** a configuração é carregada em um objeto tipado e os caminhos são resolvidos relativos à raiz do projeto

#### Scenario: Chave obrigatória ausente
- **WHEN** o `config.yaml` não contém uma chave obrigatória (por exemplo, o caminho do banco)
- **THEN** o pipeline termina antes de qualquer etapa com erro que nomeia a chave ausente e código de saída diferente de zero

### Requirement: Comando único de execução
O projeto SHALL oferecer um comando único (`python -m src.pipeline`, também exposto como `make run`) que executa as camadas na ordem Bronze, Silver, Gold.

#### Scenario: Execução completa
- **WHEN** o usuário roda `python -m src.pipeline` sem argumentos
- **THEN** as camadas bronze, silver e gold são executadas nessa ordem e o processo termina com código 0

#### Scenario: Execução parcial
- **WHEN** o usuário roda `python -m src.pipeline --camadas silver gold`
- **THEN** apenas as camadas silver e gold são executadas, sempre na ordem canônica, mesmo que a ordem informada seja outra

#### Scenario: Camada inválida
- **WHEN** o usuário informa uma camada que não existe
- **THEN** o comando recusa o argumento com mensagem de uso e código de saída diferente de zero

### Requirement: Falha interrompe o pipeline
Uma exceção em qualquer camada SHALL interromper as camadas seguintes, ser registrada no log com o nome da camada e resultar em código de saída diferente de zero.

#### Scenario: Erro na camada silver
- **WHEN** a camada silver lança uma exceção
- **THEN** a camada gold não é executada, o log registra o erro com a camada "silver" e o processo termina com código diferente de zero

### Requirement: Logging padronizado
O pipeline SHALL registrar eventos com data/hora, nível, módulo e mensagem no console e em arquivo dentro do diretório de logs configurado, e SHALL NOT usar `print` para registrar progresso.

#### Scenario: Log em arquivo
- **WHEN** o pipeline é executado
- **THEN** o arquivo de log configurado recebe uma linha de início e uma de fim para cada camada executada, com o tempo decorrido

### Requirement: Ambiente reprodutível
O projeto SHALL declarar todas as dependências Python com versão exata (`==`) e a versão do Python usada, e SHALL oferecer um alvo `make setup` que cria o ambiente a partir delas.

#### Scenario: Versões fixas
- **WHEN** o arquivo `requirements.txt` é inspecionado
- **THEN** toda linha de dependência usa o operador `==`

#### Scenario: Instalação do zero
- **WHEN** o usuário roda `make setup` em uma cópia limpa do repositório
- **THEN** um ambiente virtual é criado com Python 3.12 e as dependências declaradas, e `make test` executado em seguida termina com código 0

### Requirement: Dados gerados em data/ com a Bronze versionada
Os dados gerados (brutos, banco, logs e benchmarks) SHALL ficar no diretório `data/`; o banco, os logs e os benchmarks SHALL estar ignorados pelo `.gitignore`; a Bronze (`data/bronze/`: arquivos brutos e `manifest.json`) SHALL ser versionada, exceto os arquivos temporários `*.part`, para preservar no repositório os bytes exatos coletados (as fontes podem revisar as séries e mudar o conteúdo publicado).

#### Scenario: data/ ignorado
- **WHEN** o `.gitignore` é inspecionado
- **THEN** ele ignora o conteúdo de `data/` (`data/*`), reinclui `data/bronze/` e ignora `data/bronze/**/*.part`

#### Scenario: Bronze versionada sem arquivos temporários
- **WHEN** o git avalia `data/bronze/manifest.json`, um arquivo bruto em `data/bronze/<fonte>/`, um `<arquivo>.part` em `data/bronze/<fonte>/`, `data/reports/gold_qualidade.json`, `.env`, `data/logs/pipeline.log` e `data/benchmarks/bronze_download.json`
- **THEN** só o manifesto e o arquivo bruto não são ignorados; o `.part`, o relatório, o `.env` (credenciais locais), o log e o benchmark são ignorados
