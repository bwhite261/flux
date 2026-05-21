"""
`flux check`. CI-friendly health gate.

Exit code 0 if health ≥ threshold, exit code 1 otherwise.
"""
from __future__ import annotations

import argparse
import sys

from flux.config import FluxConfig
from flux.cli.pipeline import parse_repo_arg, run_pipeline
from flux.output import evaluate, format_ci_message, exit_code
from flux.ingestion import GitHubAPIError


def add_arguments(p: argparse.ArgumentParser) -> None:
    p.add_argument("--repo", required=True, help="GitHub repo as 'owner/repo'")
    p.add_argument("--threshold", type=float, default=60.0,
                   help="Minimum acceptable health score (default: 60)")
    p.add_argument("--token", default=None, help="GitHub token (overrides GITHUB_TOKEN)")


def run(args: argparse.Namespace) -> int:
    config = FluxConfig.from_env()
    if args.token:
        config.github_token = args.token

    owner, repo = parse_repo_arg(args.repo)

    try:
        # AI explanations are deliberately skipped here. `flux check` is a
        # CI gate, not an explanation tool. Skipping AI keeps it fast and
        # avoids pulling in the API key requirement for CI runs.
        result = run_pipeline(owner=owner, repo=repo, config=config, enable_ai=False)
    except GitHubAPIError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2  # different from FAIL, as this is a tool error, not a health failure

    passed = evaluate(current=result.history.current, threshold=args.threshold)
    msg = format_ci_message(
        repo=result.repo,
        current=result.history.current,
        trend=result.trend,
        threshold=args.threshold,
        passed=passed,
    )
    print(msg)
    return exit_code(passed)
