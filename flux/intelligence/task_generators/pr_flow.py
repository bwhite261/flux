"""
PR flow bottleneck task generator.

Triggers if any of:
  1. Merge rate is below the absolute floor (`pr_flow_merge_rate_floor`)
  2. Merge rate dropped from previous → current window by at least
     `pr_flow_merge_rate_drop`
  3. Any single still-open PR is older than `pr_flow_max_open_age_days`

Suppressed when the sample size is too small (< `pr_flow_min_pr_count`):
firing on 1 stale PR would produce noise.

Outputs a single repo-level task summarizing the bottleneck, not a task
per PR (we don't have PR identities at this layer beyond aggregates).
"""
from __future__ import annotations

from flux.config import FluxConfig
from flux.models import RepoSnapshot, TrendDelta, Task
from flux.intelligence.reasoning import pr_flow_acceptance_criterion


def _confidence(reasons_count: int, opened: int) -> float:
    """More triggers + larger sample → higher confidence."""
    sample_component = min(opened / 20.0, 1.0)
    triggers_component = min(reasons_count / 3.0, 1.0)
    return round(min(1.0, 0.5 * triggers_component + 0.5 * sample_component), 2)


def _priority(reasons_count: int, max_open_age_days: float, age_threshold_days: float) -> str:
    if reasons_count >= 2 or max_open_age_days >= age_threshold_days * 2:
        return "high"
    if reasons_count == 1:
        return "medium"
    return "low"


def generate(
    *,
    current: RepoSnapshot,
    previous: RepoSnapshot | None,
    config: FluxConfig,
) -> list[Task]:
    pr = current.pr_metrics

    # Sample-size guard (don't fire on tiny PR counts).
    if pr.opened < config.pr_flow_min_pr_count and pr.open_at_window_end == 0:
        return []

    reasons: list[str] = []

    # Trigger 1: absolute merge rate floor
    # Only meaningful when at least min_pr_count PRs were opened.
    if pr.opened >= config.pr_flow_min_pr_count:
        if pr.merge_rate < config.pr_flow_merge_rate_floor:
            reasons.append(
                f"merge rate is {pr.merge_rate:.0%} ({pr.merged}/{pr.opened} merged), "
                f"below the {config.pr_flow_merge_rate_floor:.0%} floor"
            )

    # Trigger 2: window-over-window merge rate drop
    if previous is not None and previous.pr_metrics.opened >= config.pr_flow_min_pr_count:
        prev_rate = previous.pr_metrics.merge_rate
        if pr.opened >= config.pr_flow_min_pr_count:
            drop = prev_rate - pr.merge_rate
            if drop >= config.pr_flow_merge_rate_drop:
                reasons.append(
                    f"merge rate dropped {drop:.0%} window-over-window "
                    f"({prev_rate:.0%} → {pr.merge_rate:.0%})"
                )

    # Trigger 3: a single PR is aging too long
    max_age_days = pr.max_open_age_hours / 24.0
    if max_age_days >= config.pr_flow_max_open_age_days:
        reasons.append(
            f"oldest open PR has been open for {max_age_days:.0f} days "
            f"(threshold: {config.pr_flow_max_open_age_days:.0f})"
        )

    if not reasons:
        return []

    priority = _priority(
        reasons_count=len(reasons),
        max_open_age_days=max_age_days,
        age_threshold_days=config.pr_flow_max_open_age_days,
    )
    confidence = _confidence(len(reasons), pr.opened)

    reason_text = "; ".join(reasons) + "."

    return [Task(
        title="Investigate and unblock PR bottlenecks",
        priority=priority,
        reason=reason_text,
        files=[],  # repo-level task, no specific files
        confidence=confidence,
        acceptance_criterion=pr_flow_acceptance_criterion(),
    )]
