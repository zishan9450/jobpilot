"""Shared posting helpers."""

from __future__ import annotations

import re

from jobpilot.textutil import html_to_text

_TAG_RE = re.compile(r"<[a-zA-Z!/]")


def as_text(value: object) -> str:
    if not isinstance(value, str):
        return ""
    if _TAG_RE.search(value):
        return html_to_text(value)
    return value.strip()


def remote_from_location(location: str, workplace: str | None = None) -> bool | None:
    blob = f"{location} {workplace or ''}".casefold()
    if "hybrid" in blob:
        return None
    if "remote" in blob:
        return True
    if workplace and workplace.casefold() in {"on-site", "onsite", "on site"}:
        return False
    if location.strip():
        return False
    return None


def first_str(data: dict[str, object], *keys: str) -> str:
    for key in keys:
        value = data.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return ""
