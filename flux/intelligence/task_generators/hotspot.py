"""
Hotspot risk task generator.

Generates a Task per file when ALL three are true:
  1. The file is a NEW hotspot this period (in trend.new_hotspots)
  2. risk_score >= config.task_risk_threshold
  3. contributor count <= config.task_max_contributors

This is the original hotspot task type, refactored as a discrete generator
under the unified task-generators package. Behavior is unchanged
except priority is now computed using an abnormal-churn signal so HIGH
isn't over-applied.
"""
from __future__ import annotations

import statistics

from flux.config import FluxConfig
from flux.models import RepoSnapshot, TrendDelta, Task
from flux.intelligence.reasoning import (
    classify_priority, compute_confidence, explain_hotspot_task,
    hotspot_acceptance_criterion,
)


def _is_abnormal_churn(churn: int, repo_churns: list[int]) -> bool:
    """Returns True when a file's churn is at least 2× the repo median.

    Uses median (not mean) to avoid bulk-commit outliers skewing the
    threshold. Falls back to False when the sample is too small to
    have a meaningful baseline.
    """
    if len(repo_churns) < 3:
        return False
    median = statistics.median(repo_churns)
    if median <= 0:
        return False
    return churn >= 2 * median


def generate(
    *,
    current: RepoSnapshot,
    trend: TrendDelta,
    config: FluxConfig,
) -> list[Task]:
    tasks: list[Task] = []

    # Pre-compute the churn distribution once for abnormal-churn detection
    repo_churns = [fm.churn for fm in current.files.values()]

    for path in trend.new_hotspots:
        file_metrics = current.files.get(path)
        if file_metrics is None:
            continue
        if file_metrics.risk_score < config.task_risk_threshold:
            continue
        if len(file_metrics.contributors) > config.task_max_contributors:
            continue

        abnormal = _is_abnormal_churn(file_metrics.churn, repo_churns)

        priority = classify_priority(
            risk_score=file_metrics.risk_score,
            contributor_count=len(file_metrics.contributors),
            abnormal_churn=abnormal,
        )
        confidence = compute_confidence(
            risk_score=file_metrics.risk_score,
            contributor_count=len(file_metrics.contributors),
            commit_count=file_metrics.commit_count,
        )

        tasks.append(Task(
            title=f"Investigate hotspot: {path}",
            priority=priority,
            reason=explain_hotspot_task(path, file_metrics, trend),
            files=[path],
            confidence=confidence,
            acceptance_criterion=hotspot_acceptance_criterion(file_metrics),
        ))

    return tasks
