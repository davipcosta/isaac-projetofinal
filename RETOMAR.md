# Como retomar o projeto

Estado em 2026-12-03 (sessão na web, claude.ai/code; branch `claude/bronze-ingestion-review-1pzl34` do repositório
privado `davipcosta/isaac-projetofinal`).

## Onde paramos: projeto concluído

As seis changes OpenSpec estão **arquivadas** (`openspec/changes/archive/`); `openspec list` não mostra change ativa.

| Change | Auditoria |
|---|---|
| `setup-projeto` | ✅ `lauda/auditoria/AUDITORIA_setup-projeto.md` |
| `ingestao-bronze` | ✅ (re-auditoria 1) `AUDITORIA_ingestao-bronze.md` |
| `limpeza-silver` | ✅ (re-auditoria 1) `AUDITORIA_limpeza-silver.md` |
| `agregacao-gold` | ⚠️ sem ❌ `AUDITORIA_agregacao-gold.md` (ressalvas resolvidas na change final) |
| `testes-e-auditoria-final` | ⚠️ sem ❌ `AUDITORIA_FINAL.md` (auditoria do projeto inteiro + resumo final) |
| `dashboard-streamlit` | ⚠️ sem ❌ `AUDITORIA_dashboard-streamlit.md` (❌ B1/B2 resolvidos; re-auditoria dispensada pelo usuário, conferência do orquestrador) |

Ressalvas ainda abertas, nenhuma obrigatória (ver `AUDITORIA_FINAL.md`, seção (e)):
- Dashboard: título do ranking "Menores valores" cortado no fim (só visual).
- R5 (Bronze): num clone, o notebook `01_bronze` mostra "Benchmark ainda não executado" (o JSON do benchmark não é versionado).
- W3: acrescentar a 3.ª medição do benchmark (1,26×, 95 % do teto de Amdahl) ao `lauda/06` e escrever a faixa como 1,26–1,64×.
- Observação: validar no `load_config` se o componente de cada faixa de idade bate com `idade_min_dias`/`idade_max_dias`.

Decisões já tomadas (não reabrir): tema 3, pergunta e hipóteses em `lauda/01_objetivo_e_recorte.md`; nada de DATASUS;
DuckDB; **um notebook por camada** (`01_bronze`, `02_silver`, `03_gold`) chamando o código de `src/`; Bronze versionada;
símbolos `..`/`...`/`X` do SIDRA interrompem a camada (CLAUDE.md).

## Reproduzir em outra máquina

O repositório é a fonte: `git clone` (ou `git pull`) já traz a Bronze. Banco, logs, relatórios e benchmarks não são
versionados e se refazem com os comandos abaixo.

1. Instalar `uv` e `make` (e, para mexer nas specs, Node/npm e `npm install -g @fission-ai/openspec@2.2.0`).
2. Na pasta do projeto: `make setup`, `make all` (pipeline + notebooks; a Bronze é pulada pelo sha256) e
   `make reproduce` (deve dizer "Reprodução idêntica": hash global `f9bc7e65…b014f` de `lauda/reproducao.json`).
3. Testes: `make test` (sem integração) e `make test-all` (tudo).
