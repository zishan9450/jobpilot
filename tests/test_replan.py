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
    monkeypatch.setattr("jobpilot.worker.pipeline._load_posting", lambda *_args, **_kwargs: (200, "", False))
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


def test_replan_passes_a_stored_cover_letter(monkeypatch, tmp_path) -> None:
    plan = ApplyPlan(
        ats="greenhouse",
        url="https://boards.greenhouse.io/stripe/jobs/1",
        supported=True,
        manual_reason=None,
        human_challenge=None,
        fields=[FieldPlan("#note", "Note", "text", "fill", "ok", "profile", required=False)],
        unknown_questions=[],
        submit_selector="button",
    )
    seen: dict[str, object] = {}

    def form(*_args, **kwargs):
        seen["cover_path"] = kwargs.get("cover_path")
        return plan, {"form_source": "greenhouse_questions"}

    def cover(_destination, note: str) -> str:
        path = tmp_path / "cover.md"
        path.write_text(note, encoding="utf-8")
        return str(path)

    monkeypatch.setattr("jobpilot.worker.pipeline._load_posting", lambda *_args, **_kwargs: (200, "", False))
    monkeypatch.setattr("jobpilot.worker.pipeline._form_plan", form)
    monkeypatch.setattr("jobpilot.worker.pipeline._cover_file", cover)
    monkeypatch.setattr("jobpilot.worker.pipeline.load_standing", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("jobpilot.worker.pipeline._answers", lambda *_args, **_kwargs: [])
    monkeypatch.setattr("jobpilot.worker.pipeline._maybe_auto_apply", lambda *_args, **_kwargs: None)

    store = _Store(cover_note="A short note about the role.")
    status = replan_application(store, "user-1", "app-1", settings=None)  # type: ignore[arg-type]
    assert status == "prepared"
    assert seen["cover_path"] == str(tmp_path / "cover.md")
    assert (tmp_path / "cover.md").read_text(encoding="utf-8") == "A short note about the role."


def test_replan_keeps_a_captcha_in_needs_you(monkeypatch) -> None:
    plan = ApplyPlan(
        ats="greenhouse",
        url="https://boards.greenhouse.io/stripe/jobs/1",
        supported=True,
        manual_reason=None,
        human_challenge="captcha",
        fields=[FieldPlan("#name", "Name", "text", "fill", "Avery", "profile", required=True)],
        unknown_questions=[],
        submit_selector="button",
    )
    called = {"auto": 0}
    monkeypatch.setattr(
        "jobpilot.worker.pipeline._load_posting",
        lambda *_args, **_kwargs: (200, "<form></form>", False),
    )
    monkeypatch.setattr("jobpilot.worker.pipeline._form_plan", lambda *_args, **_kwargs: (plan, {}))
    monkeypatch.setattr("jobpilot.worker.pipeline.load_standing", lambda *_args, **_kwargs: None)
    monkeypatch.setattr("jobpilot.worker.pipeline._answers", lambda *_args, **_kwargs: [])

    def auto(*_args, **_kwargs):
        called["auto"] += 1

    monkeypatch.setattr("jobpilot.worker.pipeline._maybe_auto_apply", auto)
    store = _Store()
    status = replan_application(store, "user-1", "app-1", settings=None)  # type: ignore[arg-type]
    assert status == "needs_you"
    assert "captcha" in str(store.wrote["review"]["hold_reason"])
    assert called["auto"] == 0


class _Store:
    def __init__(self, cover_note: str = "") -> None:
        self.wrote: dict[str, object] | None = None
        self.still_pending: set[str] | None = None
        self.queued: list[str] = []
        self.cover_note = cover_note

    def get_application(self, user_id: str, application_id: str) -> dict[str, object]:
        return {
            "status": "needs_you",
            "job_id": "job-1",
            "review": {},
            "cover_note": self.cover_note,
            "resume_md": "",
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
