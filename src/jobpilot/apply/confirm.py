"""Detect a real application confirmation, and whether a posting is still open."""

from __future__ import annotations

import re

_SUCCESS = re.compile(
    r"(?i)(thank you for applying|thanks for applying|application (has been |was )?submitted|"
    r"application received|we have received your application|successfully submitted|"
    r"your application has been received)"
)
_CLOSED = re.compile(
    r"(?i)(no longer accepting|position (has been |is )?filled|"
    r"this (job|posting|position) (is |has been )?(closed|filled)|"
    r"job (is )?closed|no longer available)"
)


def confirmation_text(html: str) -> str | None:
    """A short confirmation sentence, or None when the page does not say it was received."""
    text = re.sub(r"<[^>]+>", " ", html or "")
    text = re.sub(r"\s+", " ", text).strip()
    match = _SUCCESS.search(text)
    if not match:
        return None
    start = max(0, match.start() - 40)
    end = min(len(text), match.end() + 80)
    return text[start:end].strip()


def job_still_open(status_code: int, html: str) -> bool:
    if status_code >= 400:
        return False
    return _CLOSED.search(html or "") is None
