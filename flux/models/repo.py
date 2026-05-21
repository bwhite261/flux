"""
RepoSnapshot model. The central, IMMUTABLE view of a repository
during a specific time window. Snapshots never mix raw GitHub data
with derived metrics.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass(frozen=True)
class FileMetrics:
    path: str
    commit_count: int
    churn: int
    contributors: frozenset[str]
    last_modified: datetime
    risk_score: float


@dataclass(frozen=True)
class ContributorMetrics:
    name: str
    commit_count: int
    files_touched: int


@dataclass(frozen=True)
class PRMetrics:
    """Aggregated pull-request statistics for a window.

    No raw GitHub objects are stored. Only the derived counts and stats
    the intelligence layer needs.
    """
    total: int = 0
    opened: int = 0          # PRs created in this window
    merged: int = 0          # PRs merged in this window
    closed_unmerged: int = 0 # PRs closed without merging in this window
    open_at_window_end: int = 0  # still-open PRs at the end of the window
    avg_merge_hours: float = 0.0     # mean time-to-merge for merged PRs (hours)
    avg_open_age_hours: float = 0.0  # mean age of still-open PRs (hours)
    max_open_age_hours: float = 0.0  # oldest still-open PR (hours)

    @property
    def merge_rate(self) -> float:
        """Fraction of PRs created in the window that were merged."""
        if self.opened == 0:
            return 0.0
        return self.merged / self.opened


@dataclass(frozen=True)
class IssueMetrics:
    """Aggregated issue statistics for a window."""
    total: int = 0
    opened: int = 0          # issues created in this window
    closed: int = 0          # issues closed in this window
    open_at_window_end: int = 0  # still-open at end of window
    avg_open_age_hours: float = 0.0  # mean age of still-open issues
    max_open_age_hours: float = 0.0

    @property
    def net_backlog_change(self) -> int:
        """Positive value means backlog grew; negative means it shrank."""
        return self.opened - self.closed


@dataclass(frozen=True)
class RepoSnapshot:
    repo: str
    start_date: datetime
    end_date: datetime

    total_commits: int
    total_prs: int
    total_issues: int

    files: dict[str, FileMetrics]
    contributors: dict[str, ContributorMetrics]

    health_score: float

    # Structured PR/issue aggregates for non-hotspot task generators.
    # Default to empty so existing callers (tests, demos) continue to work.
    pr_metrics: PRMetrics = field(default_factory=PRMetrics)
    issue_metrics: IssueMetrics = field(default_factory=IssueMetrics)

    @property
    def hotspots_top_n(self) -> list[str]:
        """Top files ranked by (weighted_churn + commit_count) descending.

        Weighted churn = churn × file-type weight (CODE=1.0, CONFIG=0.5,
        ASSET=0.1, IGNORED files are dropped before the snapshot is built).
        Used by the trend engine to compute new/resolved hotspots.
        """
        # Local import to keep the model layer free of analysis-package
        # imports at module load time.
        from flux.analysis.file_type import file_type_weight

        return [
            path for path, _ in sorted(
                self.files.items(),
                key=lambda kv: kv[1].churn * file_type_weight(kv[0]) + kv[1].commit_count,
                reverse=True,
            )
        ]

    def hotspots(self, n: int = 10) -> list[FileMetrics]:
        return [
            self.files[p] for p in self.hotspots_top_n[:n]
        ]

    @property
    def avg_contributors_per_file(self) -> float:
        if not self.files:
            return 0.0
        return sum(len(f.contributors) for f in self.files.values()) / len(self.files)
