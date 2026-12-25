"""Configurações do aplicativo persistidas em disco.

Arquivo: ``~/.config/git-graph-visualizer/config.json``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from pathlib import Path
from types import MappingProxyType
from typing import Mapping

MAX_RECENT_REPOSITORIES = 8
EXTENSION_APP_DEFAULTS_KEY = "extension_app_defaults"

# Quantos commits o app carrega por página (configurável no config.json).
DEFAULT_COMMIT_PAGE_SIZE = 100
MIN_COMMIT_PAGE_SIZE = 1
MAX_COMMIT_PAGE_SIZE = 1000

DEFAULT_APP_PRIMARY = "#7D39EB"
DEFAULT_GRAPH_PRIMARY = "#C6FF33"
DEFAULT_GRAPH_SECONDARY: tuple[str, ...] = (
    "#E8944A",  # laranja
    "#E25C5C",  # vermelho
    "#A06BE8",  # roxo
    "#4C8DFF",  # azul
    "#E5C04B",  # amarelo
)

_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


def _clean_page_size(value: object) -> int:
    """Normaliza o tamanho da página de commits para os limites aceitos."""
    if isinstance(value, bool) or not isinstance(value, int):
        return DEFAULT_COMMIT_PAGE_SIZE
    return max(MIN_COMMIT_PAGE_SIZE, min(value, MAX_COMMIT_PAGE_SIZE))


def _clean_path(value: object) -> str | None:
    """Normaliza um caminho vindo do JSON (ou de ``Path``) para string."""
    if isinstance(value, (str, Path)):
        text = str(value).strip()
        return text or None
    return None


def _valid_color(value: object) -> str | None:
    """Cor ``#RRGGBB`` normalizada (maiúsculas), ou None se inválida."""
    if isinstance(value, str) and _HEX_RE.match(value):
        return value.upper()
    return None


def _normalize_extension(value: object) -> str | None:
    """Normaliza uma extensão para minúsculas e com um ponto inicial."""
    if not isinstance(value, str):
        return None
    extension = value.strip().lower()
    if not extension:
        return None
    normalized = extension if extension.startswith(".") else f".{extension}"
    if any(character.isspace() or character in "/\\" for character in normalized):
        return None
    return normalized


def _clean_extension_app_defaults(value: object) -> Mapping[str, str]:
    """Filtra e normaliza valores válidos do mapeamento por extensão."""
    if not isinstance(value, Mapping):
        return MappingProxyType({})

    cleaned: dict[str, str] = {}
    for raw_extension, raw_app_id in value.items():
        extension = _normalize_extension(raw_extension)
        app_id = raw_app_id.strip() if isinstance(raw_app_id, str) else ""
        if extension is not None and app_id:
            cleaned[extension] = app_id
    return MappingProxyType(cleaned)


@dataclass(frozen=True)
class AppConfig:
    """Cores configuráveis, último repositório aberto e recentes."""

    app_primary: str = DEFAULT_APP_PRIMARY
    graph_primary: str = DEFAULT_GRAPH_PRIMARY
    graph_secondary: tuple[str, ...] = DEFAULT_GRAPH_SECONDARY
    last_repository: str | None = None
    recent_repositories: tuple[str, ...] = ()
    editor: str = ""
    commit_page_size: int = DEFAULT_COMMIT_PAGE_SIZE
    extension_app_defaults: Mapping[str, str] = field(
        default_factory=lambda: MappingProxyType({})
    )

    def __post_init__(self) -> None:
        # Mesmas limpezas do load_config, valendo para qualquer construção:
        # uma cor inválida quebraria o tema, não só a leitura do JSON.
        object.__setattr__(
            self,
            "app_primary",
            _valid_color(self.app_primary) or DEFAULT_APP_PRIMARY,
        )
        object.__setattr__(
            self,
            "graph_primary",
            _valid_color(self.graph_primary) or DEFAULT_GRAPH_PRIMARY,
        )
        if isinstance(self.graph_secondary, (list, tuple)):
            object.__setattr__(
                self,
                "graph_secondary",
                tuple(
                    color
                    for item in self.graph_secondary
                    if (color := _valid_color(item)) is not None
                ),
            )
        else:
            object.__setattr__(
                self, "graph_secondary", DEFAULT_GRAPH_SECONDARY
            )
        object.__setattr__(
            self,
            "editor",
            self.editor.strip() if isinstance(self.editor, str) else "",
        )
        object.__setattr__(
            self,
            "commit_page_size",
            _clean_page_size(self.commit_page_size),
        )
        object.__setattr__(
            self,
            "extension_app_defaults",
            _clean_extension_app_defaults(self.extension_app_defaults),
        )
        object.__setattr__(
            self, "last_repository", _clean_path(self.last_repository)
        )
        raw = self.recent_repositories
        if raw is None:
            items: list[object] = []
        elif isinstance(raw, (str, Path)):
            items = [raw]
        else:
            items = list(raw)
        cleaned: list[str] = []
        for item in items:
            path = _clean_path(item)
            if path is not None and path not in cleaned:
                cleaned.append(path)
        object.__setattr__(
            self,
            "recent_repositories",
            tuple(cleaned[:MAX_RECENT_REPOSITORIES]),
        )

    def with_repository(self, repository: str | Path) -> AppConfig:
        """Config com ``repository`` como último aberto e cabeça dos recentes."""
        cleaned = _clean_path(repository)
        if cleaned is None:
            return self
        recents = [cleaned] + [
            path for path in self.recent_repositories if path != cleaned
        ]
        return replace(
            self,
            last_repository=cleaned,
            recent_repositories=tuple(recents),
        )

    def without_repository(self, repository: str | Path) -> AppConfig:
        """Config sem ``repository`` (limpa o último se for ele)."""
        cleaned = _clean_path(repository)
        if cleaned is None:
            return self
        return replace(
            self,
            last_repository=(
                None
                if self.last_repository == cleaned
                else self.last_repository
            ),
            recent_repositories=tuple(
                path
                for path in self.recent_repositories
                if path != cleaned
            ),
        )


def config_path() -> Path:
    """Caminho do arquivo de configuração do usuário."""
    return Path.home() / ".config" / "git-graph-visualizer" / "config.json"


def load_config(path: Path | None = None) -> AppConfig:
    """Lê o config.json; usa os padrões se o arquivo não existir ou for inválido."""
    target = path or config_path()
    try:
        raw = json.loads(target.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return AppConfig()
    if not isinstance(raw, dict):
        return AppConfig()

    app_primary = _valid_color(raw.get("app_primary")) or DEFAULT_APP_PRIMARY
    graph_primary = (
        _valid_color(raw.get("graph_primary")) or DEFAULT_GRAPH_PRIMARY
    )

    secondary_raw = raw.get("graph_secondary")
    if isinstance(secondary_raw, list):
        colors = [
            color
            for item in secondary_raw
            if (color := _valid_color(item)) is not None
        ]
        graph_secondary = tuple(colors)
    else:
        graph_secondary = DEFAULT_GRAPH_SECONDARY

    # Chaves novas são opcionais: config antigo (só cores) usa os padrões.
    last_repository = _clean_path(raw.get("last_repository"))

    editor_raw = raw.get("editor")
    editor = editor_raw.strip() if isinstance(editor_raw, str) else ""

    commit_page_size = _clean_page_size(
        raw.get("commit_page_size", DEFAULT_COMMIT_PAGE_SIZE)
    )

    recents_raw = raw.get("recent_repositories")
    recent_repositories = (
        tuple(
            item
            for item in recents_raw
            if isinstance(item, (str, Path))
        )
        if isinstance(recents_raw, list)
        else ()
    )

    extension_app_defaults = _clean_extension_app_defaults(
        raw.get(EXTENSION_APP_DEFAULTS_KEY, {})
    )

    return AppConfig(
        app_primary=app_primary,
        graph_primary=graph_primary,
        graph_secondary=graph_secondary,
        last_repository=last_repository,
        recent_repositories=recent_repositories,
        editor=editor,
        commit_page_size=commit_page_size,
        extension_app_defaults=extension_app_defaults,
    )


def save_config(config: AppConfig, path: Path | None = None) -> None:
    """Grava o config.json, criando o diretório se necessário."""
    target = path or config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "app_primary": config.app_primary,
        "graph_primary": config.graph_primary,
        "graph_secondary": list(config.graph_secondary),
        "last_repository": config.last_repository,
        "recent_repositories": list(config.recent_repositories),
        "editor": config.editor,
        "commit_page_size": config.commit_page_size,
        EXTENSION_APP_DEFAULTS_KEY: dict(config.extension_app_defaults),
    }
    target.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
