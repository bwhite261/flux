"""Tests for the output layer (CI gate, JSON serialization)."""
from __future__ import annotations

import json
from datetime import datetime, timezone

from flux.models import RepoSnapshot, TrendDelta
from flux.output import evaluate, format_ci_message, exit_code, export_json_string


def _empty_snapshot(health: float) -> RepoSnapshot:
    return RepoSnapshot(
        repo="x/y",
        start_date=datetime.now(timezone.utc),
        end_date=datetime.now(timezone.utc),
        total_commits=0, total_prs=0, total_issues=0,
        files={}, contributors={},
        health_score=health,
    )


def test_evaluate_pass():
    assert evaluate(current=_empty_snapshot(80), threshold=60) is True


def test_evaluate_fail():
    assert evaluate(current=_empty_snapshot(40), threshold=60) is False


def test_evaluate_at_threshold_passes():
    """`>= threshold` is the spec — exact match should pass."""
    assert evaluate(current=_empty_snapshot(60), threshold=60) is True


def test_exit_codes():
    assert exit_code(True) == 0
    assert exit_code(False) == 1


def test_format_ci_message_pass():
    snap = _empty_snapshot(80)
    trend = TrendDelta(health_delta=2.0, trend_direction="stable")
    msg = format_ci_message(repo="a/b", current=snap, trend=trend, threshold=60, passed=True)
    assert "PASS" in msg
    assert "a/b" in msg
    assert "80" in msg


def test_export_json_is_valid_and_roundtrips():
    snap = _empty_snapshot(70)
    trend = TrendDelta(health_delta=0.0, trend_direction="stable")
    payload = export_json_string(current=snap, previous=snap, trend=trend, tasks=[])
    parsed = json.loads(payload)
    assert parsed["repo"] == "x/y"
    assert parsed["current"]["health_score"] == 70
    assert parsed["trend"]["trend_direction"] == "stable"
    assert parsed["tasks"] == []
    # ai_explanations field is always present — empty when AI disabled
    assert "ai_explanations" in parsed
    assert parsed["ai_explanations"]["repo_summary"] == ""
    assert parsed["ai_explanations"]["hotspot_explanations"] == {}
    assert parsed["ai_explanations"]["task_acceptance_criteria"] == {}


def test_export_json_includes_ai_when_provided():
    from flux.ai import AIExplanations
    snap = _empty_snapshot(70)
    trend = TrendDelta(health_delta=0.0, trend_direction="stable")
    ai = AIExplanations(
        repo_summary="Health is stable.",
        hotspot_explanations={"a.py": "Solo author."},
        task_acceptance_criteria={"Some task": "Add tests."},
    )
    payload = export_json_string(
        current=snap, previous=snap, trend=trend, tasks=[],
        ai_explanations=ai,
    )
    parsed = json.loads(payload)
    assert parsed["ai_explanations"]["repo_summary"] == "Health is stable."
    assert parsed["ai_explanations"]["hotspot_explanations"]["a.py"] == "Solo author."
