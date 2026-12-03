# Spec Delta

## MODIFIED Requirements

### Requirement: Fontes declaradas em configuração
Cada arquivo a coletar SHALL ser derivado da seção `sources` do `config.yaml` (id, órgão, URL ou modelo com `{ano}`, anos, formato, licença); o código SHALL NOT conter URLs das fontes.

#### Scenario: Expansão por ano
- **WHEN** a fonte `rc_obitos` declara os anos 2021, 2022 e 2023 e um modelo de URL com `{ano}`
- **THEN** a Bronze planeja três arquivos distintos, um por ano, com o ano no nome do arquivo

#### Scenario: Conjunto completo de fontes
- **WHEN** a camada bronze é planejada com o `config.yaml` do repositório
- **THEN** o plano contém exatamente 11 arquivos: municípios do PA, malha municipal do PA, Censo água, Censo esgoto, 3 de óbitos, 3 de nascidos vivos e o zip do SINISA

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
