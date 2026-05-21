"""
Deterministic task generator. Entry point.

Now, this is now a thin wrapper around the multi-signal aggregator in
`intelligence/task_generators/`. The aggregator runs every deterministic
generator and produces a single merged task list:

  - hotspot        (file churn + risk + new this period)
  - bus_factor     (high risk + low contributor count)
  - pr_flow        (PR merge rate / aging)
  - issue_backlog  (open > closed, stale issues)
  - health_trend   (health regression)

The existing function signature is preserved so the pipeline and tests
continue to work, `previous` is now passed-through optionally to enable
the trend-aware generators (PR flow, backlog growth, health regression).

NO LLM logic. AI lives strictly downstream.
"""
from __future__ import annotations

from flux.config import FluxConfig
from flux.models import RepoSnapshot, TrendDelta, Task
from flux.intelligence.task_generators import generate_all


def generate_tasks(
    *,
    current: RepoSnapshot,
    trend: TrendDelta,
    previous: RepoSnapshot | None = None,
    config: FluxConfig | None = None,
) -> list[Task]:
    """Run every deterministic task generator. Returns an ordered list."""
    cfg = config or FluxConfig()
    return generate_all(
        current=current,
        previous=previous,
        trend=trend,
        config=cfg,
    )
