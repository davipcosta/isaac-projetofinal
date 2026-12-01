# Tasks

## 1. Impressão digital e reprodução

- [ ] 1.1 Implementar `src/gold/fingerprint.py` (serialização canônica do design, sha256 por tabela e global, gravação em `data/reports/gold_fingerprint.json` ao fim da camada gold, `--gravar-referencia`, `--reproduzir`); verificar com testes de "Mesmo conteúdo, mesma impressão digital", "Ordem de inserção não importa", "Conteúdo diferente, impressão digital diferente", "NULL distinto de texto" e "Tabela ou coluna a mais" sobre Golds sintéticas.
- [ ] 1.2 Gerar e versionar `lauda/reproducao.json` a partir da execução auditada; verificar com "Referência coerente com a execução".
- [ ] 1.3 Acrescentar os alvos `all` e `reproduce` ao `Makefile`; verificar com "Reprodução idêntica", "Reprodução divergente" e "Bronze diferente da referência" (estes dois com cópias temporárias), "Benchmarks preservados" e "make all a partir do estado limpo".

## 2. Testes de ponta a ponta

- [ ] 2.1 Escrever `tests/integration/` com "Óbitos e nascidos conservados", "Domicílios conservados", "Exposições recalculadas da fonte" (leitura da Bronze só com `json`, mais um teste estático de que esses módulos não importam `src.silver`/`src.gold`), "Integridade genérica" e "Segunda execução completa" (warehouse temporário); verificar com `make test-all` após `make run`, com 0 testes pulados.

## 3. Documentação e auditoria final

- [ ] 3.1 Revisar toda a `lauda/` contra o código e o banco: README com o passo a passo final (`make setup`, `make all`, `make reproduce`, caminho para quem não tem a Bronze); `07_testes.md` com os resultados consolidados de `make test-all` e da cobertura; números citados em 02, 06, 08 e 09 conferidos contra os relatórios; referências a notebooks coerentes (`01_bronze`, `02_silver`, `03_gold`) também no `CLAUDE.md`; verificar que cada número citado bate com `data/reports/*.json`, `lauda/reproducao.json` ou consulta ao banco.
- [ ] 3.2 Conferir que as quatro changes anteriores estão arquivadas e com auditoria sem ❌; verificar com "Changes anteriores arquivadas e aprovadas".
- [ ] 3.3 Reviewer escreve `lauda/auditoria/AUDITORIA_FINAL.md` cobrindo o projeto inteiro (código, dados, modelagem, specs, testes, documentação e Gold sem nada sobrando), com veredito; verificar com "Relatório final presente e aprovado".

## Workflow follow-up

- Archive somente após ✅ (ou ⚠️ sem ❌) na auditoria final.
