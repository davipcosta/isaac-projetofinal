# Como retomar o projeto

Estado em 2026-12-02 (sessão na web, claude.ai/code; branch `claude/bronze-ingestion-review-1pzl34` do repositório
privado `davipcosta/isaac-projetofinal`).

## Onde paramos

| Change OpenSpec | Situação |
|---|---|
| `setup-projeto` | ✅ auditada e **arquivada** (`openspec/changes/archive/2026-12-01-setup-projeto/`) |
| `ingestao-bronze` | ✅ re-auditada e **arquivada**. Bronze recoletada em 2026-12-01 19:04Z (bytes iguais aos auditados) e **versionada** em `data/bronze/` (`.gitattributes` com `-text`). Ressalvas R1–R4 resolvidas nas rodadas seguintes |
| `limpeza-silver` | ✅ re-auditada e **arquivada**; 12 tabelas em 3FN no schema `silver`. Ressalvas O1 e O3 resolvidas depois |
| `agregacao-gold` | ⚠️ auditada (sem ❌) e **arquivada**; 3 tabelas no schema `gold`, notebook `03_gold`, `lauda/08`. Ressalvas G1, D2, D3, C3, C5, C6 resolvidas na change seguinte |
| `testes-e-auditoria-final` | spec revisada (2ª rodada, `lauda/auditoria/REVISAO_SPEC_testes-e-auditoria-final.md`); coder concluiu 1.1–1.3 (impressão digital, `lauda/reproducao.json`, `make all`/`make reproduce`); **tester** escrevendo os testes 1.x/2.1; depois o **reviewer** escreve `lauda/auditoria/AUDITORIA_FINAL.md` (que é também a auditoria desta change) e então arquiva |

**Pendente com o usuário:** o `CLAUDE.md` diz que `..`/`...`/`X` do SIDRA viram NULL com motivo; a spec aprovada e o
código interrompem a camada (símbolos não ocorrem nos dados). Só o usuário altera o `CLAUDE.md`.

Decisões já tomadas (não reabrir): tema 3, pergunta e hipóteses em `lauda/01_objetivo_e_recorte.md`; nada de DATASUS;
DuckDB; **um notebook por camada** (`01_bronze`, `02_silver`, `03_gold`) chamando o código de `src/`; Bronze versionada.

## Retomar em outra máquina

O repositório é a fonte: `git clone` (ou `git pull`) já traz a Bronze. `data/warehouse.duckdb`, logs, relatórios e
benchmarks não são versionados e se refazem com os comandos abaixo.

1. Instalar: Claude Code, `uv`, `make`, Node/npm e OpenSpec (`npm install -g @fission-ai/openspec@2.2.0`, ou com
   `--prefix ~/.local` sem sudo).
2. Na pasta do projeto: `make setup`, `make all` (pipeline + notebooks; a Bronze é pulada pelo sha256) e
   `make reproduce` (confere a Gold contra `lauda/reproducao.json`); `make test` / `make test-all`.
3. Abrir `claude` na pasta e pedir:

> Leia o CLAUDE.md e o RETOMAR.md, rode `openspec list` e veja `lauda/auditoria/`. Conclua a change
> `testes-e-auditoria-final` com o ciclo tester + reviewer (agentes em `.claude/agents/`), arquive após a auditoria
> final sem ❌ e me mostre o resumo de `lauda/auditoria/AUDITORIA_FINAL.md`.
