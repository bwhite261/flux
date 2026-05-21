"""
Tests for the EnrichedTask attachment fix.

Contract:
  - `attach_explanations_to_tasks(tasks, explanations)` always returns a
    list of EnrichedTask with the same length and order as `tasks`.
  - When AI is disabled, every `EnrichedTask.acceptance_criterion == ""`.
  - When AI is enabled, criteria flow through inline — no title-based
    lookup needed by consumers.
  - JSON output contains the criterion as a per-task field, not a sidecar.
"""
from __future__ import annotations

import json

from flux.ai import (
    AIExplanations, EnrichedTask, attach_explanations_to_tasks,
)
from flux.models import Task
from flux.output import render_tasks_text, export_tasks_only


def _task(title: str = "Investigate hotspot: src/auth.py") -> Task:
    return Task(
        title=title,
        priority="high",
        reason="reason",
        files=["src/auth.py"],
        confidence=0.9,
    )


# ---------------------------------------------------------------- #
# attach_explanations_to_tasks
# ---------------------------------------------------------------- #

def test_attach_returns_same_length_and_order():
    tasks = [_task(f"task {i}") for i in range(3)]
    enriched = attach_explanations_to_tasks(tasks, AIExplanations.empty())
    assert len(enriched) == 3
    for original, et in zip(tasks, enriched):
        assert et.task is original  # by-reference, no mutation
        assert et.title == original.title


def test_attach_empty_explanations_yields_empty_criteria():
    tasks = [_task("a"), _task("b")]
    enriched = attach_explanations_to_tasks(tasks, AIExplanations.empty())
    assert all(et.acceptance_criterion == "" for et in enriched)
    assert all(not et.has_ai_criterion for et in enriched)


def test_attach_inlines_matching_criteria():
    tasks = [_task("Investigate hotspot: src/a.py"), _task("Investigate hotspot: src/b.py")]
    explanations = AIExplanations(
        repo_summary="",
        hotspot_explanations={},
        task_acceptance_criteria={
            "Investigate hotspot: src/a.py": "Add unit tests for src/a.py.",
        },
    )
    enriched = attach_explanations_to_tasks(tasks, explanations)
    assert enriched[0].acceptance_criterion == "Add unit tests for src/a.py."
    assert enriched[0].has_ai_criterion is True
    # The second task got no matching criterion — falls through cleanly.
    assert enriched[1].acceptance_criterion == ""
    assert enriched[1].has_ai_criterion is False


def test_attach_does_not_mutate_underlying_task():
    """EnrichedTask wraps; original Task remains immutable."""
    original = _task()
    enriched = attach_explanations_to_tasks(
        [original],
        AIExplanations(task_acceptance_criteria={original.title: "something"}),
    )
    # Original Task is unchanged
    assert original.title == _task().title
    # EnrichedTask carries the criterion separately
    assert enriched[0].acceptance_criterion == "something"


# ---------------------------------------------------------------- #
# JSON export with EnrichedTask
# ---------------------------------------------------------------- #

def test_export_tasks_only_inlines_criterion_for_enriched_tasks():
    tasks = [_task("X")]
    enriched = attach_explanations_to_tasks(
        tasks,
        AIExplanations(task_acceptance_criteria={"X": "Verify Y."}),
    )
    out = export_tasks_only(enriched)
    parsed = json.loads(out)
    assert len(parsed) == 1
    # The criterion is inlined as a per-task field — no sidecar lookup.
    assert parsed[0]["acceptance_criterion"] == "Verify Y."
    # And the underlying Task fields are intact.
    assert parsed[0]["title"] == "X"
    assert parsed[0]["priority"] == "high"


def test_export_tasks_only_emits_field_with_criterion_source():
    """`acceptance_criterion` is now a contract field — always present.
    `criterion_source` indicates where it came from."""
    # _task() helper creates a Task with no deterministic criterion
    enriched = attach_explanations_to_tasks([_task("Y")], AIExplanations.empty())
    out = export_tasks_only(enriched)
    parsed = json.loads(out)
    assert "acceptance_criterion" in parsed[0]
    assert "criterion_source" in parsed[0]
    # No AI, no deterministic → empty string with source "none"
    assert parsed[0]["acceptance_criterion"] == ""
    assert parsed[0]["criterion_source"] == "none"


def test_export_tasks_only_still_works_with_plain_tasks():
    """Backward-compat: plain Task list + sidecar dict path still works."""
    tasks = [_task("Z")]
    explanations = AIExplanations(task_acceptance_criteria={"Z": "Do thing."})
    out = export_tasks_only(tasks, ai_explanations=explanations)
    parsed = json.loads(out)
    assert parsed[0]["acceptance_criterion"] == "Do thing."


# ---------------------------------------------------------------- #
# Pipeline integration
# ---------------------------------------------------------------- #

def test_pipeline_result_always_has_enriched_tasks(monkeypatch):
    """Even with AI disabled, enriched_tasks is populated (criteria empty)."""
    from datetime import datetime, timezone, timedelta
    from unittest.mock import patch

    from flux.cli.pipeline import run_pipeline
    from flux.config import FluxConfig
    from flux.models import Commit

    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)

    now = datetime(2026, 5, 1, tzinfo=timezone.utc)
    commits = [
        Commit(
            sha=f"c{i}",
            message="x",
            author="alice",
            timestamp=now - timedelta(days=10 + i),
            files_changed=["src/x.py"],
            additions=100,
            deletions=10,
        )
        for i in range(5)
    ]

    with patch("flux.cli.pipeline.fetch_commits", return_value=commits), \
         patch("flux.cli.pipeline.fetch_prs", return_value=[]), \
         patch("flux.cli.pipeline.fetch_issues", return_value=[]), \
         patch("flux.cli.pipeline.GitHubClient"):
        result = run_pipeline(
            owner="x", repo="y", config=FluxConfig(), now=now, enable_ai=False,
        )

    # enriched_tasks always exists, same length as tasks
    assert len(result.enriched_tasks) == len(result.tasks)
    # MVP3.1+: deterministic criteria are populated even without AI.
    # Source must be 'deterministic' (not 'ai') when AI is off.
    for et in result.enriched_tasks:
        # If a criterion is present, it must have come from the deterministic
        # default — never from AI when the layer is disabled.
        if et.acceptance_criterion:
            assert et.criterion_source == "deterministic"
        # has_ai_criterion is strictly False when AI is disabled
        assert et.has_ai_criterion is False


def test_pipeline_attaches_ai_criteria_when_enabled(monkeypatch):
    """When AI is enabled and returns criteria, they appear on enriched_tasks."""
    from datetime import datetime, timezone, timedelta
    from unittest.mock import patch

    from flux.cli.pipeline import run_pipeline
    from flux.config import FluxConfig
    from flux.models import Commit

    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-stub")

    now = datetime(2026, 5, 1, tzinfo=timezone.utc)
    # Build commits that will yield at least one task: a new hotspot,
    # high risk, low contributors.
    commits = [
        Commit(
            sha=f"c{i}", message="x", author="alice",
            timestamp=now - timedelta(days=5 + i),
            files_changed=["src/auth.py"],
            additions=200, deletions=50,
        )
        for i in range(10)
    ]

    class _StubClient:
        def complete(self, prompt: str) -> str:
            if prompt.startswith("Sprint task:"):
                return "Add code review checklist for src/auth.py."
            return "summary"

    # Patch the client constructor so the explainer uses our stub
    def _stub_client(*args, **kwargs):
        return _StubClient()

    with patch("flux.cli.pipeline.fetch_commits", return_value=commits), \
         patch("flux.cli.pipeline.fetch_prs", return_value=[]), \
         patch("flux.cli.pipeline.fetch_issues", return_value=[]), \
         patch("flux.cli.pipeline.GitHubClient"), \
         patch("flux.ai.explainer.AnthropicClient", _stub_client):
        result = run_pipeline(
            owner="x", repo="y", config=FluxConfig(), now=now, enable_ai=True,
        )

    # If the deterministic core produced any tasks, each enriched task
    # should now have the AI criterion attached.
    if result.tasks:
        assert any(et.acceptance_criterion for et in result.enriched_tasks)
        for et, t in zip(result.enriched_tasks, result.tasks):
            assert et.task is t  # original task untouched


# ---------------------------------------------------------------- #
# Issue 7: Deterministic acceptance criterion fallback
# ---------------------------------------------------------------- #

def test_enriched_task_falls_back_to_deterministic_criterion():
    """When AI is silent, EnrichedTask uses the task's deterministic criterion."""
    task_with_default = Task(
        title="Investigate hotspot: src/x.py",
        priority="high",
        reason="...",
        files=["src/x.py"],
        confidence=0.9,
        acceptance_criterion="Deterministic check: review src/x.py for risks.",
    )
    enriched = attach_explanations_to_tasks(
        [task_with_default],
        AIExplanations.empty(),
    )
    assert enriched[0].acceptance_criterion == "Deterministic check: review src/x.py for risks."
    assert enriched[0].criterion_source == "deterministic"
    # has_ai_criterion should be False — it's deterministic, not AI
    assert enriched[0].has_ai_criterion is False


def test_ai_criterion_overrides_deterministic_when_present():
    """AI text always wins over deterministic default."""
    task = Task(
        title="X",
        priority="high",
        reason="...",
        files=[],
        confidence=0.5,
        acceptance_criterion="Default check.",
    )
    explanations = AIExplanations(task_acceptance_criteria={"X": "AI says: do Y."})
    enriched = attach_explanations_to_tasks([task], explanations)
    assert enriched[0].acceptance_criterion == "AI says: do Y."
    assert enriched[0].criterion_source == "ai"
    assert enriched[0].has_ai_criterion is True


def test_no_criterion_at_all_yields_empty_with_source_none():
    """Task with no deterministic default + no AI → empty + source 'none'."""
    task = Task(title="X", priority="low", reason="...", files=[], confidence=0.1)
    enriched = attach_explanations_to_tasks([task], AIExplanations.empty())
    assert enriched[0].acceptance_criterion == ""
    assert enriched[0].criterion_source == "none"


def test_all_generators_attach_deterministic_criterion():
    """Every MVP3.1 generator must populate task.acceptance_criterion."""
    from datetime import datetime, timezone
    from flux.config import FluxConfig
    from flux.models import (
        RepoSnapshot, FileMetrics, TrendDelta, PRMetrics, IssueMetrics,
    )
    from flux.intelligence.task_generators import (
        hotspot, bus_factor, pr_flow, issue_backlog, health_trend,
    )

    cfg = FluxConfig()
    fm = FileMetrics(
        path="src/auth.py", commit_count=5, churn=500,
        contributors=frozenset({"alice"}),
        last_modified=datetime(2026, 5, 1, tzinfo=timezone.utc),
        risk_score=0.85,
    )

    snap = RepoSnapshot(
        repo="x/y",
        start_date=datetime(2026, 4, 1, tzinfo=timezone.utc),
        end_date=datetime(2026, 5, 1, tzinfo=timezone.utc),
        total_commits=10, total_prs=10, total_issues=10,
        files={"src/auth.py": fm},
        contributors={},
        health_score=50.0,
        pr_metrics=PRMetrics(opened=10, merged=2, open_at_window_end=8,
                             max_open_age_hours=24 * 30),
        issue_metrics=IssueMetrics(opened=10, closed=2, open_at_window_end=15,
                                    max_open_age_hours=24 * 90),
    )
    trend = TrendDelta(
        health_delta=-15.0, trend_direction="declining",
        new_hotspots=["src/auth.py"], resolved_hotspots=[], bus_factor_delta=0,
    )
    snap_prev = RepoSnapshot(
        repo="x/y",
        start_date=datetime(2026, 3, 1, tzinfo=timezone.utc),
        end_date=datetime(2026, 4, 1, tzinfo=timezone.utc),
        total_commits=10, total_prs=0, total_issues=0,
        files={}, contributors={}, health_score=65.0,
    )

    for gen_name, tasks_produced in (
        ("hotspot", hotspot.generate(current=snap, trend=trend, config=cfg)),
        ("bus_factor", bus_factor.generate(current=snap, trend=trend, config=cfg)),
        ("pr_flow", pr_flow.generate(current=snap, previous=None, config=cfg)),
        ("issue_backlog", issue_backlog.generate(current=snap, previous=None, config=cfg)),
        ("health_trend", health_trend.generate(current=snap, previous=snap_prev, trend=trend, config=cfg)),
    ):
        assert tasks_produced, f"{gen_name} should have produced a task in this scenario"
        for t in tasks_produced:
            assert t.acceptance_criterion, (
                f"{gen_name} produced a task with no deterministic acceptance_criterion"
            )
