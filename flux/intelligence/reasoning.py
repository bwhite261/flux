"""
Pure reasoning helpers for the intelligence layer.

These functions are entirely deterministic — they convert structured signals
into priority labels, confidence scores, and human-readable reasons.

NO AI calls live here. The intelligence layer is rules-only by design.
"""
from __future__ import annotations

from flux.models import FileMetrics, TrendDelta


# Priority calibration:
#
#   CRITICAL: high risk AND low ownership AND abnormal churn — the trifecta.
#             A file scoring high on all three signals is the strongest
#             possible engineering risk.
#
#   HIGH:     high risk OR (bus-factor + meaningful risk).
#             Either dimension alone is enough to call HIGH.
#
#   MEDIUM:   moderate risk, OR config/docs instability.
#
#   LOW:      docs/config minor signals.
#
# This replaces the previous logic which over-promoted to HIGH because
# the old thresholds were tuned for an MVP1 world without bus-factor /
# pr-flow generators competing for attention.
def classify_priority(
    *,
    risk_score: float,
    contributor_count: int,
    abnormal_churn: bool = False,
) -> str:
    """Map (risk, contributor count, abnormal churn flag) → priority.

    `abnormal_churn` is True when a file's churn is well above the repo
    median — a strong amplifier when it co-occurs with high risk and
    low ownership. Defaults to False so existing call sites keep working.
    """
    high_risk = risk_score >= 0.75
    moderate_risk = risk_score >= 0.5
    light_risk = risk_score >= 0.3
    bus_factor = contributor_count <= 1
    low_ownership = contributor_count <= 2

    # CRITICAL — strict trifecta
    if high_risk and bus_factor and abnormal_churn:
        return "critical"

    # HIGH — either strong-single-signal or strong-pair
    if high_risk and low_ownership:
        return "high"
    if moderate_risk and bus_factor and abnormal_churn:
        return "high"

    # MEDIUM — single moderate signal
    if moderate_risk:
        return "medium"
    if light_risk and low_ownership:
        return "medium"

    # LOW
    return "low"


def compute_confidence(
    *,
    risk_score: float,
    contributor_count: int,
    commit_count: int,
) -> float:
    """
    Confidence in [0, 1] reflecting strength of the underlying signal.

    Heuristic — combines:
      - risk magnitude (stronger risk → more confident)
      - small bus factor (fewer contributors → more confident the risk is real)
      - sample size (need ≥ ~3 commits to be confident the file is "active")
    """
    risk_component = min(risk_score, 1.0)
    bus_component = max(0.0, 1.0 - (contributor_count - 1) / 4)  # 1→1.0, 2→0.75, 5→0.0
    sample_component = min(commit_count / 5, 1.0)

    confidence = (
        risk_component * 0.5
        + bus_component * 0.3
        + sample_component * 0.2
    )
    return round(max(0.0, min(1.0, confidence)), 2)


# ------------------------------------------------------------------ #
# Acceptance-criterion templates (Issue 7)
#
# Every task type gets a deterministic, actionable, verifiable
# acceptance criterion. AI enrichment may layer on top, but these
# defaults guarantee every task is testable even when AI is off.
# ------------------------------------------------------------------ #

def hotspot_acceptance_criterion(file_metrics: FileMetrics) -> str:
    return (
        f"Review `{file_metrics.path}`, identify the top 3 risk areas "
        f"(complexity, test coverage, ownership), and either land a "
        f"refactor PR or document why no action is needed."
    )


def bus_factor_acceptance_criterion(file_metrics: FileMetrics) -> str:
    return (
        f"Add at least one additional reviewer/owner for `{file_metrics.path}` "
        f"(via CODEOWNERS or team review policy) and confirm two engineers "
        f"can independently land a change to this file."
    )


def merged_hotspot_bus_factor_acceptance_criterion(file_metrics: FileMetrics) -> str:
    return (
        f"Within one sprint: (1) add a second reviewer/owner for "
        f"`{file_metrics.path}`, (2) land a refactor or test-coverage PR "
        f"that reduces the file's risk score below 0.5."
    )


def pr_flow_acceptance_criterion() -> str:
    return (
        "Within one week: triage stalled PRs (assign reviewers, close stale, "
        "or merge), and confirm the rolling merge rate is back above 50%."
    )


def issue_backlog_acceptance_criterion() -> str:
    return (
        "Within one sprint: triage all open issues (close stale, label by "
        "priority), and confirm the open-issue count has not grown vs the "
        "previous window."
    )


def health_trend_acceptance_criterion() -> str:
    return (
        "Within one sprint: hold a retro to identify root causes of the "
        "health decline, document at least 3 process changes, and verify "
        "next window's health score has stabilized or improved."
    )


def explain_hotspot_task(
    path: str,
    file_metrics: FileMetrics,
    trend: TrendDelta,
) -> str:
    """Produce a one-sentence rationale for a hotspot task."""
    pieces = [
        f"`{path}` became a new hotspot this period",
        f"risk score is {file_metrics.risk_score:.2f}",
        f"only {len(file_metrics.contributors)} contributor(s)",
        f"churned {file_metrics.churn} lines across {file_metrics.commit_count} commits",
    ]
    if trend.trend_direction == "declining":
        pieces.append("repo health is declining")
    return "; ".join(pieces) + "."
