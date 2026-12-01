# Spec Delta

## Purpose

Tornar verificável a exigência do enunciado de que qualquer pessoa reexecute o pipeline do zero e chegue à mesma Gold,
com os totais conservados da fonte bruta até a camada final.

## ADDED Requirements

### Requirement: Impressão digital da Gold
Ao fim da camada gold, o pipeline SHALL calcular um sha256 por tabela do esquema `gold` (listadas pelo catálogo) e um sha256 global sobre uma serialização inequívoca (cabeçalho `nome:tipo` das colunas e cada linha como lista JSON UTF-8, ordenada pela PK, com DECIMAL em texto de escala fixa e NULL como `null`), e SHALL gravá-los em `data/reports/gold_fingerprint.json` com a versão do DuckDB e o sha256 do manifesto da Bronze fora do hash.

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

### Requirement: Referência de reprodução versionada
O projeto SHALL versionar em `lauda/reproducao.json` o hash global de referência da Gold, os hashes por tabela e o sha256 de cada arquivo da Bronze usados para obtê-lo, para que quem não tem `data/` possa comparar o resultado.

#### Scenario: Referência coerente com a execução
- **WHEN** `make run` termina sobre a Bronze do manifesto
- **THEN** o hash global em `data/reports/gold_fingerprint.json` é igual ao de `lauda/reproducao.json`, e os sha256 da Bronze listados lá são iguais aos do manifesto

### Requirement: Reprodução do zero
O comando `make reproduce` SHALL conferir os sha256 da Bronze contra o manifesto, apagar o banco e os relatórios de qualidade (preservando `data/bronze/`, `data/benchmarks/` e a referência), reexecutar Silver e Gold e comparar o novo hash global com o de `lauda/reproducao.json`.

#### Scenario: Reprodução idêntica
- **WHEN** o usuário roda `make reproduce` com a Bronze íntegra
- **THEN** o comando informa que o hash global é idêntico ao de referência e termina com código 0

#### Scenario: Reprodução divergente
- **WHEN** o hash global obtido difere do de referência
- **THEN** o comando lista as tabelas cujos hashes diferem e termina com código diferente de zero

#### Scenario: Bronze diferente da referência
- **WHEN** algum arquivo da Bronze tem sha256 diferente do registrado em `lauda/reproducao.json`
- **THEN** o comando avisa que a fonte mudou (possível revisão do IBGE), nomeia os arquivos e termina com código diferente de zero sem comparar a Gold

#### Scenario: Benchmarks preservados
- **WHEN** `make reproduce` termina
- **THEN** `data/bronze/` e `data/benchmarks/` continuam com os mesmos arquivos

### Requirement: Execução completa com notebooks
O alvo `make all` SHALL executar o pipeline e, em seguida, os notebooks de camada `01_bronze`, `02_silver` e `03_gold`, em ordem.

#### Scenario: make all a partir do estado limpo
- **WHEN** o usuário roda `make clean` e depois `make all`, com a Bronze presente
- **THEN** o pipeline e os três notebooks executam sem erro e o comando termina com código 0

### Requirement: Conservação de totais de ponta a ponta
Os totais do estado SHALL ser iguais nas camadas, recalculados por testes que leem os JSON da Bronze só com a biblioteca padrão (tratando `-` como zero) e sem importar `src.silver` nem `src.gold`: óbitos pós-neonatais, óbitos neonatais precoces e nascidos vivos (Bronze = Silver = Gold) e domicílios do Censo (total SIDRA da Bronze = soma das folhas da Silver).

#### Scenario: Óbitos e nascidos conservados
- **WHEN** os totais são recalculados dos arquivos da Bronze, da Silver e da Gold
- **THEN** os três valores coincidem para cada medida

#### Scenario: Domicílios conservados
- **WHEN** o total de domicílios do PA é recalculado da Bronze (categorias de total) e da Silver (soma das folhas)
- **THEN** os valores coincidem, para água e para esgoto

#### Scenario: Exposições recalculadas da fonte
- **WHEN** `pct_dom_sem_rede_agua` (100 − 100 × 72144/72129) e `pct_dom_esgoto_precario` são recalculados da Bronze para cada município
- **THEN** diferem dos valores da Gold em no máximo 0,01

### Requirement: Integridade e idempotência do pipeline completo
Após `make run`, nenhuma FK declarada (lida de `duckdb_constraints()`) SHALL ter valor órfão e nenhuma PK SHALL ter duplicata, e uma segunda execução completa num warehouse temporário SHALL produzir as mesmas contagens por tabela e o mesmo hash global.

#### Scenario: Integridade genérica
- **WHEN** todas as FKs e PKs dos esquemas `silver` e `gold` são verificadas a partir do catálogo
- **THEN** não há órfãos nem duplicatas

#### Scenario: Segunda execução completa
- **WHEN** o pipeline é executado duas vezes seguidas num warehouse temporário sobre a mesma Bronze
- **THEN** as contagens de todas as tabelas e o hash global da Gold são iguais nas duas execuções

### Requirement: Auditoria final do projeto
O projeto SHALL ter `lauda/auditoria/AUDITORIA_FINAL.md`, escrito pelo reviewer, cobrindo código, dados, modelagem, aderência às specs, testes, documentação e "Gold sem nada sobrando", com veredito final, e as quatro changes anteriores SHALL estar arquivadas com auditoria ✅ ou ⚠️ sem ❌.

#### Scenario: Relatório final presente e aprovado
- **WHEN** a change é arquivada
- **THEN** `lauda/auditoria/AUDITORIA_FINAL.md` existe, cobre as sete dimensões e tem veredito final ✅ ou ⚠️ sem itens ❌

#### Scenario: Changes anteriores arquivadas e aprovadas
- **WHEN** `openspec list` e `lauda/auditoria/` são inspecionados
- **THEN** não há change ativa além desta e cada uma das quatro anteriores está em `openspec/changes/archive/` com seu `AUDITORIA_<change>.md` com veredito final sem ❌
