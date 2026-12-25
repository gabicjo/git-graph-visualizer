"""Behavior tests for the existing hamburger action flows."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtCore import QPoint
from PySide6.QtWidgets import QApplication, QMessageBox

from git_graph_visualizer import main_window
from git_graph_visualizer.config import AppConfig
from git_graph_visualizer.main_window import MainWindow


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Provide Qt's required application object in headless test runs."""
    return QApplication.instance() or QApplication([])


def _window(config: AppConfig | None = None) -> MainWindow:
    """Build a window without depending on a real Git service."""
    return MainWindow(service=SimpleNamespace(), config=config or AppConfig())


def test_folder_action_uses_repository_selection_flow(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, tmp_path: Path
) -> None:
    # Arrange - capture the native folder choice and existing load flow.
    del qapp
    window = _window()
    selected = tmp_path / "chosen-repository"
    dialogs: list[tuple[str, str]] = []
    loads: list[Path] = []
    monkeypatch.setattr(
        main_window.QFileDialog,
        "getExistingDirectory",
        lambda _parent, title, start: (
            dialogs.append((title, start)) or str(selected)
        ),
    )
    monkeypatch.setattr(window, "_load_repository", lambda path: loads.append(path))

    # Act - activate the selection item inside the Folder submenu.
    window._select_folder_action.trigger()

    # Assert - the normal picker and repository loader receive the selection.
    assert dialogs == [("Selecionar repositório Git", str(Path.home()))]
    assert loads == [selected]
    window.close()


def test_refresh_action_respects_initial_disabled_state_then_refreshes(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, tmp_path: Path
) -> None:
    # Arrange - no repository means Refresh is disabled; attach a current path
    # and loaded history to exercise the existing refresh policy afterwards.
    del qapp
    window = _window()
    loads: list[tuple[Path, int | None]] = []
    window._all_commits = (object(), object(), object())  # type: ignore[assignment]
    window._refresh_action.trigger()
    assert not window._refresh_action.isEnabled()
    assert not loads

    window._current_path = tmp_path
    window._set_snapshot_loading(False)
    monkeypatch.setattr(
        window,
        "_load_repository",
        lambda path, **kwargs: loads.append(
            (path, kwargs.get("commit_limit"))
        ),
    )

    # Act - trigger Refresh once repository selection makes it available.
    window._refresh_action.trigger()

    # Assert - the existing refresh flow retains the number of loaded commits.
    assert window._refresh_action.isEnabled()
    assert loads == [(tmp_path, window._config.commit_page_size)]
    window.close()


def test_pull_action_respects_initial_disabled_state_and_opens_confirmation(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    # Arrange - the action starts disabled; provide branch/upstream state and
    # an inline preview so triggering it reaches the usual confirmation flow.
    del qapp
    preview = ("main", "origin/main", 1, ("incoming commit",))
    service = SimpleNamespace(preview_pull=lambda root: preview)
    window = MainWindow(service=service, config=AppConfig())
    questions: list[tuple[str, str]] = []
    window._pull_action.trigger()
    assert not window._pull_action.isEnabled()
    assert not questions

    window._snapshot = SimpleNamespace(
        info=SimpleNamespace(root=tmp_path, branch="main", upstream="origin/main")
    )
    window._set_snapshot_loading(False)

    def run_inline(
        request_id: int,
        operation: Any,
        on_success: Any,
        on_failure: Any,
    ) -> None:
        try:
            on_success(request_id, operation())
        except Exception as exc:  # noqa: BLE001 - mimic worker failure delivery
            on_failure(request_id, exc)

    monkeypatch.setattr(window, "_start_background_task", run_inline)
    monkeypatch.setattr(
        main_window.QMessageBox,
        "question",
        lambda _parent, title, text, *_args: (
            questions.append((title, text)) or QMessageBox.StandardButton.No
        ),
    )

    # Act - a Pull action runs the established preview and confirmation flow.
    window._pull_action.trigger()

    # Assert - the flow presents the preview and safely honors cancellation.
    assert window._pull_action.isEnabled()
    assert questions == [
        (
            "Confirmar pull",
            "Branch: main\n"
            "Upstream: origin/main\n"
            "Commits recebidos: 1\n\n"
            "• incoming commit\n\n"
            "Executar git pull --ff-only?",
        )
    ]
    window.close()


def test_settings_action_opens_existing_settings_dialog(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    # Arrange - replace the dialog with a lightweight recorder.
    del qapp
    window = _window()
    opened: list[tuple[AppConfig, MainWindow]] = []

    class SettingsDialogStub:
        def __init__(self, config: AppConfig, parent: MainWindow) -> None:
            opened.append((config, parent))

        def exec(self) -> int:
            return int(main_window.QDialog.DialogCode.Rejected)

    monkeypatch.setattr(main_window, "SettingsDialog", SettingsDialogStub)

    # Act - choose Settings from the hamburger menu.
    window._settings_action.trigger()

    # Assert - the established dialog is constructed with current settings.
    assert opened == [(window._config, window)]
    window.close()


def test_git_action_labels_remain_english(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication
) -> None:
    # Arrange - capture the commit context menu while keeping its dialog nonblocking.
    del qapp
    window = _window()
    window._commits_table.setRowCount(1)
    window._commits = (  # type: ignore[assignment]
        SimpleNamespace(hash="abc123", subject="subject"),
    )
    window.show()
    QApplication.processEvents()
    menus: list[main_window.QMenu] = []
    monkeypatch.setattr(
        main_window.QMenu,
        "exec",
        lambda menu, *_args: menus.append(menu),
    )

    # Act - build the commit context menu for its sole row.
    index = window._commits_table.model().index(0, 0)
    position = window._commits_table.visualRect(index).center()
    window._show_commit_context_menu(position)

    # Assert - the existing Git operations have English action labels.
    assert window._send_button.text() == "[ Commit ]"
    assert window._detail_revert_button.text() == "[ Revert this commit… ]"
    assert [action.text() for action in menus[0].actions() if action.isEnabled()][-1] == (
        "Revert this commit…"
    )
    assert not any(action.text() == "Push" for action in window._actions_menu.actions())
    window.close()
