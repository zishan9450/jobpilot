"""Postgres queue. Claim with SKIP LOCKED so more than one worker is safe."""

from __future__ import annotations

from datetime import datetime, timezone

from jobpilot.worker.log import log_event
from jobpilot.worker.pipeline import (
    _maybe_auto_apply,
    prepare_application,
    provider_for,
    refresh_user,
    replan_application,
    revalidate,
    run_apply,
    run_discover,
    run_extract,
    send_digest,
    submit_eligible,
)
from jobpilot.worker.reeval import schedule_reevaluations
from jobpilot.worker.settings import WorkerSettings
from jobpilot.worker.store import Store


def _hour() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d%H")


def _day() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%d")


def dispatch(store: Store, settings: WorkerSettings, row: dict) -> None:
    kind = row["kind"]
    user_id = str(row["user_id"]) if row["user_id"] else None
    payload = row["payload"] if isinstance(row["payload"], dict) else {}
    store.actor()
    if kind == "discover":
        run_discover(store, settings, queue_id=str(row["id"]))
        if user_id is None:
            hour = _hour()
            day = _day()
            for ready in store.ready_users():
                store.enqueue("refresh", ready, {}, f"refresh:{ready}:{hour}")
                store.enqueue("digest", ready, {}, f"digest:{ready}:{day}")
            store.enqueue("reevaluate", None, {}, f"reevaluate:{hour}")
        return
    if kind == "reevaluate":
        queued = schedule_reevaluations(store)
        log_event("queue.reevaluate", queued=queued)
        return
    if user_id is None:
        raise RuntimeError(f"{kind} requires a user")
    if kind == "refresh":
        refresh_user(store, user_id, settings, rescore=bool(payload.get("rescore")))
        return
    if kind == "extract_resume":
        resume_id = str(payload.get("resume_id") or "")
        if not resume_id:
            raise RuntimeError("resume_id is required")
        run_extract(store, user_id, resume_id, settings)
        return
    if kind == "prepare_application":
        job_id = str(payload.get("job_id") or "")
        job = store.get_job(job_id)
        if job is None:
            raise RuntimeError("job not found")
        provider, source = provider_for(store, user_id, settings)
        application_id = prepare_application(store, user_id, job, settings, provider=provider, source=source)
        if application_id:
            _maybe_auto_apply(store, user_id, application_id, settings)
        return
    if kind == "apply":
        application_id = str(payload.get("application_id") or "")
        mode = str(payload.get("mode") or "dry-run")
        run_apply(
            store,
            user_id,
            application_id,
            settings,
            mode=mode,
            source=str(payload.get("source") or "manual"),
        )
        return
    if kind == "replan_application" or kind == "evaluate_application":
        application_id = str(payload.get("application_id") or "")
        outcome = replan_application(store, user_id, application_id, settings)
        log_event("queue.replan", application_id=application_id, outcome=outcome)
        return
    if kind == "submit_eligible":
        outcome = submit_eligible(store, user_id, settings)
        log_event("queue.submit_eligible", user_id=user_id, **outcome)
        return
    if kind == "digest":
        send_digest(store, user_id, settings)
        return
    if kind == "revalidate_application":
        application_id = str(payload.get("application_id") or "")
        revalidate(store, user_id, application_id)
        return
    raise RuntimeError(f"unknown work kind {kind}")


def process_available(store: Store, settings: WorkerSettings, worker_id: str = "worker") -> bool:
    """Claim and run one job. Returns False when the queue is empty."""
    store.enqueue("discover", None, {}, f"discover:{_hour()}")
    row = store.claim(worker_id)
    if row is None:
        store.conn.commit()
        return False
    store.conn.commit()
    try:
        dispatch(store, settings, row)
        store.complete(str(row["id"]))
        store.conn.commit()
        log_event("queue.done", kind=row["kind"], job_id=str(row["id"]))
    except Exception as exc:
        store.conn.rollback()
        store.fail(
            str(row["id"]),
            f"{type(exc).__name__}: {exc}",
            int(row["attempts"]),
            int(row["max_attempts"]),
        )
        store.conn.commit()
        log_event("queue.failed", kind=row["kind"], job_id=str(row["id"]), error=type(exc).__name__)
    return True
