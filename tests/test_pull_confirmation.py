"""Tests for the explicit pull preview and confirmation boundary."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from PySide6.QtWidgets import QApplication, QMessageBox

from git_graph_visualizer import main_window
from git_graph_visualizer.config import AppConfig
from git_graph_visualizer.main_window import MainWindow


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Provide Qt's required application object in headless test runs."""
    return QApplication.instance() or QApplication([])


def _window(path: Path) -> MainWindow:
    preview = ("main", "origin/main", 2, ("first incoming", "second incoming"))
    service = SimpleNamespace(preview_pull=lambda _root: preview)
    window = MainWindow(service=service, config=AppConfig())
    window._snapshot = SimpleNamespace(
        info=SimpleNamespace(root=path, branch="main", upstream="origin/main")
    )
    window._snapshot_loading = False
    return window


def test_pull_confirmation_shows_preview_and_starts_pull_only_after_yes(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, tmp_path: Path
) -> None:
    # Arrange - substitute the worker with a synchronous callback and accept
    # the explicit confirmation; no real service or network call is involved.
    del qapp
    window = _window(tmp_path)
    dialogs: list[tuple[str, str]] = []
    started: list[tuple[Path, str, str]] = []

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
            dialogs.append((title, text)) or QMessageBox.StandardButton.Yes
        ),
    )
    monkeypatch.setattr(
        window,
        "_execute_pull",
        lambda root, branch, upstream: started.append((root, branch, upstream)),
    )

    # Act - ask for a pull; the preview must be presented before execution.
    window._request_pull()

    # Assert - the preview is complete and execution follows explicit approval.
    assert dialogs == [
        (
            "Confirmar pull",
            "Branch: main\n"
            "Upstream: origin/main\n"
            "Commits recebidos: 2\n\n"
            "• first incoming\n• second incoming\n\n"
            "Executar git pull --ff-only?",
        )
    ]
    assert started == [(tmp_path, "main", "origin/main")]
    window.close()


def test_declining_pull_confirmation_does_not_start_pull(
    monkeypatch: pytest.MonkeyPatch, qapp: QApplication, tmp_path: Path
) -> None:
    # Arrange - return a valid preview, then decline its confirmation.
    del qapp
    window = _window(tmp_path)
    started: list[bool] = []
    monkeypatch.setattr(
        window,
        "_start_background_task",
        lambda request_id, operation, on_success, _on_failure: on_success(
            request_id, operation()
        ),
    )
    monkeypatch.setattr(
        main_window.QMessageBox,
        "question",
        lambda *_args: QMessageBox.StandardButton.No,
    )
    monkeypatch.setattr(window, "_execute_pull", lambda *_args: started.append(True))

    # Act - decline the preview.
    window._request_pull()

    # Assert - cancellation has no network-write path.
    assert started == []
    window.close()
