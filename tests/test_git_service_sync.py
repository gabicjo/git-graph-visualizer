"""Behavior tests for explicit Git synchronization operations."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

from git_graph_visualizer.git_service import GitError, GitService


def _completed(
    args: list[str],
    *,
    stdout: bytes = b"",
    stderr: bytes = b"",
    returncode: int = 0,
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.CompletedProcess(args, returncode, stdout, stderr)


def test_preview_pull_returns_upstream_and_received_subjects(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - provide deterministic responses for the preview's Git queries.
    responses: dict[tuple[str, ...], subprocess.CompletedProcess[bytes]] = {
        ("git", "symbolic-ref", "--short", "-q", "HEAD"): _completed(
            ["git", "symbolic-ref"], stdout=b"main\n"
        ),
        (
            "git",
            "rev-parse",
            "--abbrev-ref",
            "--symbolic-full-name",
            "@{u}",
        ): _completed(["git", "rev-parse"], stdout=b"origin/main\n"),
        ("git", "fetch", "origin"): _completed(["git", "fetch"]),
        ("git", "log", "--format=%s", "HEAD..origin/main"): _completed(
            ["git", "log"], stdout=b"first incoming\nsecond incoming\n"
        ),
    }
    calls: list[tuple[str, ...]] = []

    def fake_run(
        command: list[str], *, cwd: Path, capture_output: bool, check: bool
    ) -> subprocess.CompletedProcess[bytes]:
        del cwd, capture_output, check
        call = tuple(command)
        calls.append(call)
        return responses[call]

    monkeypatch.setattr(subprocess, "run", fake_run)
    service = GitService()

    # Act - create the confirmation preview without contacting a real remote.
    preview = service.preview_pull(tmp_path)

    # Assert - the preview identifies the target and lists received subjects.
    assert preview == (
        "main",
        "origin/main",
        2,
        ("first incoming", "second incoming"),
    )
    assert ("git", "fetch", "origin") in calls


def test_preview_pull_rejects_branch_without_upstream(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - resolve a local branch but make its upstream lookup fail.
    calls: list[tuple[str, ...]] = []

    def fake_run(
        command: list[str], *, cwd: Path, capture_output: bool, check: bool
    ) -> subprocess.CompletedProcess[bytes]:
        del cwd, capture_output, check
        calls.append(tuple(command))
        if command[1:4] == ["symbolic-ref", "--short", "-q"]:
            return _completed(command, stdout=b"feature/no-tracking\n")
        return _completed(command, stderr=b"no upstream", returncode=1)

    monkeypatch.setattr(subprocess, "run", fake_run)
    service = GitService()

    # Act / Assert - no upstream is a clear failure and no fetch is attempted.
    with pytest.raises(GitError, match="não possui upstream configurado"):
        service.preview_pull(tmp_path)
    assert not any(call[1] == "fetch" for call in calls)


def test_pull_ff_only_returns_new_head(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    # Arrange - allow a fast-forward pull and return the resulting commit id.
    calls: list[tuple[str, ...]] = []

    def fake_run(
        command: list[str], *, cwd: Path, capture_output: bool, check: bool
    ) -> subprocess.CompletedProcess[bytes]:
        del cwd, capture_output, check
        calls.append(tuple(command))
        if command[1:] == ["pull", "--ff-only"]:
            return _completed(command, stdout=b"Updating abc..def\n")
        if command[1:] == ["rev-parse", "HEAD"]:
            return _completed(command, stdout=b"def0123456789\n")
        raise AssertionError(f"Unexpected Git command: {command!r}")

    monkeypatch.setattr(subprocess, "run", fake_run)
    service = GitService()

    # Act - perform the approved fast-forward-only pull.
    new_head = service.pull_ff_only(tmp_path)

    # Assert - it reports the new HEAD and uses no merge/rebase fallback.
    assert new_head == "def0123456789"
    assert calls == [("git", "pull", "--ff-only"), ("git", "rev-parse", "HEAD")]


def test_pull_ff_only_propagates_non_fast_forward_failure_without_fallback(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - Git refuses a divergent pull under --ff-only.
    calls: list[tuple[str, ...]] = []

    def fake_run(
        command: list[str], *, cwd: Path, capture_output: bool, check: bool
    ) -> subprocess.CompletedProcess[bytes]:
        del cwd, capture_output, check
        calls.append(tuple(command))
        return _completed(
            command,
            stderr=b"fatal: Not possible to fast-forward, aborting.",
            returncode=128,
        )

    monkeypatch.setattr(subprocess, "run", fake_run)
    service = GitService()

    # Act / Assert - the fast-forward error stays readable and is not retried.
    with pytest.raises(GitError, match="Not possible to fast-forward"):
        service.pull_ff_only(tmp_path)
    assert calls == [("git", "pull", "--ff-only")]


def test_pull_ff_only_fails_if_new_head_cannot_be_read(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - pull succeeds but the post-operation HEAD query fails.
    def fake_run(
        command: list[str], *, cwd: Path, capture_output: bool, check: bool
    ) -> subprocess.CompletedProcess[bytes]:
        del cwd, capture_output, check
        if command[1:] == ["pull", "--ff-only"]:
            return _completed(command)
        return _completed(command, stderr=b"missing HEAD", returncode=1)

    monkeypatch.setattr(subprocess, "run", fake_run)
    service = GitService()

    # Act / Assert - do not report success without a refreshed HEAD.
    with pytest.raises(GitError, match="HEAD não foi lido"):
        service.pull_ff_only(tmp_path)
