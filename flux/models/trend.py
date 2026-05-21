"""TrendDelta model — comparison between two RepoSnapshots."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class TrendDelta:
    health_delta: float
    trend_direction: str  # "improving" | "declining" | "stable"
    new_hotspots: list[str] = field(default_factory=list)
    resolved_hotspots: list[str] = field(default_factory=list)
    bus_factor_delta: int = 0
