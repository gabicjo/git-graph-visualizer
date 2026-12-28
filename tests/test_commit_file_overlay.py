"""Behavior tests for the selected commit's changed-file overlay."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import Qt
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication, QBoxLayout, QLabel

from git_graph_visualizer.config import AppConfig
from git_graph_visualizer.main_window import MainWindow
from git_graph_visualizer.models import ChangeKind, CommitFileChange, CommitInfo


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Provide Qt's required application object in headless test runs."""
    return QApplication.instance() or QApplication([])


def _commit(hash_value: str, subject: str) -> CommitInfo:
    return CommitInfo(
        hash=hash_value * 40,
        subject=subject,
        parents=(),
        timestamp=1_700_000_000,
    )


def _window(path: Path) -> MainWindow:
    window = MainWindow(service=SimpleNamespace(), config=AppConfig())
    window._snapshot = SimpleNamespace(
        info=SimpleNamespace(root=path, principal_branch=None)
    )
    window._render_commits(
        (
            _commit("a", "First change"),
            _commit("b", "Second change"),
        )
    )
    window._empty_state.hide()
    window._content.setVisible(True)
    window._content_scroll.setVisible(True)
    return window


def _capture_detail_requests(
    monkeypatch: pytest.MonkeyPatch, window: MainWindow
) -> list[tuple[int, Callable[[int, object], None]]]:
    requests: list[tuple[int, Callable[[int, object], None]]] = []

    def capture(
        request_id: int,
        _operation: Callable[[], object],
        on_success: Callable[[int, object], None],
        _on_failure: Callable[[int, Exception], None],
    ) -> None:
        requests.append((request_id, on_success))

    monkeypatch.setattr(window, "_start_background_task", capture)
    return requests


def _select_commit(window: MainWindow, row: int) -> None:
    window._commits_table.setCurrentCell(row, 1)
    QApplication.processEvents()


def _displayed_changes(window: MainWindow) -> list[CommitFileChange]:
    changes: list[CommitFileChange] = []
    for index in range(window._commit_files_list.count()):
        change = window._commit_files_list.item(index).data(
            Qt.ItemDataRole.UserRole
        )
        if isinstance(change, CommitFileChange):
            changes.append(change)
    return changes


def _complete_detail_request(
    requests: list[tuple[int, Callable[[int, object], None]]],
    index: int,
    changes: tuple[CommitFileChange, ...],
) -> None:
    request_id, on_success = requests[index]
    on_success(request_id, changes)


def test_selecting_commit_opens_overlay_and_close_returns_to_table(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - select a commit while retaining its pending detail request.
    del qapp
    window = _window(tmp_path)
    _capture_detail_requests(monkeypatch, window)
    window.show()
    _select_commit(window, 0)

    # Act - close the visible detail overlay.
    assert window._commit_detail_panel.isVisible()
    window._detail_close_button.click()
    QApplication.processEvents()

    # Assert - the table stays visible and its selected row is preserved.
    assert window._commits_table.isVisible()
    assert not window._commit_detail_panel.isVisible()
    assert window._commits_table.currentRow() == 0
    window.close()


def test_overlay_content_updates_for_the_newly_selected_commit(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - retain requests for two selected commits.
    del qapp
    window = _window(tmp_path)
    requests = _capture_detail_requests(monkeypatch, window)
    window.show()
    _select_commit(window, 0)
    _select_commit(window, 1)
    new_change = CommitFileChange(
        "new.py", ChangeKind.MODIFIED, additions=7, deletions=3
    )

    # Act - complete the request for the newly selected commit.
    _complete_detail_request(requests, 1, (new_change,))
    QApplication.processEvents()

    # Assert - its path and per-file addition/removal counts are displayed.
    assert _displayed_changes(window) == [new_change]
    row_widget = window._commit_files_list.itemWidget(
        window._change_items[new_change]
    )
    assert row_widget is not None
    assert {label.text() for label in row_widget.findChildren(QLabel)} >= {
        "+7",
        "-3",
    }
    window.close()


def test_stale_commit_detail_result_does_not_replace_new_selection(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - select two commits and create distinct result sets.
    del qapp
    window = _window(tmp_path)
    requests = _capture_detail_requests(monkeypatch, window)
    window.show()
    _select_commit(window, 0)
    _select_commit(window, 1)
    old_change = CommitFileChange(
        "old.py", ChangeKind.MODIFIED, additions=2, deletions=1
    )
    new_change = CommitFileChange(
        "new.py", ChangeKind.MODIFIED, additions=7, deletions=3
    )

    # Act - deliver the old request after the selection has already changed.
    _complete_detail_request(requests, 0, (old_change,))
    _complete_detail_request(requests, 1, (new_change,))
    QApplication.processEvents()

    # Assert - the stale completion cannot change the active overlay content.
    assert _displayed_changes(window) == [new_change]
    window.close()


def test_escape_closes_overlay_without_losing_commit_selection(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - open the overlay for the selected row.
    del qapp
    window = _window(tmp_path)
    _capture_detail_requests(monkeypatch, window)
    window.show()
    _select_commit(window, 1)

    # Act - dispatch Escape through the existing window handler.
    handled = window._handle_escape()

    # Assert - Escape closes the overlay and preserves table selection.
    assert handled
    assert not window._commit_detail_panel.isVisible()
    assert window._commits_table.currentRow() == 1
    window.close()


def test_narrow_overlay_stays_within_and_resizes_with_table_area(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - show a narrow window and open a selected commit's overlay.
    del qapp
    window = _window(tmp_path)
    _capture_detail_requests(monkeypatch, window)
    window.resize(360, 600)
    window.show()
    _select_commit(window, 0)
    QApplication.processEvents()

    # Act - compare both stacked children to their shared table-area parent.
    host = window._commits_table_host
    panel = window._commit_detail_panel

    # Assert - the overlay stays in bounds, follows the table geometry, and
    # reflows its controls instead of requiring a wide header.
    assert host.width() < 600
    assert host.rect().contains(panel.geometry())
    assert panel.geometry() == window._commits_table.geometry()
    assert window._detail_header_layout.direction() == (
        QBoxLayout.Direction.TopToBottom
    )
    window.close()


def test_detail_does_not_show_a_changed_file_total_indicator(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - complete a detail request containing one changed file.
    del qapp
    window = _window(tmp_path)
    requests = _capture_detail_requests(monkeypatch, window)
    window.show()
    _select_commit(window, 0)
    change = CommitFileChange(
        "single.py", ChangeKind.MODIFIED, additions=1, deletions=0
    )

    # Act - render the change and inspect labels shown in the overlay.
    requests[0][1](requests[0][0], (change,))
    QApplication.processEvents()
    visible_label_texts = {
        label.text()
        for label in window._commit_detail_panel.findChildren(QLabel)
        if label.isVisible()
    }

    # Assert - the file-row counts remain, but the redundant total chip is gone.
    assert "+1" in visible_label_texts
    assert "-0" in visible_label_texts
    assert "1 arquivo" not in visible_label_texts
    assert "1 arquivos" not in visible_label_texts
    window.close()


def _open_detail(
    window: MainWindow,
    requests: list[tuple[int, Callable[[int, object], None]]],
) -> None:
    change = CommitFileChange(
        "single.py", ChangeKind.MODIFIED, additions=1, deletions=0
    )
    _select_commit(window, 0)
    _complete_detail_request(requests, 0, (change,))
    QApplication.processEvents()


def test_wide_detail_header_keeps_subject_visible_and_buttons_unclipped(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - wide window with a completed commit detail.
    del qapp
    window = _window(tmp_path)
    requests = _capture_detail_requests(monkeypatch, window)
    window.resize(960, 800)
    window.show()
    _open_detail(window, requests)

    # Assert - two-row header: subject takes its natural width and every
    # action button fits its own text (regression: subject collapsed to
    # 0px and button labels were clipped mid-text at 960px).
    assert window._commit_detail_panel.isVisible()
    assert window._detail_header_layout.direction() == (
        QBoxLayout.Direction.TopToBottom
    )
    assert window._detail_actions_layout.direction() == (
        QBoxLayout.Direction.LeftToRight
    )
    subject = window._detail_subject_label
    subject_width = QFontMetrics(subject.font()).horizontalAdvance(
        subject.text()
    )
    assert subject.isVisible()
    assert subject.width() >= subject_width
    for button in (
        window._detail_revert_button,
        window._detail_create_tag_button,
        window._detail_remove_tag_button,
    ):
        assert button.width() >= button.minimumSizeHint().width()
    window.close()


def test_detail_actions_stack_when_window_shrinks(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - detail open on a wide window.
    del qapp
    window = _window(tmp_path)
    requests = _capture_detail_requests(monkeypatch, window)
    window.resize(960, 800)
    window.show()
    _select_commit(window, 0)
    _complete_detail_request(
        requests,
        0,
        (
            CommitFileChange(
                "single.py", ChangeKind.MODIFIED, additions=128, deletions=2
            ),
        ),
    )
    QApplication.processEvents()

    # Act - shrink below the actions breakpoint while detail stays open.
    window.resize(360, 700)
    QApplication.processEvents()

    # Assert - actions stack vertically, the subject stays visible, the
    # totals remain shown next to the meta line, and even the longest
    # button fits its full text.
    assert window._detail_actions_layout.direction() == (
        QBoxLayout.Direction.TopToBottom
    )
    assert window._detail_total_added_label.text() == "+128"
    assert window._detail_total_added_label.isVisible()
    assert window._detail_subject_label.width() > 0
    for button in (
        window._detail_revert_button,
        window._detail_create_tag_button,
        window._detail_remove_tag_button,
    ):
        assert button.width() >= button.minimumSizeHint().width()
    window.close()
