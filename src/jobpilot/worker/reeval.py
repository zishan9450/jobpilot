"""Retry prepared, needs-you, and approved applications that have gone stale."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any

MAX_EVAL_ATTEMPTS = 3
EVAL_STALE = timedelta(hours=4)
_BACKOFF = (timedelta(0), timedelta(hours=2), timedelta(hours=6))
RETRY_STATUSES = ("prepared", "needs_you", "approved")
# Timer replan cannot clear these. A person has to retry or solve the wall.
_HOLD_NOT_FIXED_BY_REPLAN = (
    "captcha detected",
    "login detected",
    "the application form had no fields",
)


def hold_blocks_timer_replan(reason: str | None) -> bool:
    folded = (reason or "").casefold()
    return any(marker in folded for marker in _HOLD_NOT_FIXED_BY_REPLAN)


def captcha_hold(application: dict[str, Any] | None) -> bool:
    """Cloud Playwright cannot clear a CAPTCHA. Those rows wait in Quick-Finish."""
    if not application:
        return False
    review = application.get("review") if isinstance(application.get("review"), dict) else {}
    blob = " ".join(
        str(part or "")
        for part in (
            review.get("hold_reason"),
            review.get("human_challenge"),
            application.get("notes"),
        )
    ).casefold()
    return "captcha" in blob


@dataclass(frozen=True)
class EvalPlan:
    user_id: str
    application_id: str
    key: str
    run_after: datetime
    attempt: int


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value


def evaluation_backoff(attempts_done: int) -> timedelta:
    index = min(max(int(attempts_done), 0), len(_BACKOFF) - 1)
    return _BACKOFF[index]


def evaluation_key(application_id: str, attempt_number: int) -> str:
    return f"reeval:{application_id}:{attempt_number}"


def evaluation_due(
    *,
    attempts: int,
    last_evaluated: datetime | None,
    updated_at: datetime | None,
    now: datetime,
    in_flight: bool,
    stale: timedelta = EVAL_STALE,
) -> bool:
    if in_flight or attempts >= MAX_EVAL_ATTEMPTS:
        return False
    anchor = _aware(last_evaluated) or _aware(updated_at)
    if anchor is None:
        return True
    current = _aware(now) or now
    return current - anchor >= stale


def plan_reevaluations(rows: list[dict[str, Any]], now: datetime) -> list[EvalPlan]:
    """One next attempt per application. The key includes the attempt, so a rerun is a no-op."""
    current = _aware(now) or now.replace(tzinfo=timezone.utc)
    plans: list[EvalPlan] = []
    for row in rows:
        status = str(row.get("status") or "")
        if status not in RETRY_STATUSES:
            continue
        if hold_blocks_timer_replan(str(row.get("hold_reason") or row.get("notes") or "")):
            continue
        attempts = int(row.get("attempts") or 0)
        if not evaluation_due(
            attempts=attempts,
            last_evaluated=row.get("last_evaluated"),
            updated_at=row.get("updated_at"),
            now=current,
            in_flight=bool(row.get("in_flight")),
        ):
            continue
        # attempts is the count since the profile, settings, or saved answers
        # changed, so that cap can start over. sequence keeps the key unique.
        sequence = row.get("sequence")
        attempt = int(attempts if sequence is None else sequence) + 1
        application_id = str(row["id"])
        plans.append(
            EvalPlan(
                user_id=str(row["user_id"]),
                application_id=application_id,
                key=evaluation_key(application_id, attempt),
                run_after=current + evaluation_backoff(attempts),
                attempt=attempt,
            )
        )
    return plans


def schedule_reevaluations(store: Any, now: datetime | None = None) -> int:
    moment = now or datetime.now(timezone.utc)
    queued = 0
    for plan in plan_reevaluations(store.applications_for_reeval(), moment):
        store.enqueue(
            "evaluate_application",
            plan.user_id,
            {"application_id": plan.application_id},
            plan.key,
            run_after=plan.run_after,
        )
        queued += 1
    return queued
