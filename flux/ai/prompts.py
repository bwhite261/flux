"""
Prompt builders for the optional AI explanation layer.

Pure functions: take deterministic outputs (snapshot, trend, task) and
return a string prompt, with no I/O or AI calls. So, unit-testable.

Each builder is intentionally narrow:
  - One prompt produces one short explanation.
  - Prompts include only the data already computed by the deterministic
    core. AI never sees raw GitHub data.
"""
from __future__ import annotations

from flux.models import (
    RepoSnapshot, TrendDelta, FileMetrics, Task,
)


def build_repo_summary_prompt(
    *,
    snapshot: RepoSnapshot,
    trend: TrendDelta,
) -> str:
    """One short prompt summarising the repo's current state and trend."""
    top_hotspots = snapshot.hotspots_top_n[:5]
    return (
        f"Repository: {snapshot.repo}\n"
        f"Health score: {snapshot.health_score}/100\n"
        f"Trend: {trend.trend_direction} (delta: {trend.health_delta:+})\n"
        f"Commits this period: {snapshot.total_commits}\n"
        f"Pull requests this period: {snapshot.total_prs}\n"
        f"Issues this period: {snapshot.total_issues}\n"
        f"Top hotspots: {', '.join(top_hotspots) if top_hotspots else 'none'}\n"
        f"New hotspots this period: "
        f"{', '.join(trend.new_hotspots) if trend.new_hotspots else 'none'}\n"
        f"Resolved hotspots: "
        f"{', '.join(trend.resolved_hotspots) if trend.resolved_hotspots else 'none'}\n"
        f"\n"
        f"In 2-3 sentences, summarise the engineering health of this repository "
        f"and the single most important risk to address. "
        f"Be specific. No headings. No filler."
    )


def build_hotspot_explanation_prompt(file_metrics: FileMetrics) -> str:
    return (
        f"File: {file_metrics.path}\n"
        f"Risk score: {file_metrics.risk_score:.2f} (0-1 scale)\n"
        f"Commits in window: {file_metrics.commit_count}\n"
        f"Churn (lines added + removed): {file_metrics.churn}\n"
        f"Distinct contributors: {len(file_metrics.contributors)}\n"
        f"\n"
        f"In 1-2 sentences, explain why this file is risky and the single "
        f"most useful action an engineer should take. No filler."
    )


def build_task_acceptance_criteria_prompt(task: Task) -> str:
    return (
        f"Sprint task: {task.title}\n"
        f"Priority: {task.priority}\n"
        f"Reason: {task.reason}\n"
        f"Files: {', '.join(task.files) if task.files else 'none'}\n"
        f"Confidence: {task.confidence}\n"
        f"\n"
        f"Write a single concise acceptance criterion for this task. "
        f"One sentence. Start with a verb."
    )
