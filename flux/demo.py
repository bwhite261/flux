"""
End-to-end MVP2 demo. No GitHub required.

Builds a realistic two-window synthetic repo:
  - previous window: foo.py was the hotspot, lots of contributors
  - current window: NEW hotspots emerged (auth.py, billing.py), health declining

If ANTHROPIC_API_KEY is set in your environment, the full AI layer runs and
you'll see AI Summary, hotspot explanations, and task acceptance criteria.
If not, the deterministic output runs unchanged.

Usage:
    python -m flux.demo
    ANTHROPIC_API_KEY=sk-ant-... python -m flux.demo

Flux MVP2 — https://github.com/bwhite261/flux
Created by Braden White (bwhite261)
"""
from __future__ import annotations

import os
import sys
from datetime import datetime, timezone, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from flux.config import FluxConfig
from flux.models import Commit, PullRequest, Issue
from flux.cli.pipeline import run_pipeline
from flux.output import render_analyze, export_json_string, write_json


def synthetic_data():
    now = datetime.now(tz=timezone.utc)

    # ---- Previous window (30-55 days ago): foo.py was hot, lots of contributors
    previous_commits = []
    for i in range(40):
        adds = 30 + (i % 20)
        dels = 8 + (i % 10)
        if i % 2 == 0:
            files = ["src/foo.py", "src/utils.py"]
            # foo.py gets 70% of the churn, utils.py gets 30%
            foo_adds = int(adds * 0.7)
            foo_dels = int(dels * 0.7)
            util_adds = adds - foo_adds
            util_dels = dels - foo_dels
            file_stats = {
                "src/foo.py": (foo_adds, foo_dels),
                "src/utils.py": (util_adds, util_dels),
            }
        else:
            files = ["src/foo.py"]
            file_stats = {"src/foo.py": (adds, dels)}

        previous_commits.append(Commit(
            sha=f"prev{i:03d}",
            message="feat: add report",
            author=f"user{i % 5}",
            timestamp=now - timedelta(days=35 + (i % 18)),
            files_changed=files,
            additions=adds,
            deletions=dels,
            file_stats=file_stats,
        ))

    # ---- Current window (5-25 days ago): new hotspots, fewer contributors
    current_commits = []

    # auth.py -> solo author, high churn, brand new hotspot
    for i in range(15):
        adds = 80 + i * 5
        dels = 20 + i * 2
        current_commits.append(Commit(
            sha=f"cura{i:03d}",
            message="fix: auth flow",
            author="alice",
            timestamp=now - timedelta(days=5 + (i % 20)),
            files_changed=["src/auth.py"],
            additions=adds,
            deletions=dels,
            file_stats={"src/auth.py": (adds, dels)},
        ))

    # billing.py -> solo author, high churn, brand new hotspot
    for i in range(10):
        adds = 50 + i * 3
        dels = 10
        current_commits.append(Commit(
            sha=f"curb{i:03d}",
            message="feat: billing",
            author="bob",
            timestamp=now - timedelta(days=8 + (i % 15)),
            files_changed=["src/billing.py"],
            additions=adds,
            deletions=dels,
            file_stats={"src/billing.py": (adds, dels)},
        ))

    # foo.py still has some activity
    for i in range(5):
        current_commits.append(Commit(
            sha=f"curf{i:03d}",
            message="chore: tidy",
            author="alice",
            timestamp=now - timedelta(days=10 + i),
            files_changed=["src/foo.py"],
            additions=10,
            deletions=3,
            file_stats={"src/foo.py": (10, 3)},
        ))

    commits = current_commits + previous_commits

    prs = [
        PullRequest(
            number=i + 1,
            title=f"PR #{i + 1}",
            author="alice",
            state="closed",
            created_at=now - timedelta(days=10 + i),
            merged_at=now - timedelta(days=9 + i),
        )
        for i in range(8)
    ]

    issues = [
        Issue(
            number=100 + i,
            title=f"Issue {i}",
            author="bob",
            state="open" if i % 3 else "closed",
            created_at=now - timedelta(days=20 + i),
            closed_at=None if i % 3 else now - timedelta(days=10),
        )
        for i in range(12)
    ]

    return commits, prs, issues


def main():
    config = FluxConfig()
    config.output_dir = Path("/tmp/flux2_demo")

    ai_enabled = bool(os.getenv("ANTHROPIC_API_KEY"))
    if ai_enabled:
        print("  ✓ ANTHROPIC_API_KEY detected — AI insights enabled\n")
    else:
        print("  ℹ  No ANTHROPIC_API_KEY — running deterministic output only\n"
              "     Set ANTHROPIC_API_KEY=sk-ant-... to enable AI insights\n")

    commits, prs, issues = synthetic_data()

    with patch("flux.cli.pipeline.fetch_commits", return_value=commits), \
         patch("flux.cli.pipeline.fetch_prs", return_value=prs), \
         patch("flux.cli.pipeline.fetch_issues", return_value=issues), \
         patch("flux.cli.pipeline.GitHubClient"):
        result = run_pipeline(
            owner="acme",
            repo="payments",
            config=config,
            enable_ai=ai_enabled,
        )

    render_analyze(
        repo=result.repo,
        current=result.history.current,
        previous=result.history.previous,
        trend=result.trend,
        tasks=result.tasks,
        ai_explanations=result.ai_explanations,
    )

    payload = export_json_string(
        current=result.history.current,
        previous=result.history.previous,
        trend=result.trend,
        tasks=result.tasks,
        ai_explanations=result.ai_explanations,
    )
    path = write_json(payload, config.output_dir, "acme_payments")
    print(f"  📄 JSON saved: {path}\n")


if __name__ == "__main__":
    main()
