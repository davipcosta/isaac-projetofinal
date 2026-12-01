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
  ordenadas pela PK, colunas em ordem fixa), gravado em `<paths.reports>/gold_fingerprint.json` ao fim da camada gold.
- Alvo `make all` (= `make run` + `make notebooks`) e alvo `make reproduce`: confere a Bronze contra a referência,
  apaga o banco e os relatórios de `data/reports/` (preserva `data/bronze/`, `data/benchmarks/` e `data/logs/`), roda
  Silver e Gold do zero sobre a Bronze versionada e compara a impressão digital com a referência versionada.
- Testes de integração de ponta a ponta (marker `integration`):
  - conservação de totais Bronze → Silver → Gold (óbitos, nascidos vivos e domicílios), no estado e por município;
  - contagens por camada;
  - integridade referencial nos dois esquemas;
  - idempotência do pipeline completo;
  - clone novo do repositório reproduz a referência.
- Revisão final de toda a `lauda/` (README com o passo a passo final, `07_testes.md` com os resultados consolidados).
- `lauda/auditoria/AUDITORIA_FINAL.md`, a auditoria do projeto inteiro feita pelo reviewer, que é também a auditoria
  desta change e traz o resumo final do projeto.

## Capabilities

### New Capabilities
- `reprodutibilidade`: garantia verificável de que o pipeline reexecutado do zero produz a mesma Gold e conserva os totais entre camadas.

### Modified Capabilities
<!-- nenhuma: as capacidades anteriores não mudam de requisito -->

## Impact

- `src/gold/` ganha o cálculo da impressão digital (sem alterar as tabelas).
- `config.yaml` ganha a seção `reproducao` (arquivo da impressão digital em `paths.reports` e caminho da referência).
- `Makefile` ganha `all` e `reproduce`.
- Novos testes em `tests/integration/`.
- Nenhuma fonte nova, nenhuma tabela nova.
