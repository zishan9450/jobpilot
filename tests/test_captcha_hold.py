"""CAPTCHA-held applications stay in Quick-Finish instead of cloud submit retries."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from jobpilot.worker.pipeline import _maybe_auto_apply, run_apply, submit_eligible
from jobpilot.worker.reeval import captcha_hold, plan_reevaluations

UTC = timezone.utc


def _row(**overrides: object) -> dict[str, object]:
    now = datetime(2026, 12, 23, 12, tzinfo=UTC)
    base: dict[str, object] = {
        "id": "app-a",
        "user_id": "user-1",
        "status": "needs_you",
        "attempts": 0,
        "sequence": 0,
        "last_evaluated": None,
        "updated_at": now - timedelta(hours=5),
        "in_flight": False,
        "hold_reason": "unanswered required field",
    }
    base.update(overrides)
    return base


def test_captcha_hold_reads_review_and_notes() -> None:
    assert captcha_hold({"review": {"hold_reason": "captcha detected"}, "notes": ""})
    assert captcha_hold({"review": {"human_challenge": "captcha"}, "notes": ""})
    assert captcha_hold({"review": {}, "notes": "captcha detected"})
    assert not captcha_hold({"review": {"hold_reason": "unanswered required field"}, "notes": ""})
    assert not captcha_hold(None)


def test_timer_reevaluation_still_skips_captcha_holds() -> None:
    now = datetime(2026, 12, 23, 12, tzinfo=UTC)
    captcha = _row(hold_reason="captcha detected")
    assert plan_reevaluations([captcha], now) == []


class _Store:
    def __init__(self, application: dict[str, object]) -> None:
        self.application = application
        self.queued: list[tuple[object, ...]] = []

    def preferences_flags(self, user_id: str) -> dict[str, object]:
        del user_id
        return {"auto_apply": True, "auto_submit": True, "pause_all": False}

    def get_application(self, user_id: str, application_id: str) -> dict[str, object]:
        del user_id, application_id
        return self.application

    def enqueue(self, *args: object, **kwargs: object) -> None:
        self.queued.append(args)

    def open_applications(self, user_id: str) -> list[dict[str, str]]:
        del user_id
        return [{"id": "app-1", "status": "needs_you"}]


def test_auto_apply_does_not_requeue_captcha_held_applications() -> None:
    store = _Store(
        {
            "id": "app-1",
            "status": "needs_you",
            "review": {"hold_reason": "captcha detected", "human_challenge": "captcha"},
            "notes": "captcha detected",
        }
    )
    _maybe_auto_apply(store, "user-1", "app-1", settings=None)  # type: ignore[arg-type]
    assert store.queued == []


def test_auto_submit_skips_captcha_held_applications_without_loading_the_profile() -> None:
    store = _Store(
        {
            "id": "app-1",
            "status": "needs_you",
            "job_id": "job-1",
            "review": {"hold_reason": "captcha detected"},
            "notes": "captcha detected",
        }
    )
    result = run_apply(store, "user-1", "app-1", settings=None, mode="submit", source="auto")  # type: ignore[arg-type]
    assert result["skipped"] is True
    assert result["detail"] == "captcha"


def test_submit_eligible_counts_captcha_holds_as_held(monkeypatch) -> None:
    store = _Store(
        {
            "id": "app-1",
            "status": "needs_you",
            "review": {"hold_reason": "captcha detected"},
            "notes": "captcha detected",
        }
    )
    called = {"n": 0}

    def boom(*_args, **_kwargs):
        called["n"] += 1
        raise AssertionError("captcha-held applications must not be submitted by the cloud worker")

    monkeypatch.setattr("jobpilot.worker.pipeline.run_apply", boom)
    outcome = submit_eligible(store, "user-1", settings=None)  # type: ignore[arg-type]
    assert outcome == {"submitted": 0, "held": 1}
    assert called["n"] == 0
