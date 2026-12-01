# Design

## Context

As changes `setup-projeto`, `ingestao-bronze`, `limpeza-silver` e `agregacao-gold` estão implementadas e arquivadas,
cada uma com sua auditoria. Esta change não altera dados nem tabelas: só acrescenta a verificação. `data/` não é
versionado. Por isso a referência de reprodução precisa morar em `lauda/`.

## Goals / Non-Goals

**Goals:** provar reprodutibilidade e conservação; deixar a `lauda/` coerente e completa.

**Non-Goals:**
- Recoletar a Bronze em `make reproduce`. A reprodução usa a Bronze congelada (sha256 no manifesto e em
  `lauda/reproducao.json`). Recoletar é uma decisão explícita (`--refresh`), porque o IBGE e o Ministério das Cidades
  podem revisar as publicações. Quem não tem a Bronze roda `make all` (que coleta) e compara o hash com a referência
  publicada. Se divergir, o `reproduce` mostra se foi a fonte que mudou (sha256 da Bronze) ou o código.
- Novas análises.

## Decisions

1. **Serialização canônica** (`src/gold/fingerprint.py`):
   - As tabelas vêm de `duckdb_tables()` filtrado por `schema_name = 'gold'`, em ordem alfabética.
   - As colunas vêm de `duckdb_columns()` em ordem de declaração.
   - O hash de cada tabela é sha256(UTF-8 de `cabecalho + "\n" + linhas`). O cabeçalho é `json.dumps([[nome, tipo], …])`.
   - Cada linha é `json.dumps(lista_de_valores, ensure_ascii=False)` sobre `SELECT … ORDER BY <colunas da PK>`. Na
     lista, DECIMAL vira `str(Decimal)` (escala fixa do tipo), INTEGER e SMALLINT viram `int`, VARCHAR vira `str` e NULL
     vira `None` (`null`). O JSON escapa separadores, quebras de linha e aspas, e a serialização fica inequívoca.
   - O hash global é sha256 de `json.dumps([[tabela, hash], …])`.
   - Ficam no arquivo, mas fora do hash: versão do DuckDB, data/hora, sha256 do `manifest.json`.
   - *Alternativa:* hash do arquivo `.duckdb`, descartada porque o arquivo muda com metadados internos mesmo com
     conteúdo igual.
2. **Referência versionada**: `lauda/reproducao.json` = {hash global, hashes por tabela, sha256 de cada arquivo da
   Bronze, versão do DuckDB, data}. É gerada por `python -m src.gold.fingerprint --gravar-referencia`, depois da
   auditoria aprovada da Gold.
3. **`make reproduce`** = `python -m src.gold.fingerprint --reproduzir`:
   - confere os sha256 da Bronze contra a referência e para com código ≠ 0 se a fonte mudou;
   - apaga `data/warehouse.duckdb*` e `data/reports/*_qualidade.json` (preserva `data/bronze/`, `data/benchmarks/`,
     `data/logs/`);
   - roda `python -m src.pipeline --camadas silver gold`;
   - compara com `lauda/reproducao.json` e lista as tabelas divergentes.

   `make clean` não muda de comportamento.
4. **`make all`** = `make run` + `make notebooks`.
5. **Testes de ponta a ponta** em `tests/integration/` com marker `integration`:
   - Os testes de conservação leem a Bronze com `json` e não importam `src.silver` nem `src.gold`, o que é conferido
     por um teste estático. Assim o código não é testado com ele mesmo.
   - Os testes de idempotência rodam o pipeline num warehouse temporário (cópia da config com `paths.warehouse` em
     `tmp_path`), sem tocar no banco do usuário.
   - Na verificação final, a suíte de integração tem que rodar com **0 testes pulados**.

## Risks / Trade-offs

- [Mudança de versão do DuckDB alterar a representação de DECIMAL] → a versão é fixada no `requirements.txt` e gravada na referência; a serialização usa `Decimal` do Python, não o texto do DuckDB.
- [Empates na ordenação] → a ordenação é pela PK, única por definição.
