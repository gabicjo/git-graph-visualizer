# Git Graph Visualizer

Visualizador desktop de repositórios Git locais, em **Python 3 + Qt6 (PySide6)**.
Selecione a pasta de um repositório e veja, num design system dark inspirado
nas referências em `inspo/`:

- **Topo** — nome do repositório e branch atual (ou `detached @ <hash>`)
  num botão clicável que abre o seletor de branches. Ao lado da branch,
  um selo discreto mostra o estado do upstream usando somente refs locais:
  `✓ sincronizado`, `↑N` para commits à frente, `↓N` para commits atrás ou
  `↑N ↓N` para divergência. O tooltip identifica o upstream (ex.: `origin/main`);
  sem upstream ou em detached HEAD o selo fica oculto. F5/Atualizar recalcula
  esse estado sem fazer `fetch`, `pull` ou qualquer outra chamada de rede;
- **Arquivos alterados** — `git status` em relação ao último commit, com
  badges por tipo: `A` adicionado, `M` modificado, `D` removido, `R` renomeado
  (exibido como `antigo → novo`), `?` não rastreado, incluindo staged;
- **Commits** — tabela com o grafo de branches/merges desenhado em lanes
  coloridas, hash curto, mensagem e data (`--all`, `--topo-order`). O app
  carrega 100 commits por página; quando o repositório tem mais, o chip
  mostra `N de M` (histórico parcial) e o rodapé do card oferece
  `[ Carregar mais N ]` — a próxima página por `--skip`, mantendo a ordem
  e sem repetir commits — e `[ Carregar tudo ]`, limitado a 5.000 commits
  para não travar a interface. Repositórios com até uma página não mostram
  botão extra. O tamanho da página pode ser mudado em `config.json`
  (`commit_page_size`, padrão 100).
  Acima da tabela, a busca ao vivo filtra por trecho da mensagem, hash
  curto/completo ou nome/e-mail do autor (sem diferenciar maiúsculas).
  `[ Filtros ]` abre os filtros adicionais de branch (commits alcançáveis
  por ela) e período (data inicial/final); todos se combinam. O contador
  mostra `N de M commits` e `[ Limpar ]` restaura a lista completa;
  o grafo é recalculado sobre os commits filtrados. O autor aparece no
  tooltip da mensagem e no detalhe do commit. Tags que apontam para um
  commit aparecem como etiquetas em contorno (`tag: nome`) ao lado da
  mensagem, com estilo distinto das pills de branch, e também no
  detalhe e no tooltip; elas são metadados do commit e não mudam as
  lanes ou curvas do grafo. Clicar num commit abre,
  dentro do próprio card, o diff dele contra o primeiro pai: arquivos
  adicionados/removidos/editados agrupados, com linhas adicionadas
  (verde) e removidas (vermelho) ao lado de cada arquivo e os totais do
  commit. Clicar numa linha de arquivo expande ali mesmo o diff unificado
  daquele arquivo no commit, carregado sob demanda: cabeçalhos `@@ ... @@`
  em cor neutra, adicionadas com fundo verde e prefixo `+`, removidas com
  fundo vermelho e prefixo `-`, contexto em cinza claro e fonte
  monoespaçada. Arquivos binários mostram `binário`; renomeações usam
  origem e destino no `git show`. Diffs com mais de 2.000 linhas são
  cortados com `[ Mostrar mais ]`. Fechar o detalhe ou selecionar outro
  commit recolhe todos os arquivos expandidos.

O botão **Atualizar** (ou `F5`) recarrega status e commits manualmente e
mantém a mesma quantidade de commits já carregada (nunca volta sozinho para
a primeira página).

### Teclado

- `Ctrl+O` escolhe a pasta, `Ctrl+,` abre as configurações e
  `Ctrl+R`/`F5` atualiza (mantendo a linha atual da tabela/listas).
- Na tabela de commits, setas, `PageUp`/`PageDown` e `Home`/`End`
  (primeiro/último commit) navegam; `Enter`/`Espaço` abrem o detalhe
  e `Esc` o fecha mantendo a linha selecionada; `Ctrl+C` copia o hash
  completo (colunas grafo/hash), o assunto ou a data, conforme a
  coluna atual.
- Na lista de arquivos alterados, as setas navegam e `Enter` alterna
  preparar/despreparar a linha; no detalhe do commit, `Enter` abre o
  arquivo da linha e um clique expande ou recolhe o diff.
- `Tab` percorre os controles na ordem visual da tela, com foco
  visível neles. Nenhum atalho envia commit, faz checkout ou remove
  branch: a escrita continua só nas ações explícitas de sempre (mais
  o preparar/despreparar pelo `Enter` da lista).

Nas linhas de arquivo, o duplo clique (na lista de arquivos alterados) ou
`[ Abrir ]` (nas duas listas) mostra um seletor de aplicativos gráficos
instalados e compatíveis com o tipo indicado pela extensão do arquivo. A
escolha pode ser usada uma vez ou salva como padrão para aquela extensão em
`extension_app_defaults` no `config.json`; arquivos sem extensão não salvam um
padrão. Se o tipo for desconhecido ou não houver app compatível, o seletor
explica que está mostrando a lista genérica de aplicativos gráficos. Cancelar
não abre nada. `[ Pasta ]` abre a pasta que contém o arquivo no gerenciador de
arquivos; arquivos removidos ou ausentes abrem a pasta que os continha. Abrir
nunca altera o repositório; falhas aparecem como aviso na interface.

O último repositório aberto é lembrado em
`~/.config/git-graph-visualizer/config.json` (`last_repository`, cores e
`extension_app_defaults`): ao reabrir o app, ele é carregado automaticamente —
se a pasta não existir mais, o app abre no estado vazio, sem erro, e limpa a
entrada. Os
repositórios recentes (até 8, do mais recente para o mais antigo) ficam como
atalhos clicáveis no estado vazio e no menu do botão
`[ Selecionar pasta… ]`.

Também é possível **manipular o repositório** pelo card de arquivos:
`[ Preparar ]`/`[ Despreparar ]` roda `git add`/`git restore --staged` no
arquivo da linha (preparados ficam no topo, separados por uma linha), e a
caixa de mensagem com `[ Enviar ]` cria o commit — só dos preparados, ou de
todas as alterações via `git add .` quando nada está preparado. O envio pede
confirmação em dois passos (Enter ou clique de novo) e limpa a caixa ao
concluir.

Pelo botão da branch no topo também dá para trocar de branch (selecionar
faz `checkout`, e os próximos commits vão para ela), renomear ou remover
cada branch (`git branch -d`, seguro: só remove se já incorporada), criar
uma nova branch já selecionada e fazer merge — o popup mostra, num painel
lateral, as outras branches para mesclar na atual; em conflito, o merge
para e os arquivos conflitando aparecem no status para resolver e enviar.

O botão **Puxar** no topo fica disponível somente quando há branch atual e
upstream configurado. Ao acioná-lo, o app busca o upstream em segundo plano
para mostrar branch, upstream, quantidade de commits recebidos e seus
assuntos; somente após confirmação executa `git pull --ff-only`. Casos que
exijam merge/rebase são recusados pelo modo fast-forward-only, com a falha
legível, e o snapshot é recarregado após sucesso ou falha.

No menu de contexto do commit (botão direito) e no detalhe do commit há
`Criar tag…`: pede o nome e permite tag leve ou anotada (com mensagem),
valida o nome com `git check-ref-format` e recusa nome inválido ou tag
duplicada com mensagem clara. A tag é criada só no repositório local e o
snapshot é recarregado; nada é enviado a remotos. `Remover tag…` (também
no menu e no detalhe) pede confirmação e roda `git tag -d` apenas no
repositório local. Também há `Reverter este commit…`: com confirmação em dois passos, roda
`git revert --no-edit <hash>` e cria um commit novo que desfaz o escolhido,
sem reescrever o histórico. Commits de merge são recusados com mensagem
clara (escolher o parente com `-m` ainda não é suportado); em conflito, o
revert para e os arquivos conflitando aparecem no status para resolver e
enviar o commit pela caixa de mensagem.

## Requisitos

- [uv](https://docs.astral.sh/uv/) (o projeto é gerenciado com `uv`)
- Python 3.15+ (resolvido automaticamente pelo `uv`)
- `git` disponível no `PATH` — tudo é feito via subprocess (`rev-parse`,
  `status --porcelain`, `log`, `diff`; escrita apenas com as ações explícitas
  de preparar/enviar da UI)

## Instalação no sistema

Use o `install.sh` para instalar a aplicação na sua máquina, em qualquer
distro Linux com glibc:

```bash
./install.sh          # instala em ~/.local (sem root)
sudo ./install.sh     # instala em /usr/local (root)
```

O script instala o `git` se faltar (pelo gerenciador de pacotes da distro),
instala o `uv` se faltar, cria um ambiente isolado com Python 3.15 e PySide6,
cria o comando `git-graph-visualizer` no `PATH` e um atalho no menu de
aplicativos. Requer internet na instalação.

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
  git_service.py     # leitura/escrita do Git via subprocess
  graph.py           # algoritmo de lanes do grafo (puro, sem Qt)
  graph_delegate.py  # pintura QPainter das lanes/curvas na tabela
  config.py          # config.json: cores, repos, página e apps padrão por extensão
  opener.py          # descobre apps gráficos e abre arquivos/pastas sem shell
  settings_dialog.py # diálogo de configurações de cores
  workers.py         # tarefas de leitura em segundo plano (QThreadPool)
```

## Fora do escopo da v1

Push e busca no histórico além do que foi
carregado, tema claro. O grafo desenha branches e merges existentes;
branches aparecem no tooltip da mensagem do commit e tags aparecem na
linha do commit, no tooltip e no detalhe.
