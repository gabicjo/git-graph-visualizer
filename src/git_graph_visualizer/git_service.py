"""Leitura de repositórios Git via subprocess (somente leitura).

Nenhum comando aqui escreve no repositório: apenas consultas
(``rev-parse``, ``status --porcelain``, ``log``).
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from .models import CommitInfo, FileChange, RepositoryInfo, RepositorySnapshot

DEFAULT_COMMIT_LIMIT = 100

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

        return RepositoryInfo(
            root=root,
            name=root.name or str(root),
            branch=branch.strip() if branch else None,
            head_hash=head_hash.strip() if head_hash else None,
            is_detached=is_detached,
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

    def list_commits(
        self, root: Path, limit: int = DEFAULT_COMMIT_LIMIT
    ) -> tuple[CommitInfo, ...]:
        """Histórico completo (--all, topo-order) até ``limit`` commits."""
        if self._run_optional(root, ["rev-parse", "--verify", "-q", "HEAD"]) is None:
            return ()  # Repositório ainda sem nenhum commit.
        fmt = "%H%x1f%P%x1f%ct%x1f%s%x1f%D%x1e"
        raw = self._run(
            root,
            ["log", "--all", "--topo-order", f"--max-count={limit}", f"--format={fmt}"],
        )
        commits: list[CommitInfo] = []
        for record in raw.split(_RECORD_SEP):
            record = record.strip("\n")
            if not record:
                continue
            fields = record.split(_FIELD_SEP)
            if len(fields) != 5:
                continue
            commit_hash, parents, timestamp, subject, refs_raw = fields
            refs, is_head = self._parse_refs(refs_raw)
            commits.append(
                CommitInfo(
                    hash=commit_hash,
                    subject=subject,
                    parents=tuple(parents.split()) if parents.strip() else (),
                    timestamp=int(timestamp),
                    refs=refs,
                    is_head=is_head,
                )
            )
        return tuple(commits)

    # ------------------------------------------------------------------
    # Internos
    # ------------------------------------------------------------------
    @staticmethod
    def _parse_refs(refs_raw: str) -> tuple[tuple[str, ...], bool]:
        """Limpa ``HEAD -> main, origin/main, tag: v1`` → (refs, is_head)."""
        refs: list[str] = []
        is_head = False
        for token in refs_raw.split(","):
            token = token.strip()
            if not token:
                continue
            if token == "HEAD":
                is_head = True
            elif token.startswith("HEAD -> "):
                is_head = True
                refs.append(token.removeprefix("HEAD -> "))
            elif token.startswith("tag: "):
                refs.append(token.removeprefix("tag: "))
            else:
                refs.append(token)
        return tuple(refs), is_head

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
            raise GitError(f"git {' '.join(args[:1])} falhou: {detail}")
        return result.stdout

    def _run_optional(self, cwd: Path, args: list[str]) -> str | None:
        """Roda um comando que pode falhar legitimamente; None se falhar."""
        try:
            result = subprocess.run(
                [self._git, *args],
                cwd=cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="surrogateescape",
                check=False,
            )
        except FileNotFoundError as exc:
            raise GitNotFoundError(
                "O executável 'git' não foi encontrado no PATH."
            ) from exc
        if result.returncode != 0:
            return None
        return result.stdout

    def _run(
        self,
        cwd: Path,
        args: list[str],
        *,
        error_class: type[GitError] = GitError,
        error_message: str | None = None,
    ) -> str:
        try:
            result = subprocess.run(
                [self._git, *args],
                cwd=cwd,
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="surrogateescape",
                check=False,
            )
        except FileNotFoundError as exc:
            raise GitNotFoundError(
                "O executável 'git' não foi encontrado no PATH."
            ) from exc
        if result.returncode != 0:
            detail = result.stderr.strip()
            message = error_message or f"git {args[0]} falhou: {detail}"
            raise error_class(message)
        return result.stdout
