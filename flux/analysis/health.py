"""
Repository health scoring.

health_score = (churn_score * 0.4)
             + (stability_score * 0.4)
             + (contributor_score * 0.2)

All sub-scores in [0, 100]. Output in [0, 100].
"""
from __future__ import annotations

import statistics

from flux.config import FluxConfig
from flux.analysis.risk import FileAggregate


def _churn_score(aggregates: dict[str, FileAggregate]) -> float:
    """
    Score 0–100. Higher is better.
    Looks at total churn. extreme churn is penalized using a saturating curve.
    """
    if not aggregates:
        return 50.0
    total_churn = sum(a.churn for a in aggregates.values())
    file_count = len(aggregates)
    avg = total_churn / file_count if file_count else 0
    # Sweet spot ~ < 200 lines avg per file in window. Beyond that, score drops.
    if avg <= 50:
        return 100.0
    if avg <= 100:
        return 90.0
    if avg <= 200:
        return 75.0
    if avg <= 400:
        return 55.0
    if avg <= 800:
        return 35.0
    return 15.0


def _stability_score(aggregates: dict[str, FileAggregate]) -> float:
    """
    Score 0–100. Higher = churn is well-distributed.
    Penalizes concentration — i.e. a few files holding most of the churn.
    """
    if not aggregates:
        return 50.0
    churns = [a.churn for a in aggregates.values()]
    if len(churns) < 2:
        return 80.0
    mean = statistics.mean(churns)
    if mean == 0:
        return 100.0
    # share of files with churn > 5x mean = "runaway" files
    runaway = sum(1 for c in churns if c > mean * 5)
    pct = runaway / len(churns)
    if pct < 0.02:
        return 100.0
    if pct < 0.05:
        return 90.0
    if pct < 0.10:
        return 70.0
    if pct < 0.20:
        return 45.0
    return 20.0


def _contributor_score(aggregates: dict[str, FileAggregate]) -> float:
    """
    Score 0–100. Higher = more contributor diversity per file.
    """
    if not aggregates:
        return 50.0
    avg_contribs = sum(len(a.contributors) for a in aggregates.values()) / len(aggregates)
    if avg_contribs >= 3.0:
        return 100.0
    if avg_contribs >= 2.0:
        return 80.0
    if avg_contribs >= 1.5:
        return 60.0
    if avg_contribs >= 1.0:
        return 40.0
    return 20.0


def compute_health_score(
    aggregates: dict[str, FileAggregate],
    config: FluxConfig,
) -> float:
    """Apply the spec formula and return a 0–100 score (float)."""
    churn = _churn_score(aggregates)
    stability = _stability_score(aggregates)
    contributors = _contributor_score(aggregates)

    score = (
        config.health_churn_weight * churn
        + config.health_stability_weight * stability
        + config.health_contributor_weight * contributors
    )
    return round(score, 1)


def health_breakdown(
    aggregates: dict[str, FileAggregate],
) -> dict[str, float]:
    """Expose sub-scores for output rendering."""
    return {
        "churn_score": _churn_score(aggregates),
        "stability_score": _stability_score(aggregates),
        "contributor_score": _contributor_score(aggregates),
    }
