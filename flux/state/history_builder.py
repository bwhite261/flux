"""
History builder.

Given the raw fetched data, produces TWO snapshots:
  - current   (last 30 days)
  - previous  (30-60 days ago)

This is the time-aware backbone of MVP2.
"""
from __future__ import annotations

from datetime import datetime, timezone, timedelta
from dataclasses import dataclass

from flux.config import FluxConfig
from flux.models import Commit, PullRequest, Issue, RepoSnapshot
from flux.analysis import run_analysis
from flux.state.repo_snapshot import (
    build_snapshot, filter_commits, filter_prs, filter_issues,
)


@dataclass(frozen=True)
class RepoHistory:
    """Container for the two windowed snapshots that drive trend analysis."""
    current: RepoSnapshot
    previous: RepoSnapshot

    @property
    def has_previous_data(self) -> bool:
        return self.previous.total_commits > 0


def build_history(
    *,
    repo: str,
    commits: list[Commit],
    prs: list[PullRequest],
    issues: list[Issue],
    config: FluxConfig,
    now: datetime | None = None,
) -> RepoHistory:
    """Build the current + previous 30-day snapshots."""
    now = now or datetime.now(tz=timezone.utc)
    window = timedelta(days=config.window_days)

    current_start = now - window
    current_end = now
    previous_start = now - window * 2
    previous_end = current_start

    # ---- current window
    cur_commits = filter_commits(commits, current_start, current_end)
    cur_prs = filter_prs(prs, current_start, current_end)
    cur_issues = filter_issues(issues, current_start, current_end)
    cur_analysis = run_analysis(cur_commits, config)
    current = build_snapshot(
        repo=repo,
        start_date=current_start,
        end_date=current_end,
        commits=cur_commits,
        prs=cur_prs,
        issues=cur_issues,
        analysis=cur_analysis,
        all_prs=prs,
        all_issues=issues,
    )

    # ---- previous window
    prev_commits = filter_commits(commits, previous_start, previous_end)
    prev_prs = filter_prs(prs, previous_start, previous_end)
    prev_issues = filter_issues(issues, previous_start, previous_end)
    prev_analysis = run_analysis(prev_commits, config)
    previous = build_snapshot(
        repo=repo,
        start_date=previous_start,
        end_date=previous_end,
        commits=prev_commits,
        prs=prev_prs,
        issues=prev_issues,
        analysis=prev_analysis,
        all_prs=prs,
        all_issues=issues,
    )

    return RepoHistory(current=current, previous=previous)
