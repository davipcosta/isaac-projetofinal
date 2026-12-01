# Como retomar o projeto em outro PC

Estado em 2026-12-01 (fim do expediente).

## Onde paramos

| Change OpenSpec | Situação |
|---|---|
| `setup-projeto` | ✅ auditada e **arquivada** (`openspec/changes/archive/2026-12-01-setup-projeto/`) |
| `ingestao-bronze` | implementada pelo coder (10 arquivos coletados em `data/bronze/`, benchmark, `notebooks/01_bronze.ipynb`); **tester e reviewer estavam auditando**. Se `lauda/auditoria/AUDITORIA_ingestao-bronze.md` não existir ou estiver incompleto, rodar a auditoria de novo |
| `limpeza-silver` | spec aprovada pelo reviewer (com ressalvas já incorporadas) — falta implementar |
| `agregacao-gold` | spec aprovada pelo reviewer (com ressalvas já incorporadas) — falta implementar |
| `testes-e-auditoria-final` | spec aprovada pelo reviewer (com ressalvas já incorporadas) — falta implementar |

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

(`tar` preserva os links simbólicos de `.claude/skills/`.) Alternativa: repositório **privado** no GitHub — lembre que
`data/` está no `.gitignore`, então `data/bronze/` vai à parte ou é recoletado com `make run`.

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
