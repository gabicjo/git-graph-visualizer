"""Abertura de arquivos no editor configurado e de pastas no gerenciador.

Nunca usa o Git: só lê caminhos da working tree e lança um programa externo
com argumentos separados (sem shell), então espaços e acentos funcionam.
"""

from __future__ import annotations

import os
import shlex
import shutil
import subprocess
from pathlib import Path

VISUAL_ENV_ORDER: tuple[str, ...] = ("VISUAL", "EDITOR")
FALLBACK_OPENER = "xdg-open"


class OpenError(RuntimeError):
    """Falha ao abrir um arquivo ou pasta; a mensagem é exibida na UI."""


def editor_command(config_editor: str = "") -> list[str]:
    """Comando do editor: ``config.json`` -> ``$VISUAL`` -> ``$EDITOR`` -> xdg-open."""
    candidates = [config_editor]
    candidates.extend(os.environ.get(name, "") for name in VISUAL_ENV_ORDER)
    for candidate in candidates:
        if not candidate or not candidate.strip():
            continue
        try:
            parts = shlex.split(candidate)
        except ValueError as exc:
            raise OpenError(
                f"Comando de editor inválido ({candidate!r}): {exc}"
            ) from exc
        if parts:
            return parts
    return [FALLBACK_OPENER]


def _launch(command: list[str], target: Path) -> None:
    """Inicia ``command`` com ``target`` como último argumento."""
    executable = command[0]
    if shutil.which(executable) is None:
        raise OpenError(f"Programa não encontrado: {executable}")
    try:
        subprocess.Popen(
            [*command, str(target)],
            start_new_session=True,
        )
    except OSError as exc:
        raise OpenError(f"Falha ao executar {executable}: {exc}") from exc


def containing_folder(root: Path, relative_path: str) -> Path:
    """Pasta que contém ``relative_path`` dentro de ``root``.

    Um diretório não rastreado aparece no status como ``pasta/``: a
    pasta dele é ele mesmo, não o pai.
    """
    target = root / relative_path
    folder = target if relative_path.endswith("/") else target.parent
    while not folder.exists() and folder != folder.parent:
        folder = folder.parent
    return folder


def open_folder(root: Path, relative_path: str) -> None:
    """Abre a pasta que contém o arquivo no gerenciador de arquivos."""
    folder = containing_folder(root, relative_path)
    if not folder.is_dir():
        raise OpenError(f"Pasta não encontrada: {folder}")
    _launch([FALLBACK_OPENER], folder)


def open_file(
    root: Path,
    relative_path: str,
    *,
    deleted: bool = False,
    editor: str = "",
) -> None:
    """Abre o arquivo no editor; removido/ausente/diretório abre a pasta."""
    target = root / relative_path
    if (
        deleted
        or not target.exists()
        or (target.is_dir() and not target.is_symlink())
    ):
        open_folder(root, relative_path)
        return
    _launch(editor_command(editor), target)
