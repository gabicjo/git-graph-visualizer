"""Behavior tests for tag metadata display on commits."""

from __future__ import annotations

import subprocess
from pathlib import Path
from types import SimpleNamespace

import pytest
from PySide6.QtWidgets import QApplication

from git_graph_visualizer.config import AppConfig
from git_graph_visualizer.git_service import GitService
from git_graph_visualizer.graph import layout_graph
from git_graph_visualizer.main_window import MainWindow
from git_graph_visualizer.models import CommitInfo


@pytest.fixture(scope="session")
def qapp() -> QApplication:
    """Provide Qt's required application object in headless test runs."""
    return QApplication.instance() or QApplication([])


def test_list_commits_separates_tags_from_branches_and_refs(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - Git decorates one commit with a branch, HEAD and a tag.
    log_format = "%H%x1f%P%x1f%ct%x1f%s%x1f%D%x1f%an%x1f%ae%x1e"
    decoration = "HEAD -> main, tag: v1.0, tag: release"

    def fake_run(
        command: list[str], *, cwd: Path, capture_output: bool, check: bool
    ) -> subprocess.CompletedProcess[bytes]:
        del cwd, capture_output, check
        if command[1] == "branch":
            return subprocess.CompletedProcess(
                command, 0, b"main\n", b""
            )
        assert command[1] == "log"
        assert f"--format={log_format}" in command
        line = (
            f"abc123{chr(0x1f)}{chr(0x1f)}1700000000{chr(0x1f)}"
            f"subject{chr(0x1f)}{decoration}{chr(0x1f)}Ana{chr(0x1f)}a@x"
            f"{chr(0x1e)}"
        )
        return subprocess.CompletedProcess(
            command, 0, line.encode(), b""
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    service = GitService()

    # Act - read the commit metadata.
    commits = service.list_commits(tmp_path)

    # Assert - tags are exposed both separately and in refs.
    assert commits[0].branches == ("main",)
    assert commits[0].tags == ("v1.0", "release")
    assert "v1.0" in commits[0].refs


def test_graph_lanes_are_unchanged_when_commit_has_tags() -> None:
    # Arrange - two series of commits, one with a tag at the tip.
    def commit(hash_value: str, subject: str, tags: tuple[str, ...] = ()) -> CommitInfo:
        return CommitInfo(
            hash=hash_value,
            subject=subject,
            parents=("a" if hash_value == "b" else ()),
            timestamp=1_700_000_000,
            branches=("main",),
            tags=tags,
        )

    plain = (commit("b", "two"), commit("a", "one"))
    tagged = (
        commit("b", "two", ("v1.0",)),
        commit("a", "one"),
    )

    # Act - lay out both histories.
    plain_rows = layout_graph(plain, "main")
    tagged_rows = layout_graph(tagged, "main")

    # Assert - tag stays as metadata and lane geometry is identical.
    assert tagged_rows[0].tags == ("v1.0",)
    for plain_row, tagged_row in zip(plain_rows, tagged_rows, strict=True):
        assert tagged_row.lane == plain_row.lane
        assert tagged_row.incoming_lanes == plain_row.incoming_lanes
        assert tagged_row.outgoing_lanes == plain_row.outgoing_lanes
        assert tagged_row.active_before == plain_row.active_before
        assert tagged_row.active_after == plain_row.active_after


def test_commit_tooltip_and_detail_show_tags(
    qapp: QApplication, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - render a commit that carries a tag.
    del qapp
    commit = CommitInfo(
        hash="a" * 40,
        subject="Release",
        parents=(),
        timestamp=1_700_000_000,
        tags=("v1.0",),
    )
    window = MainWindow(service=SimpleNamespace(), config=AppConfig())
    window._snapshot = SimpleNamespace(
        info=SimpleNamespace(root=tmp_path, principal_branch=None)
    )
    window._render_commits((commit,))
    monkeypatch.setattr(window, "_start_background_task", lambda *_args: None)

    # Act - open the commit detail.
    window._populate_commit_detail(commit, window._graph_rows[0])

    # Assert - tags show in the tooltip and as a detail label.
    tooltip = window._commits_table.item(0, 2).toolTip()
    assert "Tags: v1.0" in tooltip
    assert not window._detail_tags_label.isHidden()
    assert window._detail_tags_label.text() == "tag: v1.0"
    window.close()
