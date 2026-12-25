"""Behavior tests for remote branch listing, checkout, and fetch."""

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


def _mock_git(
    monkeypatch: pytest.MonkeyPatch,
    responses: dict[tuple[str, ...], subprocess.CompletedProcess[bytes]],
) -> list[tuple[str, ...]]:
    calls: list[tuple[str, ...]] = []

    def fake_run(
        command: list[str], *, cwd: Path, capture_output: bool, check: bool
    ) -> subprocess.CompletedProcess[bytes]:
        del cwd, capture_output, check
        call = tuple(command)
        calls.append(call)
        return responses[call]

    monkeypatch.setattr(subprocess, "run", fake_run)
    return calls


def test_list_remote_branches_excludes_head_refs_for_all_remotes(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - Git reports symbolic HEAD refs alongside branch refs.
    responses = {
        (
            "git",
            "branch",
            "--remotes",
            "--format=%(refname:short)",
        ): _completed(
            ["git", "branch"],
            stdout=b"origin/HEAD\norigin/main\nbackup/HEAD\nbackup/release\n",
        ),
    }
    _mock_git(monkeypatch, responses)
    service = GitService()

    # Act - list remote-tracking branches.
    branches = service.list_remote_branches(tmp_path)

    # Assert - every symbolic */HEAD entry is omitted, not only origin/HEAD.
    assert branches == ("origin/main", "backup/release")


def test_checkout_remote_branch_checks_out_existing_local_branch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - the matching local branch already exists.
    remote_refs = (
        "git",
        "branch",
        "--remotes",
        "--format=%(refname:short)",
    )
    check_name = ("git", "check-ref-format", "--branch", "topic")
    local_refs = ("git", "branch", "--format=%(refname:short)")
    checkout = ("git", "checkout", "topic")
    calls = _mock_git(
        monkeypatch,
        {
            remote_refs: _completed(["git", "branch"], stdout=b"origin/topic\n"),
            check_name: _completed(
                ["git", "check-ref-format"], stdout=b"topic\n"
            ),
            local_refs: _completed(["git", "branch"], stdout=b"topic\nmain\n"),
            checkout: _completed(["git", "checkout"]),
        },
    )
    service = GitService()

    # Act - choose the remote branch.
    local_branch = service.checkout_remote_branch(tmp_path, "origin/topic")

    # Assert - select the existing local branch without creating a duplicate.
    assert local_branch == "topic"
    assert calls == [remote_refs, check_name, local_refs, checkout]


def test_checkout_remote_branch_creates_tracking_branch_when_missing(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - only the remote-tracking branch exists.
    remote_refs = (
        "git",
        "branch",
        "--remotes",
        "--format=%(refname:short)",
    )
    local_refs = ("git", "branch", "--format=%(refname:short)")
    check_name = ("git", "check-ref-format", "--branch", "topic")
    checkout = ("git", "checkout", "--track", "-b", "topic", "origin/topic")
    calls = _mock_git(
        monkeypatch,
        {
            remote_refs: _completed(["git", "branch"], stdout=b"origin/topic\n"),
            check_name: _completed(["git", "check-ref-format"], stdout=b"topic\n"),
            local_refs: _completed(["git", "branch"], stdout=b"main\n"),
            checkout: _completed(["git", "checkout"]),
        },
    )
    service = GitService()

    # Act - choose the remote branch.
    local_branch = service.checkout_remote_branch(tmp_path, "origin/topic")

    # Assert - create the short local name and configure its upstream.
    assert local_branch == "topic"
    assert calls == [remote_refs, check_name, local_refs, checkout]


def test_checkout_remote_branch_rejects_ref_not_in_repository(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - the supplied ref is not among the repository's remote refs.
    _mock_git(
        monkeypatch,
        {
            (
                "git",
                "branch",
                "--remotes",
                "--format=%(refname:short)",
            ): _completed(["git", "branch"], stdout=b"origin/main\n"),
        },
    )
    service = GitService()

    # Act / Assert - reject the unknown ref before any checkout command.
    with pytest.raises(GitError, match="não está disponível"):
        service.checkout_remote_branch(tmp_path, "origin/unknown")


def test_fetch_all_remotes_runs_explicit_fetch(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    # Arrange - accept the explicit all-remotes fetch command.
    calls = _mock_git(
        monkeypatch,
        {
            ("git", "fetch", "--all"): _completed(["git", "fetch"]),
        },
    )
    service = GitService()

    # Act - perform the fetch.
    service.fetch_all_remotes(tmp_path)

    # Assert - use an argument list and fetch all configured remotes.
    assert calls == [("git", "fetch", "--all")]
