"""Synthetic data builders for MVP2 tests."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta

from flux.models import Commit, PullRequest, Issue


def make_commit(
    sha: str,
    *,
    author: str = "alice",
    files: list[str] | None = None,
    additions: int = 10,
    deletions: int = 2,
    days_ago: int = 5,
    message: str = "feat: change",
) -> Commit:
    file_list = files or []
    # Auto-populate per-file stats by splitting evenly across files.
    # This simulates an enriched commit (as the GitHub API would return)
    # and ensures test commits don't trigger the fallback division path.
    n = max(1, len(file_list))
    per_file_adds = additions // n
    per_file_dels = deletions // n
    file_stats = {f: (per_file_adds, per_file_dels) for f in file_list}
    return Commit(
        sha=sha,
        message=message,
        author=author,
        timestamp=datetime.now(tz=timezone.utc) - timedelta(days=days_ago),
        files_changed=file_list,
        additions=additions,
        deletions=deletions,
        file_stats=file_stats,
    )


def make_pr(number: int, *, days_ago: int = 5, merged: bool = True) -> PullRequest:
    now = datetime.now(tz=timezone.utc)
    return PullRequest(
        number=number,
        title=f"PR {number}",
        author="alice",
        state="closed" if merged else "open",
        created_at=now - timedelta(days=days_ago),
        merged_at=now - timedelta(days=days_ago - 1) if merged else None,
    )


def make_issue(number: int, *, days_ago: int = 5, closed: bool = True) -> Issue:
    now = datetime.now(tz=timezone.utc)
    return Issue(
        number=number,
        title=f"Issue {number}",
        author="bob",
        state="closed" if closed else "open",
        created_at=now - timedelta(days=days_ago),
        closed_at=now - timedelta(days=days_ago - 1) if closed else None,
    )
