"""
Multi-signal task aggregator.

Runs every deterministic task generator and produces a single ordered
task list. No LLM logic lives here. Rules-only by design.

Generators:
  - hotspot       (file churn + risk)
  - bus_factor    (high risk + low contributor count)
  - pr_flow       (PR merge rate / aging)
  - issue_backlog (open > closed, stale issues)
  - health_trend  (health regression)

Task merging. When multiple generators fire on the same file, their
reasons are combined into a single task with a sharper title (e.g.
"High-risk, single-owner hotspot: X") rather than producing duplicates.
This keeps the task list focused and lets the title carry the actual
diagnosis.
"""
from __future__ import annotations

from flux.config import FluxConfig
from flux.models import RepoSnapshot, TrendDelta, Task

from . import hotspot, bus_factor, pr_flow, issue_backlog, health_trend


_PRIORITY_RANK = {"critical": 0, "high": 1, "medium": 2, "low": 3}


def _stronger_priority(a: str, b: str) -> str:
    return a if _PRIORITY_RANK.get(a, 99) <= _PRIORITY_RANK.get(b, 99) else b


def _merge_file_tasks(
    a: Task,
    b: Task,
) -> Task:
    """Combine two tasks for the same file into a single task.

    The merged task takes:
      - the stronger priority of the two
      - the higher confidence of the two
      - a combined title that names BOTH dimensions
      - both reasons concatenated
      - the more specific merged acceptance criterion
    """
    # Identify hotspot vs bus_factor by title prefix, fall back to using `a`.
    is_hotspot_a = a.title.startswith("Investigate hotspot")
    is_bus_a = a.title.startswith("Increase ownership")
    is_hotspot_b = b.title.startswith("Investigate hotspot")
    is_bus_b = b.title.startswith("Increase ownership")

    file_path = a.files[0] if a.files else (b.files[0] if b.files else "?")

    is_merged_hotspot_bf = (
        (is_hotspot_a and is_bus_b) or (is_hotspot_b and is_bus_a)
    )
    if is_merged_hotspot_bf:
        merged_title = f"High-risk, single-owner hotspot: {file_path}"
    else:
        merged_title = a.title

    # Combine reasons, deduping if identical
    if a.reason == b.reason:
        merged_reason = a.reason
    else:
        merged_reason = f"{a.reason.rstrip('. ')}. Additionally: {b.reason}"

    priority = _stronger_priority(a.priority, b.priority)
    confidence = max(a.confidence, b.confidence)

    # Merged acceptance criterion: when hotspot -> bus_factor both fired,
    # use the dedicated combined template. Otherwise prefer the more
    # specific (longer) of the two.
    if is_merged_hotspot_bf:
        # Build a dummy FileMetrics-like accessor. The template only needs
        # the path. We use the source task's path.
        from flux.intelligence.reasoning import (
            merged_hotspot_bus_factor_acceptance_criterion,
        )
        # Find a FileMetrics-shaped object. Both tasks are file-scoped on the
        # same file, but `Task` doesn't carry FileMetrics. We construct a
        # minimal stub for the template (path is all the template uses).
        class _PathStub:
            path = file_path
        merged_criterion = merged_hotspot_bus_factor_acceptance_criterion(_PathStub())
    else:
        # Pick the longer (more specific) criterion when both are present.
        a_ac = a.acceptance_criterion or ""
        b_ac = b.acceptance_criterion or ""
        merged_criterion = a_ac if len(a_ac) >= len(b_ac) else b_ac

    return Task(
        title=merged_title,
        priority=priority,
        reason=merged_reason,
        files=a.files,
        confidence=confidence,
        acceptance_criterion=merged_criterion,
    )


def _merge_by_primary_file(tasks: list[Task]) -> list[Task]:
    """Merge multiple file-attributed tasks pointing at the same primary file.

    Repo-level tasks (files == []) pass through unchanged.
    """
    by_file: dict[str, Task] = {}
    repo_tasks: list[Task] = []

    for t in tasks:
        if not t.files:
            repo_tasks.append(t)
            continue
        key = t.files[0]
        if key not in by_file:
            by_file[key] = t
        else:
            by_file[key] = _merge_file_tasks(by_file[key], t)

    return list(by_file.values()) + repo_tasks


def _sort(tasks: list[Task]) -> list[Task]:
    """Stable ordering: priority -> confidence (desc) -> title."""
    return sorted(
        tasks,
        key=lambda t: (
            _PRIORITY_RANK.get(t.priority, 99),
            -t.confidence,
            t.title,
        ),
    )


def generate_all(
    *,
    current: RepoSnapshot,
    previous: RepoSnapshot | None,
    trend: TrendDelta,
    config: FluxConfig,
) -> list[Task]:
    """Run every generator and produce the merged, ordered task list."""
    all_tasks: list[Task] = []

    # 1. Hotspot tasks (file-attributed)
    all_tasks.extend(hotspot.generate(current=current, trend=trend, config=config))

    # 2. Bus factor tasks (file-attributed)
    all_tasks.extend(bus_factor.generate(current=current, trend=trend, config=config))

    # 3. PR flow tasks (repo-level)
    all_tasks.extend(pr_flow.generate(current=current, previous=previous, config=config))

    # 4. Issue backlog tasks (repo-level)
    all_tasks.extend(issue_backlog.generate(
        current=current, previous=previous, config=config,
    ))

    # 5. Health trend tasks (repo-level)
    all_tasks.extend(health_trend.generate(
        current=current, previous=previous, trend=trend, config=config,
    ))

    return _sort(_merge_by_primary_file(all_tasks))


__all__ = [
    "generate_all",
    "hotspot",
    "bus_factor",
    "pr_flow",
    "issue_backlog",
    "health_trend",
]
