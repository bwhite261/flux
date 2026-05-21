"""Tests for the deterministic intelligence layer."""
from __future__ import annotations

from datetime import datetime, timezone

from flux.config import FluxConfig
from flux.intelligence import (
    generate_tasks, classify_priority, compute_confidence, explain_hotspot_task,
)
from flux.intelligence.task_generator import generate_tasks
from flux.models import RepoSnapshot, FileMetrics, TrendDelta


def _snap(files: dict[str, FileMetrics]) -> RepoSnapshot:
    return RepoSnapshot(
        repo="x/y",
        start_date=datetime.now(timezone.utc),
        end_date=datetime.now(timezone.utc),
        total_commits=0,
        total_prs=0,
        total_issues=0,
        files=files,
        contributors={},
        health_score=50.0,
    )


def _file(path: str, *, risk: float, contribs: int = 1, churn: int = 100, commits: int = 5):
    return FileMetrics(
        path=path,
        commit_count=commits,
        churn=churn,
        contributors=frozenset({f"u{i}" for i in range(contribs)}),
        last_modified=datetime.now(timezone.utc),
        risk_score=risk,
    )


def test_task_generated_when_all_conditions_met():
    """new_hotspot + high risk + low contributor count → task."""
    snap = _snap({"a.py": _file("a.py", risk=0.8, contribs=1)})
    trend = TrendDelta(
        health_delta=-10, trend_direction="declining",
        new_hotspots=["a.py"], resolved_hotspots=[], bus_factor_delta=0,
    )
    tasks = generate_tasks(current=snap, trend=trend)
    assert len(tasks) == 1
    assert tasks[0].files == ["a.py"]
    assert tasks[0].priority == "high"


def test_no_task_when_risk_below_threshold():
    """Hotspot generator: risk just under threshold shouldn't generate a task."""
    from flux.intelligence.task_generators import hotspot
    from flux.config import FluxConfig

    snap = _snap({"a.py": _file("a.py", risk=0.49, contribs=1)})
    trend = TrendDelta(
        health_delta=0, trend_direction="stable",
        new_hotspots=["a.py"], resolved_hotspots=[], bus_factor_delta=0,
    )
    assert hotspot.generate(current=snap, trend=trend, config=FluxConfig()) == []


def test_no_task_when_too_many_contributors():
    from flux.intelligence.task_generators import hotspot
    from flux.config import FluxConfig

    snap = _snap({"a.py": _file("a.py", risk=0.9, contribs=3)})
    trend = TrendDelta(
        health_delta=0, trend_direction="stable",
        new_hotspots=["a.py"], resolved_hotspots=[], bus_factor_delta=0,
    )
    assert hotspot.generate(current=snap, trend=trend, config=FluxConfig()) == []


def test_no_hotspot_task_when_not_new_hotspot():
    """Hotspot generator: high-risk file NOT in new_hotspots → no hotspot task.

    (The bus-factor generator may still pick it up — that's tested separately.)
    """
    from flux.intelligence.task_generators import hotspot
    from flux.config import FluxConfig

    snap = _snap({"a.py": _file("a.py", risk=0.9, contribs=1)})
    trend = TrendDelta(
        health_delta=0, trend_direction="stable",
        new_hotspots=[], resolved_hotspots=[], bus_factor_delta=0,
    )
    assert hotspot.generate(current=snap, trend=trend, config=FluxConfig()) == []


def test_classify_priority():
    """Recalibrated for MVP3.1:
    - CRITICAL: high risk + bus factor + abnormal churn (trifecta)
    - HIGH: high risk + low ownership
    - MEDIUM: moderate risk
    - LOW: light/none
    """
    # CRITICAL — full trifecta
    assert classify_priority(
        risk_score=0.9, contributor_count=1, abnormal_churn=True,
    ) == "critical"

    # HIGH — high risk + low ownership but normal churn
    assert classify_priority(risk_score=0.9, contributor_count=1) == "high"
    assert classify_priority(risk_score=0.8, contributor_count=2) == "high"

    # HIGH (alt path) — moderate risk + bus factor + abnormal churn
    assert classify_priority(
        risk_score=0.6, contributor_count=1, abnormal_churn=True,
    ) == "high"

    # MEDIUM — moderate risk alone
    assert classify_priority(risk_score=0.65, contributor_count=2) == "medium"
    assert classify_priority(risk_score=0.55, contributor_count=2) == "medium"

    # LOW — light or no risk
    assert classify_priority(risk_score=0.2, contributor_count=1) == "low"
    assert classify_priority(risk_score=0.05, contributor_count=5) == "low"


def test_compute_confidence_in_range():
    c = compute_confidence(risk_score=0.8, contributor_count=1, commit_count=10)
    assert 0.0 <= c <= 1.0


def test_explain_hotspot_task_mentions_path_and_signals():
    snap = _snap({"a.py": _file("a.py", risk=0.9, contribs=1, churn=200, commits=8)})
    trend = TrendDelta(
        health_delta=-10, trend_direction="declining",
        new_hotspots=["a.py"], resolved_hotspots=[], bus_factor_delta=0,
    )
    text = explain_hotspot_task("a.py", snap.files["a.py"], trend)
    assert "a.py" in text
    assert "0.90" in text
    assert "declining" in text


def test_tasks_sorted_by_priority_then_confidence():
    files = {
        "low.py": _file("low.py", risk=0.55, contribs=1, churn=20),
        "high.py": _file("high.py", risk=0.95, contribs=1, churn=400),
    }
    snap = _snap(files)
    trend = TrendDelta(
        health_delta=-10, trend_direction="declining",
        new_hotspots=["low.py", "high.py"], resolved_hotspots=[], bus_factor_delta=0,
    )
    tasks = generate_tasks(current=snap, trend=trend)
    assert tasks[0].files == ["high.py"]
    assert tasks[-1].files == ["low.py"]
