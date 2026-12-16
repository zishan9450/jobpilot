"""HTTP client used by discovery. Tests pass a fake with the same methods."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol

import httpx


class HttpClient(Protocol):
    def get_text(self, url: str) -> str: ...

    def get_json(self, url: str) -> Any: ...

    def close(self) -> None: ...


@dataclass(frozen=True)
class FetchResult:
    status: int
    payload: Any | None = None
    etag: str | None = None
    modified: str | None = None
    not_modified: bool = False

    @property
    def missing(self) -> bool:
        return self.status in {404, 410}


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

    def fetch(self, url: str, *, etag: str | None = None, modified: str | None = None) -> FetchResult:
        """GET with If-None-Match / If-Modified-Since. 304 leaves the payload empty."""
        headers: dict[str, str] = {}
        if etag:
            headers["If-None-Match"] = etag
        if modified:
            headers["If-Modified-Since"] = modified
        response = self._client.get(url, headers=headers)
        new_etag = response.headers.get("etag") or etag
        new_modified = response.headers.get("last-modified") or modified
        if response.status_code == 304:
            return FetchResult(
                status=304,
                etag=new_etag,
                modified=new_modified,
                not_modified=True,
            )
        if response.status_code in {404, 410}:
            return FetchResult(status=response.status_code, etag=new_etag, modified=new_modified)
        response.raise_for_status()
        return FetchResult(
            status=response.status_code,
            payload=response.json(),
            etag=new_etag,
            modified=new_modified,
        )

    def close(self) -> None:
        self._client.close()
