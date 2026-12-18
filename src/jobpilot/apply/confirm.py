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


def posting_is_closed(status_code: int, html: str) -> bool:
    """True only for a confirmed removal: 404, 410, or a closed-posting page.

    A 5xx, a network failure (status 0), or an empty body is not proof the
    job was taken down. Those stay on the normal form path.
    """
    if status_code in {404, 410}:
        return True
    if status_code and 200 <= status_code < 400 and _CLOSED.search(html or ""):
        return True
    return False


def ats_probe_url(source: str, board: str, external_id: str, page_url: str = "") -> str | None:
    """Public job URL that 404s when Greenhouse, Ashby, or Lever has removed the posting.

    Skipped when it is the same address already fetched as the application page.
    """
    kind = (source or "").casefold()
    token = (board or "").strip()
    external = (external_id or "").strip()
    if not token or not external:
        return None
    if kind == "greenhouse":
        url = f"https://boards-api.greenhouse.io/v1/boards/{token}/jobs/{external}"
    elif kind == "ashby":
        url = f"https://jobs.ashbyhq.com/{token}/{external}"
    elif kind == "lever":
        url = f"https://api.lever.co/v0/postings/{token}/{external}"
    else:
        return None
    if url.rstrip("/") == (page_url or "").rstrip("/"):
        return None
    return url
