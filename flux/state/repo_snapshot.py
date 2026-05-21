"""
Repo snapshot builder.

Constructs an immutable RepoSnapshot from raw GitHub data + analysis output.
Snapshots are the boundary between raw fetch data and the rest of the system.
Nothing downstream of this should ever touch raw GitHub responses.
"""
from __future__ import annotations

from collections import Counter
from datetime import datetime, timezone

from flux.models import (
    Commit, PullRequest, Issue,
    RepoSnapshot, FileMetrics, ContributorMetrics,
    PRMetrics, IssueMetrics,
)
from flux.analysis import AnalysisResult


def _filter_window(
    items: list,
    start: datetime,
    end: datetime,
    timestamp_attr: str,
) -> list:
    """Generic time-window filter. Inclusive of both bounds."""
    out = []
    for item in items:
        ts = getattr(item, timestamp_attr)
        if ts is None:
            continue
        ts_utc = ts.astimezone(timezone.utc) if ts.tzinfo else ts.replace(tzinfo=timezone.utc)
        if start <= ts_utc <= end:
            out.append(item)
    return out


def filter_commits(commits: list[Commit], start: datetime, end: datetime) -> list[Commit]:
    return _filter_window(commits, start, end, "timestamp")


def filter_prs(prs: list[PullRequest], start: datetime, end: datetime) -> list[PullRequest]:
    return _filter_window(prs, start, end, "created_at")


def filter_issues(issues: list[Issue], start: datetime, end: datetime) -> list[Issue]:
    return _filter_window(issues, start, end, "created_at")


def _hours_between(later: datetime, earlier: datetime) -> float:
    """Compute hour delta, handling tz-aware/naive mismatches gracefully."""
    if later.tzinfo is None:
        later = later.replace(tzinfo=timezone.utc)
    if earlier.tzinfo is None:
        earlier = earlier.replace(tzinfo=timezone.utc)
    return (later - earlier).total_seconds() / 3600.0


def _normalize(ts: datetime) -> datetime:
    """Ensure a datetime is timezone-aware (UTC)."""
    if ts.tzinfo is None:
        return ts.replace(tzinfo=timezone.utc)
    return ts


def _aggregate_pr_metrics(
    prs_in_window: list[PullRequest],
    all_prs: list[PullRequest],
    window_start: datetime,
    window_end: datetime,
) -> PRMetrics:
    """Compute PR aggregates.

    `prs_in_window` is PRs CREATED within [window_start, window_end].
    `all_prs` is the full unwindowed list, used to determine the open
    backlog at window_end (which may include PRs created earlier).
    """
    if not all_prs and not prs_in_window:
        return PRMetrics()

    ws = _normalize(window_start)
    we = _normalize(window_end)

    opened = len(prs_in_window)
    merged_count = sum(1 for p in prs_in_window if p.is_merged)
    closed_unmerged_count = sum(
        1 for p in prs_in_window
        if p.state == "closed" and not p.is_merged
    )

    # PRs still open at window_end (created at or before window_end, not merged
    # or closed by window_end).
    open_at_end = []
    for p in all_prs:
        if _normalize(p.created_at) > we:
            continue
        merged = p.merged_at is not None and _normalize(p.merged_at) <= we
        closed = p.closed_at is not None and _normalize(p.closed_at) <= we
        if not merged and not closed:
            open_at_end.append(p)

    # Avg time-to-merge for PRs that were both created AND merged in window
    merge_times = [
        _hours_between(p.merged_at, p.created_at)
        for p in prs_in_window
        if p.is_merged and p.merged_at is not None
    ]
    avg_merge_hours = sum(merge_times) / len(merge_times) if merge_times else 0.0

    open_ages = [_hours_between(window_end, p.created_at) for p in open_at_end]
    avg_open_age = sum(open_ages) / len(open_ages) if open_ages else 0.0
    max_open_age = max(open_ages) if open_ages else 0.0

    return PRMetrics(
        total=opened,
        opened=opened,
        merged=merged_count,
        closed_unmerged=closed_unmerged_count,
        open_at_window_end=len(open_at_end),
        avg_merge_hours=round(avg_merge_hours, 2),
        avg_open_age_hours=round(avg_open_age, 2),
        max_open_age_hours=round(max_open_age, 2),
    )


def _aggregate_issue_metrics(
    issues_in_window: list[Issue],
    all_issues: list[Issue],
    window_start: datetime,
    window_end: datetime,
) -> IssueMetrics:
    """Compute issue aggregates."""
    ws = _normalize(window_start)
    we = _normalize(window_end)

    opened = len(issues_in_window)

    # Issues whose `closed_at` falls inside [window_start, window_end].
    closed_in_window = sum(
        1 for i in all_issues
        if i.closed_at is not None and ws <= _normalize(i.closed_at) <= we
    )

    # Open at window end
    open_at_end = []
    for i in all_issues:
        if _normalize(i.created_at) > we:
            continue
        closed = i.closed_at is not None and _normalize(i.closed_at) <= we
        if not closed:
            open_at_end.append(i)

    open_ages = [_hours_between(window_end, i.created_at) for i in open_at_end]
    avg_open_age = sum(open_ages) / len(open_ages) if open_ages else 0.0
    max_open_age = max(open_ages) if open_ages else 0.0

    return IssueMetrics(
        total=opened,
        opened=opened,
        closed=closed_in_window,
        open_at_window_end=len(open_at_end),
        avg_open_age_hours=round(avg_open_age, 2),
        max_open_age_hours=round(max_open_age, 2),
    )


def build_snapshot(
    *,
    repo: str,
    start_date: datetime,
    end_date: datetime,
    commits: list[Commit],
    prs: list[PullRequest],
    issues: list[Issue],
    analysis: AnalysisResult,
    all_prs: list[PullRequest] | None = None,
    all_issues: list[Issue] | None = None,
) -> RepoSnapshot:
    """Build an immutable RepoSnapshot from windowed data + analysis output.

    `prs` / `issues` are the items CREATED in the window.
    `all_prs` / `all_issues` are the full unwindowed lists, used for
    accurate "open at window end" and "closed in window" counts.
    Both default to the windowed list for backward compatibility.
    """
    # --- file-level metrics
    files: dict[str, FileMetrics] = {}
    for path, agg in analysis.aggregates.items():
        files[path] = FileMetrics(
            path=path,
            commit_count=agg.commit_count,
            churn=agg.churn,
            contributors=frozenset(agg.contributors),
            last_modified=agg.last_modified,
            risk_score=round(analysis.risk_scores.get(path, 0.0), 4),
        )

    # --- contributor-level metrics
    commit_counts: Counter[str] = Counter()
    files_per_author: dict[str, set[str]] = {}
    for c in commits:
        commit_counts[c.author] += 1
        files_per_author.setdefault(c.author, set()).update(c.files_changed)

    contributors: dict[str, ContributorMetrics] = {}
    for name, count in commit_counts.items():
        contributors[name] = ContributorMetrics(
            name=name,
            commit_count=count,
            files_touched=len(files_per_author.get(name, set())),
        )

    # --- PR / issue aggregates
    pr_metrics = _aggregate_pr_metrics(
        prs_in_window=prs,
        all_prs=all_prs if all_prs is not None else prs,
        window_start=start_date,
        window_end=end_date,
    )
    issue_metrics = _aggregate_issue_metrics(
        issues_in_window=issues,
        all_issues=all_issues if all_issues is not None else issues,
        window_start=start_date,
        window_end=end_date,
    )

    return RepoSnapshot(
        repo=repo,
        start_date=start_date,
        end_date=end_date,
        total_commits=len(commits),
        total_prs=len(prs),
        total_issues=len(issues),
        files=files,
        contributors=contributors,
        health_score=analysis.health_score,
        pr_metrics=pr_metrics,
        issue_metrics=issue_metrics,
    )
