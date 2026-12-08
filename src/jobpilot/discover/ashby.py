"""Ashby public job board API.

Endpoint: https://api.ashbyhq.com/posting-api/job-board/{board}
"""

from __future__ import annotations

from typing import Any

from jobpilot.config import CompanySource
from jobpilot.discover.common import as_text, remote_from_location
from jobpilot.models import JobPosting


def ashby_url(board: str) -> str:
    return f"https://api.ashbyhq.com/posting-api/job-board/{board}"


def parse_ashby(payload: Any, source: CompanySource) -> list[JobPosting]:
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        raise ValueError("Ashby payload did not contain a jobs list")
    postings: list[JobPosting] = []
    for item in jobs:
        if not isinstance(item, dict):
            continue
        if item.get("isListed") is False:
            continue
        location = str(item.get("location") or "")
        workplace = item.get("workplaceType")
        workplace_s = str(workplace) if workplace else None
        remote = item.get("isRemote")
        if isinstance(remote, bool) and workplace_s and "hybrid" in workplace_s.casefold():
            remote_flag: bool | None = None
        elif isinstance(remote, bool):
            remote_flag = remote
        else:
            remote_flag = remote_from_location(location, workplace_s)
        title = str(item.get("title") or "").strip()
        external_id = str(item.get("id") or "").strip()
        if not title or not external_id:
            continue
        description = as_text(item.get("descriptionPlain") or item.get("descriptionHtml"))
        postings.append(
            JobPosting(
                source="ashby",
                external_id=external_id,
                company=source.name or source.board,
                board=source.board,
                title=title,
                location=location,
                remote=remote_flag,
                url=str(item.get("jobUrl") or item.get("applyUrl") or ""),
                description=description,
                department=str(item.get("department") or item.get("team") or ""),
                posted_at=str(item.get("publishedAt") or "") or None,
                raw=item,
            )
        )
    return postings
