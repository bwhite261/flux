"""
Analysis engine. Orchestrates the analysis sub-modules.

Inputs:  raw commits / PRs / issues for a window
Outputs: aggregates, file scores, health score
(Snapshot construction lives in `state/repo_snapshot.py` to keep this layer free
of model-construction concerns.)
"""
from __future__ import annotations

from dataclasses import dataclass

from flux.config import FluxConfig
from flux.models import Commit
from flux.analysis.risk import (
    FileAggregate, aggregate_files, score_all_files, compute_maturity_factor,
)
from flux.analysis.health import compute_health_score, health_breakdown


@dataclass
class AnalysisResult:
    """Bundle of derived data ready for snapshot construction."""
    aggregates: dict[str, FileAggregate]
    risk_scores: dict[str, float]
    health_score: float
    health_breakdown: dict[str, float]
    maturity_factor: float = 1.0


def run_analysis(commits: list[Commit], config: FluxConfig) -> AnalysisResult:
    aggregates = aggregate_files(commits)

    # Maturity damping: young/scaffold repos shouldn't be flagged as critical.
    # Compute the factor before scoring so it's applied uniformly.
    distinct_authors = {c.author for c in commits} if commits else set()
    maturity_factor = compute_maturity_factor(
        total_commits=len(commits),
        contributor_count=len(distinct_authors),
    )

    risk_scores = score_all_files(
        aggregates, config, maturity_factor=maturity_factor,
    )
    health = compute_health_score(aggregates, config)
    breakdown = health_breakdown(aggregates)

    return AnalysisResult(
        aggregates=aggregates,
        risk_scores=risk_scores,
        health_score=health,
        health_breakdown=breakdown,
        maturity_factor=maturity_factor,
    )
