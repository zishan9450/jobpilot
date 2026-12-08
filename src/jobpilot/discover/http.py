"""HTTP client used by discovery. Tests pass a fake with the same methods."""

from __future__ import annotations

from typing import Any, Protocol

import httpx


class HttpClient(Protocol):
    def get_text(self, url: str) -> str: ...

    def get_json(self, url: str) -> Any: ...

    def close(self) -> None: ...


class HttpxClient:
    def __init__(self, user_agent: str, timeout: float = 45) -> None:
        self._client = httpx.Client(
            timeout=timeout,
            follow_redirects=True,
            headers={
                "User-Agent": user_agent,
                "Accept": "application/json, application/xml, text/xml, text/plain, */*",
            },
        )

    def get_text(self, url: str) -> str:
        response = self._client.get(url)
        response.raise_for_status()
        return response.text

    def get_json(self, url: str) -> Any:
        response = self._client.get(url)
        response.raise_for_status()
        return response.json()

    def close(self) -> None:
        self._client.close()
