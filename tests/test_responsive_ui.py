"""Responsive header and action-menu behavior tests."""

from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication, QBoxLayout, QPushButton

from git_graph_visualizer.config import AppConfig
from git_graph_visualizer.main_window import MainWindow
from git_graph_visualizer.models import CommitInfo, FileChange


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Provide Qt's required application object in headless test runs."""
    return QApplication.instance() or QApplication([])


@pytest.mark.parametrize("width", [360, 960])
def test_hamburger_menu_is_present_with_all_actions_at_every_width(
    qapp: QApplication, width: int
) -> None:
    # Arrange - construct and display a window at a narrow or wide width.
    del qapp
    window = MainWindow(service=SimpleNamespace(), config=AppConfig())
    window.resize(width, 600)
    window.show()
    QApplication.processEvents()

    # Act - inspect the menu and its folder submenu at the requested width.
    top_actions = window._actions_menu.actions()
    folder_menu = top_actions[0].menu()

    # Assert - the sole top-level action control and required entries remain
    # available regardless of the window width.
    assert window.width() == width
    assert window._menu_button.isVisible()
    assert window._menu_button.accessibleName() == "Open actions menu"
    assert [action.text() for action in top_actions] == [
        "Folder",
        "Refresh",
        "Pull",
        "Settings",
    ]
    assert folder_menu is not None
    assert folder_menu.actions()[0].text() == "Select folder…"
    assert not any(action.text() == "Push" for action in top_actions)
    assert window._header_narrow is (width < 600)
    window.close()


def test_narrow_header_reflows_full_repository_and_branch_information(
    qapp: QApplication,
) -> None:
    # Arrange - use long labels to ensure the narrow layout gives them space.
    del qapp
    window = MainWindow(service=SimpleNamespace(), config=AppConfig())
    window.resize(360, 600)
    window._repo_name_label.setText("A repository name that wraps on a narrow window")
    window._repo_name_label.setToolTip("/home/user/projects/repository")
    window._branch_label.setText("feature/a-long-branch-name-that-remains-readable")
    window._branch_info.setVisible(True)
    window.show()
    QApplication.processEvents()

    # Act - resolve the branch and menu positions in the header coordinate space.
    identity = window._repo_name_label.parentWidget()
    menu_origin = window._menu_button.mapTo(window._header, QPoint(0, 0))
    menu_rect = QRect(menu_origin, window._menu_button.size())

    # Assert - the identity stack preserves complete text and header controls fit.
    assert window._header_narrow
    assert window._header_layout.direction() == QBoxLayout.Direction.TopToBottom
    assert window._identity_layout.direction() == QBoxLayout.Direction.TopToBottom
    assert window._repo_name_label.wordWrap()
    assert window._repo_name_label.text() == (
        "A repository name that wraps on a narrow window"
    )
    assert window._branch_label.text() == (
        "feature/a-long-branch-name-that-remains-readable"
    )
    assert window._branch_label.wordWrap()
    assert window._repo_name_label.width() > 0
    assert identity is not None
    assert identity.rect().contains(window._branch_info.geometry())
    assert window._header.rect().contains(menu_rect)
    window.close()


def test_wide_header_keeps_repository_identity_in_one_row(
    qapp: QApplication,
) -> None:
    # Arrange - show a window above the responsive breakpoint.
    del qapp
    window = MainWindow(service=SimpleNamespace(), config=AppConfig())
    window.resize(960, 600)
    window.show()
    QApplication.processEvents()

    # Act - read the active layout directions after Qt processes the resize.
    header_direction = window._header_layout.direction()
    identity_direction = window._identity_layout.direction()

    # Assert - wide windows use a single-row identity and still show the menu.
    assert header_direction == QBoxLayout.Direction.LeftToRight
    assert identity_direction == QBoxLayout.Direction.LeftToRight
    assert window._menu_button.isVisible()
    assert window._menu_button.accessibleName()
    window.close()


@pytest.mark.parametrize("width", [600, 960, 1280])
def test_wide_header_keeps_branch_name_visible_with_real_width(
    qapp: QApplication, width: int
) -> None:
    # Arrange - wide header with a current branch shown.
    del qapp
    window = MainWindow(service=SimpleNamespace(), config=AppConfig())
    window.resize(width, 600)
    window._branch_label.setText("feature/branch-name")
    window._branch_info.setVisible(True)
    window.show()
    QApplication.processEvents()

    # Act - measure the branch label in the wide (single-row) identity layout.
    text_width = QFontMetrics(
        window._branch_label.font()
    ).horizontalAdvance(window._branch_label.text())
    branch_origin = window._branch_info.mapTo(window._header, QPoint(0, 0))
    branch_rect = QRect(branch_origin, window._branch_info.size())

    # Assert - the branch name gets at least its natural text width and
    # stays inside the header (regression: Ignored policy collapsed it to 0).
    assert not window._header_narrow
    assert window._branch_label.isVisible()
    assert window._branch_label.width() >= text_width
    assert window._header.rect().contains(branch_rect)
    window.close()


def _window_with_commits() -> tuple[MainWindow, tuple[CommitInfo, ...]]:
    window = MainWindow(service=SimpleNamespace(), config=AppConfig())
    window._snapshot = SimpleNamespace(
        info=SimpleNamespace(root=Path("."), principal_branch=None)
    )
    commits = (
        CommitInfo(
            hash="a" * 40,
            subject=(
                "First change with a very long subject that keeps going "
                "and going to force the message column wide"
            ),
            parents=(),
            timestamp=1_700_000_000,
        ),
        CommitInfo(
            hash="b" * 40,
            subject="Second change",
            parents=("a" * 40,),
            timestamp=1_700_100_000,
        ),
    )
    window._render_commits(commits)
    window._empty_state.hide()
    window._content.setVisible(True)
    window._content_scroll.setVisible(True)
    return window, commits


def test_narrow_table_hides_hash_column_and_shortens_dates(
    qapp: QApplication,
) -> None:
    # Arrange - window with rendered commits, then shrunk below 600px.
    del qapp
    window, commits = _window_with_commits()
    window.resize(360, 600)
    window.show()
    QApplication.processEvents()

    # Act - read the column state at the minimum window width.
    table = window._commits_table

    # Assert - Hash hidden, short dates, and the message keeps real width
    # (regression: the message column collapsed to 2px at 360px).
    assert window._table_narrow
    assert table.isColumnHidden(1)
    assert not table.isColumnHidden(3)
    assert table.item(0, 3).text() == commits[0].date.strftime("%d/%m %H:%M")
    assert table.columnWidth(2) >= 100
    assert window._commit_pager_layout.direction() == (
        QBoxLayout.Direction.TopToBottom
    )
    visible_columns = sum(
        table.columnWidth(column)
        for column in (0, 2, 3)
        if not table.isColumnHidden(column)
    )
    assert visible_columns <= table.viewport().width() + 2
    window.close()


def test_wide_table_restores_hash_column_and_full_dates(
    qapp: QApplication,
) -> None:
    # Arrange - narrow window first, so the narrow mode is active.
    del qapp
    window, commits = _window_with_commits()
    window.resize(360, 600)
    window.show()
    QApplication.processEvents()

    # Act - widen back above the breakpoint.
    window.resize(960, 600)
    QApplication.processEvents()
    table = window._commits_table

    # Assert - Hash returns and dates use the full format again.
    assert not window._table_narrow
    assert not table.isColumnHidden(1)
    assert table.item(0, 3).text() == commits[0].date.strftime("%d/%m/%Y %H:%M")
    assert table.columnWidth(2) >= 400
    assert window._commit_pager_layout.direction() == (
        QBoxLayout.Direction.LeftToRight
    )
    window.close()


def _filter_controls(window: MainWindow) -> list:
    return [
        window._branch_filter_combo,
        window._commit_date_from_check,
        window._commit_date_from_edit,
        window._commit_date_to_check,
        window._commit_date_to_edit,
    ]


def test_narrow_filter_panel_stacks_inside_card_width(
    qapp: QApplication,
) -> None:
    # Arrange - narrow window with commits shown.
    del qapp
    window, _commits = _window_with_commits()
    window.resize(360, 700)
    window.show()
    QApplication.processEvents()

    # Act - open the filter panel at minimum width.
    window._filters_toggle_button.click()
    QApplication.processEvents()
    panel = window._commit_filter_panel

    # Assert - the panel stacks vertically and every control fits inside.
    assert panel.isVisible()
    assert window._commit_filter_layout.direction() == (
        QBoxLayout.Direction.TopToBottom
    )
    for control in _filter_controls(window):
        assert control.isVisible()
        assert control.x() >= 0
        assert control.x() + control.width() <= panel.width() + 2
    window.close()


def test_wide_filter_panel_keeps_single_row(qapp: QApplication) -> None:
    # Arrange - wide window with commits shown.
    del qapp
    window, _commits = _window_with_commits()
    window.resize(960, 700)
    window.show()
    QApplication.processEvents()

    # Act - open the filter panel.
    window._filters_toggle_button.click()
    QApplication.processEvents()
    panel = window._commit_filter_panel

    # Assert - controls stay on one row inside the panel.
    assert window._commit_filter_layout.direction() == (
        QBoxLayout.Direction.LeftToRight
    )
    for control in _filter_controls(window):
        assert control.x() + control.width() <= panel.width() + 2
    window.close()


def _window_with_status_change() -> tuple[MainWindow, FileChange]:
    window = MainWindow(service=SimpleNamespace(), config=AppConfig())
    window._empty_state.hide()
    window._content.setVisible(True)
    window._content_scroll.setVisible(True)
    change = FileChange(
        path="src/git_graph_visualizer/main_window.py",
        index_status=" ",
        worktree_status="M",
    )
    window._populate_status((change,))
    return window, change


def test_narrow_status_row_collapses_actions_into_overflow_menu(
    qapp: QApplication,
) -> None:
    # Arrange - long-path change rendered, then window shrunk to minimum.
    del qapp
    window, _change = _window_with_status_change()
    window.resize(960, 700)
    window.show()
    QApplication.processEvents()
    window.resize(360, 700)
    QApplication.processEvents()

    # Assert - a single accessible overflow button replaces the three
    # row actions and the row fits the list viewport (regression: the
    # wide row overflowed and the buttons were clipped at 360px).
    row = window._status_list.itemWidget(window._status_list.item(0))
    assert row is not None
    texts = {button.text() for button in row.findChildren(QPushButton)}
    assert texts == {"[ ⋯ ]"}
    overflow = row.findChild(QPushButton)
    assert overflow.accessibleName() == "Mais ações para este arquivo"
    assert row.width() <= window._status_list.viewport().width() + 2
    window.close()


def test_wide_status_row_keeps_inline_actions(qapp: QApplication) -> None:
    # Arrange - window above the compact breakpoint.
    del qapp
    window, _change = _window_with_status_change()
    window.resize(960, 700)
    window.show()
    QApplication.processEvents()

    # Assert - the three inline actions remain available.
    row = window._status_list.itemWidget(window._status_list.item(0))
    assert row is not None
    texts = {button.text() for button in row.findChildren(QPushButton)}
    assert texts == {"[ Abrir ]", "[ Pasta ]", "[ Preparar ]"}
    window.close()
