"""Modelos imutáveis usados pela UI e pela camada de leitura do Git."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import StrEnum
from pathlib import Path


class ChangeKind(StrEnum):
    """Tipo predominante de uma mudança na working tree."""

    ADDED = "A"
    MODIFIED = "M"
    DELETED = "D"
    RENAMED = "R"
    COPIED = "C"
    UNTRACKED = "?"
    UNKNOWN = "!"


@dataclass(frozen=True, slots=True)
class FileChange:
    """Um arquivo alterado em relação ao último commit.

    Attributes:
        path: Caminho atual (para renomeação, o destino).
        previous_path: Caminho anterior, apenas em renomeações/cópias.
        index_status: Código da coluna staged (índice) do `git status`.
        worktree_status: Código da coluna não-staged (working tree).
    """

    path: str
    index_status: str
    worktree_status: str
    previous_path: str | None = None

    @property
    def kind(self) -> ChangeKind:
        """Classifica a mudança combinando as duas colunas do XY."""
        if self.index_status == "?" and self.worktree_status == "?":
            return ChangeKind.UNTRACKED
        for code in (self.worktree_status, self.index_status):
            match code:
                case "R":
                    return ChangeKind.RENAMED
                case "C":
                    return ChangeKind.COPIED
                case "A":
                    return ChangeKind.ADDED
                case "D":
                    return ChangeKind.DELETED
                case "M" | "T":
                    return ChangeKind.MODIFIED
        return ChangeKind.UNKNOWN

    @property
    def display_path(self) -> str:
        """Caminho para exibição (`antigo → novo` em renomeações)."""
        if self.previous_path:
            return f"{self.previous_path} → {self.path}"
        return self.path

    @property
    def is_staged(self) -> bool:
        """True se há algo preparado (coluna do índice diferente de vazio/?)."""
        return self.index_status not in (" ", "?")

    @property
    def xy_code(self) -> str:
        """Código XY cru do porcelain (ex.: ``M ``, ``AM``, ``??``)."""
        return f"{self.index_status}{self.worktree_status}"


@dataclass(frozen=True, slots=True)
class CommitInfo:
    """Um commit do histórico.

    Attributes:
        hash: Hash completo.
        subject: Primeira linha da mensagem.
        parents: Hashes dos pais (0 = raiz, 2+ = merge).
        timestamp: Data do commit (segundos desde a época Unix).
        refs: Nomes de refs limpos (branches, tags, remotos) que apontam
            para o commit, sem os prefixos ``HEAD ->``/``tag:``.
        branches: Nomes das branches locais que apontam para o commit.
        tags: Nomes das tags que apontam para o commit.
        is_head: True se este commit é o HEAD atual.
        author_name: Nome do autor (``%an``).
        author_email: E-mail do autor (``%ae``).
    """

    hash: str
    subject: str
    parents: tuple[str, ...]
    timestamp: int
    refs: tuple[str, ...] = ()
    is_head: bool = False
    branches: tuple[str, ...] = ()
    tags: tuple[str, ...] = ()
    author_name: str = ""
    author_email: str = ""

    @property
    def short_hash(self) -> str:
        """Hash curto (7 caracteres) para exibição."""
        return self.hash[:7]

    @property
    def author_label(self) -> str:
        """Autor formatado para exibição (``Nome <email>``)."""
        if self.author_name and self.author_email:
            return f"{self.author_name} <{self.author_email}>"
        return self.author_name or self.author_email

    @property
    def date(self) -> datetime:
        """Data/hora local do commit."""
        return datetime.fromtimestamp(self.timestamp)


@dataclass(frozen=True, slots=True)
class CommitFileChange:
    """Um arquivo alterado por um commit, com o tamanho do diff.

    Attributes:
        path: Caminho atual (para renomeação, o destino).
        kind: Tipo predominante da mudança.
        additions: Linhas adicionadas; ``None`` para arquivos binários.
        deletions: Linhas removidas; ``None`` para arquivos binários.
        previous_path: Caminho anterior, apenas em renomeações/cópias.
    """

    path: str
    kind: ChangeKind
    additions: int | None
    deletions: int | None
    previous_path: str | None = None

    @property
    def display_path(self) -> str:
        """Caminho para exibição (`antigo → novo` em renomeações)."""
        if self.previous_path:
            return f"{self.previous_path} → {self.path}"
        return self.path

    @property
    def is_binary(self) -> bool:
        """True se o diff é binário (sem contagem de linhas)."""
        return self.additions is None or self.deletions is None


@dataclass(frozen=True, slots=True)
class RepositoryInfo:
    """Identidade do repositório resolvido a partir de uma pasta."""

    root: Path
    name: str
    branch: str | None
    head_hash: str | None
    is_detached: bool
    principal_branch: str | None = None
    upstream: str | None = None
    ahead: int = 0
    behind: int = 0

    @property
    def branch_label(self) -> str:
        """Rótulo da branch atual (ou marcação de detached HEAD)."""
        if self.branch:
            return self.branch
        if self.is_detached and self.head_hash:
            return f"detached @ {self.head_hash[:7]}"
        return "(sem branch)"


@dataclass(frozen=True, slots=True)
class RepositorySnapshot:
    """Foto completa do repositório: identidade, status e commits."""

    info: RepositoryInfo
    changes: tuple[FileChange, ...]
    commits: tuple[CommitInfo, ...]
    branches: tuple[str, ...] = ()
    total_commits: int = 0
    remote_branches: tuple[str, ...] = ()
