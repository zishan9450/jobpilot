"""Title, remote-region, and seniority gates used before any model call."""

from __future__ import annotations

import re
from datetime import date

from jobpilot.profile import Profile
from jobpilot.textutil import tokens

_GENERIC = frozenset(
    {
        "engineer",
        "engineering",
        "senior",
        "sr",
        "staff",
        "principal",
        "junior",
        "associate",
        "ii",
        "iii",
        "iv",
        "sde",
        "swe",
        "software",
    }
)
# Hard filter under about four years. Sr, Senior, and SDE III are handled separately.
_LEADERSHIP = re.compile(
    r"(?i)\b(staff\+?|principal|distinguished|director|vice president|vp|head of|architect|lead|"
    r"product manager|senior manager|manager)\b"
)
_OFF_ROLE = frozenset(
    {"manager", "scientist", "analyst", "recruiter", "support", "designer", "marketer", "relations", "productivity"}
)
_CLOSE_DATA = re.compile(
    r"(?i)\b(data(?:\s+platform)?\s+engineer|analytics engineer|data platform|"
    r"sde\b.{0,40}\bdata\b|data\b.{0,40}\bsde\b|"
    r"software engineer\b.{0,40}\bdata\b|data\b.{0,40}\bsoftware engineer\b)"
)
_MILD_SENIOR = re.compile(r"(?i)(\bsr\.?\b|\bsenior\b|\bsde\s*(?:iii|3)\b|\bswe\s*(?:iii|3)\b)")
_MONTHS = {
    "jan": 1,
    "january": 1,
    "feb": 2,
    "february": 2,
    "mar": 3,
    "march": 3,
    "apr": 4,
    "april": 4,
    "may": 5,
    "jun": 6,
    "june": 6,
    "jul": 7,
    "july": 7,
    "aug": 8,
    "august": 8,
    "sep": 9,
    "sept": 9,
    "september": 9,
    "oct": 10,
    "october": 10,
    "nov": 11,
    "november": 11,
    "dec": 12,
    "december": 12,
}
_BLOCKED_REGION = re.compile(
    r"(?i)\b(united states|u\.s\.a?\.?|usa|us|us only|united kingdom|uk|uk only|"
    r"europe|european|eu|eu only|canada|latam|emea|australia)\b"
)
_INDIA = re.compile(
    r"(?i)\b(india|pune|hyderabad|bengaluru|bangalore|mumbai|bombay|delhi|chennai|"
    r"noida|gurugram|gurgaon|kolkata)\b"
)


def experience_years(profile: Profile, *, today: date | None = None) -> float | None:
    """Years worked, from locked role dates. Month names such as ``Feb 2025`` count.

    Overlapping roles are merged. When no role has a date, years since the
    latest education end date are used instead.
    """
    today = today or date.today()
    intervals: list[tuple[date, date]] = []
    for role in profile.experience:
        start = _year_month(role.start)
        if start is None:
            continue
        end = _year_month(role.end) or today
        if end < start:
            end = start
        intervals.append((start, end))
    if not intervals:
        graduations = [_year_month(item.end) for item in profile.education]
        graduations = [item for item in graduations if item is not None and item <= today]
        if not graduations:
            return None
        return round((today - max(graduations)).days / 365.25, 2)
    intervals.sort()
    merged: list[list[date]] = [[intervals[0][0], intervals[0][1]]]
    for start, end in intervals[1:]:
        if start > merged[-1][1]:
            merged.append([start, end])
        elif end > merged[-1][1]:
            merged[-1][1] = end
    days = sum((end - start).days for start, end in merged)
    return round(days / 365.25, 2)


def _year_month(value: str) -> date | None:
    text = (value or "").strip().casefold().rstrip(".")
    if not text or text in {"present", "current", "now", "ongoing"}:
        return None
    named = re.match(r"([a-z]+)\.?\s+(\d{4})", text)
    if named and named.group(1) in _MONTHS:
        return date(int(named.group(2)), _MONTHS[named.group(1)], 1)
    iso = re.match(r"(\d{4})(?:[-/.](\d{1,2}))?", text)
    if iso:
        month = int(iso.group(2) or 1)
        month = min(max(month, 1), 12)
        return date(int(iso.group(1)), month, 1)
    swapped = re.match(r"(\d{1,2})[-/](\d{4})", text)
    if swapped:
        month = min(max(int(swapped.group(1)), 1), 12)
        return date(int(swapped.group(2)), month, 1)
    return None


def too_senior(title: str, years: float | None) -> bool:
    """Staff, Principal, Director, Lead, Architect, and similar titles.

    Filtered when locked experience is under about four years. Sr, Senior,
    and SDE III are not filtered here.
    """
    if years is None or years >= 4:
        return False
    return _LEADERSHIP.search(title or "") is not None


def mild_senior(title: str, years: float | None) -> bool:
    """Sr, Senior, and SDE III are a softer penalty, not a rejection."""
    if years is None or years >= 4 or too_senior(title, years):
        return False
    return _MILD_SENIOR.search(title or "") is not None


def remote_region_blocked(location: str, preferred: tuple[str, ...]) -> bool:
    """Remote is fine when it is global, India, APAC, or the restriction is unknown.

    US-only, EU-only, and similar restrictions are blocked when the person wants India.
    """
    if not preferred or not _INDIA.search(" ".join(preferred)):
        return False
    text = location or ""
    if _INDIA.search(text) or re.search(r"(?i)\b(apac|asia-pacific|asia pacific|worldwide|anywhere|global)\b", text):
        return False
    if _BLOCKED_REGION.search(text):
        return True
    return False


def title_fits(targets: tuple[str, ...], job_title: str) -> bool:
    """True when the posting is a target title or a close data-engineering variant.

    A shared word such as "data" or "engineer" is not enough, so Data Scientist,
    Data Analyst, and Engineering Manager do not match Data Engineer.
    """
    if not targets:
        return True
    job_tokens = set(tokens(job_title))
    folded = job_title.casefold()
    for target in targets:
        wanted = set(tokens(target))
        if any(word in job_tokens and word not in wanted for word in _OFF_ROLE):
            continue
        distinctive = wanted - _GENERIC
        if distinctive and distinctive <= job_tokens and not distinctive <= {"data"}:
            return True
        if "data" in wanted and _CLOSE_DATA.search(folded):
            return True
        if not distinctive:
            from jobpilot.score.prefilter import title_score

            if title_score((target,), job_title) >= 0.99:
                return True
    return False


def country_from_location(location: str) -> str:
    if _INDIA.search(location or ""):
        return "India"
    return ""
