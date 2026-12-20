"""Daily-cap accounting, submit retries, country options, choice answers, closed jobs."""

from __future__ import annotations

import json
import logging
from datetime import datetime, timedelta, timezone
from pathlib import Path
from types import SimpleNamespace

from jobpilot.apply.confirm import ats_probe_url, posting_is_closed
from jobpilot.apply.detect import detect_challenge
from jobpilot.apply.forms import plan_from_questions
from jobpilot.apply.limits import SubmitEvent, cap_count, company_blocked, idempotency_blocks
from jobpilot.apply.mapping import ApplyPlan, FieldPlan, match_option
from jobpilot.apply.open_ended import fill_open_ended, llm_submit_block
from jobpilot.models import JobPosting
from jobpilot.profile import Bullet, Person, Preferences, Profile, Role
from jobpilot.worker.pipeline import _cover_file, _maybe_auto_apply, prepare_application, run_apply
from jobpilot.worker.queue import dispatch
from jobpilot.worker.reeval import plan_reevaluations

ROOT = Path(__file__).resolve().parents[1]
COUNTRIES = ["British Indian Ocean Territory", "Indiana", "India", "Indonesia", "United States"]


def _event(**overrides: object) -> SubmitEvent:
    base = dict(
        application_id="app-1",
        application_status="prepared",
        queue_status="done",
        mode="submit",
        kind="queue",
    )
    base.update(overrides)
    return SubmitEvent(**base)  # type: ignore[arg-type]


def test_running_submit_does_not_block_itself_or_spend_the_cap() -> None:
    running = _event(queue_status="running")
    assert cap_count([running], exclude_application_id="app-1") == 0
    assert company_blocked([running], exclude_application_id="app-1") is False
    assert cap_count([running], exclude_application_id="app-2") == 1
    assert company_blocked([running], exclude_application_id="app-2") is True


def test_a_second_company_submit_stays_blocked_and_a_downgrade_does_not_spend_the_cap() -> None:
    downgraded = _event(application_id="app-1", queue_status="done", mode="submit")
    other = _event(application_id="app-2", queue_status="done", mode="submit")
    failed = _event(application_id="app-3", queue_status="failed", mode="submit")
    dry = _event(application_id="app-4", queue_status="done", mode="dry-run")
    submitted = _event(
        application_id="app-5",
        application_status="submitted",
        queue_status="",
        mode="submit",
        kind="submission",
    )
    assert cap_count([downgraded, dry, failed]) == 0
    assert cap_count([submitted, _event(application_id="app-5", queue_status="running")]) == 1
    assert company_blocked([downgraded], exclude_application_id="app-1") is False
    assert company_blocked([other], exclude_application_id="app-1") is True
    assert company_blocked([submitted], exclude_application_id="app-1") is True
    assert company_blocked([failed, dry], exclude_application_id="app-1") is False


def test_held_submit_can_be_queued_again_and_a_live_one_cannot() -> None:
    assert idempotency_blocks(None, active_only=True) is False
    assert idempotency_blocks("done", active_only=True) is False
    assert idempotency_blocks("failed", active_only=True) is False
    assert idempotency_blocks("queued", active_only=True) is True
    assert idempotency_blocks("running", active_only=True) is True
    assert idempotency_blocks("done", active_only=False) is True


def test_maybe_auto_apply_requeues_a_finished_submit_and_skips_a_submitted_application() -> None:
    store = _ApplyStore()
    settings = SimpleNamespace(allow_live_submit=True)
    _maybe_auto_apply(store, "user-1", "app-1", settings)  # type: ignore[arg-type]
    submit_keys = [item for item in store.enqueued if item[2] == "submit"]
    assert submit_keys
    assert submit_keys[0][1] is True
    store.keys["apply:app-1:submit"] = "done"
    before = len(store.enqueued)
    _maybe_auto_apply(store, "user-1", "app-1", settings)  # type: ignore[arg-type]
    assert [item[2] for item in store.enqueued[before:]] == ["submit"]
    store.keys["apply:app-1:submit"] = "queued"
    held = len(store.enqueued)
    _maybe_auto_apply(store, "user-1", "app-1", settings)  # type: ignore[arg-type]
    assert len([item for item in store.enqueued[held:] if item[2] == "submit"]) == 0

    store.status = "submitted"
    skipped = len(store.enqueued)
    _maybe_auto_apply(store, "user-1", "app-1", settings)  # type: ignore[arg-type]
    assert len(store.enqueued) == skipped


def test_manual_review_copilot_blocks_auto_submit_even_when_settings_are_on() -> None:
    store = _CopilotApplyStore(apply_mode="manual_review")
    settings = SimpleNamespace(allow_live_submit=True)
    _maybe_auto_apply(store, "user-1", "app-1", settings)  # type: ignore[arg-type]
    assert [item[2] for item in store.enqueued] == ["dry-run"]


def test_full_auto_copilot_queues_submit_when_gates_pass() -> None:
    store = _CopilotApplyStore(apply_mode="full_auto")
    settings = SimpleNamespace(allow_live_submit=True)
    _maybe_auto_apply(store, "user-1", "app-1", settings)  # type: ignore[arg-type]
    assert any(item[2] == "submit" for item in store.enqueued)


def test_run_apply_refuses_a_second_submit() -> None:
    store = _ClosedStore(status="submitted")
    result = run_apply(store, "user-1", "app-1", SimpleNamespace(), mode="submit")  # type: ignore[arg-type]
    assert result == {"status": "submitted", "skipped": True}
    assert store.wrote is None


def test_india_does_not_match_a_longer_country_name() -> None:
    assert match_option("India", COUNTRIES) == "India"
    assert match_option("india", ["British Indian Ocean Territory", "Indiana", "Indonesia"]) is None
    assert match_option("Pune", ["India", "United States"]) == "India"
    assert match_option("Pune, India", ["India", "United States"]) == "India"
    assert match_option("Pune", ["Pune", "Mumbai", "India"]) == "Pune"


def test_current_location_dropdown_uses_the_country() -> None:
    profile = _profile(location="Pune")
    plan = plan_from_questions(
        [
            {
                "label": "Current location",
                "required": True,
                "fields": [
                    {
                        "type": "multi_value_single_select",
                        "values": [{"label": "India"}, {"label": "United States"}],
                    }
                ],
            }
        ],
        url="https://boards.greenhouse.io/cognite/jobs/1",
        ats="greenhouse",
        profile=profile,
        answers=[],
        cover="",
        resume_path="",
    )
    chosen = next(field for field in plan.fields if field.label == "Current location")
    assert chosen.value == "India"
    assert chosen.options == ["India", "United States"]


def test_choice_llm_selects_a_listed_option_and_logs_rejects(caplog) -> None:
    caplog.set_level(logging.INFO, logger="jobpilot.worker")
    profile = _profile()
    plan = ApplyPlan(
        ats="greenhouse",
        url="https://example.com/job",
        supported=True,
        manual_reason=None,
        human_challenge=None,
        fields=[
            FieldPlan(
                "#q",
                "Have you ever interviewed here before?",
                "multi_value_single_select",
                "review",
                None,
                "needs you",
                question="Have you ever interviewed here before?",
                required=True,
                options=["Yes", "No"],
            )
        ],
        unknown_questions=["Have you ever interviewed here before?"],
        submit_selector="button",
    )
    provider = _Provider('{"answer": "Yes", "confidence": 0.9}')
    fill_open_ended(
        plan,
        profile=profile,
        company="Cognite",
        title="Data Engineer",
        description="",
        resume_text="",
        standing=None,
        provider=provider,
        allow=True,
    )
    field = plan.fields[0]
    assert field.action == "select"
    assert field.value == "Yes"
    assert field.source == "llm"
    assert plan.unknown_questions == []

    rejected = ApplyPlan(
        ats="greenhouse",
        url="https://example.com/job",
        supported=True,
        manual_reason=None,
        human_challenge=None,
        fields=[
            FieldPlan(
                "#q",
                "Can you write production-level code?",
                "select",
                "review",
                None,
                "needs you",
                question="Can you write production-level code?",
                required=True,
                options=["Yes", "No"],
            )
        ],
        unknown_questions=["Can you write production-level code?"],
        submit_selector="button",
    )
    fill_open_ended(
        rejected,
        profile=profile,
        company="Cognite",
        title="Data Engineer",
        description="",
        resume_text="",
        standing=None,
        provider=_Provider('{"answer": "Maybe", "confidence": 0.9}'),
        allow=True,
    )
    assert rejected.fields[0].action == "review"
    assert _reasons(caplog)["invalid_option"] == 1

    low = ApplyPlan(
        ats="greenhouse",
        url="https://example.com/job",
        supported=True,
        manual_reason=None,
        human_challenge=None,
        fields=[
            FieldPlan(
                "#q",
                "3+ years of experience with dbt?",
                "radio",
                "review",
                None,
                "needs you",
                question="3+ years of experience with dbt?",
                required=True,
                options=["Yes", "No"],
            )
        ],
        unknown_questions=["3+ years of experience with dbt?"],
        submit_selector="button",
    )
    fill_open_ended(
        low,
        profile=profile,
        company="Cognite",
        title="Data Engineer",
        description="",
        resume_text="",
        standing=None,
        provider=_Provider('{"answer": "Yes", "confidence": 0.4}'),
        allow=True,
    )
    assert low.fields[0].action == "review"
    assert "confidence gate" in llm_submit_block(low.fields, allow=True)
    assert _reasons(caplog)["low_confidence"] == 1


def test_choice_llm_keeps_sensitive_questions_away_from_the_model() -> None:
    profile = _profile()
    labels = [
        "Do you agree to arbitration?",
        "Will you now or in the future require visa sponsorship?",
        "Equal employment opportunity race",
        "Have you been convicted of a felony?",
        "What is your available start date?",
    ]
    provider = _Provider("nope", error=AssertionError("model must not be called"))
    plan = ApplyPlan(
        ats="greenhouse",
        url="https://example.com/job",
        supported=True,
        manual_reason=None,
        human_challenge=None,
        fields=[
            FieldPlan(
                f"#{index}",
                label,
                "select",
                "review",
                None,
                "needs you",
                question=label,
                required=True,
                options=["Yes", "No"],
            )
            for index, label in enumerate(labels)
        ],
        unknown_questions=list(labels),
        submit_selector="button",
    )
    fill_open_ended(
        plan,
        profile=profile,
        company="Cognite",
        title="Data Engineer",
        description="",
        resume_text="",
        standing=None,
        provider=provider,
        allow=True,
    )
    assert provider.calls == 0
    assert all(field.source != "llm" for field in plan.fields)


def test_text_drafts_log_why_they_were_dropped(caplog) -> None:
    caplog.set_level(logging.INFO, logger="jobpilot.worker")
    profile = _profile()
    cases = [
        ('{"answer": "I doubled pipeline throughput.", "confidence": 0.95}', "validate_prose"),
        ('{"answer": "I used Databricks daily.", "confidence": 0.95}', "invented_skill"),
        ('{"answer": "", "confidence": 0.95}', "empty"),
    ]
    for payload, reason in cases:
        plan = _text_plan()
        fill_open_ended(
            plan,
            profile=profile,
            company="Cognite",
            title="Data Engineer",
            description="",
            resume_text="",
            standing=None,
            provider=_Provider(payload),
            allow=True,
        )
        assert plan.fields[0].source != "llm"
        assert reason in _reasons(caplog)

    plan = _text_plan()
    fill_open_ended(
        plan,
        profile=profile,
        company="Cognite",
        title="Data Engineer",
        description="",
        resume_text="",
        standing=None,
        provider=_Provider("", error=RuntimeError("down")),
        allow=True,
    )
    assert "error" in _reasons(caplog)


def test_closed_posting_detection_and_prepare_does_not_ask_for_a_resume() -> None:
    assert posting_is_closed(404, "") is True
    assert posting_is_closed(410, "gone") is True
    assert posting_is_closed(200, "<p>This position is no longer available.</p>") is True
    assert posting_is_closed(200, "<form>Apply</form>") is False
    assert posting_is_closed(500, "") is False
    assert posting_is_closed(0, "") is False
    assert ats_probe_url("greenhouse", "databricks", "1").endswith("/boards/databricks/jobs/1")
    assert "jobs.ashbyhq.com/snowflake/abc" in (ats_probe_url("ashby", "snowflake", "abc") or "")
    assert ats_probe_url("lever", "notion", "xyz", "").endswith("/postings/notion/xyz")
    page = "https://api.lever.co/v0/postings/notion/xyz"
    assert ats_probe_url("lever", "notion", "xyz", page) is None
    assert ats_probe_url("workday", "acme", "1") is None

    store = _SaveStore()
    application_id = prepare_application(
        store,  # type: ignore[arg-type]
        "user-1",
        _job(),
        SimpleNamespace(),  # type: ignore[arg-type]
        html="<h1>This job is closed</h1>",
    )
    assert application_id == "saved-1"
    assert store.saved["status"] == "rejected"
    assert store.saved["notes"] == "the job is no longer open"
    assert store.saved["review"]["closed"] is True


def test_prepare_logs_when_the_tailored_resume_is_rejected(monkeypatch, caplog) -> None:
    from jobpilot.models import TailorRecord

    caplog.set_level(logging.INFO, logger="jobpilot.worker")

    def rejected(*_args, **_kwargs):
        return TailorRecord(
            job_id="greenhouse:databricks:1",
            resume_md="",
            cover_note="",
            summary="",
            validation_ok=False,
            violations=[{"kind": "title", "text": "Stripe (Connect", "detail": "skill is not in the locked profile"}],
            rejected_drafts=[],
            used_fallback=True,
            bullet_ids=[],
            resume_path="",
            cover_path="",
        )

    monkeypatch.setattr("jobpilot.worker.pipeline.tailor_job", rejected)
    store = _PrepareStore()
    application_id = prepare_application(
        store,  # type: ignore[arg-type]
        "user-1",
        _job(),
        SimpleNamespace(),  # type: ignore[arg-type]
        html="<form>Apply</form>",
    )
    assert application_id is None
    events = []
    for record in caplog.records:
        if record.name != "jobpilot.worker":
            continue
        try:
            payload = json.loads(record.message)
        except json.JSONDecodeError:
            continue
        events.append(payload)
    rejected_events = [item for item in events if item.get("event") == "prepare.resume_rejected"]
    assert rejected_events
    assert rejected_events[0]["user_id"] == "user-1"
    assert rejected_events[0]["job_id"] == "greenhouse:databricks:1"
    assert rejected_events[0]["validation_ok"] is False
    assert rejected_events[0]["violation_count"] == 1


def test_prepare_closes_an_application_already_parked_in_needs_you() -> None:
    store = _NeedsYouStore()
    application_id = prepare_application(
        store,  # type: ignore[arg-type]
        "user-1",
        _job(),
        SimpleNamespace(),  # type: ignore[arg-type]
        html="<p>This posting has been filled.</p>",
    )
    assert application_id == "existing-1"
    assert store.wrote["status"] == "rejected"
    assert store.wrote["notes"] == "the job is no longer open"


def test_run_apply_rejects_a_removed_posting(monkeypatch) -> None:
    monkeypatch.setattr(
        "jobpilot.worker.pipeline._load_posting",
        lambda *_args, **_kwargs: (404, "", True),
    )

    def boom(*_args, **_kwargs):
        raise AssertionError("a closed posting must not be scraped into needs_you")

    monkeypatch.setattr("jobpilot.worker.pipeline._form_plan", boom)
    store = _ClosedStore(status="prepared")
    result = run_apply(store, "user-1", "app-1", SimpleNamespace(), mode="submit")  # type: ignore[arg-type]
    assert result["status"] == "rejected"
    assert store.wrote["status"] == "rejected"
    assert store.wrote["notes"] == "the job is no longer open"


def test_cover_file_is_written_for_replan(tmp_path: Path) -> None:
    path = _cover_file(tmp_path, "Hello from the stored note.")
    assert Path(path).read_text(encoding="utf-8") == "Hello from the stored note."
    assert _cover_file(tmp_path, "   ") == ""


def test_prepare_queue_triggers_auto_apply(monkeypatch) -> None:
    seen: list[str] = []
    monkeypatch.setattr("jobpilot.worker.queue.provider_for", lambda *_a, **_k: (None, "none"))
    monkeypatch.setattr("jobpilot.worker.queue.prepare_application", lambda *_a, **_k: "app-9")
    monkeypatch.setattr(
        "jobpilot.worker.queue._maybe_auto_apply",
        lambda *_a, **_k: seen.append(_a[2]),
    )
    store = SimpleNamespace(actor=lambda: None, get_job=lambda _job_id: object())
    dispatch(
        store,  # type: ignore[arg-type]
        SimpleNamespace(),  # type: ignore[arg-type]
        {"kind": "prepare_application", "user_id": "user-1", "payload": {"job_id": "job-1"}, "id": "q1"},
    )
    assert seen == ["app-9"]


def test_reeval_resets_after_new_inputs_without_reusing_an_old_key() -> None:
    now = datetime(2026, 12, 18, 12, tzinfo=timezone.utc)
    old = now - timedelta(hours=5)
    plans = plan_reevaluations(
        [
            {
                "id": "app-a",
                "user_id": "user-1",
                "status": "needs_you",
                "attempts": 0,
                "sequence": 3,
                "last_evaluated": old,
                "updated_at": old,
                "in_flight": False,
            }
        ],
        now,
    )
    assert [plan.key for plan in plans] == ["reeval:app-a:4"]
    assert (
        plan_reevaluations(
            [
                {
                    "id": "app-a",
                    "user_id": "user-1",
                    "status": "needs_you",
                    "attempts": 3,
                    "sequence": 3,
                    "last_evaluated": old,
                    "updated_at": old,
                    "in_flight": False,
                }
            ],
            now,
        )
        == []
    )


def test_passive_recaptcha_script_is_not_a_challenge() -> None:
    html = '<script src="https://www.google.com/recaptcha/api.js"></script><form>Apply</form>'
    assert detect_challenge(html) is None
    wall = (ROOT / "tests" / "fixtures" / "captcha_wall.html").read_text(encoding="utf-8")
    assert detect_challenge(wall) == "captcha"


class _Provider:
    def __init__(self, payload: str, error: Exception | None = None) -> None:
        self.payload = payload
        self.error = error
        self.calls = 0

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        if self.error is not None:
            raise self.error
        return self.payload


class _ApplyStore:
    def __init__(self) -> None:
        self.status = "prepared"
        self.enqueued: list[tuple[str, bool, str]] = []
        self.keys: dict[str, str] = {}

    def preferences_flags(self, user_id: str) -> dict[str, object]:
        return {
            "auto_apply": True,
            "auto_submit": True,
            "pause_all": False,
            "auto_submit_min_label": "partial",
            "auto_submit_min_score": 0.55,
            "daily_application_cap": 20,
            "timezone": "UTC",
            "ats_allowlist": ["greenhouse", "ashby", "lever"],
            "company_cooldown_days": 30,
        }

    def get_application(self, user_id: str, application_id: str) -> dict[str, object]:
        return {
            "id": application_id,
            "status": self.status,
            "job_id": "job-1",
            "company": "Cognite",
            "ats": "greenhouse",
            "validation_ok": True,
            "review": {},
        }

    def match_verdict(self, user_id: str, job_id: str) -> dict[str, object]:
        return {"label": "partial", "final_score": 0.8}

    def submits_today(self, user_id: str, tz: str = "UTC", exclude_application_id: str = "") -> int:
        return 0

    def company_submitted_today(
        self, user_id: str, company: str, tz: str = "UTC", exclude_application_id: str = ""
    ) -> bool:
        return False

    def company_recent(self, user_id: str, company: str, days: int) -> bool:
        return False

    def has_submit_audit(self, user_id: str, job_id: str) -> bool:
        return False

    def submit_count_between(self, user_id: str, start: datetime, end: datetime) -> int:
        return 0

    def record_apply(self, *args: object, **kwargs: object) -> None:
        raise AssertionError(kwargs.get("notes") or kwargs)

    def enqueue(self, kind: str, user_id: str, payload: dict, key: str, run_after=None, *, active_only: bool = False):
        existing = self.keys.get(key)
        if idempotency_blocks(existing, active_only=active_only):
            return
        self.keys[key] = "queued"
        self.enqueued.append((key, active_only, str(payload.get("mode"))))


class _CopilotApplyStore(_ApplyStore):
    def __init__(self, apply_mode: str) -> None:
        super().__init__()
        self.apply_mode = apply_mode
        self.holds: list[str] = []

    def get_application(self, user_id: str, application_id: str) -> dict[str, object]:
        row = super().get_application(user_id, application_id)
        row["copilot_id"] = "copilot-1"
        return row

    def load_copilot(self, user_id: str, copilot_id: str) -> dict[str, object]:
        return {
            "id": copilot_id,
            "user_id": user_id,
            "status": "active",
            "apply_mode": self.apply_mode,
            "daily_application_cap": 20,
            "job_match_enabled": True,
            "match_level": "high",
        }

    def record_apply(self, *args: object, **kwargs: object) -> None:
        self.holds.append(str(kwargs.get("notes") or ""))


class _SaveStore:
    def __init__(self) -> None:
        self.saved: dict[str, object] = {}

    def load_profile(self, user_id: str) -> Profile:
        return _profile()

    def save_application(self, user_id: str, job: JobPosting, **kwargs: object) -> str:
        self.saved = kwargs
        return "saved-1"


class _PrepareStore(_SaveStore):
    def answers(self, user_id: str) -> list[tuple[str, str, list[str]]]:
        return []

    def standing_row(self, user_id: str) -> None:
        return None


class _NeedsYouStore(_SaveStore):
    """save_application refuses to overwrite needs_you, so prepare must record it."""

    def get_application(self, user_id: str, application_id: str) -> dict[str, object]:
        return {"id": application_id, "status": "needs_you", "review": {}, "ats": "greenhouse"}

    def record_apply(self, user_id: str, application_id: str, **kwargs: object) -> None:
        self.wrote = kwargs

    def save_application(self, user_id: str, job: JobPosting, **kwargs: object) -> str:
        self.saved = kwargs
        return "existing-1"


class _ClosedStore:
    def __init__(self, status: str) -> None:
        self.status = status
        self.wrote: dict[str, object] | None = None

    def get_application(self, user_id: str, application_id: str) -> dict[str, object]:
        return {
            "id": application_id,
            "status": self.status,
            "job_id": "job-1",
            "company": "Databricks",
            "title": "Engineer",
            "ats": "greenhouse",
            "url": "https://boards.greenhouse.io/databricks/jobs/1",
            "review": {},
            "cover_note": "",
            "resume_md": "",
        }

    def load_profile(self, user_id: str) -> Profile:
        return _profile()

    def get_job(self, job_id: str) -> JobPosting:
        return _job()

    def record_apply(self, user_id: str, application_id: str, **kwargs: object) -> None:
        self.wrote = kwargs


def _profile(location: str = "Pune, India") -> Profile:
    return Profile(
        person=Person(name="Avery Shah", email="avery@example.com", phone="", location=location, links={}),
        headline="Data engineer",
        skills=("Python", "SQL"),
        experience=(
            Role(
                company="Northwind Analytics",
                title="Data Engineer",
                start="2022-06",
                end="present",
                location=location,
                bullets=(Bullet(id="b1", text="Built pipelines in Python and SQL."),),
            ),
        ),
        projects=(),
        education=(),
        preferences=Preferences(
            locations=(location,),
            remote=None,
            seniority=(),
            target_titles=("Data Engineer",),
            dealbreakers=(),
            max_years_required=None,
            min_score=0.2,
        ),
    )


def _job() -> JobPosting:
    return JobPosting(
        source="greenhouse",
        external_id="1",
        company="Databricks",
        board="databricks",
        title="Engineer",
        location="India",
        remote=None,
        url="https://boards.greenhouse.io/databricks/jobs/1",
        description="",
        department="",
        posted_at=None,
    )


def _text_plan() -> ApplyPlan:
    return ApplyPlan(
        ats="greenhouse",
        url="https://example.com/job",
        supported=True,
        manual_reason=None,
        human_challenge=None,
        fields=[
            FieldPlan(
                "#why",
                "Why this role?",
                "textarea",
                "queue",
                None,
                "queued",
                question="Why this role?",
                required=True,
            )
        ],
        unknown_questions=["Why this role?"],
        submit_selector="button",
    )


def _reasons(caplog) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in caplog.records:
        if record.name != "jobpilot.worker":
            continue
        try:
            payload = json.loads(record.message)
        except json.JSONDecodeError:
            continue
        if payload.get("event") != "llm.draft_skipped":
            continue
        reason = str(payload.get("reason") or "")
        counts[reason] = counts.get(reason, 0) + 1
    return counts
