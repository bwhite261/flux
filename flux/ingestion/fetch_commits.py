"""Commit fetcher. Pulls commits and enriches with file-level data."""
from __future__ import annotations

import logging
from datetime import datetime, timezone, timedelta
from typing import Optional

from flux.models import Commit
from flux.ingestion.github_client import GitHubClient

logger = logging.getLogger("flux.fetch_commits")


def _parse_dt(s: Optional[str]) -> datetime:
    if not s:
        return datetime.now(tz=timezone.utc)
    return datetime.fromisoformat(s.replace("Z", "+00:00"))


def fetch_commits(
    client: GitHubClient,
    owner: str,
    repo: str,
    *,
    since: Optional[datetime] = None,
    max_items: int = 1000,
    enrich_top: int = 200,
) -> list[Commit]:
    """
    Fetch commits from GitHub. If `since` is provided, only commits after
    that timestamp are returned (used to scope to a 60-day window).

    `enrich_top` controls how many commits get a file-level lookup.
    File-level fetching is per-commit and expensive — we cap it.
    """
    params: dict = {}
    if since is not None:
        params["since"] = since.astimezone(timezone.utc).isoformat()

    raw_list = list(client.paginate(
        f"/repos/{owner}/{repo}/commits",
        params=params,
        max_items=max_items,
    ))

    commits: list[Commit] = []
    for raw in raw_list:
        cdata = raw.get("commit", {})
        author_info = cdata.get("author") or {}
        gh_author = raw.get("author") or {}
        commits.append(Commit(
            sha=raw["sha"],
            message=cdata.get("message", ""),
            author=gh_author.get("login") or author_info.get("name", "unknown"),
            timestamp=_parse_dt(author_info.get("date")),
        ))

    # Enrich the most-recent N commits with file-level data.
    # CRITICAL: we read per-file additions/deletions from each file entry,
    # NOT the commit-level stats.{additions,deletions} which are totals
    # across ALL files. Using commit-level totals was the root cause of
    # the "every file shows identical churn" bug.
    for c in commits[:enrich_top]:
        try:
            data = client.get(f"/repos/{owner}/{repo}/commits/{c.sha}")
            files_data = data.get("files", [])
            c.files_changed = [f["filename"] for f in files_data]

            # Per-file stats — the source of truth for per-file churn.
            file_stats: dict[str, tuple[int, int]] = {}
            total_adds = 0
            total_dels = 0
            for f in files_data:
                fname = f["filename"]
                adds = f.get("additions", 0)
                dels = f.get("deletions", 0)
                file_stats[fname] = (adds, dels)
                total_adds += adds
                total_dels += dels

            c.file_stats = file_stats
            # Commit-level totals derived from per-file sums (consistent).
            c.additions = total_adds
            c.deletions = total_dels
        except Exception as exc:
            logger.debug("Skipping commit %s enrichment: %s", c.sha[:7], exc)

    logger.info("Fetched %d commits (%d enriched with file data).",
                len(commits), min(enrich_top, len(commits)))
    return commits
