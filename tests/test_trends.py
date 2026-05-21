"""Tests for the trend engine."""
from __future__ import annotations

from datetime import datetime, timezone, timedelta

from flux.config import FluxConfig
from flux.analysis import compute_trend
from flux.state import build_history
from .fixtures import make_commit


def _two_window_commits(*, current_files: list[str], previous_files: list[str]):
    commits = []
    for i, f in enumerate(current_files):
        commits.append(make_commit(f"cur{i}", days_ago=5 + (i % 20), files=[f],
                                   additions=50, deletions=10))
    for i, f in enumerate(previous_files):
        commits.append(make_commit(f"prev{i}", days_ago=35 + (i % 20), files=[f],
                                   additions=50, deletions=10))
    return commits


def test_trend_detects_new_hotspots():
    commits = _two_window_commits(
        current_files=["new_hot.py"] * 10,
        previous_files=["old_hot.py"] * 10,
    )
    h = build_history(repo="x/y", commits=commits, prs=[], issues=[], config=FluxConfig())
    trend = compute_trend(h.current, h.previous)
    assert "new_hot.py" in trend.new_hotspots
    assert "old_hot.py" in trend.resolved_hotspots


def test_trend_direction_thresholds():
    """Verify the 5-point thresholds from the spec."""
    # Force health_delta = +6 → "improving"
    from flux.models import RepoSnapshot
    from datetime import datetime, timezone

    base = dict(
        repo="x/y", start_date=datetime.now(timezone.utc),
        end_date=datetime.now(timezone.utc),
        total_commits=0, total_prs=0, total_issues=0,
        files={}, contributors={},
    )
    cur = RepoSnapshot(**base, health_score=80.0)
    prev = RepoSnapshot(**base, health_score=72.0)
    assert compute_trend(cur, prev).trend_direction == "improving"

    cur2 = RepoSnapshot(**base, health_score=60.0)
    prev2 = RepoSnapshot(**base, health_score=72.0)
    assert compute_trend(cur2, prev2).trend_direction == "declining"

    cur3 = RepoSnapshot(**base, health_score=70.0)
    prev3 = RepoSnapshot(**base, health_score=72.0)
    assert compute_trend(cur3, prev3).trend_direction == "stable"


def test_trend_health_delta_sign():
    from flux.models import RepoSnapshot
    base = dict(
        repo="x/y",
        start_date=datetime.now(timezone.utc), end_date=datetime.now(timezone.utc),
        total_commits=0, total_prs=0, total_issues=0,
        files={}, contributors={},
    )
    cur = RepoSnapshot(**base, health_score=85.0)
    prev = RepoSnapshot(**base, health_score=80.0)
    delta = compute_trend(cur, prev)
    assert delta.health_delta == 5.0
    # exactly 5 should NOT trigger "improving" (threshold is > 5)
    assert delta.trend_direction == "stable"
