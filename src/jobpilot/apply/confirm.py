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


_VERIFY = re.compile(
    r"(?i)(security code|verification code|enter the \d+-character|"
    r"we (have )?sent (you )?a (code|verification)|"
    r"confirm your email|check your email for (a |the )?code)"
)
_VERIFY_INPUT = re.compile(
    r"(?i)(security[_-]?code|verification[_-]?code|email[_-]?code|one[_-]?time)"
)
_ERROR = re.compile(
    r"(?i)(this field is required|please (fill|complete|select|upload)|"
    r"is required|invalid|must be|there was a problem|couldn't submit|"
    r"could not submit|fix the errors)"
)
_FORM_STILL_OPEN = re.compile(
    r"(?i)(submit application|type=[\"']submit[\"']|id=[\"']submit)"
)


def _plain(html: str) -> str:
    text = re.sub(r"<[^>]+>", " ", html or "")
    return re.sub(r"\s+", " ", text).strip()


def confirmation_text(html: str) -> str | None:
    """A short confirmation sentence, or None when the page does not say it was received."""
    text = _plain(html)
    match = _SUCCESS.search(text)
    if not match:
        return None
    start = max(0, match.start() - 40)
    end = min(len(text), match.end() + 80)
    return text[start:end].strip()


def confirmation_url(url: str) -> bool:
    folded = (url or "").casefold()
    return "/confirmation" in folded or folded.rstrip("/").endswith("/confirm")


def verification_code_required(html: str) -> bool:
    text = _plain(html)
    if _VERIFY.search(text):
        return True
    return bool(_VERIFY_INPUT.search(html or ""))


def visible_validation_errors(html: str) -> list[str]:
    """Visible field errors left on the page after Submit."""
    found: list[str] = []
    raw = html or ""
    for match in re.finditer(
        r'(?is)<[^>]*(?:aria-invalid=["\']true["\']|class=["\'][^"\']*\b(?:error|field-error|invalid)[^"\']*["\'])[^>]*>(.*?)</',
        raw,
    ):
        snippet = _plain(match.group(1))
        if snippet and snippet not in found:
            found.append(snippet[:240])
    text = _plain(raw)
    if not found:
        hit = _ERROR.search(text)
        if hit:
            start = max(0, hit.start() - 20)
            found.append(text[start : hit.end() + 80].strip())
    return found[:8]


def form_still_open(html: str) -> bool:
    raw = html or ""
    if confirmation_text(raw):
        return False
    if _FORM_STILL_OPEN.search(raw):
        return True
    folded = raw.casefold()
    return "submit application" in folded or 'id="resume"' in folded or 'name="email"' in folded


def classify_submit_outcome(url: str, html: str) -> tuple[str, str]:
    """Post-click status and reason.

    Order: confirmation, email/security code, validation or form still open,
    then an ambiguous transition.
    """
    confirmation = confirmation_text(html)
    if confirmation_url(url) or confirmation:
        return "submitted", confirmation or "confirmation page"
    if verification_code_required(html):
        return "needs_you", "verification code required"
    errors = visible_validation_errors(html)
    if errors:
        return "needs_you", errors[0]
    if form_still_open(html):
        return "needs_you", "the application form was still on screen after submit"
    return "submit_unconfirmed", "submit was clicked but the confirmation page was not recognised"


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
