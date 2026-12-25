"""Discover and launch graphical applications for files and folders.

Never uses Git or a shell: desktop-entry commands are parsed into argv and
launched directly, so paths with spaces and accents remain safe.
"""

from __future__ import annotations

import configparser
import os
import re
import shlex
import shutil
import subprocess
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from pathlib import Path

FALLBACK_OPENER = "xdg-open"


class OpenError(RuntimeError):
    """Falha ao abrir um arquivo ou pasta; a mensagem é exibida na UI."""


@dataclass(frozen=True, slots=True)
class GraphicalApplication:
    """Validated desktop-entry metadata for an installed graphical app."""

    desktop_id: str
    name: str
    command: tuple[str, ...]
    mime_types: frozenset[str]
    desktop_file: Path | None = None
    icon: str = ""


OCTET_STREAM_MIME = "application/octet-stream"
_DESKTOP_MIME_PATTERN = re.compile(
    r"[A-Za-z0-9!#$&^_.+-]+/[A-Za-z0-9!#$&^_.+-]+"
)
_VALID_EXEC_FIELDS = frozenset("fFuUick%")


def discover_graphical_applications(
    mime_type: str | None,
    mime_ancestors: Iterable[str] = (),
    *,
    include_generic: bool = False,
) -> list[GraphicalApplication]:
    """Find XDG desktop applications compatible with a MIME type.

    Search follows XDG precedence: ``XDG_DATA_HOME`` first, then each
    ``XDG_DATA_DIRS`` entry. The first occurrence of a desktop ID wins, and
    results are sorted by display name and ID. Pass Qt's ``allAncestors()``
    values in ``mime_ancestors`` for inherited MIME matching. An absent or
    octet-stream classification returns no apps unless ``include_generic``
    explicitly allows an unfiltered graphical-app list.

    Args:
        mime_type: MIME name reported by Qt, or ``None`` if unclassified.
        mime_ancestors: Direct and transitive MIME ancestors reported by Qt.
        include_generic: Explicitly allow an unfiltered graphical-app list.

    Returns:
        Valid, visible graphical applications with parsed argv metadata. Invalid,
        hidden, unreadable, or non-launchable entries are omitted; discovery
        never executes an entry's ``Exec`` command.
    """
    requested_types = _requested_mime_types(mime_type, mime_ancestors)
    if not requested_types and not include_generic:
        return []

    return _discover_from_xdg(requested_types, include_generic)


def resolve_graphical_application(
    desktop_id: str,
) -> GraphicalApplication | None:
    """Resolve an installed app ID without requiring a current MIME match."""
    if not desktop_id or "/" in desktop_id or "\\" in desktop_id:
        return None
    for applications_dir in _xdg_applications_directories(os.environ):
        root = _resolved_directory(applications_dir)
        if root is None:
            continue
        for candidate in _desktop_entry_paths(applications_dir):
            relative_path = candidate.relative_to(applications_dir).as_posix()
            if relative_path.replace("/", "-") != desktop_id:
                continue
            resolved = _safe_desktop_path(candidate, root)
            if resolved is None:
                return None
            return _read_graphical_application(resolved, desktop_id)
    return None


def _discover_from_xdg(
    requested_types: frozenset[str],
    generic_list: bool,
) -> list[GraphicalApplication]:
    applications: list[GraphicalApplication] = []
    seen_ids: set[str] = set()
    for applications_dir in _xdg_applications_directories(os.environ):
        root = _resolved_directory(applications_dir)
        if root is None:
            continue
        for candidate in _desktop_entry_paths(applications_dir):
            relative_path = candidate.relative_to(applications_dir).as_posix()
            desktop_id = relative_path.replace("/", "-")
            resolved = _safe_desktop_path(candidate, root)
            if resolved is None or desktop_id in seen_ids:
                continue
            seen_ids.add(desktop_id)
            application = _read_graphical_application(resolved, desktop_id)
            if application is not None and (
                generic_list or requested_types.intersection(application.mime_types)
            ):
                applications.append(application)
    return sorted(applications, key=lambda app: (app.name.casefold(), app.desktop_id))


def _requested_mime_types(
    mime_type: str | None,
    mime_ancestors: Iterable[str],
) -> frozenset[str]:
    if not mime_type or mime_type == OCTET_STREAM_MIME:
        return frozenset()
    names = (mime_type, *mime_ancestors)
    return frozenset(
        name
        for name in names
        if name != OCTET_STREAM_MIME and _DESKTOP_MIME_PATTERN.fullmatch(name)
    )


def _xdg_applications_directories(environ: Mapping[str, str]) -> list[Path]:
    data_home = environ.get("XDG_DATA_HOME")
    if not data_home:
        home = environ.get("HOME", "")
        if not home:
            try:
                home = str(Path.home())
            except RuntimeError:
                home = ""
        data_home = str(Path(home) / ".local" / "share") if home else ""

    data_dirs = environ.get("XDG_DATA_DIRS") or "/usr/local/share:/usr/share"
    raw_directories = [data_home, *data_dirs.split(":")]
    directories: list[Path] = []
    seen: set[str] = set()
    for raw_directory in raw_directories:
        if not raw_directory:
            continue
        directory = Path(raw_directory)
        if not directory.is_absolute():
            continue
        normalized = os.path.normpath(raw_directory)
        if normalized not in seen:
            seen.add(normalized)
            directories.append(directory / "applications")
    return directories


def _resolved_directory(path: Path) -> Path | None:
    try:
        return path.resolve(strict=True) if path.is_dir() else None
    except (OSError, RuntimeError):
        return None


def _desktop_entry_paths(applications_dir: Path) -> Iterable[Path]:
    def ignore_walk_error(_error: OSError) -> None:
        return

    try:
        for current, directories, filenames in os.walk(
            applications_dir,
            onerror=ignore_walk_error,
        ):
            directories.sort()
            for filename in sorted(filenames):
                if filename.endswith(".desktop"):
                    yield Path(current) / filename
    except OSError:
        return


def _safe_desktop_path(candidate: Path, root: Path) -> Path | None:
    try:
        resolved = candidate.resolve(strict=True)
        return resolved if resolved.is_file() and resolved.is_relative_to(root) else None
    except (OSError, RuntimeError):
        return None


def _read_graphical_application(
    path: Path,
    desktop_id: str,
) -> GraphicalApplication | None:
    parser = configparser.ConfigParser(
        interpolation=None,
        strict=True,
        delimiters=("=",),
        comment_prefixes=("#",),
        empty_lines_in_values=False,
    )
    parser.optionxform = str
    try:
        with path.open(encoding="utf-8") as entry_file:
            parser.read_file(entry_file)
        section = parser["Desktop Entry"]
        if section.get("Type") != "Application":
            return None
        if any(_desktop_boolean(section, key) for key in ("Hidden", "NoDisplay", "Terminal")):
            return None
        name = section.get("Name", "").strip()
        command = _parse_exec(section.get("Exec", ""))
        try_exec_value = section.get("TryExec")
        if not name or command is None or shutil.which(command[0]) is None:
            return None
        if try_exec_value is not None and (
            not try_exec_value.strip() or shutil.which(try_exec_value.strip()) is None
        ):
            return None
        mime_types = _parse_desktop_mime_types(section.get("MimeType", ""))
        if mime_types is None:
            return None
    except (OSError, UnicodeError, configparser.Error, KeyError, ValueError):
        return None
    return GraphicalApplication(
        desktop_id=desktop_id,
        name=name,
        command=command,
        mime_types=mime_types,
        desktop_file=path,
        icon=section.get("Icon", "").strip(),
    )


def _desktop_boolean(section: configparser.SectionProxy, key: str) -> bool:
    value = section.get(key, "false")
    if value not in {"true", "false"}:
        raise ValueError(f"Invalid desktop-entry boolean: {key}")
    return value == "true"


def _parse_exec(value: str) -> tuple[str, ...] | None:
    try:
        arguments = tuple(shlex.split(value, comments=False, posix=True))
    except ValueError:
        return None
    if not arguments or not arguments[0] or "%" in arguments[0]:
        return None
    for argument in arguments:
        if not _valid_exec_field_codes(argument):
            return None
    return arguments


def _valid_exec_field_codes(argument: str) -> bool:
    index = 0
    while index < len(argument):
        if argument[index] != "%":
            index += 1
            continue
        if index + 1 == len(argument) or argument[index + 1] not in _VALID_EXEC_FIELDS:
            return False
        code = argument[index + 1]
        if code in "fFuUi" and argument != f"%{code}":
            return False
        index += 2
    return True


def _parse_desktop_mime_types(value: str) -> frozenset[str] | None:
    names = [name for name in value.split(";") if name]
    if any(_DESKTOP_MIME_PATTERN.fullmatch(name) is None for name in names):
        return None
    return frozenset(names)


def _launch_argv(arguments: list[str]) -> None:
    """Launch an argv vector directly, never through a shell or terminal."""
    if not arguments:
        raise OpenError("Comando de abertura vazio")
    executable = arguments[0]
    if shutil.which(executable) is None:
        raise OpenError(f"Programa não encontrado: {executable}")
    try:
        subprocess.Popen(arguments, start_new_session=True)
    except OSError as exc:
        raise OpenError(f"Falha ao executar {executable}: {exc}") from exc


def _launch(command: list[str], target: Path) -> None:
    """Inicia o gerenciador de arquivos com ``target`` como argumento."""
    _launch_argv([*command, str(target)])


def _expand_application_command(
    application: GraphicalApplication,
    target: Path,
) -> list[str]:
    """Expand supported Desktop Entry field codes into safe argv values."""
    absolute_target = target.resolve(strict=False)
    file_path = str(absolute_target)
    file_uri = absolute_target.as_uri()
    arguments: list[str] = []
    has_file_field = False

    for argument in application.command:
        if argument in {"%f", "%F"}:
            arguments.append(file_path)
            has_file_field = True
        elif argument in {"%u", "%U"}:
            arguments.append(file_uri)
            has_file_field = True
        elif argument == "%i":
            if application.icon:
                arguments.extend(("--icon", application.icon))
        else:
            arguments.append(
                _expand_text_field_codes(argument, application)
            )

    if not has_file_field:
        arguments.append(file_path)
    return arguments


def _expand_text_field_codes(
    argument: str,
    application: GraphicalApplication,
) -> str:
    """Expand scalar codes; reject file codes embedded in an argv token."""
    replacements = {
        "c": application.name,
        "%": "%",
    }
    if application.desktop_file is not None:
        replacements["k"] = str(application.desktop_file)
    expanded: list[str] = []
    index = 0
    while index < len(argument):
        if argument[index] != "%":
            expanded.append(argument[index])
            index += 1
            continue
        if index + 1 >= len(argument):
            raise OpenError("Código de campo inválido na entrada da aplicação")
        code = argument[index + 1]
        if code in "fFuU":
            raise OpenError("Código de arquivo deve ocupar um argumento próprio")
        replacement = replacements.get(code)
        if replacement is None:
            raise OpenError(f"Código de campo não suportado: %{code}")
        expanded.append(replacement)
        index += 2
    return "".join(expanded)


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
    application: GraphicalApplication,
    *,
    deleted: bool = False,
) -> None:
    """Open a changed file with its chosen app; missing paths open their folder."""
    target = root / relative_path
    if (
        deleted
        or not target.exists()
        or (target.is_dir() and not target.is_symlink())
    ):
        open_folder(root, relative_path)
        return
    try:
        arguments = _expand_application_command(application, target)
    except OpenError:
        raise
    except (OSError, RuntimeError, ValueError) as exc:
        raise OpenError(f"Caminho de arquivo inválido: {exc}") from exc
    _launch_argv(arguments)
