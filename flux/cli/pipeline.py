"""
Shared helpers for CLI commands.

Provides one place where:
  - the GitHub client is built
  - all data is fetched
  - history is constructed
  - tasks are generated
  - (optional) AI explanations are produced as additive metadata

Individual command files just call run_pipeline() and render the output
they care about.

The AI layer is strictly additive. `PipelineResult.history`, `.trend`,
and `.tasks` are byte-for-byte identical whether AI is enabled or not.
"""
from __future__ import annotations

import logging
import sys
from dataclasses import dataclass, field
from datetime import datetime, timezone, timedelta

from flux.config import FluxConfig
from flux.ingestion import (
    GitHubClient, GitHubAPIError, fetch_commits, fetch_prs, fetch_issues,
)
from flux.state import build_history, RepoHistory
from flux.analysis import compute_trend
from flux.intelligence import generate_tasks
from flux.models import Task, TrendDelta

logger = logging.getLogger("flux.pipeline")
from flux.ai import (
    AIExplainer, AIExplanations, EnrichedTask, attach_explanations_to_tasks,
)


@dataclass
class PipelineResult:
    repo: str
    history: RepoHistory
    trend: TrendDelta
    # Deterministic tasks — byte-identical with or without AI.
    tasks: list[Task]
    # AI explanations as a sidecar dict (kept for backward-compat with
    # earlier renderers).
    ai_explanations: AIExplanations = field(default_factory=AIExplanations.empty)
    # Tasks with AI acceptance criteria attached directly. Same length and
    # order as `tasks`; criteria are "" when AI is disabled or unavailable.
    enriched_tasks: list[EnrichedTask] = field(default_factory=list)


def parse_repo_arg(repo_arg: str) -> tuple[str, str]:
    parts = repo_arg.split("/")
    if len(parts) != 2 or not all(parts):
        print(f"error: --repo must be 'owner/repo' (got: {repo_arg})", file=sys.stderr)
        sys.exit(2)
    return parts[0], parts[1]


def run_pipeline(
    *,
    owner: str,
    repo: str,
    config: FluxConfig,
    now: datetime | None = None,
    enable_ai: bool = True,
) -> PipelineResult:
    """Run the full pipeline: ingest → state → analysis → intelligence → (optional) AI.

    The AI step is strictly post-processing. It runs only if:
      - `enable_ai=True` (default), AND
      - `ANTHROPIC_API_KEY` is set in the environment

    If AI is skipped or fails, deterministic outputs are unchanged and
    `result.ai_explanations` is an empty AIExplanations instance.
    """
    client = GitHubClient(config)

    # Only fetch commits since the start of the previous window — we never
    # need older data for MVP2.
    now = now or datetime.now(tz=timezone.utc)
    fetch_since = now - timedelta(days=config.window_days * 2 + 1)

    commits = fetch_commits(
        client, owner, repo,
        since=fetch_since,
        max_items=config.max_commits,
    )
    prs = fetch_prs(client, owner, repo, max_items=config.max_prs)
    issues = fetch_issues(client, owner, repo, max_items=config.max_issues)

    history = build_history(
        repo=f"{owner}/{repo}",
        commits=commits,
        prs=prs,
        issues=issues,
        config=config,
        now=now,
    )

    trend = compute_trend(history.current, history.previous)
    tasks = generate_tasks(
        current=history.current,
        previous=history.previous,
        trend=trend,
        config=config,
    )

    # ---- Optional AI explanation layer ---------------------------------
    # Strictly additive. Operates ONLY on deterministic outputs above.
    # NEVER feeds back into ingestion / state / analysis / intelligence.
    ai_explanations = AIExplanations.empty()
    if enable_ai:
        explainer = AIExplainer(
            max_hotspot_explanations=config.ai_max_hotspots,
            max_task_criteria=config.ai_max_tasks,
        )  # auto-detects ANTHROPIC_API_KEY
        if explainer.enabled:
            ai_explanations = explainer.explain(
                snapshot=history.current,
                trend=trend,
                tasks=tasks,
            )
        else:
            # Emitted exactly once per run when ANTHROPIC_API_KEY is absent.
            logger.info("no API key found, continuing without AI layer")

    # Attach AI explanations to each task (additive). When AI is disabled,
    # every criterion is "" — same length, same order, deterministic.
    enriched_tasks = attach_explanations_to_tasks(tasks, ai_explanations)

    return PipelineResult(
        repo=f"{owner}/{repo}",
        history=history,
        trend=trend,
        tasks=tasks,
        ai_explanations=ai_explanations,
        enriched_tasks=enriched_tasks,
    )
