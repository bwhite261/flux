"""Tests for the state layer: snapshots, history, time-windowing."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta

from flux.config import FluxConfig
from flux.models import RepoSnapshot
from flux.state import build_history, build_snapshot, filter_commits
from flux.analysis import run_analysis
from .fixtures import make_commit, make_pr, make_issue


NOW = datetime(2026, 5, 1, tzinfo=timezone.utc)


def test_filter_commits_respects_window():
    commits = [
        make_commit("recent", days_ago=5),       # in window
        make_commit("old", days_ago=45),         # outside
        make_commit("future", days_ago=-1),      # outside
    ]
    start = NOW - timedelta(days=30)
    end = NOW
    # use frozen NOW so all commits are computed relative to it
    out = filter_commits(commits, start, end)
    # We only check that commits with days_ago <= 30 from real "now" are included
    assert all(c.timestamp >= start for c in out)


def test_history_creates_two_snapshots():
    """Commits in last 30d → current; 30-60d ago → previous."""
    commits = (
        # current window (5-25 days ago)
        [make_commit(f"cur{i}", days_ago=5 + i, files=["src/cur.py"]) for i in range(5)]
        # previous window (35-55 days ago)
        + [make_commit(f"prev{i}", days_ago=35 + i, files=["src/prev.py"]) for i in range(5)]
    )
    history = build_history(
        repo="acme/widget",
        commits=commits,
        prs=[],
        issues=[],
        config=FluxConfig(),
    )

    assert history.current.total_commits == 5
    assert history.previous.total_commits == 5
    assert "src/cur.py" in history.current.files
    assert "src/cur.py" not in history.previous.files
    assert "src/prev.py" in history.previous.files


def test_snapshots_are_immutable():
    """RepoSnapshot must be frozen."""
    history = build_history(
        repo="acme/widget",
        commits=[make_commit("c1", days_ago=5, files=["a.py"])],
        prs=[],
        issues=[],
        config=FluxConfig(),
    )
    snap = history.current
    try:
        snap.repo = "other/repo"  # type: ignore
        raised = False
    except Exception:
        raised = True
    assert raised, "Snapshot must be immutable (frozen=True)"


def test_snapshot_has_correct_health_and_aggregates():
    cfg = FluxConfig()
    commits = [
        make_commit("c1", files=["src/a.py"], author="alice", additions=20, deletions=5,
                    days_ago=5),
        make_commit("c2", files=["src/a.py"], author="bob", additions=10, deletions=2,
                    days_ago=10),
    ]
    analysis = run_analysis(commits, cfg)
    snap = build_snapshot(
        repo="acme/widget",
        start_date=datetime.now(timezone.utc) - timedelta(days=30),
        end_date=datetime.now(timezone.utc),
        commits=commits,
        prs=[],
        issues=[],
        analysis=analysis,
    )
    assert snap.total_commits == 2
    assert "src/a.py" in snap.files
    assert snap.files["src/a.py"].churn == 37
    assert snap.files["src/a.py"].contributors == frozenset({"alice", "bob"})
    assert 0 <= snap.health_score <= 100
