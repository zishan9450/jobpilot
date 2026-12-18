"""Which submit attempts count toward the daily cap and the one-company-a-day rule.

A held or downgraded submit is not a submission. The job that is deciding
right now must not count itself, and a second application to that company
still does.
"""

from __future__ import annotations

from dataclasses import dataclass

_SUBMITTED = frozenset({"submitted", "submit_unconfirmed"})
_IN_FLIGHT = frozenset({"queued", "running"})


@dataclass(frozen=True)
class SubmitEvent:
    application_id: str
    application_status: str = ""
    queue_status: str = ""
    mode: str = ""
    kind: str = ""


def counts_toward_cap(event: SubmitEvent, *, exclude_application_id: str = "") -> bool:
    """True when this event uses one slot of the daily application cap.

    Confirmed submissions count. Queued or running submit jobs count, except
    the application currently being decided. A finished dry-run does not.
    """
    if event.kind == "submission":
        return event.application_status in _SUBMITTED
    if event.kind != "queue" or event.mode != "submit":
        return False
    if exclude_application_id and event.application_id == exclude_application_id:
        return False
    return event.queue_status in _IN_FLIGHT


def cap_count(events: list[SubmitEvent], *, exclude_application_id: str = "") -> int:
    ids = {
        event.application_id
        for event in events
        if event.application_id and counts_toward_cap(event, exclude_application_id=exclude_application_id)
    }
    return len(ids)


def blocks_company(event: SubmitEvent, *, exclude_application_id: str = "") -> bool:
    """True when another application to this company already used today's slot.

    The application passed as exclude is the one being decided. Its own
    in-flight or downgraded submit must not hold it. A different application's
    non-failed submit, or anyone's confirmed submission, still holds.
    """
    if not event.application_id:
        return False
    if exclude_application_id and event.application_id == exclude_application_id:
        return False
    if event.kind == "submission":
        return event.application_status in _SUBMITTED
    if event.kind != "queue" or event.mode != "submit":
        return False
    return event.queue_status != "failed"


def company_blocked(events: list[SubmitEvent], *, exclude_application_id: str = "") -> bool:
    return any(blocks_company(event, exclude_application_id=exclude_application_id) for event in events)


def idempotency_blocks(status: str | None, *, active_only: bool) -> bool:
    """Whether an existing queue row should stop a new insert of the same key.

    Discover ticks stay single-use. A finished submit key can be inserted
    again. A queued or running row always blocks, so two submits cannot run
    at once.
    """
    if not status:
        return False
    if active_only:
        return status in _IN_FLIGHT
    return True
