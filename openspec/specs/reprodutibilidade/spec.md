# reprodutibilidade Specification

## Purpose

Tornar verificável a exigência do enunciado de que qualquer pessoa reexecute o pipeline do zero e chegue à mesma Gold,
com os totais conservados da fonte bruta até a camada final.

## Requirements

### Requirement: Impressão digital da Gold
Ao fim da camada gold, o pipeline SHALL calcular um sha256 por tabela do esquema `gold` (listadas pelo catálogo) e um sha256 global sobre uma serialização inequívoca (cabeçalho `json.dumps([[nome, tipo], …])` das colunas e cada linha como lista JSON UTF-8, ordenada pela PK, DECIMAL em escala fixa, NULL como `null`) e SHALL gravá-los no arquivo `reproducao.impressao_digital` de `paths.reports`, com a versão do servidor PostgreSQL e o sha256 do manifesto da Bronze fora do hash.

#### Scenario: Mesmo conteúdo, mesma impressão digital
- **WHEN** a camada gold é executada duas vezes sobre a mesma Silver
- **THEN** os hashes por tabela e o hash global são idênticos

#### Scenario: Ordem de inserção não importa
- **WHEN** duas Golds sintéticas têm as mesmas linhas inseridas em ordens diferentes
- **THEN** os hashes são idênticos

#### Scenario: Conteúdo diferente, impressão digital diferente
- **WHEN** um único valor de uma tabela da Gold é alterado
- **THEN** o hash dessa tabela e o hash global mudam, e os hashes das outras tabelas não mudam

#### Scenario: NULL distinto de texto
- **WHEN** uma coluna VARCHAR contém NULL numa Gold sintética e a string `\N` (ou `null`) na outra
- **THEN** os hashes são diferentes

#### Scenario: Tabela ou coluna a mais
- **WHEN** uma tabela ou coluna extra é criada no esquema `gold`
- **THEN** o hash global muda

### Requirement: Falha ruidosa da impressão digital
O cálculo da impressão digital SHALL ser interrompido com erro que nomeia o objeto quando uma tabela do esquema `gold` não tem PK ou uma coluna tem tipo não suportado.

#### Scenario: Tabela sem PK
- **WHEN** uma tabela do esquema `gold` não tem PK
- **THEN** o cálculo falha com erro que nomeia a tabela

#### Scenario: Tipo não suportado
- **WHEN** uma coluna do esquema `gold` tem tipo fora de {DECIMAL, INTEGER, SMALLINT, VARCHAR}
- **THEN** o cálculo falha com erro que nomeia a coluna

### Requirement: Referência de reprodução versionada
O projeto SHALL versionar em `lauda/reproducao.json` (caminho em `reproducao.referencia` do `config.yaml`) o hash global de referência da Gold, os hashes por tabela e o sha256 de cada arquivo da Bronze usados para obtê-lo, para que quem clonar o repositório (com a Bronze versionada) compare a Gold sem depender de `data/reports/`, que não é versionado.

#### Scenario: Referência coerente com a execução
- **WHEN** `make run` termina sobre a Bronze do manifesto
- **THEN** o hash global da impressão digital gravada em `paths.reports` é igual ao de `lauda/reproducao.json`, e os sha256 da Bronze listados lá são iguais aos do manifesto

### Requirement: Reprodução do zero
O comando `make reproduce` SHALL conferir os sha256 da Bronze contra `lauda/reproducao.json` antes de apagar qualquer coisa, apagar o banco, os relatórios e a impressão digital anterior (preservando `data/bronze/`, `data/benchmarks/` e `data/logs/`), reexecutar Silver e Gold e comparar a impressão digital recalculada em processo com a de `lauda/reproducao.json`. A integridade contra o `manifest.json` continua a cargo da Silver.

#### Scenario: Reprodução idêntica
- **WHEN** o usuário roda `make reproduce` com a Bronze íntegra
- **THEN** o comando informa que o hash global é idêntico ao de referência e termina com código 0

#### Scenario: Reprodução divergente
- **WHEN** o hash global obtido difere do de referência
- **THEN** o comando lista as tabelas cujos hashes diferem e termina com código diferente de zero

#### Scenario: Bronze diferente da referência
- **WHEN** algum arquivo da Bronze tem sha256 diferente do registrado em `lauda/reproducao.json`
- **THEN** o comando avisa que a fonte mudou (possível revisão do IBGE), nomeia os arquivos e termina com código diferente de zero, sem comparar a Gold e sem apagar o banco

#### Scenario: Falha da Gold durante a reprodução
- **WHEN** a camada gold falha durante `make reproduce`
- **THEN** o comando termina com código diferente de zero e não declara hash idêntico

#### Scenario: Bronze, benchmarks e logs preservados
- **WHEN** `make reproduce` termina
- **THEN** `git status --porcelain data/bronze` é vazio, e `data/benchmarks/` e `data/logs/` têm os mesmos arquivos (o log ganha linhas, não perde)

### Requirement: Execução completa com notebooks
O alvo `make all` SHALL executar o pipeline e, em seguida, os notebooks de camada `01_bronze`, `02_silver` e `03_gold`, em ordem.

#### Scenario: make all a partir do estado limpo
- **WHEN** o usuário roda `make clean` e depois `make all`, com a Bronze presente
- **THEN** o pipeline e os três notebooks executam sem erro e o comando termina com código 0

#### Scenario: Clone novo reproduz a referência
- **WHEN** o repositório é clonado num diretório temporário e lá se rodam `make setup`, `make all` e `make reproduce`
- **THEN** a Bronze é pulada (11 pulados, 0 requisições às fontes) e o hash global é igual ao de `lauda/reproducao.json`

### Requirement: Conservação de totais de ponta a ponta
Os totais SHALL ser iguais nas camadas, recalculados por testes que leem os JSON da Bronze só com a biblioteca padrão (tratando `-` como zero), com os códigos SIDRA como constantes do próprio teste, e sem importar `src.silver` nem `src.gold`: óbitos pós-neonatais, óbitos neonatais precoces e nascidos vivos (Bronze = Silver = Gold, no estado e por município) e domicílios do Censo (total SIDRA da Bronze = soma das folhas da Silver).

#### Scenario: Óbitos e nascidos conservados
- **WHEN** os totais do estado no triênio 2021–2023 são recalculados dos arquivos da Bronze, da Silver e da Gold
- **THEN** os três valores coincidem para cada medida: óbitos pós-neonatais 1.087, neonatais precoces 1.472 e nascidos vivos 371.017

#### Scenario: Contagens e taxas por município
- **WHEN** para cada um dos 144 municípios se recalcula da Bronze a soma 2021–2023 de nascidos vivos, óbitos pós-neonatais e óbitos neonatais precoces
- **THEN** os valores do fato da Gold são iguais aos recalculados, e a taxa de mortalidade pós-neonatal do fato difere da recalculada em no máximo 0,01

#### Scenario: Domicílios conservados
- **WHEN** o total de domicílios do PA é recalculado da Bronze (categorias de total) e da Silver (soma das folhas)
- **THEN** os valores coincidem, para água e para esgoto

#### Scenario: Exposições recalculadas da fonte
- **WHEN** `pct_dom_sem_rede_agua` (100 − 100 × 72144/72129) e `pct_dom_esgoto_precario` (100 × Σ(72113, 92858, 72114, 72115, 92861) / 46292) são recalculados da Bronze para cada município
- **THEN** diferem dos valores da Gold em no máximo 0,01

#### Scenario: Contagens por camada
- **WHEN** as tabelas são contadas após `make run`
- **THEN** a Silver tem municipio 144, municipio_geometria 144, obito_infantil 1.296, nascido_vivo 432, prestador_agua 56, municipio_prestador_agua 117 e sinisa_atendimento_agua 116 linhas, e as tabelas da Gold têm as contagens fixadas na spec `camada-gold` (uma linha por município no fato e na dimensão de município)

### Requirement: Integridade e idempotência do pipeline completo
Após `make run`, nenhuma FK declarada (lida de `pg_constraint`) SHALL ter valor órfão e nenhuma PK SHALL ter duplicata, e uma segunda execução de silver e gold num banco temporário SHALL produzir as mesmas contagens por tabela e o mesmo hash global.

#### Scenario: Integridade genérica
- **WHEN** todas as FKs e PKs dos esquemas `silver` e `gold` são verificadas a partir do catálogo
- **THEN** não há órfãos nem duplicatas, e o catálogo lista 13 PKs e 13 FKs na Silver e as PKs e FKs da Gold fixadas na spec `camada-gold` (nenhum dos esquemas passa com zero restrições)

#### Scenario: Segunda execução de silver e gold
- **WHEN** silver e gold são executadas duas vezes seguidas num banco temporário (`PGDATABASE`) e com `paths.reports` e `paths.logs` em diretório temporário, sobre a mesma Bronze
- **THEN** as contagens de todas as tabelas e o hash global da Gold são iguais nas duas execuções, e `git status --porcelain data/bronze` continua vazio

### Requirement: Auditoria final do projeto
O projeto SHALL ter `lauda/auditoria/AUDITORIA_FINAL.md`, escrito pelo reviewer, que é também a auditoria desta change (com tabela própria dos requisitos desta change), cobrindo código, dados, modelagem, aderência às specs, testes, documentação e "Gold sem nada sobrando", com veredito final, e as quatro changes anteriores SHALL estar arquivadas com auditoria ✅ ou ⚠️ sem ❌ na última seção.

#### Scenario: Relatório final presente e aprovado
- **WHEN** a change é arquivada
- **THEN** `lauda/auditoria/AUDITORIA_FINAL.md` existe, cobre as sete dimensões e tem veredito final ✅ ou ⚠️ sem itens ❌

### Requirement: Resumo final do projeto
`lauda/auditoria/AUDITORIA_FINAL.md` SHALL conter um resumo com cinco seções: (a) pergunta e leitura descritiva da Gold para H1–H3, sem afirmar confirmação estatística, com a análise seguinte; (b) datasets usados (10 arquivos, URL e sha256 do manifesto); (c) tabelas da Silver e da Gold com PK e FK do catálogo; (d) resultado de `make test-all` e cobertura; (e) pontos da auditoria final e ⚠️ abertas de cada change.

#### Scenario: Resumo final completo
- **WHEN** o relatório final é lido
- **THEN** contém as seções (a)–(e), e os números citados batem com o banco, com `data/reports/*.json` e com `lauda/reproducao.json`

#### Scenario: Changes anteriores arquivadas e aprovadas
- **WHEN** `openspec list` e `lauda/auditoria/` são inspecionados
- **THEN** não há change ativa além desta e cada uma das quatro anteriores está em `openspec/changes/archive/` com seu `AUDITORIA_<change>.md` cuja última seção (auditoria ou re-auditoria N) tem veredito sem ❌
