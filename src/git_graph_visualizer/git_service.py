"""Acesso a repositórios Git locais via subprocess.

Leitura (``rev-parse``, ``status --porcelain``, ``log``, ``diff``) e
escrita pontual e explícita disparada pelo usuário (``add``,
``restore --staged`` e ``commit`` na área de envio; criar, trocar,
renomear e remover branches e fazer merge pelo seletor de branches;
criar e remover tags locais).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from .models import (
    ChangeKind,
    CommitFileChange,
    CommitInfo,
    FileChange,
    RepositoryInfo,
    RepositorySnapshot,
)

DEFAULT_COMMIT_LIMIT = 100

# Hash da árvore vazia do Git (pai virtual de commits-raiz).
EMPTY_TREE_HASH = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"

# Separadores do formato de `git log`: unidade/basename de registro
# improváveis de aparecer numa mensagem de commit.
_FIELD_SEP = "\x1f"
_RECORD_SEP = "\x1e"


class GitError(RuntimeError):
    """Erro genérico ao executar ou interpretar a saída do git."""


class GitNotFoundError(GitError):
    """O executável ``git`` não foi encontrado no PATH."""


class NotGitRepositoryError(GitError):
    """A pasta escolhida não pertence a um repositório Git."""


class GitService:
    """Consulta repositórios Git locais usando o binário ``git``."""

    def __init__(self, git_executable: str = "git") -> None:
        self._git = git_executable

    # ------------------------------------------------------------------
    # Comandos públicos
    # ------------------------------------------------------------------
    def load_snapshot(
        self, path: Path, commit_limit: int = DEFAULT_COMMIT_LIMIT
    ) -> RepositorySnapshot:
        """Carrega identidade, status e commits de uma pasta.

        Raises:
            NotGitRepositoryError: Se ``path`` não é um repositório Git.
            GitNotFoundError: Se o ``git`` não está no PATH.
            GitError: Em qualquer outra falha do git.
        """
        info = self.resolve_repository(path)
        return RepositorySnapshot(
            info=info,
            changes=self.list_changes(info.root),
            commits=self.list_commits(info.root, limit=commit_limit),
            branches=self.list_branches(info.root),
            total_commits=self.count_commits(info.root),
            remote_branches=self.list_remote_branches(info.root),
        )

    def resolve_repository(self, path: Path) -> RepositoryInfo:
        """Resolve a raiz do repositório que contém ``path``."""
        if not path.exists() or not path.is_dir():
            raise GitError(f"A pasta não existe ou não é diretório: {path}")

        top = self._run(
            path,
            ["rev-parse", "--show-toplevel"],
            error_class=NotGitRepositoryError,
            error_message=f"Esta pasta não é um repositório Git: {path}",
        )
        root = Path(top.strip())

        branch = self._run_optional(
            root, ["symbolic-ref", "--short", "-q", "HEAD"]
        )
        head_hash = self._run_optional(root, ["rev-parse", "HEAD"])
        is_detached = branch is None and head_hash is not None
        current_branch = branch.strip() if branch else None

        upstream, ahead, behind = self._upstream_status(root, current_branch)
        return RepositoryInfo(
            root=root,
            name=root.name or str(root),
            branch=current_branch,
            head_hash=head_hash.strip() if head_hash else None,
            is_detached=is_detached,
            principal_branch=self._principal_branch(root, current_branch),
            upstream=upstream,
            ahead=ahead,
            behind=behind,
        )

    def list_branches(self, root: Path) -> tuple[str, ...]:
        """Nomes das branches locais, na ordem do ``git branch``."""
        raw = self._run_optional(
            root, ["branch", "--format=%(refname:short)"]
        )
        if raw is None:
            return ()
        return tuple(
            line.strip() for line in raw.splitlines() if line.strip()
        )

    def list_remote_branches(self, root: Path) -> tuple[str, ...]:
        """Nomes de refs remotas, exceto os ponteiros simbólicos ``*/HEAD``."""
        raw = self._run(
            root,
            ["branch", "--remotes", "--format=%(refname:short)"],
        )
        return tuple(
            name
            for line in raw.splitlines()
            if (name := line.strip()) and not name.endswith("/HEAD")
        )

    def list_changes(self, root: Path) -> tuple[FileChange, ...]:
        """Arquivos modificados/adicionados/removidos vs. último commit.

        Usa ``status --porcelain=v1 -z``: cada registro é ``XY caminho``
        terminado em NUL; em renomeações/cópias um segundo registro NUL
        traz o caminho de origem.
        """
        raw = self._run_bytes(
            root,
            [
                "status",
                "--porcelain=v1",
                "-z",
                "--untracked-files=normal",
            ],
        )
        tokens = raw.split(b"\x00")
        changes: list[FileChange] = []
        index = 0
        while index < len(tokens):
            token = tokens[index]
            index += 1
            if len(token) < 4:
                continue
            entry = token.decode("utf-8", errors="surrogateescape")
            status_xy, path = entry[:2], entry[3:]
            previous_path: str | None = None
            if status_xy[0] in ("R", "C") and index < len(tokens):
                # Com -z a ordem inverte: registro traz o destino,
                # o token seguinte é a origem.
                previous_path = tokens[index].decode(
                    "utf-8", errors="surrogateescape"
                )
                index += 1
            changes.append(
                FileChange(
                    path=path,
                    index_status=status_xy[0],
                    worktree_status=status_xy[1],
                    previous_path=previous_path or None,
                )
            )
        return tuple(changes)

    def count_commits(self, root: Path) -> int:
        """Total de commits alcançáveis de todas as refs (``rev-list --count``)."""
        raw = self._run_optional(root, ["rev-list", "--count", "--all"])
        if raw is None:
            return 0
        text = raw.strip()
        return int(text) if text.isdigit() else 0

    def list_commits(
        self, root: Path, limit: int = DEFAULT_COMMIT_LIMIT, skip: int = 0
    ) -> tuple[CommitInfo, ...]:
        """Histórico (--all, topo-order) até ``limit`` commits, pulando ``skip``.

        ``skip`` permite paginar em ordem estável: a próxima página continua
        exatamente onde a anterior parou, sem repetir commits.
        """
        # Sem atalho por HEAD: repositório vazio sai vazio do próprio
        # `log --all`, e um HEAD não-nascido (branch órfã recém-criada)
        # não pode esconder os commits das outras branches.
        fmt = "%H%x1f%P%x1f%ct%x1f%s%x1f%D%x1f%an%x1f%ae%x1e"
        raw = self._run(
            root,
            [
                "log",
                "--all",
                "--topo-order",
                f"--max-count={limit}",
                f"--skip={skip}",
                f"--format={fmt}",
            ],
        )
        local_branches = self._local_branch_names(root)
        commits: list[CommitInfo] = []
        for record in raw.split(_RECORD_SEP):
            record = record.strip("\n")
            if not record:
                continue
            fields = record.split(_FIELD_SEP)
            if len(fields) != 7:
                continue
            (
                commit_hash,
                parents,
                timestamp,
                subject,
                refs_raw,
                author_name,
                author_email,
            ) = fields
            refs, is_head, branches, tags = self._parse_refs(
                refs_raw, local_branches
            )
            try:
                timestamp_value = int(timestamp)
            except ValueError as exc:
                raise GitError(
                    f"Data inesperada no histórico: {timestamp!r}."
                ) from exc
            commits.append(
                CommitInfo(
                    hash=commit_hash,
                    subject=subject,
                    parents=tuple(parents.split()) if parents.strip() else (),
                    timestamp=timestamp_value,
                    refs=refs,
                    is_head=is_head,
                    branches=branches,
                    tags=tags,
                    author_name=author_name,
                    author_email=author_email,
                )
            )
        return tuple(commits)

    def list_commit_changes(
        self, root: Path, commit: CommitInfo
    ) -> tuple[CommitFileChange, ...]:
        """Arquivos alterados por um commit, com linhas ``+``/``-``.

        O diff é do primeiro pai (ou da árvore vazia, em commits-raiz)
        até o commit — comportamento convencional para merges.
        Duas consultas (`--name-status` e `--numstat`, ambas `-z`)
        são combinadas por posição; a ordem é a mesma nas duas.
        """
        parent = commit.parents[0] if commit.parents else EMPTY_TREE_HASH
        common = ["-z", "--find-renames", parent, commit.hash, "--"]

        statuses = self._parse_name_status(
            self._run_bytes(root, ["diff", "--name-status", *common])
        )
        numstats = self._parse_numstat(
            self._run_bytes(root, ["diff", "--numstat", *common])
        )
        if len(statuses) != len(numstats):
            raise GitError(
                "Contagens de status/numstat divergiram para o commit "
                f"{commit.short_hash}."
            )

        changes: list[CommitFileChange] = []
        for (kind_letter, previous_path, path), (additions, deletions) in zip(
            statuses, numstats, strict=True
        ):
            changes.append(
                CommitFileChange(
                    path=path,
                    kind=self._kind_from_letter(kind_letter),
                    additions=additions,
                    deletions=deletions,
                    previous_path=previous_path,
                )
            )
        return tuple(changes)

    def commit_file_diff(
        self, root: Path, commit_hash: str, change: CommitFileChange
    ) -> str:
        """Diff unificado de um arquivo num commit (``git show``).

        Em renomeações/cópias passa origem e destino depois de ``--``;
        o Git então mostra o diff do arquivo renomeado como um só.
        Lê em bytes para não falhar com conteúdo não-UTF-8.
        """
        paths: list[str] = []
        for path in (change.previous_path, change.path):
            if path and path not in paths:
                paths.append(path)
        if not paths:
            # Sem pathspec o `git show` despejaria o diff do commit inteiro.
            raise GitError("Não há arquivo para mostrar o diff (caminho vazio).")
        raw = self._run_bytes(
            root,
            [
                "show",
                "--format=",
                "--patch",
                "--find-renames",
                "--no-color",
                "--no-ext-diff",
                commit_hash,
                "--",
                *paths,
            ],
        )
        return raw.decode("utf-8", errors="replace").lstrip("\r\n")

    # ------------------------------------------------------------------
    # Escrita (sempre disparada explicitamente pelo usuário)
    # ------------------------------------------------------------------
    def stage_changes(self, root: Path, changes: tuple[FileChange, ...]) -> None:
        """Prepara arquivos (``git add -- <paths>``), incluindo renomeações."""
        # Só o destino: numa renomeação já preparada o caminho antigo
        # não existe mais na working tree e o git add recusa o pathspec.
        paths = self._paths_of(changes, include_previous=False)
        if paths:
            self._run(root, ["add", "--", *paths])

    def unstage_changes(self, root: Path, changes: tuple[FileChange, ...]) -> None:
        """Desprepara arquivos (``git restore --staged -- <paths>``)."""
        paths = self._paths_of(changes, include_previous=True)
        if paths:
            self._run(root, ["restore", "--staged", "--", *paths])

    def commit_staged(self, root: Path, message: str) -> str:
        """Comita apenas o que já está preparado; retorna o hash novo."""
        return self._commit_with_message(root, message)

    def commit_all(self, root: Path, message: str) -> str:
        """Prepara tudo (``git add .``) e comita; retorna o hash novo."""
        self._run(root, ["add", "."])
        return self._commit_with_message(root, message)

    def _commit_with_message(self, root: Path, message: str) -> str:
        text = message.strip()
        if not text:
            raise GitError("A mensagem do commit não pode ficar vazia.")
        self._run(root, ["commit", "-m", text])
        new_head = self._run_optional(root, ["rev-parse", "HEAD"])
        if new_head is None:
            raise GitError("O commit foi criado, mas o HEAD não foi lido.")
        return new_head.strip()

    def _validate_branch_name(self, root: Path, name: str) -> str:
        """Valida ``name`` via check-ref-format; retorna o nome limpo."""
        cleaned = name.strip()
        if not cleaned:
            raise GitError("O nome da branch não pode ficar vazio.")
        # --branch expandiria "@{-1}" para a branch anterior; recusar.
        if "@{" in cleaned:
            raise GitError(f"Nome de branch inválido: {cleaned!r}")
        checked = self._run_optional(
            root, ["check-ref-format", "--branch", cleaned]
        )
        if checked is None or not checked.strip():
            raise GitError(f"Nome de branch inválido: {cleaned!r}")
        return checked.strip()

    def _validate_tag_name(self, root: Path, name: str) -> str:
        """Valida ``name`` como tag (``refs/tags/<name>``); retorna limpo."""
        cleaned = name.strip()
        if not cleaned:
            raise GitError("O nome da tag não pode ficar vazio.")
        if cleaned.startswith("-") or "@{" in cleaned:
            raise GitError(f"Nome de tag inválido: {cleaned!r}")
        checked = self._run_optional(
            root, ["check-ref-format", f"refs/tags/{cleaned}"]
        )
        if checked is None or not checked.strip():
            raise GitError(f"Nome de tag inválido: {cleaned!r}")
        return cleaned

    def create_tag(
        self,
        root: Path,
        name: str,
        commit: str,
        message: str | None = None,
    ) -> str:
        """Cria uma tag local em ``commit`` (leve ou anotada).

        ``message`` diferente de ``None`` cria tag anotada (``git tag -a``).
        Não envia nada para remotos; a tag fica só no repositório local.
        """
        validated = self._validate_tag_name(root, name)
        target = commit.strip()
        if not target:
            raise GitError("O commit da tag não pode ficar vazio.")
        existing = self._run_optional(
            root,
            ["rev-parse", "--verify", "--quiet", f"refs/tags/{validated}"],
        )
        if existing is not None and existing.strip():
            raise GitError(f"A tag '{validated}' já existe.")
        if message is None:
            self._run(root, ["tag", validated, target])
        else:
            text = message.strip()
            if not text:
                raise GitError(
                    "A mensagem da tag anotada não pode ficar vazia."
                )
            self._run(root, ["tag", "-a", validated, "-m", text, target])
        return validated

    def delete_tag(self, root: Path, name: str) -> None:
        """Remove uma tag apenas no repositório local (``git tag -d``)."""
        validated = self._validate_tag_name(root, name)
        existing = self._run_optional(
            root,
            ["rev-parse", "--verify", "--quiet", f"refs/tags/{validated}"],
        )
        if existing is None or not existing.strip():
            raise GitError(f"A tag '{validated}' não existe.")
        self._run(root, ["tag", "-d", validated])

    def create_branch(self, root: Path, name: str) -> str:
        """Cria a branch e já a seleciona (``checkout -b``)."""
        validated = self._validate_branch_name(root, name)
        self._run(root, ["checkout", "-b", validated])
        return validated

    def create_branch_at(
        self, root: Path, name: str, commit: str
    ) -> str:
        """Cria uma branch em ``commit`` e já a seleciona (``checkout -b``)."""
        validated = self._validate_branch_name(root, name)
        target = commit.strip()
        if not target:
            raise GitError("O commit para a nova branch não pode ficar vazio.")
        self._run(root, ["checkout", "-b", validated, target])
        return validated

    def checkout_commit(self, root: Path, commit: str) -> None:
        """Muda para um commit com HEAD destacado (``switch --detach``)."""
        target = commit.strip()
        if not target:
            raise GitError("O commit do checkout não pode ficar vazio.")
        self._run(root, ["switch", "--detach", target])

    def checkout_branch(self, root: Path, branch: str) -> None:
        """Seleciona uma branch existente (``git checkout``)."""
        self._run(root, ["checkout", branch])

    def checkout_remote_branch(self, root: Path, remote_branch: str) -> str:
        """Seleciona a branch local correspondente a uma ref remota.

        Se a branch local ainda não existe, ela é criada com tracking da ref.
        """
        if remote_branch not in self.list_remote_branches(root):
            raise GitError(
                f"A branch remota '{remote_branch}' não está disponível."
            )

        remote, separator, local_branch = remote_branch.partition("/")
        if not separator or not remote or not local_branch:
            raise GitError(f"Nome de branch remota inválido: {remote_branch!r}")

        local_branch = self._validate_branch_name(root, local_branch)
        if local_branch in self.list_branches(root):
            self.checkout_branch(root, local_branch)
        else:
            self._run(
                root,
                ["checkout", "--track", "-b", local_branch, remote_branch],
            )
        return local_branch

    def fetch_all_remotes(self, root: Path) -> None:
        """Busca explicitamente atualizações de todos os remotos."""
        self._run(root, ["fetch", "--all"])

    def rename_branch(self, root: Path, old: str, new: str) -> str:
        """Renomeia a branch (``git branch -m``); retorna o nome novo."""
        validated = self._validate_branch_name(root, new)
        if validated == old:
            return old
        self._run(root, ["branch", "-m", old, validated])
        return validated

    def delete_branch(self, root: Path, branch: str) -> None:
        """Remove a branch (``git branch -d``, só se já incorporada)."""
        current = self._run_optional(
            root, ["symbolic-ref", "--short", "-q", "HEAD"]
        )
        if current is not None and current.strip() == branch:
            raise GitError(
                f"Não é possível remover a branch atual '{branch}'; "
                "selecione outra branch primeiro."
            )
        self._run(root, ["branch", "-d", branch])

    def merge_branch(self, root: Path, source: str) -> str:
        """Faz merge de ``source`` na branch atual; retorna o novo HEAD."""
        self._run(root, ["merge", "--no-edit", source])
        new_head = self._run_optional(root, ["rev-parse", "HEAD"])
        if new_head is None:
            raise GitError("O merge foi feito, mas o HEAD não foi lido.")
        return new_head.strip()

    def preview_pull(self, root: Path) -> tuple[str, str, int, tuple[str, ...]]:
        """Busca o upstream e retorna branch, upstream, contagem e assuntos recebidos.

        Esta operação consulta o remoto e pode realizar rede, mas não altera
        a branch local. É usada antes da confirmação explícita do pull.
        """
        branch = self._run_optional(root, ["symbolic-ref", "--short", "-q", "HEAD"])
        if branch is None or not branch.strip():
            raise GitError("Não é possível puxar: o HEAD não está numa branch.")
        branch_name = branch.strip()

        upstream = self._run_optional(
            root,
            ["rev-parse", "--abbrev-ref", "--symbolic-full-name", "@{u}"],
        )
        if upstream is None or not upstream.strip():
            raise GitError(
                f"A branch '{branch_name}' não possui upstream configurado."
            )
        upstream_name = upstream.strip()

        self._run(root, ["fetch", upstream_name.split("/", 1)[0]])
        subjects_raw = self._run_optional(
            root,
            ["log", "--format=%s", f"HEAD..{upstream_name}"],
        )
        subjects = tuple(
            line.strip()
            for line in (subjects_raw or "").splitlines()
            if line.strip()
        )
        return branch_name, upstream_name, len(subjects), subjects

    def pull_ff_only(self, root: Path) -> str:
        """Executa ``git pull --ff-only`` e retorna o novo HEAD."""
        self._run(root, ["pull", "--ff-only"])
        new_head = self._run_optional(root, ["rev-parse", "HEAD"])
        if new_head is None:
            raise GitError("O pull foi concluído, mas o HEAD não foi lido.")
        return new_head.strip()

    def revert_commit(self, root: Path, commit: str) -> str:
        """Reverte ``commit`` criando um commit novo; retorna o novo HEAD.

        Recusa commits de merge (mais de um pai): escolher qual parente
        desfazer exigiria ``git revert -m``, e isso não é adivinhado aqui.
        Em conflito, o ``git revert`` para e o erro sobe como ``GitError``.
        """
        target = commit.strip()
        if not target:
            raise GitError("O commit para reverter não pode ficar vazio.")
        parents = self._run_optional(
            root, ["rev-list", "--parents", "-n", "1", target]
        )
        fields = parents.split() if parents is not None else []
        if len(fields) > 2:
            raise GitError(
                f"O commit {target[:7]} é um commit de merge; revertê-lo "
                "exige escolher qual parente desfazer (git revert -m), "
                "o que ainda não é suportado."
            )
        self._run(root, ["revert", "--no-edit", target])
        new_head = self._run_optional(root, ["rev-parse", "HEAD"])
        if new_head is None:
            raise GitError("O revert foi feito, mas o HEAD não foi lido.")
        return new_head.strip()

    @staticmethod
    def _paths_of(
        changes: tuple[FileChange, ...], *, include_previous: bool
    ) -> list[str]:
        """Caminhos únicos em ordem; origem só quando pedida (despreparar)."""
        paths: list[str] = []
        for change in changes:
            candidates = (change.previous_path, change.path)
            if not include_previous:
                candidates = (change.path,)
            for path in candidates:
                if path and path not in paths:
                    paths.append(path)
        return paths

    # ------------------------------------------------------------------
    # Internos
    # ------------------------------------------------------------------
    @staticmethod
    def _kind_from_letter(letter: str) -> ChangeKind:
        match letter:
            case "A":
                return ChangeKind.ADDED
            case "D":
                return ChangeKind.DELETED
            case "R":
                return ChangeKind.RENAMED
            case "C":
                return ChangeKind.COPIED
            case "M" | "T":
                return ChangeKind.MODIFIED
            case _:
                return ChangeKind.UNKNOWN

    @staticmethod
    def _parse_name_status(
        raw: bytes,
    ) -> list[tuple[str, str | None, str]]:
        """Parseia `--name-status -z`: (letra, caminho anterior, caminho)."""
        tokens = [t for t in raw.split(b"\x00") if t]
        entries: list[tuple[str, str | None, str]] = []
        index = 0
        while index < len(tokens):
            status = tokens[index].decode("utf-8", errors="surrogateescape")
            index += 1
            letter = status[0]
            if letter in ("R", "C"):
                if index + 1 >= len(tokens):
                    raise GitError(
                        "Saída inesperada de `git diff --name-status` "
                        "(renomeação truncada)."
                    )
                previous = tokens[index].decode(
                    "utf-8", errors="surrogateescape"
                )
                path = tokens[index + 1].decode(
                    "utf-8", errors="surrogateescape"
                )
                index += 2
                entries.append((letter, previous, path))
            else:
                if index >= len(tokens):
                    raise GitError(
                        "Saída inesperada de `git diff --name-status` "
                        "(registro truncado)."
                    )
                path = tokens[index].decode("utf-8", errors="surrogateescape")
                index += 1
                entries.append((letter, None, path))
        return entries

    @staticmethod
    def _parse_numstat(raw: bytes) -> list[tuple[int | None, int | None]]:
        """Parseia `--numstat -z`: (linhas adicionadas, linhas removidas).

        Renomeações vêm como ``add<TAB>del<TAB><NUL>origem<NUL>destino``;
        binários trazem ``-`` nos dois campos (viram ``None``).
        """
        tokens = raw.split(b"\x00")
        entries: list[tuple[int | None, int | None]] = []
        index = 0
        while index < len(tokens):
            token = tokens[index]
            index += 1
            if not token:
                continue
            fields = token.decode(
                "utf-8", errors="surrogateescape"
            ).split("\t", 2)
            if len(fields) != 3:
                continue
            additions_raw, deletions_raw, path = fields
            if path == "" and index + 1 >= len(tokens):
                raise GitError(
                    "Saída inesperada de `git diff --numstat` "
                    "(renomeação truncada)."
                )
            if path == "":
                index += 2  # Pula origem e destino (já vêm do name-status).
            try:
                additions = (
                    None if additions_raw == "-" else int(additions_raw)
                )
                deletions = (
                    None if deletions_raw == "-" else int(deletions_raw)
                )
            except ValueError as exc:
                raise GitError(
                    "Saída inesperada de `git diff --numstat`: "
                    f"{additions_raw!r}/{deletions_raw!r}."
                ) from exc
            entries.append((additions, deletions))
        return entries

    def _local_branch_names(self, root: Path) -> set[str]:
        return set(self.list_branches(root))

    def _upstream_status(
        self, root: Path, current_branch: str | None
    ) -> tuple[str | None, int, int]:
        """Resolve upstream e contagens usando somente refs locais."""
        if current_branch is None:
            return None, 0, 0
        upstream = self._run_optional(
            root,
            [
                "rev-parse",
                "--abbrev-ref",
                "--symbolic-full-name",
                "@{u}",
            ],
        )
        if upstream is None or not upstream.strip():
            return None, 0, 0

        upstream_name = upstream.strip()
        counts = self._run_optional(
            root,
            ["rev-list", "--left-right", "--count", f"HEAD...{upstream_name}"],
        )
        if counts is None:
            return upstream_name, 0, 0

        fields = counts.split()
        if len(fields) != 2:
            return upstream_name, 0, 0
        try:
            ahead, behind = int(fields[0]), int(fields[1])
        except ValueError:
            return upstream_name, 0, 0
        return upstream_name, max(ahead, 0), max(behind, 0)

    def _principal_branch(
        self, root: Path, current_branch: str | None
    ) -> str | None:
        """Branch principal: ``origin/HEAD``, senão main/master, senão a atual."""
        origin_head = self._run_optional(
            root, ["symbolic-ref", "--short", "refs/remotes/origin/HEAD"]
        )
        if origin_head and "/" in origin_head.strip():
            return origin_head.strip().split("/", 1)[1]
        local_branches = self._local_branch_names(root)
        if "main" in local_branches:
            return "main"
        if "master" in local_branches:
            return "master"
        return current_branch

    @staticmethod
    def _parse_refs(
        refs_raw: str, local_branches: set[str]
    ) -> tuple[tuple[str, ...], bool, tuple[str, ...], tuple[str, ...]]:
        """Limpa ``HEAD -> main, origin/main, tag: v1``.

        Retorna (refs, is_head, branches_locais, tags); branches locais
        são os tokens presentes no conjunto de branches locais do repo.
        Tags também entram em ``refs``, mas são separadas em ``tags``.
        """
        refs: list[str] = []
        branches: list[str] = []
        tags: list[str] = []
        is_head = False
        for token in refs_raw.split(","):
            token = token.strip()
            if not token:
                continue
            if token == "HEAD":
                is_head = True
            elif token.startswith("HEAD -> "):
                is_head = True
                name = token.removeprefix("HEAD -> ")
                refs.append(name)
                if name in local_branches:
                    branches.append(name)
            elif token.startswith("origin/HEAD -> "):
                refs.append(token.removeprefix("origin/HEAD -> "))
            elif token.startswith("tag: "):
                tag = token.removeprefix("tag: ")
                refs.append(tag)
                tags.append(tag)
            else:
                refs.append(token)
                if token in local_branches:
                    branches.append(token)
        return tuple(refs), is_head, tuple(branches), tuple(tags)

    def _run_bytes(self, cwd: Path, args: list[str]) -> bytes:
        try:
            result = subprocess.run(
                [self._git, *args],
                cwd=cwd,
                capture_output=True,
                check=False,
            )
        except FileNotFoundError as exc:
            raise GitNotFoundError(
                "O executável 'git' não foi encontrado no PATH."
            ) from exc
        if result.returncode != 0:
            detail = result.stderr.decode("utf-8", errors="replace").strip()
            if not detail:
                # Alguns comandos (commit, merge...) explicam a falha no stdout.
                detail = result.stdout.decode(
                    "utf-8", errors="replace"
                ).strip()
            raise GitError(f"git {args[0]} falhou: {detail}")
        return result.stdout

    def _run_optional(self, cwd: Path, args: list[str]) -> str | None:
        """Roda um comando que pode falhar legitimamente; None se falhar."""
        try:
            raw = self._run_bytes(cwd, args)
        except GitNotFoundError:
            raise
        except GitError:
            return None
        return raw.decode("utf-8", errors="surrogateescape")

    def _run(
        self,
        cwd: Path,
        args: list[str],
        *,
        error_class: type[GitError] = GitError,
        error_message: str | None = None,
    ) -> str:
        try:
            raw = self._run_bytes(cwd, args)
        except GitNotFoundError:
            raise
        except GitError as exc:
            if error_class is GitError and error_message is None:
                raise
            raise error_class(error_message or str(exc)) from exc
        return raw.decode("utf-8", errors="surrogateescape")
