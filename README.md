# Git Graph Visualizer

Visualizador desktop de repositórios Git locais, em **Python 3 + Qt6 (PySide6)**.
A v1 é **somente leitura**: selecione a pasta de um repositório e veja, num
design system dark inspirado nas referências em `inspo/`:

- **Topo** — nome do repositório e branch atual (ou `detached @ <hash>`);
- **Arquivos alterados** — `git status` em relação ao último commit, com
  badges por tipo: `A` adicionado, `M` modificado, `D` removido, `R` renomeado
  (exibido como `antigo → novo`), `?` não rastreado, incluindo staged;
- **Commits** — tabela com o grafo de branches/merges desenhado em lanes
  coloridas, hash curto, mensagem e data (limite de 100 commits, `--all`).
  Clicar num commit abre, dentro do próprio card, o diff dele contra o
  primeiro pai: arquivos adicionados/removidos/editados agrupados, com
  linhas adicionadas (verde) e removidas (vermelho) ao lado de cada arquivo
  e os totais do commit.

O botão **Atualizar** (ou `F5`) recarrega status e commits manualmente.

## Requisitos

- [uv](https://docs.astral.sh/uv/) (o projeto é gerenciado com `uv`)
- Python 3.15+ (resolvido automaticamente pelo `uv`)
- `git` disponível no `PATH` — toda a leitura é feita via subprocess
  (`rev-parse`, `status --porcelain`, `log`); nada é escrito no repositório

## Como rodar

```bash
uv sync
uv run git-graph-visualizer
```

Alternativamente: `uv run python -m git_graph_visualizer`.

## Estrutura

```
src/git_graph_visualizer/
  app.py             # QApplication + entrypoint
  main_window.py     # janela: header, card de status, tabela de commits
  theme.py           # design system dark (tokens + QSS)
  models.py          # dataclasses: RepositoryInfo, FileChange, CommitInfo
  git_service.py     # leitura do Git via subprocess (somente leitura)
  graph.py           # algoritmo de lanes do grafo (puro, sem Qt)
  graph_delegate.py  # pintura QPainter das lanes/curvas na tabela
```

## Fora do escopo da v1

Stage/commit/pull, difflines de conteúdo, busca e filtro de commits,
carregamento incremental além de 100 commits, tema claro, persistir a
última pasta aberta. O grafo desenha branches e merges existentes;
tags/branches aparecem no tooltip da mensagem do commit.
