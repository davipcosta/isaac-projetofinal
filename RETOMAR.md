# Como retomar o projeto

Estado em 2026-12-03 (sessão na web, claude.ai/code; branch `claude/bronze-ingestion-review-1pzl34` do repositório
privado `davipcosta/isaac-projetofinal`).

## Onde paramos: projeto concluído

As oito changes estão **arquivadas** (`openspec/changes/archive/`); `openspec list` não mostra change ativa. A última,
`migracao-postgresql`, trocou o banco DuckDB pelo **PostgreSQL** (decisões 75–81 de `lauda/09`): conexão na seção
`database` do `config.yaml` + variáveis `PG*` (senha só em `PGPASSWORD` no `.env`, copiado de `.env.example`), `make db`
cria o banco, testes com banco temporário por teste; Gold idêntica (hash `f9bc7e65…b014f`); **sem revisão de spec nem
auditoria, por decisão do usuário**. Para rodar aqui: `pg_ctlcluster 16 main start` e `.env` com `PGPASSWORD`.
A anterior, `dashboard-apresentacao`, reorganizou o dashboard para a apresentação oral: seis seções com apresentador (Introdução e
Dados e ligações: Rafael; H1: Ramon; H2: Thiago; H3: Davi; Municípios sem apresentador), estilo Bootstrap em CSS local,
filtros no topo, textos em `src/dashboard/conteudo.yaml`, critério descritivo por hipótese, sem gráficos de linha e
paleta rosa do desfecho (decisões 65–74 de `lauda/09`). Spec revisada em
`lauda/auditoria/REVISAO_SPEC_dashboard-apresentacao.md`; **sem auditoria final, por decisão do usuário** (decisão 74).
Observações do tester ainda abertas (baixa severidade, `lauda/07`): O2, entrada duplicada no manifesto conta duas vezes;
O3, com `conteudo.yaml` inválido o diagrama perde as arestas. A O1 (cor das dispersões) foi resolvida ajustando a spec:
nas dispersões a cor identifica o quartil ou o grupo.

| Change | Auditoria |
|---|---|
| `setup-projeto` | ✅ `lauda/auditoria/AUDITORIA_setup-projeto.md` |
| `ingestao-bronze` | ✅ (re-auditoria 1) `AUDITORIA_ingestao-bronze.md` |
| `limpeza-silver` | ✅ (re-auditoria 1) `AUDITORIA_limpeza-silver.md` |
| `agregacao-gold` | ⚠️ sem ❌ `AUDITORIA_agregacao-gold.md` (ressalvas resolvidas na change final) |
| `testes-e-auditoria-final` | ⚠️ sem ❌ `AUDITORIA_FINAL.md` (auditoria do projeto inteiro + resumo final) |
| `dashboard-streamlit` | ⚠️ sem ❌ `AUDITORIA_dashboard-streamlit.md` (❌ B1/B2 resolvidos; re-auditoria dispensada pelo usuário, conferência do orquestrador) |
| `dashboard-apresentacao` | dispensada pelo usuário (sem `AUDITORIA_dashboard-apresentacao.md`); revisão de spec ⚠️ sem ❌; `make test` verde |
| `migracao-postgresql` | dispensada pelo usuário (sem revisão de spec nem auditoria); `make test-all` e `make reproduce` verdes |

Ressalvas ainda abertas, nenhuma obrigatória (ver `AUDITORIA_FINAL.md`, seção (e)):
- R5 (Bronze): num clone, o notebook `01_bronze` mostra "Benchmark ainda não executado" (o JSON do benchmark não é versionado).
- W3: acrescentar a 3.ª medição do benchmark (1,26×, 95 % do teto de Amdahl) ao `lauda/06` e escrever a faixa como 1,26–1,64×.
- Observação: validar no `load_config` se o componente de cada faixa de idade bate com `idade_min_dias`/`idade_max_dias`.

Decisões já tomadas (não reabrir): tema 3, pergunta e hipóteses em `lauda/01_objetivo_e_recorte.md`; nada de DATASUS;
PostgreSQL (migrado do DuckDB na change `migracao-postgresql`); **um notebook por camada** (`01_bronze`, `02_silver`, `03_gold`) chamando o código de `src/`; Bronze versionada;
símbolos `..`/`...`/`X` do SIDRA interrompem a camada (CLAUDE.md).

## Reproduzir em outra máquina

O repositório é a fonte: `git clone` (ou `git pull`) já traz a Bronze. Banco, logs, relatórios e benchmarks não são
versionados e se refazem com os comandos abaixo.

1. Instalar `uv` e `make` (e, para mexer nas specs, Node/npm e `npm install -g @fission-ai/openspec@2.2.0`).
2. Na pasta do projeto: `make setup`, `make all` (pipeline + notebooks; a Bronze é pulada pelo sha256) e
   `make reproduce` (deve dizer "Reprodução idêntica": hash global `f9bc7e65…b014f` de `lauda/reproducao.json`).
3. Testes: `make test` (sem integração) e `make test-all` (tudo).
