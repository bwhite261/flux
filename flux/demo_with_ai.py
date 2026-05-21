"""Visual check: render_analyze with a stubbed AI explainer attached."""
from __future__ import annotations

import sys
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).parent.parent))

from flux.config import FluxConfig
from flux.cli.pipeline import run_pipeline
from flux.output import render_analyze
from flux.demo import synthetic_data


class _StubClient:
    def complete(self, prompt: str) -> str:
        if prompt.startswith("Repository:"):
            return ("Health is declining sharply this period. The biggest risk is auth.py: "
                    "a single contributor is making large unreviewed changes to the auth flow. "
                    "Add reviewer requirements before more changes land.")
        if prompt.startswith("File: src/auth.py"):
            return ("Solo-authored file with 2235 lines of churn — extreme blast radius. "
                    "Add a CODEOWNERS entry and require two reviewers on auth changes.")
        if prompt.startswith("File: src/billing.py"):
            return ("New solo-author hotspot. Pair with a second engineer on the next billing change.")
        if prompt.startswith("File: src/foo.py"):
            return ("Lower-risk now that contributor diversity has dropped. Monitor.")
        if prompt.startswith("Sprint task:") and "auth" in prompt:
            return "Require a CODEOWNERS-enforced second reviewer on every auth.py change."
        if prompt.startswith("Sprint task:") and "billing" in prompt:
            return "Pair-program the next 3 billing.py changes with a second engineer."
        return ""


def main():
    config = FluxConfig()
    config.output_dir = Path("/tmp/flux2_demo_ai")
    commits, prs, issues = synthetic_data()

    # Patch fetchers + force AI on with a stubbed client
    with patch("flux.cli.pipeline.fetch_commits", return_value=commits), \
         patch("flux.cli.pipeline.fetch_prs", return_value=prs), \
         patch("flux.cli.pipeline.fetch_issues", return_value=issues), \
         patch("flux.cli.pipeline.GitHubClient"), \
         patch("flux.ai.explainer.AIExplainer.__init__", autospec=True) as mock_init:

        from flux.ai import AIExplainer

        def _custom_init(self, *args, **kwargs):
            self.enabled = True
            self._client = _StubClient()
            self._max_hotspot_explanations = 5
            self._max_task_criteria = 5

        mock_init.side_effect = _custom_init

        result = run_pipeline(owner="acme", repo="payments", config=config, enable_ai=True)

    render_analyze(
        repo=result.repo,
        current=result.history.current,
        previous=result.history.previous,
        trend=result.trend,
        tasks=result.tasks,
        ai_explanations=result.ai_explanations,
    )


if __name__ == "__main__":
    main()
