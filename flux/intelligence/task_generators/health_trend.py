"""
Health trend regression task generator.

Triggers when:
  - The trend direction is "declining"
  - AND the absolute health drop is >= `health_trend_decline_points`

Note: with two windows we can detect a single-window regression. When
multi-window history is added later, the threshold can be applied across
N consecutive windows.

Repo-level task: signals process-level concern, not a specific file.
"""
from __future__ import annotations

from flux.config import FluxConfig
from flux.models import RepoSnapshot, TrendDelta, Task
from flux.intelligence.reasoning import health_trend_acceptance_criterion


def _priority(magnitude: float, threshold: float) -> str:
    if magnitude >= threshold * 3:
        return "high"
    if magnitude >= threshold * 1.5:
        return "high"
    if magnitude >= threshold:
        return "medium"
    return "low"


def _confidence(magnitude: float, threshold: float, sample_size: int) -> float:
    """Bigger drop + more commits → more confident."""
    magnitude_component = min(magnitude / (threshold * 3), 1.0)
    sample_component = min(sample_size / 30.0, 1.0)
    return round(min(1.0, 0.6 * magnitude_component + 0.4 * sample_component), 2)


def generate(
    *,
    current: RepoSnapshot,
    previous: RepoSnapshot | None,
    trend: TrendDelta,
    config: FluxConfig,
) -> list[Task]:
    if previous is None:
        return []

    if trend.trend_direction != "declining":
        return []

    magnitude = abs(trend.health_delta)
    if magnitude < config.health_trend_decline_points:
        return []

    priority = _priority(magnitude, config.health_trend_decline_points)
    confidence = _confidence(
        magnitude=magnitude,
        threshold=config.health_trend_decline_points,
        sample_size=current.total_commits + previous.total_commits,
    )

    reason = (
        f"Health score dropped {magnitude:.0f} points this window "
        f"({previous.health_score:.0f} → {current.health_score:.0f}); "
        f"trend is declining and likely indicates systemic engineering regression "
        f"(churn instability, contributor concentration, or merge bottlenecks). "
        f"Consider a sprint retro and reviewing process bottlenecks."
    )

    return [Task(
        title="Investigate systemic engineering regression",
        priority=priority,
        reason=reason,
        files=[],
        confidence=confidence,
        acceptance_criterion=health_trend_acceptance_criterion(),
    )]
