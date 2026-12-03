# Design

## Context

As changes `setup-projeto`, `ingestao-bronze`, `limpeza-silver` e `agregacao-gold` estão implementadas e arquivadas,
cada uma com sua auditoria. Esta change não altera dados nem tabelas: só acrescenta a verificação.

Só `data/bronze/` (arquivos brutos + `manifest.json`) é versionado (`lauda/09` nº 12; `.gitattributes` com
`data/bronze/** -text`); banco, logs, benchmarks e `data/reports/` não são. Por isso a referência da Gold mora em
`lauda/reproducao.json`, versionada.

## Goals / Non-Goals

**Goals:** provar reprodutibilidade e conservação; deixar a `lauda/` coerente e completa.

**Non-Goals:**
- Recoletar a Bronze em `make reproduce`. A reprodução usa a Bronze congelada e versionada (sha256 no manifesto e em
  `lauda/reproducao.json`). Um clone do repositório já traz a Bronze: `make all` pula os 10 arquivos pelo sha256, sem
  requisições às fontes. Recoletar é uma decisão explícita (`--refresh`), porque o IBGE e o Ministério das Cidades
  podem revisar as publicações; isso gera diff em `data/bronze/` no git, e o `reproduce` acusa a fonte alterada
  (sha256 da Bronze) em vez de comparar a Gold.
- Novas análises.

## Decisions

1. **Serialização canônica** (`src/gold/fingerprint.py`):
   - As tabelas vêm de `duckdb_tables()` filtrado por `schema_name = 'gold'`, em ordem alfabética.
   - As colunas vêm de `duckdb_columns()` em ordem de declaração.
   - O hash de cada tabela é sha256(UTF-8 de `cabecalho + "\n" + linhas`). O cabeçalho é `json.dumps([[nome, tipo], …])`.
   - Cada linha é `json.dumps(lista_de_valores, ensure_ascii=False)` sobre `SELECT … ORDER BY <colunas da PK>`. Na
     lista, DECIMAL vira `str(Decimal)` (escala fixa do tipo), INTEGER e SMALLINT viram `int`, VARCHAR vira `str` e NULL
     vira `None` (`null`). O JSON escapa separadores, quebras de linha e aspas, e a serialização fica inequívoca.
   - Falha ruidosa: tabela do esquema `gold` sem PK, ou coluna de tipo fora de {DECIMAL, INTEGER, SMALLINT, VARCHAR},
     interrompem o cálculo com erro que nomeia a tabela ou a coluna.
   - O hash global é sha256 de `json.dumps([[tabela, hash], …])`.
   - Ficam no arquivo, mas fora do hash: versão do DuckDB, data/hora, sha256 do `manifest.json`.
   - *Alternativa:* hash do arquivo `.duckdb`, descartada porque o arquivo muda com metadados internos mesmo com
     conteúdo igual.
2. **Caminhos no `config.yaml`** (nada hardcoded): seção `reproducao` com `impressao_digital: gold_fingerprint.json`
   (gravado em `paths.reports`) e `referencia: lauda/reproducao.json`. O `Makefile` espelha o que precisar, coberto
   pelo teste de paridade já existente. Os testes de "Reprodução divergente" e "Bronze diferente" usam `--config`
   apontando para uma cópia da config em `tmp_path`, com referência, warehouse, reports e logs temporários.
3. **Referência versionada**: `lauda/reproducao.json` = {hash global, hashes por tabela, sha256 de cada arquivo da
   Bronze, versão do DuckDB, data}. É gerada por `python -m src.gold.fingerprint --gravar-referencia`, depois da
   auditoria aprovada da Gold.
4. **`make reproduce`** = `python -m src.gold.fingerprint --reproduzir`:
   - confere o sha256 de cada arquivo da Bronze contra `lauda/reproducao.json` e, se a fonte mudou, para com código ≠ 0
     **antes de apagar qualquer coisa** (a integridade contra o `manifest.json` continua a cargo da Silver);
   - apaga o banco (`paths.warehouse` e `.wal`), os relatórios de qualidade e a impressão digital anterior em
     `paths.reports` (preserva `data/bronze/`, `data/benchmarks/` e `data/logs/`);
   - roda `python -m src.pipeline --camadas silver gold`; se falhar, termina com código ≠ 0 sem declarar hash idêntico;
   - recalcula a impressão digital do banco recém-construído, em processo (não lê um arquivo que possa ser antigo), e
     compara com `lauda/reproducao.json`, listando as tabelas divergentes.

   `make clean` não muda de comportamento.
5. **`make all`** = `make run` + `make notebooks`.
6. **Testes de ponta a ponta** em `tests/integration/` com marker `integration`:
   - Os testes de conservação leem a Bronze com `json` (e `zipfile` + `openpyxl` só se precisarem do SINISA) e não
     importam `src.silver` nem `src.gold`, o que é conferido por um teste estático. Os códigos SIDRA são constantes do
     próprio teste, conforme `lauda/01`, e não lidos do `config.yaml`: o oráculo fica independente da config que o
     pipeline usa.
   - Os testes de idempotência rodam `--camadas silver gold` com uma cópia da config em que `paths.warehouse`,
     `paths.reports` e `paths.logs` apontam para `tmp_path`. A Bronze real é só lida, e o teste confere que
     `git status --porcelain data/bronze` continua vazio.
   - O teste "Clone novo reproduz a referência" clona o repositório (`git clone` local) num diretório temporário e roda
     lá `make setup`, `make all` e `make reproduce`.
   - Na verificação final, `pytest tests/integration -rs` (os testes desta change) roda com **0 pulados** após
     `make run`; `make test-all` roda com 0 falhas, e cada pulo remanescente (ex.: testes de permissão que não se
     reproduzem como root) aparece com motivo em `lauda/07_testes.md`.
7. **Auditoria desta change**: `lauda/auditoria/AUDITORIA_FINAL.md` é também a auditoria desta change (substitui
   `AUDITORIA_testes-e-auditoria-final.md`) e traz uma tabela própria com os requisitos desta change, além do resumo
   final do projeto (ver spec).

## Risks / Trade-offs

- [Mudança de versão do DuckDB alterar a representação de DECIMAL] → a versão é fixada no `requirements.txt` e gravada na referência; a serialização usa `Decimal` do Python, não o texto do DuckDB.
- [Empates na ordenação] → a ordenação é pela PK, única por definição; tabela sem PK falha o cálculo.
- [Fins de linha normalizados pelo git alterarem a Bronze] → `.gitattributes` com `-text` em `data/bronze/**`.
- [`make clean` apaga `data/benchmarks/`] → os números de `lauda/06` são conferidos contra `data/benchmarks/*.json` antes de qualquer `make clean`.
