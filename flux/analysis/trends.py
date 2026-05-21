"""
Trend engine. Compares the current 30-day snapshot to the previous 30-day snapshot.

Computes:
  - health delta
  - trend direction (improving / declining / stable)
  - new_hotspots (in current but not previous)
  - resolved_hotspots (in previous but not current)
  - bus_factor_delta (avg-contributors-per-file difference)
"""
from __future__ import annotations

from flux.models import RepoSnapshot, TrendDelta


HEALTH_DELTA_THRESHOLD = 5.0


def compute_trend(
    current: RepoSnapshot,
    previous: RepoSnapshot,
    *,
    top_n: int = 10,
) -> TrendDelta:
    health_delta = round(current.health_score - previous.health_score, 2)

    if health_delta > HEALTH_DELTA_THRESHOLD:
        direction = "improving"
    elif health_delta < -HEALTH_DELTA_THRESHOLD:
        direction = "declining"
    else:
        direction = "stable"

    cur_hotspots = set(current.hotspots_top_n[:top_n])
    prev_hotspots = set(previous.hotspots_top_n[:top_n])
    new_hotspots = sorted(cur_hotspots - prev_hotspots)
    resolved_hotspots = sorted(prev_hotspots - cur_hotspots)

    # bus_factor here is "avg contributors per file" — higher = more shared knowledge.
    # The spec asks for the delta in that signal.
    bus_factor_delta = round(
        current.avg_contributors_per_file - previous.avg_contributors_per_file
    )

    return TrendDelta(
        health_delta=health_delta,
        trend_direction=direction,
        new_hotspots=new_hotspots,
        resolved_hotspots=resolved_hotspots,
        bus_factor_delta=int(bus_factor_delta),
    )
