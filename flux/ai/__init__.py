"""
Optional AI explanation layer for Flux.

Strictly additive:
  - operates only on already-computed deterministic outputs
  - never influences scoring, risk, hotspots, or task generation
  - returns AIExplanations.empty() when ANTHROPIC_API_KEY is not set
  - silently skips any individual explanation that fails
"""
from .client import AnthropicClient
from .explanations import AIExplanations
from .explainer import AIExplainer, is_enabled
from .enriched_task import EnrichedTask, attach_explanations_to_tasks

__all__ = [
    "AnthropicClient",
    "AIExplanations",
    "AIExplainer",
    "is_enabled",
    "EnrichedTask",
    "attach_explanations_to_tasks",
]
