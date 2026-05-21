"""Issue fetcher. Filters out PRs (which GitHub returns from the issues endpoint)."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from flux.models import Issue
from flux.ingestion.github_client import GitHubClient

logger = logging.getLogger("flux.fetch_issues")


def _parse_dt(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def fetch_issues(
    client: GitHubClient,
    owner: str,
    repo: str,
    *,
    max_items: int = 300,
) -> list[Issue]:
    raw_list = list(client.paginate(
        f"/repos/{owner}/{repo}/issues",
        params={"state": "all", "sort": "updated", "direction": "desc"},
        max_items=max_items,
    ))

    issues: list[Issue] = []
    for raw in raw_list:
        # GitHub returns PRs through the issues endpoint — skip them
        if raw.get("pull_request"):
            continue
        issues.append(Issue(
            number=raw["number"],
            title=raw["title"],
            author=(raw.get("user") or {}).get("login", "unknown"),
            state=raw["state"],
            created_at=_parse_dt(raw.get("created_at")) or datetime.now(timezone.utc),
            closed_at=_parse_dt(raw.get("closed_at")),
            labels=[l["name"] for l in raw.get("labels", [])],
            body=raw.get("body") or "",
        ))
    logger.info("Fetched %d issues.", len(issues))
    return issues
