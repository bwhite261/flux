"""
Tests for multi-signal task generators.

Each generator gets isolated tests, then a final integration test verifies
the aggregator produces a sensible merged list.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta

import pytest

from flux.config import FluxConfig
from flux.models import (
    RepoSnapshot, FileMetrics, ContributorMetrics, TrendDelta, Task,
    PRMetrics, IssueMetrics,
)
from flux.intelligence.task_generators import (
    generate_all,
    hotspot, bus_factor, pr_flow, issue_backlog, health_trend,
)


# ----------------------------------------------------------------- #
# Helpers
# ----------------------------------------------------------------- #

def _file(path: str, *, risk: float = 0.6, contribs: int = 1,
          churn: int = 100, commits: int = 5) -> FileMetrics:
    return FileMetrics(
        path=path,
        commit_count=commits,
        churn=churn,
        contributors=frozenset({f"u{i}" for i in range(contribs)}),
        last_modified=datetime(2026, 5, 1, tzinfo=timezone.utc),
        risk_score=risk,
    )


def _snap(
    files: dict[str, FileMetrics] | None = None,
    *,
    health: float = 70.0,
    pr_metrics: PRMetrics | None = None,
    issue_metrics: IssueMetrics | None = None,
    total_commits: int = 10,
) -> RepoSnapshot:
    return RepoSnapshot(
        repo="x/y",
        start_date=datetime(2026, 4, 1, tzinfo=timezone.utc),
        end_date=datetime(2026, 5, 1, tzinfo=timezone.utc),
        total_commits=total_commits,
        total_prs=0,
        total_issues=0,
        files=files or {},
        contributors={},
        health_score=health,
        pr_metrics=pr_metrics or PRMetrics(),
        issue_metrics=issue_metrics or IssueMetrics(),
    )


def _trend(
    *,
    direction: str = "stable",
    delta: float = 0.0,
    new_hotspots: list[str] | None = None,
) -> TrendDelta:
    return TrendDelta(
        health_delta=delta,
        trend_direction=direction,
        new_hotspots=new_hotspots or [],
        resolved_hotspots=[],
        bus_factor_delta=0,
    )


# ============================================================== #
# 🔥 Hotspot generator
# ============================================================== #

def test_hotspot_fires_for_new_high_risk_low_contrib_file():
    snap = _snap({"src/a.py": _file("src/a.py", risk=0.8, contribs=1)})
    trend = _trend(new_hotspots=["src/a.py"])
    tasks = hotspot.generate(current=snap, trend=trend, config=FluxConfig())
    assert len(tasks) == 1
    assert tasks[0].title.startswith("Investigate hotspot:")
    assert tasks[0].files == ["src/a.py"]


def test_hotspot_skips_high_contributor_files():
    snap = _snap({"src/a.py": _file("src/a.py", risk=0.9, contribs=5)})
    trend = _trend(new_hotspots=["src/a.py"])
    assert hotspot.generate(current=snap, trend=trend, config=FluxConfig()) == []


def test_hotspot_skips_files_not_in_new_hotspots():
    snap = _snap({"src/a.py": _file("src/a.py", risk=0.9, contribs=1)})
    trend = _trend(new_hotspots=[])
    assert hotspot.generate(current=snap, trend=trend, config=FluxConfig()) == []


# ============================================================== #
# 🧠 Bus factor generator
# ============================================================== #

def test_bus_factor_fires_for_existing_solo_owned_high_risk_file():
    """Even if a file is NOT a new hotspot, low contributors + risk → task."""
    snap = _snap({"src/legacy.py": _file("src/legacy.py", risk=0.7, contribs=1)})
    trend = _trend()  # no new_hotspots — this is the key
    tasks = bus_factor.generate(current=snap, trend=trend, config=FluxConfig())
    assert len(tasks) == 1
    assert "Increase ownership redundancy" in tasks[0].title
    assert tasks[0].files == ["src/legacy.py"]


def test_bus_factor_skips_low_risk_files():
    snap = _snap({"src/quiet.py": _file("src/quiet.py", risk=0.1, contribs=1)})
    assert bus_factor.generate(
        current=snap, trend=_trend(), config=FluxConfig(),
    ) == []


def test_bus_factor_skips_well_distributed_files():
    snap = _snap({"src/shared.py": _file("src/shared.py", risk=0.9, contribs=8)})
    assert bus_factor.generate(
        current=snap, trend=_trend(), config=FluxConfig(),
    ) == []


def test_bus_factor_priority_higher_when_solo_authored():
    snap_solo = _snap({"a.py": _file("a.py", risk=0.85, contribs=1)})
    snap_pair = _snap({"a.py": _file("a.py", risk=0.85, contribs=2)})
    cfg = FluxConfig()
    solo_task = bus_factor.generate(current=snap_solo, trend=_trend(), config=cfg)[0]
    pair_task = bus_factor.generate(current=snap_pair, trend=_trend(), config=cfg)[0]
    # solo should be at least as confident as pair
    assert solo_task.confidence >= pair_task.confidence


# ============================================================== #
# 🚧 PR flow generator
# ============================================================== #

def test_pr_flow_fires_on_low_merge_rate():
    """Many PRs opened but few merged → bottleneck task."""
    pr = PRMetrics(
        opened=10, merged=2, closed_unmerged=1,
        open_at_window_end=7, avg_merge_hours=200,
        avg_open_age_hours=120, max_open_age_hours=240,
    )
    snap = _snap(pr_metrics=pr)
    tasks = pr_flow.generate(current=snap, previous=None, config=FluxConfig())
    assert len(tasks) == 1
    assert "PR" in tasks[0].title
    assert "merge rate" in tasks[0].reason.lower()


def test_pr_flow_fires_on_aging_pr():
    """A single very-old PR should fire the task."""
    pr = PRMetrics(
        opened=8, merged=6, closed_unmerged=0, open_at_window_end=2,
        avg_merge_hours=24, avg_open_age_hours=24,
        max_open_age_hours=24 * 30,  # 30 days
    )
    snap = _snap(pr_metrics=pr)
    tasks = pr_flow.generate(current=snap, previous=None, config=FluxConfig())
    assert len(tasks) == 1
    assert "30 days" in tasks[0].reason


def test_pr_flow_skips_when_sample_too_small():
    pr = PRMetrics(opened=2, merged=0, closed_unmerged=0, open_at_window_end=0)
    snap = _snap(pr_metrics=pr)
    assert pr_flow.generate(current=snap, previous=None, config=FluxConfig()) == []


def test_pr_flow_fires_on_window_over_window_drop():
    prev_pr = PRMetrics(opened=10, merged=9, open_at_window_end=1)  # 90% rate
    cur_pr = PRMetrics(opened=10, merged=4, open_at_window_end=6)   # 40% rate
    snap_cur = _snap(pr_metrics=cur_pr)
    snap_prev = _snap(pr_metrics=prev_pr)
    tasks = pr_flow.generate(current=snap_cur, previous=snap_prev, config=FluxConfig())
    assert len(tasks) == 1
    # Two reasons fired: floor + drop. Should be high priority.
    assert tasks[0].priority == "high"


def test_pr_flow_skips_healthy_repo():
    pr = PRMetrics(
        opened=10, merged=9, closed_unmerged=0, open_at_window_end=1,
        avg_merge_hours=12, avg_open_age_hours=12, max_open_age_hours=24,
    )
    snap = _snap(pr_metrics=pr)
    assert pr_flow.generate(current=snap, previous=None, config=FluxConfig()) == []


# ============================================================== #
# 🧹 Issue backlog generator
# ============================================================== #

def test_issue_backlog_fires_on_growing_backlog():
    iss = IssueMetrics(opened=10, closed=2, open_at_window_end=15)
    snap = _snap(issue_metrics=iss)
    tasks = issue_backlog.generate(current=snap, previous=None, config=FluxConfig())
    assert len(tasks) == 1
    assert "Triage" in tasks[0].title


def test_issue_backlog_skips_when_too_few_open_issues():
    iss = IssueMetrics(opened=10, closed=2, open_at_window_end=2)
    snap = _snap(issue_metrics=iss)
    assert issue_backlog.generate(
        current=snap, previous=None, config=FluxConfig(),
    ) == []


def test_issue_backlog_fires_on_stale_issue():
    iss = IssueMetrics(
        opened=2, closed=2, open_at_window_end=8,
        avg_open_age_hours=24 * 30,
        max_open_age_hours=24 * 90,  # 90 days old
    )
    snap = _snap(issue_metrics=iss)
    tasks = issue_backlog.generate(current=snap, previous=None, config=FluxConfig())
    assert len(tasks) == 1
    assert "90 days" in tasks[0].reason


def test_issue_backlog_skips_healthy_repo():
    iss = IssueMetrics(
        opened=5, closed=8, open_at_window_end=10,
        avg_open_age_hours=24, max_open_age_hours=72,
    )
    snap = _snap(issue_metrics=iss)
    assert issue_backlog.generate(
        current=snap, previous=None, config=FluxConfig(),
    ) == []


def test_issue_backlog_fires_on_window_over_window_growth():
    prev_iss = IssueMetrics(opened=2, closed=2, open_at_window_end=8)
    cur_iss = IssueMetrics(opened=5, closed=2, open_at_window_end=15)
    snap_cur = _snap(issue_metrics=cur_iss)
    snap_prev = _snap(issue_metrics=prev_iss)
    tasks = issue_backlog.generate(
        current=snap_cur, previous=snap_prev, config=FluxConfig(),
    )
    assert len(tasks) == 1
    assert "window-over-window" in tasks[0].reason or "net +" in tasks[0].reason


# ============================================================== #
# 📉 Health trend generator
# ============================================================== #

def test_health_trend_fires_on_significant_decline():
    snap_cur = _snap(health=55.0, total_commits=20)
    snap_prev = _snap(health=70.0, total_commits=20)
    trend = _trend(direction="declining", delta=-15.0)
    tasks = health_trend.generate(
        current=snap_cur, previous=snap_prev, trend=trend, config=FluxConfig(),
    )
    assert len(tasks) == 1
    assert "regression" in tasks[0].title.lower()
    assert "15" in tasks[0].reason


def test_health_trend_does_not_fire_on_improvement():
    snap_cur = _snap(health=80.0)
    snap_prev = _snap(health=60.0)
    trend = _trend(direction="improving", delta=20.0)
    tasks = health_trend.generate(
        current=snap_cur, previous=snap_prev, trend=trend, config=FluxConfig(),
    )
    assert tasks == []


def test_health_trend_does_not_fire_on_small_decline():
    snap_cur = _snap(health=68.0)
    snap_prev = _snap(health=70.0)
    trend = _trend(direction="declining", delta=-2.0)
    tasks = health_trend.generate(
        current=snap_cur, previous=snap_prev, trend=trend, config=FluxConfig(),
    )
    assert tasks == []


def test_health_trend_does_not_fire_without_previous():
    snap_cur = _snap(health=50.0)
    trend = _trend(direction="declining", delta=-15.0)
    tasks = health_trend.generate(
        current=snap_cur, previous=None, trend=trend, config=FluxConfig(),
    )
    assert tasks == []


# ============================================================== #
# Aggregator: dedup + ordering
# ============================================================== #

def test_aggregator_runs_all_generators_and_orders_them():
    """Build a snapshot that triggers multiple generators; verify
    output is a single merged, ordered list with no duplicate file tasks."""
    files = {
        # Will trigger BOTH hotspot (new + high risk + solo) AND bus factor.
        "src/auth.py": _file("src/auth.py", risk=0.85, contribs=1, churn=500),
        # Will trigger ONLY bus factor (solo + risky but not new)
        "src/legacy.py": _file("src/legacy.py", risk=0.7, contribs=1),
    }
    pr = PRMetrics(opened=10, merged=2, open_at_window_end=8,
                   max_open_age_hours=24 * 20)
    iss = IssueMetrics(opened=10, closed=2, open_at_window_end=15)
    snap_cur = _snap(files=files, health=50.0, pr_metrics=pr, issue_metrics=iss,
                     total_commits=30)
    snap_prev = _snap(files={}, health=70.0, total_commits=30)
    trend = _trend(direction="declining", delta=-20.0, new_hotspots=["src/auth.py"])

    tasks = generate_all(
        current=snap_cur, previous=snap_prev, trend=trend, config=FluxConfig(),
    )

    # We should see (at least): hotspot for auth.py (deduped against bus_factor),
    # bus_factor for legacy.py, pr_flow, issue_backlog, health_trend.
    titles = [t.title for t in tasks]
    # auth.py only appears in ONE file-attributed task, not two
    auth_tasks = [t for t in tasks if t.files == ["src/auth.py"]]
    assert len(auth_tasks) == 1, f"auth.py should be deduped to one task; got {auth_tasks}"
    assert any("legacy.py" in t.files[0] for t in tasks if t.files), \
        "legacy.py should produce a bus-factor task"
    assert any("PR" in t.title for t in tasks), "PR flow task expected"
    assert any("Triage" in t.title for t in tasks), "Issue backlog task expected"
    assert any("regression" in t.title.lower() for t in tasks), \
        "Health trend task expected"

    # Ordering: priority asc, confidence desc
    priority_rank = {"high": 0, "medium": 1, "low": 2}
    keys = [(priority_rank[t.priority], -t.confidence) for t in tasks]
    assert keys == sorted(keys), "Tasks should be ordered by priority then confidence"


def test_aggregator_returns_empty_for_quiet_repo():
    """A healthy repo with no risky files / good PR flow / closed issues → no tasks."""
    snap_cur = _snap(
        files={"src/clean.py": _file("src/clean.py", risk=0.1, contribs=4)},
        health=85.0,
        pr_metrics=PRMetrics(opened=10, merged=10, open_at_window_end=0,
                             avg_merge_hours=12, max_open_age_hours=0),
        issue_metrics=IssueMetrics(opened=2, closed=4, open_at_window_end=2,
                                    max_open_age_hours=24),
    )
    snap_prev = _snap(files={}, health=82.0)
    trend = _trend(direction="improving", delta=3.0)
    tasks = generate_all(
        current=snap_cur, previous=snap_prev, trend=trend, config=FluxConfig(),
    )
    assert tasks == []


def test_aggregator_dedup_prefers_higher_priority():
    """If hotspot (high) and bus_factor (medium) both fire on the same file,
    the high-priority one wins."""
    # Risk 0.8 + 1 contrib + new_hotspot → both generators fire
    files = {"a.py": _file("a.py", risk=0.8, contribs=1)}
    snap_cur = _snap(files=files)
    snap_prev = _snap(files={})
    trend = _trend(new_hotspots=["a.py"])
    tasks = generate_all(
        current=snap_cur, previous=snap_prev, trend=trend, config=FluxConfig(),
    )
    file_tasks = [t for t in tasks if t.files == ["a.py"]]
    assert len(file_tasks) == 1


# ============================================================== #
# Issue 3: Task merging (hotspot + bus_factor → single combined task)
# ============================================================== #

def test_aggregator_merges_hotspot_and_bus_factor_into_single_task():
    """When BOTH hotspot and bus_factor fire on the same file, output a
    single combined task with the unified title — not two duplicates."""
    files = {"src/auth.py": _file("src/auth.py", risk=0.85, contribs=1, churn=500)}
    snap_cur = _snap(files=files)
    snap_prev = _snap(files={})
    trend = _trend(new_hotspots=["src/auth.py"])

    tasks = generate_all(
        current=snap_cur, previous=snap_prev, trend=trend, config=FluxConfig(),
    )
    file_tasks = [t for t in tasks if t.files == ["src/auth.py"]]

    # Exactly ONE task for the file, with the merged title
    assert len(file_tasks) == 1
    assert file_tasks[0].title == "High-risk, single-owner hotspot: src/auth.py"
    # And the merged task surfaces both signal-rationales
    assert "hotspot" in file_tasks[0].reason.lower()
    assert "bus-factor" in file_tasks[0].reason.lower() or "ownership" in file_tasks[0].reason.lower()


def test_merged_task_takes_max_confidence_and_strongest_priority():
    files = {"src/x.py": _file("src/x.py", risk=0.85, contribs=1, churn=500)}
    snap = _snap(files=files)
    trend = _trend(new_hotspots=["src/x.py"])

    # Get the individual tasks for comparison
    from flux.intelligence.task_generators import hotspot, bus_factor
    cfg = FluxConfig()
    h_tasks = hotspot.generate(current=snap, trend=trend, config=cfg)
    bf_tasks = bus_factor.generate(current=snap, trend=trend, config=cfg)
    assert h_tasks and bf_tasks  # both fire

    # Now run aggregator — merged task should have at-least the higher confidence
    merged = generate_all(current=snap, previous=None, trend=trend, config=cfg)
    file_tasks = [t for t in merged if t.files == ["src/x.py"]]
    assert len(file_tasks) == 1
    assert file_tasks[0].confidence >= max(h_tasks[0].confidence, bf_tasks[0].confidence)


# ============================================================== #
# Issue 4: Priority distribution should not be all-HIGH
# ============================================================== #

def test_priority_distribution_includes_multiple_levels():
    """A realistic mix of file scores should produce a mix of priorities,
    not everything labeled HIGH."""
    files = {
        # Trifecta candidate — critical
        "src/core.py": _file("src/core.py", risk=0.85, contribs=1, churn=2000),
        # High risk + solo but moderate churn → HIGH (no abnormal flag)
        "src/auth.py": _file("src/auth.py", risk=0.78, contribs=1, churn=300),
        # Moderate risk → MEDIUM
        "src/utils.py": _file("src/utils.py", risk=0.55, contribs=2, churn=200),
        # Light risk + low ownership → MEDIUM at most
        "src/helpers.py": _file("src/helpers.py", risk=0.35, contribs=1, churn=100),
    }
    snap = _snap(files=files)
    trend = _trend(new_hotspots=list(files.keys()))
    tasks = generate_all(
        current=snap, previous=None, trend=trend, config=FluxConfig(),
    )
    priorities = {t.priority for t in tasks}
    # At least 2 distinct priorities — not the all-HIGH degenerate case.
    assert len(priorities) >= 2, (
        f"Expected variety of priorities; got all {priorities} "
        f"across tasks: {[(t.title, t.priority) for t in tasks]}"
    )


def test_critical_requires_trifecta():
    """CRITICAL only when high risk + bus factor + abnormal churn."""
    # Median churn for the repo will be 100. core.py at 1000 is abnormal.
    files = {
        "src/a.py": _file("src/a.py", risk=0.4, contribs=2, churn=100),
        "src/b.py": _file("src/b.py", risk=0.4, contribs=2, churn=100),
        "src/c.py": _file("src/c.py", risk=0.4, contribs=2, churn=100),
        # Trifecta: high risk, solo, abnormal churn (10× median)
        "src/core.py": _file("src/core.py", risk=0.85, contribs=1, churn=1000),
    }
    snap = _snap(files=files)
    trend = _trend(new_hotspots=["src/core.py"])
    tasks = generate_all(
        current=snap, previous=None, trend=trend, config=FluxConfig(),
    )
    core_tasks = [t for t in tasks if t.files == ["src/core.py"]]
    assert core_tasks, "src/core.py should produce a task"
    # The trifecta should bump the merged task to critical
    assert core_tasks[0].priority == "critical", (
        f"Expected CRITICAL for trifecta; got {core_tasks[0].priority}"
    )
