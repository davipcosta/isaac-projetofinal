# Revisão de spec (Modo 1) — `testes-e-auditoria-final` — 2ª rodada

- **Data:** 2026-12-01 (sessão na web). **Revisor:** reviewer. `openspec validate testes-e-auditoria-final --strict` → válido.
- **Veredito:** ⚠️ aprovada com ressalvas. C1–C9 são obrigatórias antes da implementação (aplicadas como sugerido,
  dispensam nova rodada); C10–C14 recomendadas. Coerente com `limpeza-silver` e `agregacao-gold`.

## Obrigatórias

| # | Problema | Correção |
|---|---|---|
| C1 | Texto supõe `data/` não versionado | design (Context, Non-Goals), spec ("Referência de reprodução versionada") e task 3.1: só `data/bronze/` é versionado (`lauda/09` nº 12); clone já traz a Bronze, `make all` pula os 10 arquivos; `--refresh` gera diff em `data/bronze/` e o `reproduce` acusa a fonte alterada. Revisar também `RETOMAR.md`. |
| C2 | Contra o que o `reproduce` confere a Bronze (manifesto × `lauda/reproducao.json`) | Requisito: sha256 de cada arquivo da Bronze contra `lauda/reproducao.json`; a integridade contra o `manifest.json` fica com a Silver. |
| C3 | Proposta "apaga logs" × design "preserva `data/logs/`" | Proposta: apaga o banco e `data/reports/` (preserva `data/bronze/`, `data/benchmarks/`, `data/logs/`). Cenário "Bronze, benchmarks e logs preservados": `git status --porcelain data/bronze` vazio; benchmarks e logs mantidos (log só cresce). |
| C4 | `reproduce` pode comparar impressão digital velha | Apagar também `gold_fingerprint.json` (ou recalcular em processo). Cenário: gold falha no `reproduce` → código ≠ 0, sem declarar hash idêntico. "Bronze diferente da referência": sem comparar a Gold **e sem apagar o banco**. |
| C5 | Caminhos hardcoded | `paths.reports` e `reproducao.referencia` no `config.yaml` (Makefile espelha, com teste de paridade); testes com `--config` em `tmp_path`. |
| C6 | Teste de idempotência sobrescreveria dados do usuário | `--camadas silver gold` com config cujo `paths.warehouse`, `paths.reports` e `paths.logs` apontam para `tmp_path`; Bronze só lida; `git status --porcelain data/bronze` vazio. Cenário "Segunda execução completa" → "silver e gold executadas duas vezes". |
| C7 | "0 pulados" inalcançável (root, sem git/uv, rede) | `pytest tests/integration -rs` (desta change) com 0 pulados após `make run`; `make test-all` com 0 falhas e cada pulo justificado em `lauda/07_testes.md`. |
| C8 | Resumo final não especificado | `AUDITORIA_FINAL.md` SHALL conter: (a) pergunta e o que a Gold mostra para H1–H3 (descritivo) + análise seguinte; (b) datasets (fontes, 10 arquivos, URL, sha256); (c) tabelas Silver e Gold com PK/FK de `duckdb_constraints()`; (d) resultado de `make test-all` e cobertura; (e) pontos da auditoria final e ⚠️ abertas de cada change (inclusive R1–R4 da Bronze). Cenário: relatório contém (a)–(e) e os números batem com o banco. |
| C9 | Quem audita esta change | `AUDITORIA_FINAL.md` é também a auditoria desta change, com tabela própria dos requisitos. "Changes anteriores arquivadas e aprovadas": a **última** seção (auditoria ou re-auditoria N) sem ❌. |

## Recomendadas

| # | Correção |
|---|---|
| C10 | Cenário por município: contagens do fato = soma 2021–2023 recalculada da Bronze; taxa difere ≤ 0,01. Totais do triênio: pós-neonatal 1.087; neonatal precoce 1.472; nascidos vivos 371.017. |
| C11 | Cenário "Contagens por camada" com os valores aprovados (municipio 144; obito_infantil 1.296; nascido_vivo 432; prestador_agua 56; municipio_prestador_agua 117; sinisa_atendimento_agua 116; dim_municipio 144; dim_tipo_prestador_agua 5; fato 144) — conferir contra o implementado — ou tirar da proposta. |
| C12 | Integridade não pode passar com zero restrições: catálogo lista 12 PKs/12 FKs na Silver e 3 PKs/2 FKs na Gold. Fórmula do esgoto por extenso: 100 × Σ(72113, 92858, 72114, 72115, 92861) / 46292; códigos SIDRA como constantes do teste (oráculo independente do config). |
| C13 | Cabeçalho da impressão digital: usar `json.dumps([[nome, tipo], …])` na spec e no design. Cenários: tabela gold sem PK → falha nomeando a tabela; tipo fora de {DECIMAL, INTEGER, SMALLINT, VARCHAR} → falha nomeando a coluna. |
| C14 | Cenário "Clone novo reproduz a referência" (clone temporário, `make setup`/`all`/`reproduce`, 10 pulados, 0 requisições, hash igual). Task 3.1: conferir `data/benchmarks/*.json` antes de qualquer `make clean`. Trocar "referências … também no `CLAUDE.md`" por "verificar (sem editar) a coerência do `CLAUDE.md`; divergências vão ao usuário". |

> Os números de C11/C12 vêm das specs aprovadas; confirmar contra o implementado da Silver/Gold ao aplicar.
