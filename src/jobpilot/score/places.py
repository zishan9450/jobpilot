"""City names that refer to the same place."""

from __future__ import annotations

import re

# Longer aliases first so "new delhi" wins over "delhi".
_ALIASES: tuple[tuple[str, str], ...] = (
    ("new delhi", "delhi"),
    ("delhi ncr", "delhi"),
    ("bangalore", "bengaluru"),
    ("bengaluru", "bengaluru"),
    ("bombay", "mumbai"),
    ("mumbai", "mumbai"),
    ("gurgaon", "gurugram"),
    ("gurugram", "gurugram"),
    ("madras", "chennai"),
    ("chennai", "chennai"),
    ("calcutta", "kolkata"),
    ("kolkata", "kolkata"),
    ("hyderabad", "hyderabad"),
    ("pune", "pune"),
    ("noida", "noida"),
    ("delhi", "delhi"),
)


def canonicalize_places(text: str) -> str:
    folded = text.casefold()
    for alias, canon in _ALIASES:
        folded = re.sub(rf"\b{re.escape(alias)}\b", canon, folded)
    return folded


def location_hits(preferred: tuple[str, ...], haystack: str) -> bool:
    if not preferred:
        return False
    blob = canonicalize_places(haystack)
    for place in preferred:
        canon = canonicalize_places(place).strip()
        if canon and re.search(rf"\b{re.escape(canon)}\b", blob):
            return True
    return False


def job_is_remote(location: str, remote_flag: bool | None) -> bool:
    if remote_flag is True:
        return True
    folded = location.casefold()
    return "remote" in folded or "work from home" in folded or "wfh" in folded
