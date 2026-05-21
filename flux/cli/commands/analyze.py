"""`flux analyze` — full analysis pipeline + human-readable output."""
from __future__ import annotations

import argparse
import sys

from flux.config import FluxConfig
from flux.cli.pipeline import parse_repo_arg, run_pipeline
from flux.output import (
    render_analyze, export_json_string, write_json,
)
from flux.ingestion import GitHubAPIError


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--repo", required=True, help="GitHub repo as 'owner/repo'")
    p.add_argument("--token", default=None, help="GitHub token (overrides GITHUB_TOKEN)")
    p.add_argument("--max-commits", type=int, default=None, help="Cap commits fetched")
    p.add_argument("--json", action="store_true", help="Also write JSON to output dir")
    p.add_argument("--output-dir", default=None, help="Directory for JSON exports")
    # AI is opt-out: enabled if ANTHROPIC_API_KEY is set, unless --no-ai is passed.
    p.add_argument(
        "--no-ai", action="store_true",
        help="Disable optional AI explanation layer even if ANTHROPIC_API_KEY is set",
    )


def run(args: argparse.Namespace) -> int:
    config = FluxConfig.from_env()
    if args.token:
        config.github_token = args.token
    if args.max_commits:
        config.max_commits = args.max_commits
    if args.output_dir:
        from pathlib import Path
        config.output_dir = Path(args.output_dir)

    owner, repo = parse_repo_arg(args.repo)

    try:
        result = run_pipeline(
            owner=owner,
            repo=repo,
            config=config,
            enable_ai=not args.no_ai,
        )
    except GitHubAPIError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1

    render_analyze(
        repo=result.repo,
        current=result.history.current,
        previous=result.history.previous,
        trend=result.trend,
        tasks=result.tasks,
        ai_explanations=result.ai_explanations,
    )

    if args.json:
        payload = export_json_string(
            current=result.history.current,
            previous=result.history.previous,
            trend=result.trend,
            tasks=result.tasks,
            ai_explanations=result.ai_explanations,
        )
        path = write_json(payload, config.output_dir, f"{owner}_{repo}")
        print(f"  📄 JSON saved: {path}\n")

    return 0
