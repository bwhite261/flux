"""Commit data model."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Commit:
    sha: str
    message: str
    author: str
    timestamp: datetime
    files_changed: list[str] = field(default_factory=list)
    additions: int = 0       # commit-level total (kept for backward compat)
    deletions: int = 0       # commit-level total
    # Per-file additions/deletions from the GitHub commit detail API.
    # Keyed by filename. Populated during enrichment; empty for un-enriched
    # commits. This is the source of truth for per-file churn.
    file_stats: dict[str, tuple[int, int]] = field(default_factory=dict)
    # e.g. {"src/auth.py": (120, 30), "src/utils.py": (45, 10)}

    @property
    def churn(self) -> int:
        """Commit-level total churn (all files). Used as a fallback when
        per-file stats are unavailable."""
        return self.additions + self.deletions

    def file_churn(self, path: str) -> int:
        """Return the churn (additions + deletions) for a specific file.

        If per-file stats are available (enriched commit), returns the exact
        per-file value. If not (un-enriched commit), falls back to dividing
        the commit total evenly across files (an imperfect estimate, but
        better than crediting the full commit total to every file).
        """
        if path in self.file_stats:
            adds, dels = self.file_stats[path]
            return adds + dels
        # Fallback: divide commit total evenly
        n = max(1, len(self.files_changed))
        return self.churn // n
