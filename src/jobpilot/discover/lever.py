"""Lever public postings API.

Endpoint: https://api.lever.co/v0/postings/{board}?mode=json
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from jobpilot.config import CompanySource
from jobpilot.discover.common import as_text, remote_from_location
from jobpilot.models import JobPosting


def lever_url(board: str) -> str:
    return f"https://api.lever.co/v0/postings/{board}?mode=json"


def _posted_at(value: object) -> str | None:
    if isinstance(value, (int, float)):
        seconds = value / 1000 if value > 10_000_000_000 else value
        return datetime.fromtimestamp(seconds, tz=timezone.utc).replace(microsecond=0).isoformat()
    if isinstance(value, str) and value.strip():
        return value
    return None


def parse_lever(payload: Any, source: CompanySource) -> list[JobPosting]:
    if isinstance(payload, dict):
        rows = payload.get("postings") or payload.get("data")
    else:
        rows = payload
    if not isinstance(rows, list):
        raise ValueError("Lever payload was not a list of postings")
    postings: list[JobPosting] = []
    for item in rows:
        if not isinstance(item, dict):
            continue
        categories = item.get("categories") if isinstance(item.get("categories"), dict) else {}
        location = str(categories.get("location") or "")
        department = str(categories.get("team") or categories.get("department") or "")
        workplace = item.get("workplaceType")
        workplace_s = str(workplace) if workplace else None
        description = "\n\n".join(
            part
            for part in (
                as_text(item.get("descriptionPlain") or item.get("description")),
                as_text(item.get("descriptionBodyPlain") or item.get("descriptionBody")),
                as_text(item.get("additionalPlain") or item.get("additional")),
            )
            if part
        )
        title = str(item.get("text") or item.get("title") or "").strip()
        external_id = str(item.get("id") or "").strip()
        if not title or not external_id:
            continue
        postings.append(
            JobPosting(
                source="lever",
                external_id=external_id,
                company=source.name or source.board,
                board=source.board,
                title=title,
                location=location,
                remote=remote_from_location(location, workplace_s),
                url=str(item.get("hostedUrl") or item.get("applyUrl") or ""),
                description=description,
                department=department,
                posted_at=_posted_at(item.get("createdAt")),
                raw=item,
            )
        )
    return postings
