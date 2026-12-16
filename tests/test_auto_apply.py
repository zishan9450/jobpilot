"""PDF resumes, form resolution, required questions, and the extra submit gates."""

from __future__ import annotations

import json
from pathlib import Path

from jobpilot.apply.forms import missing_core_fields, resolve_form_url
from jobpilot.apply.mapping import ApplyPlan, FieldPlan, map_fields
from jobpilot.apply.open_ended import blocks_llm, fill_open_ended, is_open_ended, llm_submit_block
from jobpilot.apply.policy import SubmitContext, decide
from jobpilot.models import JobPosting
from jobpilot.profile import Bullet, Person, Preferences, Profile, Role, load_profile
from jobpilot.tailor.pdf import markdown_to_pdf, uploadable_resume
from jobpilot.tailor.pipeline import tailor_job
from jobpilot.worker.settings import platform_token_cap

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


def _ctx(**overrides: object) -> SubmitContext:
    base = dict(
        source="auto",
        policy_on=True,
        pause_all=False,
        global_live=True,
        label="strong",
        score=0.82,
        min_score=0.70,
        unanswered=0,
        challenge=None,
        prompt_injection=False,
        validation_ok=True,
        submits_today=0,
        daily_cap=5,
        company_recent=False,
        ats="greenhouse",
        allowlist=("greenhouse", "ashby", "lever"),
        job_open=True,
        already_submitted=False,
    )
    base.update(overrides)
    return SubmitContext(**base)  # type: ignore[arg-type]


def _profile() -> Profile:
    return Profile(
        person=Person(name="Avery Shah", email="avery@example.com", phone="", location="Bengaluru", links={}),
        headline="Data engineer",
        skills=("Python", "SQL"),
        experience=(
            Role(
                company="Northwind Analytics",
                title="Data Engineer",
                start="2022-06",
                end="present",
                location="Bengaluru",
                bullets=(Bullet(id="b1", text="Built pipelines in Python and SQL."),),
            ),
        ),
        projects=(),
        education=(),
        preferences=Preferences(
            locations=("Bengaluru",),
            remote=None,
            seniority=(),
            target_titles=("Data Engineer",),
            dealbreakers=(),
            max_years_required=None,
            min_score=0.2,
        ),
    )


class _Draft:
    def __init__(self, answer: str, confidence: float) -> None:
        self.answer = answer
        self.confidence = confidence

    def complete(self, system: str, user: str) -> str:
        return json.dumps({"answer": self.answer, "confidence": self.confidence})


def _open_plan(label: str, *, required: bool = True) -> ApplyPlan:
    field = FieldPlan("#why", label, "textarea", "queue", None, "queued", question=label, required=required)
    return ApplyPlan(
        ats="greenhouse",
        url="https://boards.greenhouse.io/example/jobs/1",
        supported=True,
        manual_reason=None,
        human_challenge=None,
        fields=[field],
        unknown_questions=[label] if required else [],
        submit_selector="button",
    )


def test_markdown_becomes_a_pdf_and_never_a_markdown_upload(tmp_path: Path) -> None:
    pdf = markdown_to_pdf("# Avery Shah\nData engineer\nBuilt pipelines in Python.")
    assert pdf.startswith(b"%PDF")
    path = uploadable_resume(tmp_path, "# Avery\nPython and SQL.")
    assert path.endswith("resume.pdf")
    assert Path(path).read_bytes().startswith(b"%PDF")
    fallback = uploadable_resume(tmp_path / "fallback", "", b"%PDF-1.4\noriginal")
    assert Path(fallback).read_bytes().startswith(b"%PDF-1.4")
    assert uploadable_resume(tmp_path / "empty", "", b"not a pdf") == ""


def test_tailor_writes_pdf_and_keeps_markdown(tmp_path: Path) -> None:
    profile = load_profile(ROOT / "config" / "profile.example.yaml")
    job = JobPosting(
        source="greenhouse",
        external_id="1",
        company="Example Co",
        board="example",
        title="Data Engineer",
        location="Bengaluru",
        remote=None,
        url="https://boards.greenhouse.io/example/jobs/1",
        description="Build pipelines.",
        department="Data",
        posted_at=None,
    )
    record = tailor_job(profile, job, output_dir=tmp_path, provider=None, strict=False)
    assert record is not None
    assert record.resume_path.endswith(".pdf")
    assert Path(record.resume_path).read_bytes().startswith(b"%PDF")
    assert (Path(record.resume_path).parent / "resume.md").is_file()


def test_embedded_greenhouse_and_empty_ashby_forms() -> None:
    embed = (FIXTURES / "greenhouse_embed.html").read_text(encoding="utf-8")
    shell = (FIXTURES / "greenhouse_shell.html").read_text(encoding="utf-8")
    assert resolve_form_url("https://www.databricks.com/careers/job", embed).startswith(
        "https://job-boards.greenhouse.io/databricks/jobs/515151"
    )
    assert resolve_form_url("https://www.databricks.com/careers/job", shell) == (
        "https://job-boards.greenhouse.io/databricks/jobs/424242"
    )
    ashby = (FIXTURES / "ashby_shell.html").read_text(encoding="utf-8")
    plan = map_fields(
        ashby,
        _profile(),
        [],
        url="https://jobs.ashbyhq.com/acme/12345678-aaaa-bbbb-cccc-ddddeeeeffff",
        ats="ashby",
        supported=True,
        manual_reason=None,
        challenge=None,
        cover="",
        resume_path="",
    )
    assert plan.fields == []
    assert missing_core_fields(plan) == "the application form had no fields, so auto-submit is blocked"


def test_optional_questions_do_not_block_and_required_ones_do() -> None:
    html = """
    <label for="nick">Nickname</label><input id="nick" type="text">
    <label for="why">Why do you want to work here?</label><textarea id="why" required></textarea>
    """
    plan = map_fields(
        html,
        _profile(),
        [],
        url="https://boards.greenhouse.io/example/jobs/1",
        ats="greenhouse",
        supported=True,
        manual_reason=None,
        challenge=None,
        cover="",
        resume_path="/tmp/resume.pdf",
    )
    by_label = {field.label: field for field in plan.fields}
    assert by_label["Nickname"].action == "skip"
    assert "Nickname" not in plan.unknown_questions
    assert "Why do you want to work here?" in plan.unknown_questions


def test_llm_answers_stay_inside_the_resume(tmp_path: Path) -> None:
    del tmp_path
    profile = _profile()
    grounded = _open_plan("Why do you want to work here?")
    fill_open_ended(
        grounded,
        profile=profile,
        company="Example Co",
        title="Data Engineer",
        description="Build pipelines.",
        resume_text="Built pipelines in Python and SQL at Northwind Analytics.",
        standing=None,
        provider=_Draft("I build pipelines in Python and SQL at Northwind Analytics.", 0.9),
        allow=True,
    )
    drafted = grounded.fields[0]
    assert drafted.source == "llm"
    assert drafted.action == "fill"
    assert drafted.confidence == 0.9
    assert "Why do you want to work here?" not in grounded.unknown_questions

    invented = _open_plan("Why this company?")
    fill_open_ended(
        invented,
        profile=profile,
        company="Example Co",
        title="Data Engineer",
        description="Kubernetes platform.",
        resume_text="Built pipelines in Python and SQL.",
        standing=None,
        provider=_Draft("I worked at Google and used Kubernetes.", 0.95),
        allow=True,
    )
    assert invented.fields[0].value is None
    assert invented.fields[0].source != "llm"

    low = _open_plan("What motivates you?")
    fill_open_ended(
        low,
        profile=profile,
        company="Example Co",
        title="Data Engineer",
        description="Build pipelines.",
        resume_text="Built pipelines in Python and SQL.",
        standing=None,
        provider=_Draft("I build pipelines in Python and SQL at Northwind Analytics.", 0.4),
        allow=True,
    )
    assert low.fields[0].action == "review"
    assert llm_submit_block(low.fields, allow=True) == "an LLM answer is below the confidence gate"

    held = _open_plan("Tell us more")
    fill_open_ended(
        held,
        profile=profile,
        company="Example Co",
        title="Data Engineer",
        description="Build pipelines.",
        resume_text="Built pipelines in Python and SQL.",
        standing=None,
        provider=_Draft("I build pipelines in Python and SQL at Northwind Analytics.", 0.9),
        allow=False,
    )
    assert held.fields[0].action == "review"
    assert llm_submit_block(held.fields, allow=False) == "LLM answers are turned off for auto-submit"


def test_sensitive_questions_are_not_open_ended() -> None:
    labels = [
        "Do you agree to arbitration?",
        "Will you require visa sponsorship?",
        "Expected CTC",
        "Voluntary EEO self-identification",
        "Have you been convicted of a felony?",
        "What is your earliest start date?",
    ]
    for label in labels:
        assert blocks_llm(label) is True
        field = FieldPlan("#q", label, "textarea", "queue", None, "queued", required=True)
        assert is_open_ended(field) is False
    optional = FieldPlan("#n", "Anything else?", "textarea", "queue", None, "queued", required=False)
    assert is_open_ended(optional) is False
    assert blocks_llm("Why do you want to work here?") is False


def test_policy_strong_only_bulk_and_form_gates() -> None:
    assert decide(_ctx())[0] is True
    allowed, reason = decide(_ctx(strong_only=True, label="partial", score=0.8))
    assert allowed is False
    assert "not strong" in reason
    allowed, reason = decide(_ctx(source="bulk", policy_on=False))
    assert allowed is True
    assert reason == ""
    allowed, reason = decide(_ctx(source="bulk", policy_on=False, score=0.2, min_score=0.65))
    assert allowed is False
    assert "below" in reason
    gap = "the application form had no fields, so auto-submit is blocked"
    assert decide(_ctx(form_gap=gap)) == (False, gap)
    assert decide(_ctx(llm_block="an LLM answer is below the confidence gate"))[1].startswith("an LLM")


def test_platform_token_cap_override() -> None:
    assert platform_token_cap(200000, None) == 200000
    assert platform_token_cap(200000, 50000) == 50000
    assert platform_token_cap(200000, 0) == 0
