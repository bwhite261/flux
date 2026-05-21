"""
AI explanation container.

This is the ONLY thing the AI layer produces. It is consumed by the output
layer for richer rendering, but it never feeds back into ingestion, state,
analysis, or intelligence.

The container is independent of the deterministic outputs. Code that uses
deterministic outputs continues to work whether or not AIExplanations is
attached anywhere.
"""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass(frozen=True)
class AIExplanations:
    """Explanations attached as additive metadata.

    Empty dicts and empty strings indicate "no AI output", never errors.
    """
    repo_summary: str = ""
    # file path -> 1-2 sentence explanation
    hotspot_explanations: dict[str, str] = field(default_factory=dict)
    # task title -> 1-sentence acceptance criterion
    task_acceptance_criteria: dict[str, str] = field(default_factory=dict)

    @property
    def is_empty(self) -> bool:
        return (
            not self.repo_summary
            and not self.hotspot_explanations
            and not self.task_acceptance_criteria
        )

    @classmethod
    def empty(cls) -> "AIExplanations":
        """Sentinel: returned when AI is disabled or unavailable."""
        return cls()
