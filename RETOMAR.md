# Como retomar o projeto em outro PC

Estado em 2026-12-01 (sessão na web, claude.ai/code; branch `claude/bronze-ingestion-review-1pzl34`).

## Onde paramos

| Change OpenSpec | Situação |
|---|---|
| `setup-projeto` | ✅ auditada e **arquivada** (`openspec/changes/archive/2026-12-01-setup-projeto/`) |
| `ingestao-bronze` | ✅ re-auditada e **arquivada** (`openspec/changes/archive/2026-12-01-ingestao-bronze/`). Bronze recoletada na web em 2026-12-01 19:04Z (bytes iguais aos auditados) e **versionada** em `data/bronze/` (`.gitattributes` com `-text`). Ressalvas abertas (⚠️, sem bloqueio): R1 ganho do benchmark como faixa 1,3–1,6×; R2 teste `git check-attr` do `.gitattributes`; R3 testes de log (ANSI, `quiet_jupyter_logs`, `KERNEL_ARGUMENTS`, `display_path`); R4 5 logs de erro com caminho absoluto — ver `lauda/auditoria/AUDITORIA_ingestao-bronze.md` |
| `limpeza-silver` | ✅ re-auditada e **arquivada** (`openspec/changes/archive/2026-12-02-limpeza-silver/`); 12 tabelas em 3FN no schema `silver`. Ressalvas abertas: O1 ramo inalcançável em `sinisa.py:71`; O3 notebook `02_silver` com campo `"V"` e caminhos fixos (só exibição). **Pendente com o usuário:** alinhar o `CLAUDE.md` sobre `..`/`...`/`X` do SIDRA (spec manda parar a camada) |
| `agregacao-gold` | ⚠️ auditada (sem ❌) e **arquivada** (`openspec/changes/archive/2026-12-02-agregacao-gold/`); 3 tabelas no schema `gold`, notebook `03_gold`, `lauda/08`. Ressalvas G1, D2, D3, C3, C5, C6 vão para a rodada do coder da `testes-e-auditoria-final` |
| `testes-e-auditoria-final` | spec revisada de novo na web (2ª rodada, ⚠️ C1–C14 aplicadas: `lauda/auditoria/REVISAO_SPEC_testes-e-auditoria-final.md`) — em implementação |

Decisões já tomadas (não reabrir): tema 3, pergunta e hipóteses em `lauda/01_objetivo_e_recorte.md`; nada de DATASUS;
DuckDB; **um notebook por camada** (`01_bronze`, `02_silver`, `03_gold`) chamando o código de `src/`.

## Levar para o outro PC

Copie a pasta inteira **sem `.venv/`** (356 MB, não é portável). Inclua `data/bronze/` (22 MB) para não recoletar
(o IBGE pode revisar séries e mudar o sha256). Exemplo, depois que os agentes terminarem:

```bash
cd ~/Documentos
tar --exclude='isaac-projetofinal/.venv' --exclude='*/__pycache__' --exclude='*/.pytest_cache' \
    -czf isaac-projetofinal.tar.gz isaac-projetofinal
```

(`tar` preserva os links simbólicos de `.claude/skills/`.) Alternativa (a usada agora): repositório **privado** no GitHub
(`davipcosta/isaac-projetofinal`). `data/bronze/` é versionado (só banco, logs, benchmarks e relatórios ficam fora),
então um clone já traz a Bronze; no PC do trabalho basta `git pull`.

Opcional: a memória do Claude fica em `~/.claude/projects/-home-davipcosta-Documentos-isaac-projetofinal/memory/`
(só é reaproveitada se o projeto ficar no mesmo caminho; o essencial já está no `CLAUDE.md`).

## No outro PC

1. Instalar: Claude Code, `uv`, `make`, Node/npm e OpenSpec (`npm install -g @fission-ai/openspec@2.2.0`, ou com
   `--prefix ~/.local` sem sudo).
2. Na pasta do projeto: `make setup` (cria `.venv` com Python 3.12) e `make test` (deve passar tudo).
3. Abrir `claude` na pasta e pedir:

> Leia o CLAUDE.md e o RETOMAR.md, rode `openspec list` e veja `lauda/auditoria/`. Continue o pipeline com o ciclo
> coder → tester + reviewer (agentes em `.claude/agents/`): conclua a auditoria da `ingestao-bronze`, marque as tasks
> e arquive; depois implemente `limpeza-silver`, `agregacao-gold` e `testes-e-auditoria-final`, cada uma só arquivada
> após ✅ do reviewer. No fim, gere `lauda/auditoria/AUDITORIA_FINAL.md` e o resumo pedido no prompt original.
