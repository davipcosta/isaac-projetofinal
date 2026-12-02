# Tasks

## 1. Impressão digital e reprodução

- [x] 1.1 Implementar `src/gold/fingerprint.py` (serialização canônica do design, sha256 por tabela e global, falha ruidosa para tabela sem PK e tipo não suportado, gravação em `<paths.reports>/<reproducao.impressao_digital>` ao fim da camada gold, `--gravar-referencia`, `--reproduzir`) e a seção `reproducao` do `config.yaml`; verificar com testes de "Mesmo conteúdo, mesma impressão digital", "Ordem de inserção não importa", "Conteúdo diferente, impressão digital diferente", "NULL distinto de texto", "Tabela ou coluna a mais", "Tabela sem PK" e "Tipo não suportado" sobre Golds sintéticas.
- [x] 1.2 Gerar e versionar `lauda/reproducao.json` a partir da execução auditada; verificar com "Referência coerente com a execução".
- [x] 1.3 Acrescentar os alvos `all` e `reproduce` ao `Makefile`; verificar com "Reprodução idêntica", "Reprodução divergente", "Bronze diferente da referência" e "Falha da Gold durante a reprodução" (estes três com `--config` em `tmp_path`), "Bronze, benchmarks e logs preservados", "make all a partir do estado limpo" e "Clone novo reproduz a referência".

## 2. Testes de ponta a ponta

- [x] 2.1 Escrever `tests/integration/` com "Óbitos e nascidos conservados", "Contagens e taxas por município", "Domicílios conservados", "Exposições recalculadas da fonte" (leitura da Bronze só com a biblioteca padrão e códigos SIDRA como constantes do teste, mais um teste estático de que esses módulos não importam `src.silver`/`src.gold`), "Contagens por camada", "Integridade genérica" e "Segunda execução de silver e gold" (warehouse, reports e logs em `tmp_path`); verificar com `pytest tests/integration -rs` após `make run`, com 0 pulados, e `make test-all` com 0 falhas e pulos justificados em `lauda/07_testes.md`.

## 3. Documentação e auditoria final

- [x] 3.1 Revisar toda a `lauda/` contra o código e o banco: README com o passo a passo final (`make setup`, `make all`, `make reproduce`; o clone já traz a Bronze; recoleta opcional com `--refresh` e como interpretar a divergência no `reproduce`); `07_testes.md` com os resultados consolidados de `make test-all` e da cobertura; números citados em 02, 06, 08 e 09 conferidos contra os relatórios (para `06`, contra `data/benchmarks/*.json`, antes de qualquer `make clean`); verificar que cada número citado bate com `data/reports/*.json`, `lauda/reproducao.json` ou consulta ao banco; verificar (sem editar) a coerência do `CLAUDE.md` e do `RETOMAR.md` — divergências vão ao usuário/orquestrador.
- [x] 3.2 Conferir que as quatro changes anteriores estão arquivadas e com auditoria sem ❌ na última seção; verificar com "Changes anteriores arquivadas e aprovadas".
- [x] 3.3 Reviewer escreve `lauda/auditoria/AUDITORIA_FINAL.md` (que é também a auditoria desta change, com tabela própria dos requisitos desta change) cobrindo o projeto inteiro (código, dados, modelagem, specs, testes, documentação e Gold sem nada sobrando), com o resumo final (a)–(e) exigido pela spec e veredito; verificar com "Relatório final presente e aprovado" e "Resumo final completo".

## Workflow follow-up

- Archive somente após ✅ (ou ⚠️ sem ❌) na auditoria final.
