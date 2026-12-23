"""Embedding refreshes must not reset the re-eval cap, and stuck holds stay put."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from jobpilot.apply.mapping import ApplyPlan, FieldPlan
from jobpilot.apply.open_ended import fill_open_ended
from jobpilot.profile import profile_from_mapping
from jobpilot.worker.reeval import MAX_EVAL_ATTEMPTS, hold_blocks_timer_replan, plan_reevaluations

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


def test_max_eval_attempts_caps_timer_reevaluations_at_three() -> None:
    now = datetime(2026, 12, 23, 12, tzinfo=UTC)
    old = now - timedelta(hours=5)
    assert plan_reevaluations([_row(attempts=MAX_EVAL_ATTEMPTS, last_evaluated=old)], now) == []
    retry = plan_reevaluations([_row(attempts=2, last_evaluated=old, sequence=2)], now)
    assert len(retry) == 1
    assert retry[0].key == "reeval:app-a:3"


def test_captcha_and_empty_form_holds_are_skipped_by_timer_reevaluation() -> None:
    now = datetime(2026, 12, 23, 12, tzinfo=UTC)
    captcha = _row(hold_reason="captcha detected")
    empty = _row(id="app-b", hold_reason="the application form had no fields, so auto-submit is blocked")
    ordinary = _row(id="app-c", hold_reason="unanswered required field")
    plans = plan_reevaluations([captcha, empty, ordinary], now)
    assert [plan.application_id for plan in plans] == ["app-c"]
    assert hold_blocks_timer_replan("captcha detected")
    assert hold_blocks_timer_replan("the application form had no fields, so auto-submit is blocked")
    assert not hold_blocks_timer_replan("unanswered required field")


class _Counter:
    def __init__(self) -> None:
        self.calls = 0

    def complete(self, system: str, user: str) -> str:
        del system, user
        self.calls += 1
        return '{"answer": "I work with Python and SQL.", "confidence": 0.92}'


def _profile():
    return profile_from_mapping(
        {
            "person": {"name": "Avery Shah", "email": "avery@example.com", "phone": "", "location": "Bengaluru"},
            "skills": ["Python", "SQL"],
        }
    )


def _open_plan() -> ApplyPlan:
    return ApplyPlan(
        ats="greenhouse",
        url="https://boards.greenhouse.io/example/jobs/1",
        supported=True,
        manual_reason=None,
        human_challenge=None,
        fields=[
            FieldPlan(
                "#why",
                "Why do you want to work here?",
                "textarea",
                "queue",
                None,
                "queued",
                question="Why do you want to work here?",
                required=True,
            )
        ],
        unknown_questions=["Why do you want to work here?"],
        submit_selector="button",
    )


def test_unchanged_blank_question_reuses_the_prior_llm_draft() -> None:
    provider = _Counter()
    profile = _profile()
    resume = "Skills: Python and SQL."
    first = _open_plan()
    cache = fill_open_ended(
        first,
        profile=profile,
        company="Example Co",
        title="Data Engineer",
        description="Build pipelines.",
        resume_text=resume,
        standing=None,
        provider=provider,
        allow=True,
    )
    assert provider.calls == 1
    second = _open_plan()
    fill_open_ended(
        second,
        profile=profile,
        company="Example Co",
        title="Data Engineer",
        description="Build pipelines.",
        resume_text=resume,
        standing=None,
        provider=provider,
        allow=True,
        draft_cache=cache,
    )
    assert provider.calls == 1
    assert second.fields[0].source == "llm"
    assert second.fields[0].value
