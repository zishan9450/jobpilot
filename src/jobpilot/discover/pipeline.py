"""Fetch configured sources and store new postings."""

from __future__ import annotations

import time
from dataclasses import dataclass, field

from jobpilot.config import Settings
from jobpilot.db import Database
from jobpilot.discover.ashby import ashby_url, parse_ashby
from jobpilot.discover.feeds import parse_json_feed, parse_rss
from jobpilot.discover.greenhouse import greenhouse_url, parse_greenhouse
from jobpilot.discover.http import HttpClient, HttpxClient
from jobpilot.discover.lever import lever_url, parse_lever
from jobpilot.models import JobPosting
from jobpilot.profile import Profile
from jobpilot.score.prefilter import prefilter


@dataclass
class SourceResult:
    name: str
    ats: str
    fetched: int = 0
    inserted: int = 0
    updated: int = 0
    duplicates: int = 0
    error: str | None = None


@dataclass
class DiscoverStats:
    sources: list[SourceResult] = field(default_factory=list)

    @property
    def inserted(self) -> int:
        return sum(item.inserted for item in self.sources)

    @property
    def ok(self) -> int:
        return sum(1 for item in self.sources if item.error is None)


def _prefer(postings: list[JobPosting], limit: int, profile: Profile | None) -> list[JobPosting]:
    """Keep the closest roles when a source returns more than the caller asked to store."""
    if limit <= 0 or len(postings) <= limit:
        return postings
    if profile is None:
        return postings[:limit]
    ranked = sorted(
        postings,
        key=lambda job: prefilter(profile, job, threshold=0).score,
        reverse=True,
    )
    return ranked[:limit]


def _store(db: Database, postings: list[JobPosting], limit: int) -> tuple[int, int, int, int]:
    considered = postings if limit <= 0 else postings[:limit]
    inserted = updated = duplicates = 0
    for posting in considered:
        outcome = db.upsert_job(posting)
        if outcome == "inserted":
            inserted += 1
        elif outcome == "updated":
            updated += 1
        else:
            duplicates += 1
    return len(considered), inserted, updated, duplicates


def discover(
    settings: Settings,
    db: Database,
    *,
    limit: int = 0,
    client: HttpClient | None = None,
    profile: Profile | None = None,
) -> DiscoverStats:
    own_client = client is None
    http = client or HttpxClient(settings.user_agent)
    stats = DiscoverStats()
    try:
        for index, company in enumerate(settings.companies):
            result = SourceResult(name=company.name, ats=company.ats)
            try:
                if company.ats == "greenhouse":
                    payload = http.get_json(greenhouse_url(company.board))
                    postings = parse_greenhouse(payload, company)
                elif company.ats == "lever":
                    payload = http.get_json(lever_url(company.board))
                    postings = parse_lever(payload, company)
                elif company.ats == "ashby":
                    payload = http.get_json(ashby_url(company.board))
                    postings = parse_ashby(payload, company)
                else:
                    raise ValueError(f"unknown ats {company.ats}")
                chosen = _prefer(postings, limit, profile)
                result.fetched, result.inserted, result.updated, result.duplicates = _store(db, chosen, 0)
            except Exception as exc:  # one board should not sink the run
                result.error = f"{type(exc).__name__}: {exc}"
            stats.sources.append(result)
            if settings.discover_delay and index < len(settings.companies) - 1:
                time.sleep(settings.discover_delay)

        for feed in settings.feeds:
            if not feed.enabled:
                continue
            result = SourceResult(name=feed.name, ats=feed.kind)
            try:
                if feed.kind == "rss":
                    postings = parse_rss(http.get_text(feed.url), feed)
                elif feed.kind == "json":
                    postings = parse_json_feed(http.get_json(feed.url), feed)
                else:
                    raise ValueError(f"unknown feed type {feed.kind}")
                chosen = _prefer(postings, limit, profile)
                result.fetched, result.inserted, result.updated, result.duplicates = _store(db, chosen, 0)
            except Exception as exc:
                result.error = f"{type(exc).__name__}: {exc}"
            stats.sources.append(result)
    finally:
        if own_client:
            http.close()
    return stats
