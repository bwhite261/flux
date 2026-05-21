"""
CI reporter. Produces machine-friendly PASS/FAIL output for `flux check`.

Exit codes:
  0 → health score ≥ threshold (PASS)
  1 → health score < threshold (FAIL)
"""
from __future__ import annotations

from flux.models import RepoSnapshot, TrendDelta


def evaluate(
    *,
    current: RepoSnapshot,
    threshold: float,
) -> bool:
    """Return True iff the snapshot passes the threshold."""
    return current.health_score >= threshold


def format_ci_message(
    *,
    repo: str,
    current: RepoSnapshot,
    trend: TrendDelta,
    threshold: float,
    passed: bool,
) -> str:
    """Return a single-line CI-friendly status string."""
    status = "PASS" if passed else "FAIL"
    return (
        f"flux: {status} repo={repo} "
        f"health={current.health_score}/100 "
        f"threshold={threshold} "
        f"trend={trend.trend_direction} "
        f"delta={trend.health_delta:+}"
    )


def exit_code(passed: bool) -> int:
    return 0 if passed else 1
