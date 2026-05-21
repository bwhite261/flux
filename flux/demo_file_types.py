"""
Demonstrates the file-type weighting fix.

Builds a synthetic repo where:
  - src/auth.py:        modest churn      → should be CRITICAL/HIGH risk
  - assets/hero.png:    massive churn     → must NOT be high/critical
  - package-lock.json:  large churn       → must NOT be critical
  - node_modules/x.js:  any churn         → must be IGNORED entirely

Run:
    python flux/demo_file_types.py
"""
from __future__ import annotations

import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from flux.config import FluxConfig
from flux.cli.pipeline import run_pipeline
from flux.models import Commit
from flux.output import render_analyze


def synthetic():
    now = datetime.now(tz=timezone.utc)

    commits: list[Commit] = []

    # CODE — 10 commits, ~150 churn each
    for i in range(10):
        commits.append(Commit(
            sha=f"py{i:03d}", message="feat", author="alice",
            timestamp=now - timedelta(days=5 + i),
            files_changed=["src/auth.py"],
            additions=120, deletions=30,
        ))

    # ASSET — same window, MASSIVE churn (think binary diffs of an image)
    for i in range(8):
        commits.append(Commit(
            sha=f"img{i:03d}", message="art", author="bob",
            timestamp=now - timedelta(days=5 + i),
            files_changed=["assets/hero.png"],
            additions=8000, deletions=200,
        ))

    # CONFIG — 6 commits, large churn (lockfile noise)
    for i in range(6):
        commits.append(Commit(
            sha=f"lock{i:03d}", message="chore: deps", author="alice",
            timestamp=now - timedelta(days=5 + i),
            files_changed=["package-lock.json"],
            additions=2000, deletions=500,
        ))

    # IGNORED — should never appear in the report
    for i in range(4):
        commits.append(Commit(
            sha=f"nm{i:03d}", message="vendor", author="bob",
            timestamp=now - timedelta(days=5 + i),
            files_changed=["node_modules/lodash/index.js", "dist/bundle.js"],
            additions=5000, deletions=1000,
        ))

    return commits


def main():
    config = FluxConfig()
    config.output_dir = Path("/tmp/flux2_filetype_demo")
    commits = synthetic()

    with patch("flux.cli.pipeline.fetch_commits", return_value=commits), \
         patch("flux.cli.pipeline.fetch_prs", return_value=[]), \
         patch("flux.cli.pipeline.fetch_issues", return_value=[]), \
         patch("flux.cli.pipeline.GitHubClient"):
        result = run_pipeline(
            owner="acme", repo="filetype-demo", config=config, enable_ai=False,
        )

    render_analyze(
        repo=result.repo,
        current=result.history.current,
        previous=result.history.previous,
        trend=result.trend,
        tasks=result.tasks,
        ai_explanations=result.ai_explanations,
    )

    # Quick contract check
    files = result.history.current.files
    print("\n--- file-type weighting check ---")
    print(f"  src/auth.py present:         {'src/auth.py' in files}")
    print(f"  assets/hero.png present:     {'assets/hero.png' in files}")
    print(f"  package-lock.json present:   {'package-lock.json' in files}")
    print(f"  node_modules path filtered:  "
          f"{not any('node_modules' in p for p in files)}")
    print(f"  dist/ path filtered:         "
          f"{not any(p.startswith('dist/') for p in files)}")


if __name__ == "__main__":
    main()
