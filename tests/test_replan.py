"""A replan writes the application even when other questions are still pending."""

from __future__ import annotations

from jobpilot.apply.mapping import ApplyPlan, FieldPlan
from jobpilot.models import JobPosting
from jobpilot.profile import profile_from_mapping
from jobpilot.worker.pipeline import replan_application


def test_replan_persists_while_other_questions_remain(monkeypatch) -> None:
    plan = ApplyPlan(
        ats="greenhouse",
        url="https://boards.greenhouse.io/stripe/jobs/1",
        supported=True,
        manual_reason=None,
        human_challenge=None,
        fields=[
            FieldPlan("#open", "Still open?", "text", "review", None, "review", question="Still open?", required=True),
        ],
        unknown_questions=["Still open?"],
        submit_selector="button",
    )
    monkeypatch.setattr("jobpilot.worker.pipeline._fetch_html", lambda *_args, **_kwargs: "")
    monkeypatch.setattr("jobpilot.worker.pipeline._form_plan", lambda *_args, **_kwargs: (plan, {}))
    monkeypatch.setattr("jobpilot.worker.pipeline.load_standing", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("jobpilot.worker.pipeline._answers", lambda *_args, **_kwargs: [])
    monkeypatch.setattr("jobpilot.worker.pipeline._maybe_auto_apply", lambda *_args, **_kwargs: None)

    store = _Store()
    status = replan_application(store, "user-1", "app-1", settings=None)  # type: ignore[arg-type]
    assert status == "needs_you"
    assert store.wrote is not None
    assert store.wrote["status"] == "needs_you"
    assert store.wrote["review"]["hold_reason"] == "unanswered required field"
    assert store.still_pending == {"still open"}
    assert store.queued == ["Still open?"]


class _Store:
    def __init__(self) -> None:
        self.wrote: dict[str, object] | None = None
        self.still_pending: set[str] | None = None
        self.queued: list[str] = []

    def get_application(self, user_id: str, application_id: str) -> dict[str, object]:
        return {
            "status": "needs_you",
            "job_id": "job-1",
            "review": {},
            "cover_note": "",
        }

    def load_profile(self, user_id: str):
        return profile_from_mapping({"person": {"name": "Avery", "email": "a@example.com"}})

    def get_job(self, job_id: str) -> JobPosting:
        return JobPosting(
            source="greenhouse",
            external_id="1",
            company="Stripe",
            board="stripe",
            title="Analyst",
            location="Remote",
            remote=True,
            url="https://boards.greenhouse.io/stripe/jobs/1",
            description="",
            department="",
            posted_at=None,
        )

    def record_apply(self, user_id: str, application_id: str, **kwargs: object) -> None:
        self.wrote = kwargs

    def resolve_pending(self, user_id: str, application_id: str, still_pending: set[str]) -> None:
        self.still_pending = still_pending

    def queue_question(
        self,
        user_id: str,
        job_id: str,
        application_id: str,
        question: str,
        normalized: str,
        detail: dict | None = None,
    ) -> None:
        self.queued.append(question)
        self.detail = detail
