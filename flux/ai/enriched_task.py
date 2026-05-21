"""
EnrichedTask = Task plus its (AI-generated or deterministic) acceptance criterion.

This wrapper lives in the AI package because it's the join point between
the deterministic intelligence layer and the optional AI explanation layer.
The deterministic core never produces or consumes EnrichedTask. It works
exclusively with the immutable `Task` dataclass from `flux.models`.

Acceptance criterion resolution:
  1. AI-generated criterion if available (highest priority)
  2. Deterministic criterion from Task.acceptance_criterion ( -> always present
     for generator tasks)
  3. Empty string only if neither is set

This guarantees every task has a verifiable acceptance criterion, even
when the AI layer is disabled or fails.
"""
from __future__ import annotations

from dataclasses import dataclass

from flux.models import Task

from .explanations import AIExplanations


@dataclass(frozen=True)
class EnrichedTask:
    task: Task
    # The criterion that the renderer should display. Resolved by
    # `attach_explanations_to_tasks` from AI output or the task's
    # deterministic default.
    acceptance_criterion: str = ""
    # Tracks where `acceptance_criterion` came from so renderers and
    # tests can distinguish AI-generated vs deterministic output.
    criterion_source: str = "none"  # "ai" | "deterministic" | "none"

    # Convenience pass-through accessors so render code can treat an
    # EnrichedTask much like a Task (e.g. `et.title`, `et.priority`).
    @property
    def title(self) -> str:
        return self.task.title

    @property
    def priority(self) -> str:
        return self.task.priority

    @property
    def reason(self) -> str:
        return self.task.reason

    @property
    def files(self) -> list[str]:
        return self.task.files

    @property
    def confidence(self) -> float:
        return self.task.confidence

    @property
    def has_ai_criterion(self) -> bool:
        """True only when the criterion came from the AI layer.

        Returns False when the criterion came from the deterministic default
        even if it's non-empty. Lets renderers style AI output differently.
        """
        return self.criterion_source == "ai"


def attach_explanations_to_tasks(
    tasks: list[Task],
    explanations: AIExplanations,
) -> list[EnrichedTask]:
    """Pair each Task with the best available acceptance criterion.

    Resolution priority per task:
      1. AI criterion from `explanations.task_acceptance_criteria[task.title]`
      2. Task's deterministic criterion (`task.acceptance_criterion`)
      3. Empty string

    Order is preserved and original Task objects are never mutated.
    """
    out: list[EnrichedTask] = []
    for t in tasks:
        ai_criterion = explanations.task_acceptance_criteria.get(t.title, "")
        if ai_criterion:
            criterion = ai_criterion
            source = "ai"
        elif t.acceptance_criterion:
            criterion = t.acceptance_criterion
            source = "deterministic"
        else:
            criterion = ""
            source = "none"

        out.append(EnrichedTask(
            task=t,
            acceptance_criterion=criterion,
            criterion_source=source,
        ))
    return out
