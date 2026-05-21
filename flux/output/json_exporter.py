"""Structured JSON output of analysis results."""
from __future__ import annotations

import json
from dataclasses import asdict
from datetime import datetime
from pathlib import Path
from typing import Optional, Union

from flux.models import RepoSnapshot, TrendDelta, Task
from flux.ai import AIExplanations, EnrichedTask


class _FluxJSONEncoder(json.JSONEncoder):
    def default(self, obj):
        if isinstance(obj, datetime):
            return obj.isoformat()
        if isinstance(obj, (set, frozenset)):
            return sorted(obj)
        return super().default(obj)


def _snapshot_dict(snap: RepoSnapshot) -> dict:
    return {
        "repo": snap.repo,
        "start_date": snap.start_date,
        "end_date": snap.end_date,
        "total_commits": snap.total_commits,
        "total_prs": snap.total_prs,
        "total_issues": snap.total_issues,
        "health_score": snap.health_score,
        "files": {
            path: {
                "path": fm.path,
                "commit_count": fm.commit_count,
                "churn": fm.churn,
                "contributors": sorted(fm.contributors),
                "last_modified": fm.last_modified,
                "risk_score": fm.risk_score,
            }
            for path, fm in snap.files.items()
        },
        "contributors": {
            name: asdict(cm) for name, cm in snap.contributors.items()
        },
    }


def export_json_dict(
    *,
    current: RepoSnapshot,
    previous: RepoSnapshot,
    trend: TrendDelta,
    tasks: list[Task],
    ai_explanations: Optional[AIExplanations] = None,
) -> dict:
    """Build the structured JSON payload (does not write to disk).

    `ai_explanations` is strictly additive. When None or empty, the JSON
    contains the same deterministic data plus an empty `ai_explanations`
    field. Consumers can safely ignore this field.
    """
    payload = {
        "repo": current.repo,
        "current": _snapshot_dict(current),
        "previous": _snapshot_dict(previous),
        "trend": asdict(trend),
        "tasks": [asdict(t) for t in tasks],
        "ai_explanations": (
            asdict(ai_explanations) if ai_explanations is not None
            else asdict(AIExplanations.empty())
        ),
    }
    return payload


def export_json_string(
    *,
    current: RepoSnapshot,
    previous: RepoSnapshot,
    trend: TrendDelta,
    tasks: list[Task],
    ai_explanations: Optional[AIExplanations] = None,
    indent: int = 2,
) -> str:
    payload = export_json_dict(
        current=current, previous=previous, trend=trend, tasks=tasks,
        ai_explanations=ai_explanations,
    )
    return json.dumps(payload, indent=indent, cls=_FluxJSONEncoder)


def export_tasks_only(
    tasks: Union[list[Task], list[EnrichedTask]],
    *,
    ai_explanations: Optional[AIExplanations] = None,
    indent: int = 2,
) -> str:
    """Render a list of tasks (or EnrichedTasks) as JSON.

    `acceptance_criterion` is always present on the output. It's a
    deterministic contract field now. Resolution priority:
      1. EnrichedTask.acceptance_criterion (AI or deterministic, whichever set)
      2. ai_explanations sidecar lookup (legacy path for plain Task lists)
      3. Task.acceptance_criterion (deterministic default)

    For EnrichedTask inputs, an additional `criterion_source` field is
    emitted ("ai" | "deterministic" | "none") so consumers can tell where
    the criterion came from.
    """
    items: list[dict] = []
    for t in tasks:
        if isinstance(t, EnrichedTask):
            item = asdict(t.task)
            # The wrapper's resolved criterion wins over the underlying
            # Task default (which is what AI replaces).
            item["acceptance_criterion"] = t.acceptance_criterion
            item["criterion_source"] = t.criterion_source
        else:
            item = asdict(t)
            # Legacy path: Task only, optional sidecar
            if ai_explanations:
                ac = ai_explanations.task_acceptance_criteria.get(t.title)
                if ac:
                    item["acceptance_criterion"] = ac
        items.append(item)
    return json.dumps(items, indent=indent, cls=_FluxJSONEncoder)


def write_json(content: str, output_dir: Path, slug: str) -> Path:
    output_dir.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    path = output_dir / f"flux_{slug.replace('/', '_')}_{ts}.json"
    path.write_text(content, encoding="utf-8")
    return path
