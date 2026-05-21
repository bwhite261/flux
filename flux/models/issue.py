"""Issue data model."""
from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Optional


@dataclass
class Issue:
    number: int
    title: str
    author: str
    state: str  # "open" | "closed"
    created_at: datetime
    closed_at: Optional[datetime] = None
    labels: list[str] = field(default_factory=list)
    body: str = ""
