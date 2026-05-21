"""
Bus factor risk task generator.

Generates a Task per file when:
  - file.risk_score >= config.bus_factor_risk_threshold
  - AND len(file.contributors) <= config.bus_factor_max_contributors

The key distinction from the hotspot generator is that this fires on ANY currently
risky file with low contributor count even if it's not a NEW hotspot.

A long-standing solo-owned high-risk file is exactly the kind of bus-factor
problem that the hotspot generator (which requires `trend.new_hotspots`) misses.

Output is suppressed for files that are already producing a hotspot task in
the same run (dedup happens in the aggregator).
"""
from __future__ import annotations

import statistics

from flux.config import FluxConfig
from flux.models import RepoSnapshot, TrendDelta, Task, FileMetrics
from flux.intelligence.reasoning import (
    classify_priority, compute_confidence,
    bus_factor_acceptance_criterion,
)


def _is_abnormal_churn(churn: int, repo_churns: list[int]) -> bool:
    if len(repo_churns) < 3:
        return False
    median = statistics.median(repo_churns)
    if median <= 0:
        return False
    return churn >= 2 * median


def _explain(file_metrics: FileMetrics) -> str:
    contrib_count = len(file_metrics.contributors)
    contrib_word = "owner" if contrib_count == 1 else "contributors"
    contrib_names = ", ".join(sorted(file_metrics.contributors)) if file_metrics.contributors else "no recorded authors"
    return (
        f"`{file_metrics.path}` carries a high risk score "
        f"({file_metrics.risk_score:.2f}) but is owned by only {contrib_count} "
        f"{contrib_word} ({contrib_names}); "
        f"increasing review coverage and adding a second maintainer would "
        f"reduce bus-factor risk."
    )


def generate(
    *,
    current: RepoSnapshot,
    trend: TrendDelta,
    config: FluxConfig,
) -> list[Task]:
    tasks: list[Task] = []

    repo_churns = [fm.churn for fm in current.files.values()]

    for path, fm in current.files.items():
        if fm.risk_score < config.bus_factor_risk_threshold:
            continue
        if len(fm.contributors) > config.bus_factor_max_contributors:
            continue

        abnormal = _is_abnormal_churn(fm.churn, repo_churns)

        priority = classify_priority(
            risk_score=fm.risk_score,
            contributor_count=len(fm.contributors),
            abnormal_churn=abnormal,
        )
        confidence = compute_confidence(
            risk_score=fm.risk_score,
            contributor_count=len(fm.contributors),
            commit_count=fm.commit_count,
        )

        tasks.append(Task(
            title=f"Increase ownership redundancy: {path}",
            priority=priority,
            reason=_explain(fm),
            files=[path],
            confidence=confidence,
            acceptance_criterion=bus_factor_acceptance_criterion(fm),
        ))

    return tasks
