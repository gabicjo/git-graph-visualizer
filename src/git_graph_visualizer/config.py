"""Configurações do aplicativo persistidas em disco.

Arquivo: ``~/.config/git-graph-visualizer/config.json``.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from pathlib import Path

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


@dataclass(frozen=True)
class AppConfig:
    """Cores configuráveis do aplicativo e do grafo."""

    app_primary: str = DEFAULT_APP_PRIMARY
    graph_primary: str = DEFAULT_GRAPH_PRIMARY
    graph_secondary: tuple[str, ...] = DEFAULT_GRAPH_SECONDARY


def config_path() -> Path:
    """Caminho do arquivo de configuração do usuário."""
    return Path.home() / ".config" / "git-graph-visualizer" / "config.json"


def _valid_color(value: object) -> str | None:
    if isinstance(value, str) and _HEX_RE.match(value):
        return value.upper()
    return None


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

    return AppConfig(
        app_primary=app_primary,
        graph_primary=graph_primary,
        graph_secondary=graph_secondary,
    )


def save_config(config: AppConfig, path: Path | None = None) -> None:
    """Grava o config.json, criando o diretório se necessário."""
    target = path or config_path()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "app_primary": config.app_primary,
        "graph_primary": config.graph_primary,
        "graph_secondary": list(config.graph_secondary),
    }
    target.write_text(
        json.dumps(payload, indent=2, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
