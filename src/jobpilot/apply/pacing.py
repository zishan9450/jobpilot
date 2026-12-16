"""Spread auto-submits across 09:00–21:00 in the user's timezone."""

from __future__ import annotations

import math
from collections.abc import Callable
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

ACTIVE_START_HOUR = 9
ACTIVE_END_HOUR = 21
ACTIVE_HOURS = ACTIVE_END_HOUR - ACTIVE_START_HOUR


def hourly_submit_budget(daily_cap: int, active_hours: int = ACTIVE_HOURS) -> int:
    """At most this many auto-submits in one active hour. The daily cap still applies."""
    cap = max(0, int(daily_cap))
    hours = active_hours if active_hours > 0 else ACTIVE_HOURS
    if cap == 0:
        return 0
    return max(1, math.ceil(cap / hours))


def zone_for(name: str) -> ZoneInfo:
    try:
        return ZoneInfo(name or "UTC")
    except Exception:
        return ZoneInfo("UTC")


def next_submit_at(
    now: datetime,
    tz_name: str,
    *,
    daily_cap: int,
    queued_in: Callable[[datetime, datetime], int],
    jitter_seconds: int,
) -> datetime | None:
    """UTC time for the next auto-submit, or None when no active hour has room.

    `queued_in(start, end)` counts submit jobs already scheduled in that window.
    Jitter is applied inside the chosen hour so a batch does not fire at :00.
    """
    budget = hourly_submit_budget(daily_cap)
    if budget <= 0:
        return None
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    tz = zone_for(tz_name)
    local = now.astimezone(tz)
    jitter = max(0, int(jitter_seconds))
    cursor = local
    if cursor.hour < ACTIVE_START_HOUR:
        cursor = cursor.replace(hour=ACTIVE_START_HOUR, minute=0, second=0, microsecond=0)
    elif cursor.hour >= ACTIVE_END_HOUR:
        nxt = cursor + timedelta(days=1)
        cursor = nxt.replace(hour=ACTIVE_START_HOUR, minute=0, second=0, microsecond=0)
    else:
        cursor = cursor.replace(minute=0, second=0, microsecond=0)

    for _ in range(ACTIVE_HOURS + 1):
        if not (ACTIVE_START_HOUR <= cursor.hour < ACTIVE_END_HOUR):
            nxt = cursor + timedelta(days=1)
            cursor = nxt.replace(hour=ACTIVE_START_HOUR, minute=0, second=0, microsecond=0)
            continue
        start = cursor
        end = start + timedelta(hours=1)
        if queued_in(start.astimezone(timezone.utc), end.astimezone(timezone.utc)) < budget:
            inside = start <= local < end
            if inside:
                delay = min(jitter, 15 * 60)
                candidate = local + timedelta(seconds=delay)
                if candidate >= end:
                    candidate = end - timedelta(seconds=1)
                return candidate.astimezone(timezone.utc)
            return (start + timedelta(seconds=min(jitter, 59 * 60))).astimezone(timezone.utc)
        cursor = end
    return None
