"""
Minimal Anthropic API client for the optional AI explanation layer.

Module is intentionally small and isolated. NEVER raises into the
caller. Every failure mode (no key, network error, malformed response,
timeout) returns an empty string. Caller decides what to do with that.

Critical to the contract -> The system must run identically with
or without AI enabled.
"""
from __future__ import annotations

import logging
from typing import Optional

import requests

logger = logging.getLogger("flux.ai.client")


_ANTHROPIC_API_URL = "https://api.anthropic.com/v1/messages"
_API_VERSION = "2023-06-01"


class AnthropicClient:
    """Tiny wrapper around the Anthropic /messages endpoint.

    Designed to never raise. All error paths log and return "".
    """

    def __init__(
        self,
        *,
        api_key: str,
        model: str = "claude-sonnet-4-6",
        max_tokens: int = 512,
        timeout: float = 20.0,
        system_prompt: Optional[str] = None,
    ):
        self.api_key = api_key
        self.model = model
        self.max_tokens = max_tokens
        self.timeout = timeout
        self.system_prompt = (
            system_prompt
            or (
                "You are a senior staff engineer reviewing a GitHub repository. "
                "Provide concise, factual, plain-English insight. Be direct. "
                "No filler. No emojis. Short sentences."
            )
        )

    def complete(self, prompt: str) -> str:
        """Call the API and return the text response, or "" on any failure."""
        if not self.api_key:
            return ""
        if not prompt or not prompt.strip():
            return ""

        payload = {
            "model": self.model,
            "max_tokens": self.max_tokens,
            "system": self.system_prompt,
            "messages": [{"role": "user", "content": prompt}],
        }
        headers = {
            "x-api-key": self.api_key,
            "anthropic-version": _API_VERSION,
            "content-type": "application/json",
        }

        try:
            resp = requests.post(
                _ANTHROPIC_API_URL,
                headers=headers,
                json=payload,
                timeout=self.timeout,
            )
        except requests.RequestException as exc:
            logger.warning("Anthropic API request failed: %s", exc)
            return ""

        if not resp.ok:
            logger.warning(
                "Anthropic API returned %d: %s", resp.status_code, resp.text[:200],
            )
            return ""

        try:
            data = resp.json()
            content = data["content"]
            if not content:
                return ""
            text = content[0].get("text", "")
            return text.strip()
        except (ValueError, KeyError, IndexError, TypeError) as exc:
            logger.warning("Failed to parse Anthropic API response: %s", exc)
            return ""
