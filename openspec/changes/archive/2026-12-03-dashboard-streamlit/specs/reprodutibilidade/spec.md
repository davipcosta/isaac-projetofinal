# Spec Delta

## MODIFIED Requirements

### Requirement: Execução completa com notebooks
O alvo `make all` SHALL executar o pipeline e, em seguida, os notebooks de camada `01_bronze`, `02_silver` e `03_gold`, em ordem.

#### Scenario: make all a partir do estado limpo
- **WHEN** o usuário roda `make clean` e depois `make all`, com a Bronze presente
- **THEN** o pipeline e os três notebooks executam sem erro e o comando termina com código 0

#### Scenario: Clone novo reproduz a referência
- **WHEN** o repositório é clonado num diretório temporário e lá se rodam `make setup`, `make all` e `make reproduce`
- **THEN** a Bronze é pulada (11 pulados, 0 requisições às fontes) e o hash global é igual ao de `lauda/reproducao.json`

### Requirement: Integridade e idempotência do pipeline completo
Após `make run`, nenhuma FK declarada (lida de `duckdb_constraints()`) SHALL ter valor órfão e nenhuma PK SHALL ter duplicata, e uma segunda execução de silver e gold num warehouse temporário SHALL produzir as mesmas contagens por tabela e o mesmo hash global.

#### Scenario: Integridade genérica
- **WHEN** todas as FKs e PKs dos esquemas `silver` e `gold` são verificadas a partir do catálogo
- **THEN** não há órfãos nem duplicatas, e o catálogo lista 13 PKs e 13 FKs na Silver e as PKs e FKs da Gold fixadas na spec `camada-gold` (nenhum dos esquemas passa com zero restrições)

#### Scenario: Segunda execução de silver e gold
- **WHEN** silver e gold são executadas duas vezes seguidas com `paths.warehouse`, `paths.reports` e `paths.logs` em diretório temporário, sobre a mesma Bronze
- **THEN** as contagens de todas as tabelas e o hash global da Gold são iguais nas duas execuções, e `git status --porcelain data/bronze` continua vazio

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
