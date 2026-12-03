# modelo-silver Specification

## Purpose

Transformar os arquivos brutos da Bronze em um modelo relacional normalizado (3FN), tipado e validado, em que as três
fontes se ligam pelo código IBGE do município e a integridade referencial é garantida pelo banco.

## Requirements

### Requirement: Reconstrução idempotente do esquema
A camada silver SHALL recriar o esquema `silver` do zero a cada execução a partir da Bronze, de forma que duas execuções seguidas produzam tabelas com o mesmo conteúdo e as mesmas contagens.

#### Scenario: Duas execuções seguidas
- **WHEN** a camada silver é executada duas vezes sobre a mesma Bronze
- **THEN** cada tabela tem o mesmo número de linhas e o mesmo conteúdo nas duas execuções, sem duplicatas

#### Scenario: Bronze ausente
- **WHEN** um arquivo esperado da Bronze não existe ou seu sha256 não confere com o manifesto
- **THEN** a camada silver falha antes de alterar o esquema, com erro que nomeia o arquivo

### Requirement: Integridade declarada no banco
Toda tabela da Silver SHALL ter PRIMARY KEY, todo relacionamento SHALL ter FOREIGN KEY declarada no DDL e toda coluna de FK SHALL ter índice.

#### Scenario: Catálogo de restrições
- **WHEN** o catálogo do DuckDB (`duckdb_constraints()` e `duckdb_indexes()`) é consultado para o esquema `silver`
- **THEN** existem 13 tabelas, com 13 PKs e 13 FKs: as 12 da tabela "Esquema silver" do design da change `limpeza-silver` e `municipio_geometria` como no design da change `dashboard-streamlit`, e cada coluna de FK tem um índice explícito

#### Scenario: FK órfã rejeitada
- **WHEN** se tenta inserir em `silver.obito_infantil` uma linha com o código `1599999` (válido no CHECK, mas inexistente em `silver.municipio`)
- **THEN** o banco rejeita a inserção

#### Scenario: PK duplicada rejeitada
- **WHEN** se tenta inserir em `silver.nascido_vivo` uma segunda linha com o mesmo município e ano
- **THEN** o banco rejeita a inserção

### Requirement: Município como chave harmonizada
O código do município SHALL ser `VARCHAR(7)` com 7 dígitos, começando por `15` (UF Pará), em todas as tabelas; `silver.municipio` SHALL conter exatamente os 144 municípios da API de Localidades do IBGE.

#### Scenario: Código numérico sem zero à esquerda ou como inteiro
- **WHEN** uma fonte traz o código do município como número (por exemplo, `1500107` lido como inteiro ou `1500107.0`)
- **THEN** a Silver o grava como o texto de 7 dígitos `1500107`

#### Scenario: Linhas técnicas abaixo do cabeçalho do SINISA
- **WHEN** a aba tem, logo após o cabeçalho, uma linha de unidades (código e UF vazios, "Percentual" nas colunas de indicador) e uma linha de rótulos técnicos (`cod_IBGE`)
- **THEN** essas linhas não entram na Silver e não causam erro de conversão do código

#### Scenario: Município fora do PA no SINISA
- **WHEN** a planilha do SINISA contém linhas de outras UFs
- **THEN** apenas as linhas com UF `PA` entram na Silver

#### Scenario: Município desconhecido
- **WHEN** uma fonte traz um código de município do PA que não está na API de Localidades
- **THEN** a camada silver falha com erro que lista os códigos desconhecidos

### Requirement: Símbolos do SIDRA tratados explicitamente
Na leitura do SIDRA, o valor `-` SHALL ser convertido em zero; qualquer outro valor não numérico SHALL interromper a camada com erro que lista tabela, município, categoria e símbolo encontrados.

#### Scenario: Traço vira zero
- **WHEN** o SIDRA informa `-` para os domicílios de um município em uma categoria de esgotamento
- **THEN** a Silver grava 0 domicílios nessa combinação

#### Scenario: Símbolo inesperado
- **WHEN** o SIDRA informa `X` ou `...` em uma célula
- **THEN** a camada falha com erro que identifica a célula e o símbolo

### Requirement: Apenas categorias-folha do Censo
As tabelas de domicílios do Censo SHALL guardar apenas as categorias-folha configuradas (15 formas de abastecimento de água e 8 tipos de esgotamento), excluindo totais e subtotais, e a soma das folhas de cada município SHALL ser igual ao total informado pelo SIDRA.

#### Scenario: Subtotal não é gravado
- **WHEN** a resposta da tabela 6805 contém a categoria 46290 (subtotal de rede geral ou fossa ligada à rede)
- **THEN** ela não é gravada em `silver.censo_domicilio_esgoto`, e suas componentes 72110 e 72111 são

#### Scenario: Soma das folhas confere com o total
- **WHEN** a Silver é construída
- **THEN** para cada município, a soma dos domicílios das categorias-folha de água é igual ao total (72129) e a de esgoto é igual ao total (46292); qualquer diferença interrompe a camada

### Requirement: Classificação das categorias
Cada forma de abastecimento SHALL indicar se é "rede geral como forma principal" e cada tipo de esgotamento SHALL indicar se é "precário", conforme a configuração e as definições de `lauda/01_objetivo_e_recorte.md`.

#### Scenario: Rede geral como forma principal
- **WHEN** a tabela `silver.forma_abastecimento_agua` é consultada
- **THEN** somente a categoria 72144 tem a marcação de rede geral como forma principal

#### Scenario: Esgotamento precário
- **WHEN** a tabela `silver.tipo_esgotamento` é consultada
- **THEN** exatamente as categorias 72113, 92858, 72114, 72115 e 92861 são marcadas como precárias

### Requirement: Óbitos infantis por componente
`silver.obito_infantil` SHALL guardar, por município de residência e ano (2021–2023), os óbitos das faixas neonatal precoce (0–6 dias), neonatal tardia (7–27 dias) e pós-neonatal (28–364 dias); a faixa "menos de 1 ano" SHALL ser usada apenas para validação.

#### Scenario: Componentes somam o total infantil
- **WHEN** a Silver é construída
- **THEN** para cada município e ano, a soma das três faixas é igual ao total "menos de 1 ano" do SIDRA; qualquer diferença é registrada no relatório e interrompe a camada

#### Scenario: Cobertura completa
- **WHEN** a Silver é construída
- **THEN** `silver.obito_infantil` tem 144 × 3 × 3 = 1.296 linhas e `silver.nascido_vivo` tem 144 × 3 = 432 linhas

### Requirement: Prestadores de água do SINISA normalizados
A Silver SHALL separar os prestadores listados na mesma célula do SINISA (separador `;`), alinhando nome, sigla e natureza jurídica pela posição, SHALL identificar cada prestador pela chave natural do design (nome normalizado, mais o município atendido quando a natureza é Município ou Autarquia) e SHALL registrar cada vínculo município–prestador do ano de referência 2023.

#### Scenario: Município com dois prestadores
- **WHEN** a linha do SINISA traz natureza "Município;Sociedade de economia mista" e dois nomes separados por `;`
- **THEN** `silver.municipio_prestador_agua` tem duas linhas para esse município, cada uma ligada a um prestador com sua própria natureza jurídica

#### Scenario: Partes desalinhadas
- **WHEN** a quantidade de partes separadas por `;` difere entre nome e natureza jurídica na mesma linha
- **THEN** a camada falha com erro que identifica o município

#### Scenario: Prestador regional atende vários municípios
- **WHEN** a COSANPA (sociedade de economia mista) atende vários municípios
- **THEN** ela aparece uma única vez em `silver.prestador_agua`, com `cod_municipio_sede` nulo e identificador estável entre execuções

#### Scenario: Autarquias homônimas são prestadores distintos
- **WHEN** duas autarquias de municípios diferentes têm o mesmo nome "Serviço Autônomo de Água e Esgoto"
- **THEN** `silver.prestador_agua` tem dois prestadores distintos, cada um com o seu `cod_municipio_sede`

#### Scenario: Prestador regional repetido rejeitado
- **WHEN** se tenta inserir em `silver.prestador_agua` uma segunda linha com o mesmo nome de um prestador regional e `cod_municipio_sede` nulo
- **THEN** o banco rejeita a inserção

#### Scenario: Sede coerente com a natureza
- **WHEN** a Silver é construída
- **THEN** todo prestador com natureza Município ou Autarquia tem `cod_municipio_sede` preenchido e todos os demais têm `cod_municipio_sede` nulo; qualquer violação interrompe a camada

#### Scenario: Normalização do nome
- **WHEN** o mesmo nome regional aparece com espaços extras ou em forma Unicode decomposta (NFD)
- **THEN** as ocorrências são reconhecidas como o mesmo prestador

### Requirement: Indicador de cobertura do SINISA tipado
`silver.sinisa_atendimento_agua` SHALL guardar, por município, o percentual de domicílios totais atendidos com rede de água como DECIMAL entre 0 e 100, ou NULL quando o SINISA informa um texto "Não Calc.", e SHALL guardar esse texto numa coluna de status.

#### Scenario: Indicador não calculado
- **WHEN** a célula do indicador contém "Não Calc.- Dados Não Inf."
- **THEN** o percentual é NULL e o status guarda o texto original

#### Scenario: Indicador numérico
- **WHEN** a célula contém 85.71
- **THEN** o percentual é 85.71 e o status é `calculado`

### Requirement: Relatório de qualidade
Ao final, a camada silver SHALL executar as validações configuradas, classificar cada uma como bloqueante ou alerta, gravar o resultado de todas em `data/reports/silver_qualidade.json` e falhar se alguma validação bloqueante falhar.

#### Scenario: Relatório gravado
- **WHEN** a camada silver termina
- **THEN** o relatório lista cada validação com nome, severidade, status (ok/falhou) e detalhe numérico, incluindo contagens por tabela

#### Scenario: Validação bloqueante falha
- **WHEN** uma validação bloqueante falha
- **THEN** o relatório é gravado e a camada termina com erro que nomeia a validação

### Requirement: Notebook da camada Silver
O projeto SHALL ter `notebooks/02_silver.ipynb`, executado por `make notebooks` depois do da Bronze, que roda a Silver chamando o código de `src/` e mostra, por tabela, o DER, uma amostra e a contagem de linhas, o relatório de qualidade e a evidência de cada hipótese operacional da Silver registrada em `lauda/09_registro_decisoes.md`.

#### Scenario: Notebook da Silver executa
- **WHEN** o usuário roda `make notebooks` com a Bronze coletada
- **THEN** `notebooks/02_silver.ipynb` executa sem erro e é salvo com as amostras, contagens e o relatório de qualidade

#### Scenario: Sem lógica de limpeza duplicada
- **WHEN** o código das células de `notebooks/02_silver.ipynb` é inspecionado
- **THEN** a construção das tabelas vem de `src` (o notebook só consulta e exibe) e não contém `CREATE TABLE` nem `INSERT`

### Requirement: Geometria municipal validada
A Silver SHALL gravar em `silver.municipio_geometria` exatamente uma geometria por município de `silver.municipio`, lida da malha municipal da Bronze só com a biblioteca padrão, reserializada de forma canônica, do tipo `Polygon` ou `MultiPolygon` e com todas as coordenadas finitas dentro da caixa do Pará configurada, sem ler arquivo acima do teto `silver.geometria.max_bytes`; qualquer violação SHALL falhar a camada com relatório e rollback.

#### Scenario: Uma geometria por município
- **WHEN** a Silver é construída sobre a Bronze versionada
- **THEN** `silver.municipio_geometria` tem 144 linhas, com os mesmos códigos de `silver.municipio`

#### Scenario: Município sem geometria ou código a mais
- **WHEN** a malha não tem a feature de um município de `silver.municipio`, ou tem um código fora dele, ou repete um código
- **THEN** a camada falha nomeando os códigos, grava o relatório de qualidade e mantém o esquema anterior

#### Scenario: Geometria inválida
- **WHEN** uma feature tem tipo diferente de `Polygon`/`MultiPolygon`, uma coordenada fora da caixa do Pará ou um valor `NaN`/`Infinity`
- **THEN** a camada falha nomeando o município

#### Scenario: Malha acima do teto
- **WHEN** o arquivo da malha passa do teto configurado em `silver.geometria.max_bytes`
- **THEN** a camada falha nomeando o arquivo, sem decodificar o JSON

#### Scenario: Serialização canônica
- **WHEN** a Silver é construída duas vezes sobre a mesma Bronze
- **THEN** `geometria_geojson` é idêntica byte a byte nas duas execuções e é um JSON válido cujo `type` é `Polygon` ou `MultiPolygon`
