"""Drop postings at ingest so the shared catalog stays the roles we would apply to."""

from __future__ import annotations

import re
from collections.abc import Iterable

from jobpilot.models import JobPosting
from jobpilot.score.places import canonicalize_places, location_hits
from jobpilot.textutil import tokens

# Cities and regions a Pune-based search should keep. Word boundaries avoid "Indiana".
_INDIA_TOKENS = (
    "india",
    "pune",
    "bengaluru",
    "hyderabad",
    "mumbai",
    "delhi",
    "gurugram",
    "noida",
    "chennai",
    "kolkata",
    "ahmedabad",
    "jaipur",
    "kochi",
    "chandigarh",
    "indore",
    "nagpur",
    "lucknow",
    "thiruvananthapuram",
    "coimbatore",
    "vadodara",
    "surat",
    "visakhapatnam",
    "bhubaneswar",
    "mysuru",
    "mangaluru",
)
_REMOTE_PHRASES = (
    "remote",
    "anywhere",
    "worldwide",
    "work from home",
    "wfh",
    "apac",
    "asia pacific",
    "asia-pacific",
)
# Family the product is aimed at, plus whatever titles the user saved.
DEFAULT_ROLE_KEYWORDS = (
    "data engineer",
    "data analyst",
    "data scientist",
    "analytics engineer",
    "analytics",
    "backend",
    "back-end",
    "back end",
    "machine learning",
    "data platform",
    "platform engineer",
)
_TITLE_STOP = {
    "and",
    "the",
    "for",
    "with",
    "senior",
    "junior",
    "lead",
    "staff",
    "principal",
    "intern",
    "associate",
}


def location_allowed(location: str, remote: bool | None, *, extra_places: tuple[str, ...] = ()) -> bool:
    """India, an India city, remote, APAC, anywhere, or a place the user listed."""
    if remote is True:
        return True
    folded = canonicalize_places(location)
    raw = location.casefold()
    if any(phrase in raw or phrase in folded for phrase in _REMOTE_PHRASES):
        return True
    for token in _INDIA_TOKENS:
        if re.search(rf"\b{re.escape(token)}\b", folded):
            return True
    if extra_places and location_hits(extra_places, location):
        return True
    return False


def role_keywords(titles: Iterable[str]) -> tuple[str, ...]:
    """User titles first, then the data, analytics, and backend family."""
    custom: list[str] = []
    for title in titles:
        text = title.strip().casefold()
        if len(text) >= 3:
            custom.append(text)
    return tuple(dict.fromkeys([*custom, *DEFAULT_ROLE_KEYWORDS]))


def role_allowed(title: str, department: str, keywords: tuple[str, ...]) -> bool:
    blob = f"{title}\n{department}".casefold()
    blob_tokens = set(tokens(blob))
    for key in keywords:
        if key and key in blob:
            return True
        parts = [part for part in tokens(key) if len(part) > 2 and part not in _TITLE_STOP]
        if len(parts) >= 2 and all(part in blob_tokens for part in parts):
            return True
        if len(parts) == 1 and len(parts[0]) >= 5 and parts[0] in blob_tokens:
            return True
    return False


def posting_kept(
    job: JobPosting,
    keywords: tuple[str, ...],
    *,
    extra_places: tuple[str, ...] = (),
) -> bool:
    if not location_allowed(job.location, job.remote, extra_places=extra_places):
        return False
    return role_allowed(job.title, job.department, keywords)
