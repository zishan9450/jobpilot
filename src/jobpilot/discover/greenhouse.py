"""Greenhouse public job board API.

Endpoint: https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true
"""

from __future__ import annotations

from typing import Any

from jobpilot.config import CompanySource
from jobpilot.discover.common import as_text, remote_from_location
from jobpilot.models import JobPosting


def greenhouse_url(board: str) -> str:
    return f"https://boards-api.greenhouse.io/v1/boards/{board}/jobs?content=true"


def parse_greenhouse(payload: Any, source: CompanySource) -> list[JobPosting]:
    jobs = payload.get("jobs") if isinstance(payload, dict) else None
    if not isinstance(jobs, list):
        raise ValueError("Greenhouse payload did not contain a jobs list")
    postings: list[JobPosting] = []
    for item in jobs:
        if not isinstance(item, dict):
            continue
        location = ""
        loc = item.get("location")
        if isinstance(loc, dict):
            location = str(loc.get("name") or "")
        departments = item.get("departments") or []
        department = ""
        if isinstance(departments, list) and departments and isinstance(departments[0], dict):
            department = str(departments[0].get("name") or "")
        title = str(item.get("title") or "").strip()
        external_id = str(item.get("id") or "").strip()
        if not title or not external_id:
            continue
        company = source.name or str(item.get("company_name") or source.board)
        description = as_text(item.get("content"))
        posted = item.get("first_published") or item.get("updated_at")
        postings.append(
            JobPosting(
                source="greenhouse",
                external_id=external_id,
                company=company,
                board=source.board,
                title=title,
                location=location,
                remote=remote_from_location(location),
                url=str(item.get("absolute_url") or ""),
                description=description,
                department=department,
                posted_at=str(posted) if posted else None,
                raw=item,
            )
        )
    return postings
