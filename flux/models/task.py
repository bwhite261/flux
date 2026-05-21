"""Task data model. Output of the deterministic intelligence layer."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class Task:
    title: str
    priority: str  # "critical" | "high" | "medium" | "low"
    reason: str
    files: list[str] = field(default_factory=list)
    confidence: float = 0.0
    # Deterministic acceptance criterion. Set by each generator using the
    # templates in `intelligence.reasoning`. Always populated for deterministic
    # tasks so output is verifiable even when AI enrichment is disabled.
    acceptance_criterion: str = ""
