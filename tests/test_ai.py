"""
Tests for the optional AI explanation layer.

These tests prove the strict additive contract:
  - Deterministic outputs are byte-identical with or without AI
  - AI is skipped when ANTHROPIC_API_KEY is unset
  - Network/parse failures during AI never propagate to the caller
  - AI explanations are independent of risk/health/task computation
"""
from __future__ import annotations

import os
from datetime import datetime, timezone
from unittest.mock import patch

import pytest

from flux.ai import AIExplainer, AIExplanations, AnthropicClient, is_enabled
from flux.ai.prompts import (
    build_repo_summary_prompt,
    build_hotspot_explanation_prompt,
    build_task_acceptance_criteria_prompt,
)
from flux.models import RepoSnapshot, FileMetrics, TrendDelta, Task


# ---------------------------------------------------------------- #
# Fixtures
# ---------------------------------------------------------------- #

def _file(path: str, *, risk: float = 0.8, contribs: int = 1) -> FileMetrics:
    return FileMetrics(
        path=path,
        commit_count=10,
        churn=300,
        contributors=frozenset({f"u{i}" for i in range(contribs)}),
        last_modified=datetime.now(timezone.utc),
        risk_score=risk,
    )


def _snap() -> RepoSnapshot:
    return RepoSnapshot(
        repo="acme/widget",
        start_date=datetime.now(timezone.utc),
        end_date=datetime.now(timezone.utc),
        total_commits=10,
        total_prs=2,
        total_issues=3,
        files={"src/auth.py": _file("src/auth.py")},
        contributors={},
        health_score=55.0,
    )


def _trend() -> TrendDelta:
    return TrendDelta(
        health_delta=-10.0,
        trend_direction="declining",
        new_hotspots=["src/auth.py"],
        resolved_hotspots=[],
        bus_factor_delta=-2,
    )


def _task() -> Task:
    return Task(
        title="Investigate hotspot: src/auth.py",
        priority="high",
        reason="risk score 0.80; 1 contributor",
        files=["src/auth.py"],
        confidence=0.9,
    )


# ---------------------------------------------------------------- #
# is_enabled
# ---------------------------------------------------------------- #

def test_is_enabled_false_without_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    assert is_enabled() is False


def test_is_enabled_true_with_explicit_key():
    assert is_enabled("sk-ant-test") is True


def test_is_enabled_explicit_empty_overrides_env(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "from-env")
    assert is_enabled("") is False


# ---------------------------------------------------------------- #
# Empty / disabled behavior
# ---------------------------------------------------------------- #

def test_explainer_disabled_without_key(monkeypatch):
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    explainer = AIExplainer()
    assert explainer.enabled is False
    result = explainer.explain(snapshot=_snap(), trend=_trend(), tasks=[_task()])
    assert isinstance(result, AIExplanations)
    assert result.is_empty


def test_explainer_disabled_makes_no_network_calls(monkeypatch):
    """When disabled, AI must not even instantiate a client."""
    monkeypatch.delenv("ANTHROPIC_API_KEY", raising=False)
    with patch("flux.ai.client.requests.post") as mock_post:
        explainer = AIExplainer()
        explainer.explain(snapshot=_snap(), trend=_trend(), tasks=[_task()])
        assert mock_post.call_count == 0


def test_aiexplanations_empty_sentinel_is_empty():
    e = AIExplanations.empty()
    assert e.is_empty
    assert e.repo_summary == ""
    assert e.hotspot_explanations == {}
    assert e.task_acceptance_criteria == {}


# ---------------------------------------------------------------- #
# Successful enrichment
# ---------------------------------------------------------------- #

class _StubClient:
    """Deterministic stub that echoes a canned reply per prompt prefix."""

    def __init__(self, replies: dict[str, str]):
        self.replies = replies
        self.calls: list[str] = []

    def complete(self, prompt: str) -> str:
        self.calls.append(prompt)
        for prefix, reply in self.replies.items():
            if prompt.startswith(prefix):
                return reply
        return ""


def test_explainer_produces_explanations_when_enabled():
    stub = _StubClient({
        "Repository: acme/widget": "Health is declining. Auth file is the main risk.",
        "File: src/auth.py": "Solo-authored file with growing churn. Pair-review next change.",
        "Sprint task:": "Add unit tests covering the new auth flow before merge.",
    })
    explainer = AIExplainer(api_key="sk-ant-stub", client=stub)

    result = explainer.explain(
        snapshot=_snap(),
        trend=_trend(),
        tasks=[_task()],
    )

    assert result.repo_summary
    assert result.hotspot_explanations.get("src/auth.py")
    assert result.task_acceptance_criteria.get("Investigate hotspot: src/auth.py")


# ---------------------------------------------------------------- #
# Failure isolation — AI errors must NEVER leak
# ---------------------------------------------------------------- #

class _ExplodingClient:
    def complete(self, prompt: str) -> str:
        raise RuntimeError("simulated catastrophic failure")


def test_ai_failures_never_propagate():
    explainer = AIExplainer(api_key="sk-ant-stub", client=_ExplodingClient())
    # Must not raise
    result = explainer.explain(
        snapshot=_snap(), trend=_trend(), tasks=[_task()],
    )
    assert isinstance(result, AIExplanations)
    assert result.is_empty


class _PartialFailureClient:
    """Returns a summary but fails on hotspot explanation."""

    def __init__(self):
        self.n = 0

    def complete(self, prompt: str) -> str:
        self.n += 1
        if self.n == 1:
            return "Health declining."
        # Subsequent calls "fail" by returning empty string (the contract)
        return ""


def test_partial_failures_yield_partial_explanations():
    explainer = AIExplainer(
        api_key="sk-ant-stub", client=_PartialFailureClient(),
    )
    result = explainer.explain(
        snapshot=_snap(), trend=_trend(), tasks=[_task()],
    )
    assert result.repo_summary == "Health declining."
    assert result.hotspot_explanations == {}
    assert result.task_acceptance_criteria == {}


# ---------------------------------------------------------------- #
# Determinism contract: deterministic outputs are unaffected
# ---------------------------------------------------------------- #

def test_deterministic_outputs_unaffected_by_ai():
    """
    The same inputs must produce identical snapshot/trend/task data
    regardless of whether AI is enabled. This is the central contract
    of the additive AI layer.
    """
    from flux.config import FluxConfig
    from flux.state import build_history
    from flux.analysis import compute_trend
    from flux.intelligence import generate_tasks
    from flux.models import Commit
    from datetime import timedelta

    now = datetime(2026, 5, 1, tzinfo=timezone.utc)
    commits = [
        Commit(
            sha=f"c{i}",
            message="feat: change",
            author="alice",
            timestamp=now - timedelta(days=10 + i),
            files_changed=["src/x.py"],
            additions=50,
            deletions=10,
        )
        for i in range(5)
    ]

    cfg = FluxConfig()

    # Run the deterministic pipeline twice — once "with AI", once without —
    # and confirm the deterministic outputs are byte-identical.
    history1 = build_history(
        repo="x/y", commits=commits, prs=[], issues=[], config=cfg, now=now,
    )
    trend1 = compute_trend(history1.current, history1.previous)
    tasks1 = generate_tasks(current=history1.current, trend=trend1)

    # Now imagine AI is "enabled" — but it operates only on outputs
    explainer = AIExplainer(api_key="sk-ant-stub", client=_StubClient({"Repository:": "ok"}))
    _ = explainer.explain(snapshot=history1.current, trend=trend1, tasks=tasks1)

    # Recompute deterministically — must match exactly
    history2 = build_history(
        repo="x/y", commits=commits, prs=[], issues=[], config=cfg, now=now,
    )
    trend2 = compute_trend(history2.current, history2.previous)
    tasks2 = generate_tasks(current=history2.current, trend=trend2)

    assert history1.current.health_score == history2.current.health_score
    assert history1.current.files == history2.current.files
    assert trend1 == trend2
    assert tasks1 == tasks2


# ---------------------------------------------------------------- #
# Prompt builders are pure (no I/O)
# ---------------------------------------------------------------- #

def test_repo_summary_prompt_includes_key_data():
    p = build_repo_summary_prompt(snapshot=_snap(), trend=_trend())
    assert "acme/widget" in p
    assert "55" in p
    assert "declining" in p
    assert "src/auth.py" in p


def test_hotspot_prompt_includes_metrics():
    p = build_hotspot_explanation_prompt(_file("src/auth.py", risk=0.85))
    assert "src/auth.py" in p
    assert "0.85" in p


def test_task_prompt_includes_title():
    p = build_task_acceptance_criteria_prompt(_task())
    assert "Investigate hotspot: src/auth.py" in p


# ---------------------------------------------------------------- #
# Anthropic client failure modes
# ---------------------------------------------------------------- #

def test_client_returns_empty_with_no_key():
    client = AnthropicClient(api_key="")
    assert client.complete("anything") == ""


def test_client_returns_empty_on_network_error():
    client = AnthropicClient(api_key="sk-test")
    with patch("flux.ai.client.requests.post") as mock_post:
        import requests
        mock_post.side_effect = requests.ConnectionError("boom")
        assert client.complete("hi") == ""


def test_client_returns_empty_on_http_error():
    client = AnthropicClient(api_key="sk-test")
    with patch("flux.ai.client.requests.post") as mock_post:
        mock_post.return_value.ok = False
        mock_post.return_value.status_code = 500
        mock_post.return_value.text = "internal error"
        assert client.complete("hi") == ""


def test_client_returns_empty_on_malformed_response():
    client = AnthropicClient(api_key="sk-test")
    with patch("flux.ai.client.requests.post") as mock_post:
        mock_post.return_value.ok = True
        mock_post.return_value.json.return_value = {"unexpected": "shape"}
        assert client.complete("hi") == ""
