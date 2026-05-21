"""Low-level GitHub REST client. Handles pagination and rate limits."""
from __future__ import annotations

import logging
import time
from typing import Any, Generator, Optional

import requests

from flux.config import FluxConfig

logger = logging.getLogger("flux.github_client")


class GitHubAPIError(Exception):
    def __init__(self, status_code: int, message: str):
        self.status_code = status_code
        super().__init__(f"GitHub API error {status_code}: {message}")


class GitHubClient:
    def __init__(self, config: FluxConfig):
        self.config = config
        self.session = requests.Session()
        self.session.headers.update(config.github_headers)

    def get(self, path: str, params: Optional[dict] = None) -> Any:
        url = f"{self.config.github_api_base}{path}"
        return self._get(url, params)

    def paginate(
        self,
        path: str,
        params: Optional[dict] = None,
        max_items: int = 1000,
    ) -> Generator[dict, None, None]:
        params = dict(params or {})
        params.setdefault("per_page", 100)
        page = 1
        fetched = 0
        url = f"{self.config.github_api_base}{path}"

        while fetched < max_items:
            params["page"] = page
            items = self._get(url, params)
            if not items:
                break
            for item in items:
                if fetched >= max_items:
                    return
                yield item
                fetched += 1
            if len(items) < params["per_page"]:
                break
            page += 1

    def _get(self, url: str, params: Optional[dict] = None) -> Any:
        for attempt in range(3):
            resp = self.session.get(url, params=params, timeout=30)

            if resp.status_code == 403 and "rate limit" in resp.text.lower():
                reset = int(resp.headers.get("X-RateLimit-Reset", time.time() + 60))
                wait = max(0, reset - int(time.time())) + 1
                if wait > 60:
                    raise GitHubAPIError(
                        429,
                        f"GitHub rate limit exceeded. Resets in {wait // 60}m {wait % 60}s. "
                        f"Tip: set GITHUB_TOKEN to a personal access token for a "
                        f"higher limit (5000 req/hr vs 60 req/hr unauthenticated)."
                    )
                logger.warning("GitHub rate-limited. Sleeping %ds", wait)
                time.sleep(wait)
                continue

            if resp.status_code == 404:
                raise GitHubAPIError(404, f"Not found: {url}")

            if not resp.ok:
                raise GitHubAPIError(resp.status_code, resp.text[:200])

            return resp.json()

        raise GitHubAPIError(429, "Rate-limit retries exhausted")
