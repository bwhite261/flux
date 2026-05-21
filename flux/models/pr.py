"""Pull request data model."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class PullRequest:
    number: int
    title: str
    author: str
    state: str  # "open" | "closed"
    created_at: datetime
    merged_at: Optional[datetime] = None
    closed_at: Optional[datetime] = None
    labels: list[str] = field(default_factory=list)
    additions: int = 0
    deletions: int = 0

    @property
    def is_merged(self) -> bool:
        return self.merged_at is not None
