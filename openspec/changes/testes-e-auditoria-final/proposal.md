# Proposal

## Why

O critério central do enunciado é que "alguém de fora consiga reexecutar o pipeline do zero e chegar à mesma gold".
Até aqui cada camada foi testada e auditada isoladamente. Falta provar, de ponta a ponta, que:
- uma execução do zero reproduz exatamente a mesma Gold;
- os totais se conservam da fonte bruta até a Gold;
- a documentação inteira (`lauda/`) descreve o que o código de fato faz.

Esta change fecha o projeto com essa prova e com a auditoria final.

## What Changes

- Impressão digital da Gold: hash sha256 do conteúdo das tabelas da Gold, exportado de forma canônica (linhas
  ordenadas pela PK, colunas em ordem fixa), gravado em `data/reports/gold_fingerprint.json` ao fim da camada gold.
- Alvo `make all` (= `make run` + `make notebooks`) e alvo `make reproduce`: apaga banco, relatórios e logs, roda o
  pipeline do zero sobre a Bronze e compara a impressão digital com a anterior.
- Testes de integração de ponta a ponta (marker `integration`):
  - conservação de totais Bronze → Silver → Gold (óbitos, nascidos vivos e domicílios);
  - contagens por camada;
  - integridade referencial nos dois esquemas;
  - idempotência do pipeline completo.
- Revisão final de toda a `lauda/` (README com o passo a passo final, `07_testes.md` com os resultados consolidados).
- `lauda/auditoria/AUDITORIA_FINAL.md`, a auditoria do projeto inteiro feita pelo reviewer.

## Capabilities

### New Capabilities
- `reprodutibilidade`: garantia verificável de que o pipeline reexecutado do zero produz a mesma Gold e conserva os totais entre camadas.

### Modified Capabilities
<!-- nenhuma: as capacidades anteriores não mudam de requisito -->

## Impact

- `src/gold/` ganha o cálculo da impressão digital (sem alterar as tabelas).
- `Makefile` ganha `all` e `reproduce`.
- Novos testes em `tests/` (integração).
- Nenhuma fonte nova, nenhuma tabela nova.
