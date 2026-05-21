"""`flux tasks` — print just the recommended tasks."""
from __future__ import annotations

import argparse
import sys

from flux.config import FluxConfig
from flux.cli.pipeline import parse_repo_arg, run_pipeline
from flux.output import render_tasks_text, export_tasks_only
from flux.ingestion import GitHubAPIError


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--repo", required=True, help="GitHub repo as 'owner/repo'")
    p.add_argument("--json", action="store_true", help="Emit JSON to stdout")
    p.add_argument("--token", default=None, help="GitHub token (overrides GITHUB_TOKEN)")
    p.add_argument(
        "--ai", action="store_true",
        help="Enable optional AI acceptance criteria (requires ANTHROPIC_API_KEY)",
    )


def run(args: argparse.Namespace) -> int:
    config = FluxConfig.from_env()
    if args.token:
        config.github_token = args.token

    owner, repo = parse_repo_arg(args.repo)

    try:
        # AI is opt-in for `tasks`. Keeps the default JSON output stable and
        # script-friendly. Pass --ai to enrich each task with an acceptance
        # criterion (requires ANTHROPIC_API_KEY).
        result = run_pipeline(
            owner=owner, repo=repo, config=config, enable_ai=args.ai,
        )
    except GitHubAPIError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    if args.json:
        # Use enriched_tasks so the per-task acceptance_criterion is
        # inlined in the JSON output (no sidecar lookup needed by callers).
        print(export_tasks_only(result.enriched_tasks))
    else:
        render_tasks_text(result.enriched_tasks)

    return 0
