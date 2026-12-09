"""Cheap keyword and hashing-embedding gate that runs before any LLM call."""

from __future__ import annotations

import hashlib
import math
import re
from dataclasses import dataclass, field

from jobpilot.models import JobPosting
from jobpilot.profile import Profile
from jobpilot.score.fit import experience_years, mild_senior, remote_region_blocked, title_fits, too_senior
from jobpilot.score.money import salary_below_floor
from jobpilot.score.places import job_is_remote, location_hits
from jobpilot.textutil import phrase_hit, tokens

_YEARS_PLUS = re.compile(r"(?i)(\d+)\s*\+\s*years")
_YEARS_AT_LEAST = re.compile(r"(?i)(?:at least|minimum(?: of)?|requires?)\s+(\d+)\s+\+?\s*years")
_YEARS_RANGE = re.compile(r"(?i)(\d+)\s*-\s*\d+\s+years")
_REQUIREMENT_WINDOW = (
    "experience",
    "required",
    "requirement",
    "qualification",
    "you have",
    "you'll have",
    "you will have",
)
_ONSITE = re.compile(r"(?i)\b(on-?site only|no remote|onsite required|in[- ]office only)\b")
_INTERN = re.compile(r"(?i)\bintern(ship)?\b")


@dataclass
class PrefilterResult:
    score: float
    keyword_score: float
    embedding_score: float
    label: str
    reasons: list[str] = field(default_factory=list)
    dealbreakers: list[str] = field(default_factory=list)
    matched_skills: list[str] = field(default_factory=list)


def hash_embed(text: str, dims: int = 256) -> list[float]:
    """Signed feature-hash embedding. Deterministic and local, no model download."""
    vec = [0.0] * dims
    toks = tokens(text)
    grams = list(toks)
    grams.extend(f"{a}_{b}" for a, b in zip(toks, toks[1:], strict=False))
    for gram in grams:
        digest = hashlib.blake2s(gram.encode(), digest_size=4).digest()
        hashed = int.from_bytes(digest, "little")
        index = hashed % dims
        sign = 1.0 if (hashed >> 8) & 1 else -1.0
        vec[index] += sign
    norm = math.sqrt(sum(value * value for value in vec))
    if norm == 0:
        return vec
    return [value / norm for value in vec]


def cosine(left: list[float], right: list[float]) -> float:
    if not left or not right or len(left) != len(right):
        return 0.0
    return max(0.0, min(1.0, sum(a * b for a, b in zip(left, right, strict=True))))


def skill_hit(skill: str, haystack: str) -> bool:
    folded = haystack.casefold()
    needle = skill.casefold().strip()
    if not needle:
        return False
    compact = re.sub(r"[^a-z0-9+#]", "", needle)
    if len(compact) <= 3:
        return re.search(rf"\b{re.escape(needle)}\b", folded) is not None
    if needle in folded:
        return True
    hay_compact = re.sub(r"[^a-z0-9+#]", "", folded)
    return compact in hay_compact


def title_score(target_titles: tuple[str, ...], job_title: str) -> float:
    job_tokens = set(tokens(job_title))
    best = 0.0
    for title in target_titles:
        wanted = set(tokens(title))
        if not wanted:
            continue
        best = max(best, len(wanted & job_tokens) / len(wanted))
    return best


def years_required(text: str) -> int | None:
    found: list[int] = []
    for pattern in (_YEARS_PLUS, _YEARS_AT_LEAST, _YEARS_RANGE):
        for match in pattern.finditer(text):
            window = text[max(0, match.start() - 80) : match.end() + 40].casefold()
            if any(hint in window for hint in _REQUIREMENT_WINDOW):
                found.append(int(match.group(1)))
    return max(found) if found else None


def _company_eq(left: str, right: str) -> bool:
    return left.casefold().strip() == right.casefold().strip()


def _wants_internships(profile: Profile) -> bool:
    blob = " ".join(profile.preferences.target_titles + profile.preferences.seniority).casefold()
    return "intern" in blob


def _location_miss(profile: Profile, job: JobPosting) -> bool:
    places = profile.preferences.locations
    if not places:
        return False
    haystack = f"{job.location}\n{job.title}"
    if location_hits(places, haystack):
        return False
    remote_pref = profile.preferences.remote
    if job_is_remote(job.location, job.remote) and remote_pref is not False:
        if remote_region_blocked(f"{job.location}\n{job.title}", profile.preferences.locations):
            return True
        return False
    return True


def prefilter(profile: Profile, job: JobPosting, *, threshold: float) -> PrefilterResult:
    blob = f"{job.title}\n{job.location}\n{job.description}"
    reasons: list[str] = []
    dealbreakers: list[str] = []
    for company in profile.preferences.exclude_companies:
        if _company_eq(company, job.company):
            dealbreakers.append(f"excluded company {job.company}")
    salary_reason = salary_below_floor(
        blob,
        profile.preferences.salary_floor,
        profile.preferences.salary_currency,
        raw=job.raw if isinstance(job.raw, dict) else None,
    )
    if salary_reason:
        dealbreakers.append(salary_reason)
    if _INTERN.search(job.title) and not _wants_internships(profile):
        dealbreakers.append("internship (not requested)")
    years = experience_years(profile)
    if too_senior(job.title, years):
        dealbreakers.append(f"title is too senior for about {years} years of experience")
    for phrase in profile.preferences.dealbreakers:
        if phrase_hit(phrase, blob):
            dealbreakers.append(phrase)

    needed = years_required(blob)
    limit = profile.preferences.max_years_required
    if needed is not None and limit is not None and needed >= limit:
        dealbreakers.append(f"requires {needed}+ years (limit is under {limit})")

    matched = [skill for skill in profile.skills if skill_hit(skill, blob)]
    skill_recall = len(matched) / len(profile.skills) if profile.skills else 0.0
    titles = title_score(profile.preferences.target_titles, job.title)
    keyword = 0.45 * skill_recall + 0.55 * titles if profile.preferences.target_titles else skill_recall
    embedding = cosine(hash_embed(profile_text(profile)), hash_embed(blob))
    score = 0.8 * keyword + 0.2 * embedding

    if matched:
        reasons.append("skills: " + ", ".join(matched))
    if titles >= 0.6:
        reasons.append(f"title overlap {titles:.2f}")
    location_bonus = location_hits(profile.preferences.locations, f"{job.location}\n{job.title}")
    if not dealbreakers and _location_miss(profile, job):
        reasons.append("location is outside the preferred cities and is not remote")
        return PrefilterResult(0.0, keyword, embedding, "filtered", reasons, [], matched)
    if location_bonus and not dealbreakers:
        score = min(1.0, score + 0.12)
        reasons.append("location matches a preference")
    title_ok = title_fits(profile.preferences.target_titles, job.title)
    if profile.preferences.target_titles and not title_ok and not dealbreakers:
        reasons.append("title is not a target or a close variant")
        return PrefilterResult(0.0, keyword, embedding, "filtered", reasons, [], matched)
    if profile.preferences.target_titles and titles == 0 and not dealbreakers:
        score *= 0.45
        reasons.append("title does not match the preferred titles")
    if any(_company_eq(company, job.company) for company in profile.preferences.include_companies):
        if not dealbreakers:
            score = min(1.0, score + 0.05)
            reasons.append("company is on the include list")
    if (
        profile.preferences.remote is True
        and _ONSITE.search(blob)
        and not location_bonus
        and not dealbreakers
    ):
        score *= 0.85
        reasons.append("on-site wording, remote preferred")

    if not dealbreakers and mild_senior(job.title, years):
        score *= 0.6
        reasons.append(f"senior title down-weighted for about {years} years of experience")
    score = max(0.0, min(1.0, score))
    if dealbreakers:
        reasons.append("dealbreaker: " + "; ".join(dealbreakers))
        return PrefilterResult(0.0, keyword, embedding, "reject", reasons, dealbreakers, matched)
    if score >= 0.55:
        label = "strong"
    elif score >= 0.35:
        label = "partial"
    elif score >= threshold:
        label = "weak"
    else:
        label = "filtered"
        reasons.append(f"below prefilter threshold {threshold:.2f}")
    return PrefilterResult(score, keyword, embedding, label, reasons, [], matched)


def profile_text(profile: Profile) -> str:
    lines = [profile.headline, " ".join(profile.skills), " ".join(profile.preferences.target_titles)]
    for role in profile.experience:
        lines.append(f"{role.title} {role.company}")
        lines.extend(bullet.text for bullet in role.bullets)
    for project in profile.projects:
        lines.append(f"{project.name} {project.description}")
    return "\n".join(lines)
