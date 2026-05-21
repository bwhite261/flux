"""
AI explainer -> single public entry point of the AI layer.

CONTRACT (strict):
  - Takes ONLY deterministic outputs (snapshot, trend, tasks) as input.
  - Produces an AIExplanations object as additive metadata.
  - NEVER mutates any input. NEVER influences scores or task decisions.
  - If `ANTHROPIC_API_KEY` is not set, returns AIExplanations.empty()
    immediately without making any network calls.
  - Any failure during enrichment (network, parse, timeout) silently
    yields an empty string for that explanation. The caller is unaffected.
"""
from __future__ import annotations

import logging
import os
from typing import Optional

from flux.models import RepoSnapshot, TrendDelta, Task

from .client import AnthropicClient
from .explanations import AIExplanations
from .prompts import (
    build_repo_summary_prompt,
    build_hotspot_explanation_prompt,
    build_task_acceptance_criteria_prompt,
)

logger = logging.getLogger("flux.ai.explainer")


# Hard caps to keep the AI layer cheap and bounded. Should no surprises in cost or latency.
# Can be overridden via the AIExplainer constructor.
_MAX_HOTSPOT_EXPLANATIONS = 5
_MAX_TASK_CRITERIA = 10


def is_enabled(api_key: Optional[str] = None) -> bool:
    """Single source of truth for whether AI is available."""
    key = api_key if api_key is not None else os.getenv("ANTHROPIC_API_KEY", "")
    return bool(key)


class AIExplainer:
    """
    Optional post-processing explainer.

    Construct once with deterministic outputs already in hand:

        explainer = AIExplainer(api_key=os.getenv("ANTHROPIC_API_KEY"))
        explanations = explainer.explain(
            snapshot=current_snapshot,
            trend=trend,
            tasks=tasks,
        )

    If `api_key` is empty/None, `.explain()` returns AIExplanations.empty()
    without performing any network calls. The deterministic pipeline is
    completely unaffected by this layer.
    """

    def __init__(
        self,
        *,
        api_key: Optional[str] = None,
        client: Optional[AnthropicClient] = None,
        max_hotspot_explanations: int = _MAX_HOTSPOT_EXPLANATIONS,
        max_task_criteria: int = _MAX_TASK_CRITERIA,
    ):
        # Resolve the key once. After this, `self.enabled` is the only thing
        # the rest of the class needs to check.
        resolved_key = api_key if api_key is not None else os.getenv("ANTHROPIC_API_KEY", "")
        self.enabled = bool(resolved_key)

        # Allow injecting a client for tests; otherwise build one only if enabled.
        if client is not None:
            self._client = client
        elif self.enabled:
            self._client = AnthropicClient(api_key=resolved_key)
        else:
            self._client = None

        self._max_hotspot_explanations = max_hotspot_explanations
        self._max_task_criteria = max_task_criteria

    # ---------------------------------------------------------------- #
    # Public entry point
    # ---------------------------------------------------------------- #

    def explain(
        self,
        *,
        snapshot: RepoSnapshot,
        trend: TrendDelta,
        tasks: list[Task],
    ) -> AIExplanations:
        """
        Produce AI explanations for already-computed deterministic outputs.

        Inputs are NEVER mutated. Output is always an `AIExplanations`
        instance — empty if AI is disabled.
        """
        if not self.enabled or self._client is None:
            return AIExplanations.empty()

        logger.info("AI explanation layer running …")

        repo_summary = self._safe_complete(
            build_repo_summary_prompt(snapshot=snapshot, trend=trend)
        )

        hotspot_explanations: dict[str, str] = {}
        # Explain only the top N hotspots. Bounded for cost/latency.
        top_hotspots = snapshot.hotspots(self._max_hotspot_explanations)
        for fm in top_hotspots:
            text = self._safe_complete(build_hotspot_explanation_prompt(fm))
            if text:
                hotspot_explanations[fm.path] = text

        task_criteria: dict[str, str] = {}
        for task in tasks[: self._max_task_criteria]:
            text = self._safe_complete(build_task_acceptance_criteria_prompt(task))
            if text:
                task_criteria[task.title] = text

        result = AIExplanations(
            repo_summary=repo_summary,
            hotspot_explanations=hotspot_explanations,
            task_acceptance_criteria=task_criteria,
        )
        logger.info(
            "AI explanations: repo_summary=%s, hotspots=%d, tasks=%d",
            "yes" if repo_summary else "no",
            len(hotspot_explanations),
            len(task_criteria),
        )
        return result

    # ---------------------------------------------------------------- #
    # Internal helpers
    # ---------------------------------------------------------------- #

    def _safe_complete(self, prompt: str) -> str:
        """Wrap client.complete to guarantee no exceptions ever escape."""
        if self._client is None:
            return ""
        try:
            return self._client.complete(prompt)
        except Exception as exc:  # should never happen, but just in case:
            logger.warning("Unexpected error during AI completion: %s", exc)
            return ""
