"""
Hotspot detection.

Hotspots = top N files ranked by (weighted_churn + commit_count), where
weighted_churn = churn × file_type_weight (see analysis/file_type.py).

This prevents asset and config files from out-ranking real engineering
hotspots regardless of how many lines were added/removed.
"""
from __future__ import annotations

from flux.analysis.risk import FileAggregate


def _hotspot_score(agg: FileAggregate) -> float:
    return agg.weighted_churn + agg.commit_count


def rank_hotspots(
    aggregates: dict[str, FileAggregate],
    top_n: int = 10,
) -> list[str]:
    """Return file paths ranked by (weighted_churn + commit_count) descending."""
    return [
        path for path, _ in sorted(
            aggregates.items(),
            key=lambda kv: _hotspot_score(kv[1]),
            reverse=True,
        )
    ][:top_n]
