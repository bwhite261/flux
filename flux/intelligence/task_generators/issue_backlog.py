"""
Issue backlog growth task generator.

Triggers if any of:
  1. Net new issues (opened − closed) ≥ `issue_backlog_growth_threshold`
     in the current window
  2. Open backlog grew window-over-window by ≥ growth_threshold
  3. Oldest open issue is older than `issue_backlog_max_open_age_days`

Sample-size guard: requires at least `issue_backlog_min_open` issues
currently open before firing, small backlogs aren't a problem.

Repo-level task: no specific file attribution.
"""
from __future__ import annotations

from flux.config import FluxConfig
from flux.models import RepoSnapshot, Task
from flux.intelligence.reasoning import issue_backlog_acceptance_criterion


def _priority(reasons_count: int, oldest_age_days: float, age_threshold_days: float) -> str:
    if reasons_count >= 2 or oldest_age_days >= age_threshold_days * 1.5:
        return "high"
    if reasons_count == 1:
        return "medium"
    return "low"


def _confidence(reasons_count: int, open_count: int) -> float:
    sample_component = min(open_count / 30.0, 1.0)
    triggers_component = min(reasons_count / 3.0, 1.0)
    return round(min(1.0, 0.5 * triggers_component + 0.5 * sample_component), 2)


def generate(
    *,
    current: RepoSnapshot,
    previous: RepoSnapshot | None,
    config: FluxConfig,
) -> list[Task]:
    iss = current.issue_metrics

    # Sample-size guard
    if iss.open_at_window_end < config.issue_backlog_min_open:
        return []

    reasons: list[str] = []

    # Trigger 1: net positive backlog growth this window
    net = iss.net_backlog_change
    if net >= config.issue_backlog_growth_threshold:
        reasons.append(
            f"opened {iss.opened} issues this window, closed only {iss.closed} "
            f"(net +{net})"
        )

    # Trigger 2: window-over-window open backlog growth
    if previous is not None:
        delta = iss.open_at_window_end - previous.issue_metrics.open_at_window_end
        if delta >= config.issue_backlog_growth_threshold:
            reasons.append(
                f"open backlog grew by {delta} window-over-window "
                f"({previous.issue_metrics.open_at_window_end} → "
                f"{iss.open_at_window_end})"
            )

    # Trigger 3: stale open issues
    oldest_age_days = iss.max_open_age_hours / 24.0
    if oldest_age_days >= config.issue_backlog_max_open_age_days:
        reasons.append(
            f"oldest open issue has been open for {oldest_age_days:.0f} days "
            f"(threshold: {config.issue_backlog_max_open_age_days:.0f})"
        )

    if not reasons:
        return []

    priority = _priority(
        reasons_count=len(reasons),
        oldest_age_days=oldest_age_days,
        age_threshold_days=config.issue_backlog_max_open_age_days,
    )
    confidence = _confidence(len(reasons), iss.open_at_window_end)

    reason_text = "; ".join(reasons) + "."

    return [Task(
        title="Triage growing issue backlog",
        priority=priority,
        reason=reason_text,
        files=[],
        confidence=confidence,
        acceptance_criterion=issue_backlog_acceptance_criterion(),
    )]
