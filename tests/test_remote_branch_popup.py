"""UI behavior tests for remote branch selection and explicit fetch."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox, QPushButton

from git_graph_visualizer import main_window
from git_graph_visualizer.config import AppConfig
from git_graph_visualizer.git_service import GitError
from git_graph_visualizer.main_window import MainWindow


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Provide Qt's required application object in headless test runs."""
    return QApplication.instance() or QApplication([])


def _window(path: Path) -> MainWindow:
    window = MainWindow(service=SimpleNamespace(), config=AppConfig())
    window._current_path = path
    window._snapshot = SimpleNamespace(
        info=SimpleNamespace(
            root=path,
            branch="main",
            is_detached=False,
            head_hash="abc123",
        ),
        branches=("main", "feature/local"),
        remote_branches=("origin/feature/remote",),
    )
    window._snapshot_loading = False
    return window


def test_branch_popup_shows_remote_group_without_remote_mutation_actions(
    qapp: QApplication, tmp_path: Path
) -> None:
    # Arrange - show local and remote refs together in the branch selector.
    del qapp
    window = _window(tmp_path)

    # Act - build the popup.
    window._show_branch_popup()
    popup = window._branch_popup
    assert popup is not None

    # Assert - remote ref is selectable, but remote mutation controls are absent.
    button_labels = [button.text() for button in popup.findChildren(QPushButton)]
    assert "↳ origin/feature/remote" in button_labels
    assert "[ Renomear ]" in button_labels
    assert "[ Remover ]" in button_labels
    assert button_labels.count("[ Renomear ]") == 2
    assert button_labels.count("[ Remover ]") == 1
    window.close()


def test_merge_panel_lists_only_local_branches(
    qapp: QApplication, tmp_path: Path
) -> None:
    # Arrange - a remote branch exists alongside one other local branch.
    del qapp
    window = _window(tmp_path)

    # Act - open the local-only merge panel.
    window._show_branch_popup()
    window._toggle_merge_panel()
    assert window._merge_panel is not None
    merge_labels = [
        button.text()
        for button in window._merge_panel.findChildren(QPushButton)
    ]

    # Assert - remotes are absent from merge sources.
    assert "feature/local" in merge_labels
    assert "origin/feature/remote" not in merge_labels
    window.close()


def test_fetch_requires_confirmation_and_starts_background_operation(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    # Arrange - confirm fetch but capture the worker instead of starting it.
    del qapp
    window = _window(tmp_path)
    dialogs: list[tuple[str, str]] = []
    started: list[tuple[int, Any]] = []

    def run_background(
        request_id: int,
        operation: Any,
        _on_success: Any,
        _on_failure: Any,
    ) -> None:
        started.append((request_id, operation))

    monkeypatch.setattr(window, "_start_background_task", run_background)
    monkeypatch.setattr(
        main_window.QMessageBox,
        "question",
        lambda _parent, title, text, *_args: (
            dialogs.append((title, text)) or QMessageBox.StandardButton.Yes
        ),
    )
    window._service = SimpleNamespace(fetch_all_remotes=lambda _root: None)

    # Act - request fetch.
    window._request_fetch()

    # Assert - explicit confirmation precedes background dispatch.
    assert dialogs and dialogs[0][0] == "Buscar branches remotas"
    assert "acessa a rede" in dialogs[0][1]
    assert len(started) == 1
    assert started[0][1]() is None
    assert window._fetching
    window.close()


def test_declining_fetch_confirmation_does_not_start_operation(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    # Arrange - decline the fetch confirmation.
    del qapp
    window = _window(tmp_path)
    started: list[bool] = []
    monkeypatch.setattr(
        main_window.QMessageBox,
        "question",
        lambda *_args: QMessageBox.StandardButton.No,
    )
    monkeypatch.setattr(
        window,
        "_start_background_task",
        lambda *_args: started.append(True),
    )

    # Act - request fetch and decline.
    window._request_fetch()

    # Assert - no background operation is scheduled.
    assert started == []
    assert not window._fetching
    window.close()


def test_fetch_failure_shows_readable_offline_error(
    monkeypatch: pytest.MonkeyPatch,
    qapp: QApplication,
    tmp_path: Path,
) -> None:
    # Arrange - capture the worker's failure handler and the resulting dialog.
    del qapp
    window = _window(tmp_path)
    failure_handlers: list[Any] = []
    dialogs: list[tuple[str, str]] = []

    def capture_failure(
        _request_id: int,
        _operation: Any,
        _on_success: Any,
        on_failure: Any,
    ) -> None:
        failure_handlers.append(on_failure)

    monkeypatch.setattr(window, "_start_background_task", capture_failure)
    monkeypatch.setattr(
        main_window.QMessageBox,
        "question",
        lambda *_args: QMessageBox.StandardButton.Yes,
    )
    monkeypatch.setattr(
        main_window.QMessageBox,
        "critical",
        lambda _parent, title, text: dialogs.append((title, text)),
    )

    # Act - request fetch, then deliver a network-related worker failure.
    window._request_fetch()
    failure_handlers[0](window._fetch_request_id, GitError("Could not resolve host"))

    # Assert - the user sees actionable Portuguese guidance and the Git detail.
    assert dialogs[0][0] == "Fetch não concluído"
    assert "Verifique a conexão" in dialogs[0][1]
    assert "Could not resolve host" in dialogs[0][1]
    assert not window._fetching
    window.close()
