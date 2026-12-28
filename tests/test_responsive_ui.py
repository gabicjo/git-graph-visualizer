"""Responsive header and action-menu behavior tests."""

from __future__ import annotations

from types import SimpleNamespace

import pytest
from PySide6.QtCore import QPoint, QRect
from PySide6.QtGui import QFontMetrics
from PySide6.QtWidgets import QApplication, QBoxLayout

from git_graph_visualizer.config import AppConfig
from git_graph_visualizer.main_window import MainWindow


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
