"""Pull request fetcher."""
from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Optional

from flux.models import PullRequest
from flux.ingestion.github_client import GitHubClient

logger = logging.getLogger("flux.fetch_prs")


def _parse_dt(s: Optional[str]) -> Optional[datetime]:
    if not s:
        return None
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def fetch_prs(
    client: GitHubClient,
    owner: str,
    repo: str,
    *,
    max_items: int = 300,
) -> list[PullRequest]:
    raw_list = list(client.paginate(
        f"/repos/{owner}/{repo}/pulls",
        params={"state": "all", "sort": "updated", "direction": "desc"},
        max_items=max_items,
    ))

    prs: list[PullRequest] = []
    for raw in raw_list:
        prs.append(PullRequest(
            number=raw["number"],
            title=raw["title"],
            author=(raw.get("user") or {}).get("login", "unknown"),
            state=raw["state"],
            created_at=_parse_dt(raw.get("created_at")) or datetime.now(timezone.utc),
            merged_at=_parse_dt(raw.get("merged_at")),
            closed_at=_parse_dt(raw.get("closed_at")),
            labels=[l["name"] for l in raw.get("labels", [])],
            additions=raw.get("additions", 0),
            deletions=raw.get("deletions", 0),
        ))
    logger.info("Fetched %d PRs.", len(prs))
    return prs
