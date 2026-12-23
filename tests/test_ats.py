from __future__ import annotations

from pathlib import Path

from jobpilot.answers.bank import load_answer_file
from jobpilot.apply.detect import detect_ats
from jobpilot.apply.runner import SUBMIT_PHRASE, MemoryFiller, apply_html
from jobpilot.profile import Profile

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"


def _html(name: str) -> str:
    return (FIXTURES / name).read_text(encoding="utf-8")


def test_greenhouse_dry_run_fills_known_fields_and_does_not_submit(
    profile: Profile, answers_path: Path
) -> None:
    filler = MemoryFiller()
    plan, execution = apply_html(
        _html("greenhouse_form.html"),
        url="https://boards.greenhouse.io/example/jobs/101",
        profile=profile,
        answers=load_answer_file(answers_path),
        cover="Hello from the locked profile.",
        resume_path="/tmp/avery-resume.md",
        mode="dry-run",
        confirm=None,
        filler=filler,
    )
    assert plan.ats == "greenhouse"
    assert execution.submitted is False
    assert filler.submitted is False
    actions = {selector: (action, value) for action, selector, value in execution.actions}
    assert actions["#first_name"] == ("fill", "Avery")
    assert actions["#last_name"] == ("fill", "Shah")
    assert actions["#email"][1] == "avery.shah@example.com"
    assert actions["#resume"] == ("upload", "/tmp/avery-resume.md")
    auth = next(field for field in plan.fields if field.selector == "#question_auth")
    assert auth.action == "fill"
    assert auth.source == "answer_bank"
    assert auth.value
    assert actions["#question_auth"][0] == "fill"
    assert "#question_why" not in actions
    assert "Why do you want to work here?" in plan.unknown_questions
    assert execution.status == "needs_answers"
    assert not any(action == "check" for action, _selector, _value in execution.actions)
    assert not any(action == "submit" for action, _selector, _value in execution.actions)
    assert "password" not in " ".join(selector for _action, selector, _value in execution.actions)


def test_work_authorisation_without_a_saved_answer_stays_flagged(profile: Profile) -> None:
    plan, execution = apply_html(
        _html("greenhouse_form.html"),
        url="https://boards.greenhouse.io/example/jobs/101",
        profile=profile,
        answers=[],
        cover="",
        resume_path="/tmp/avery-resume.md",
    )
    auth = next(field for field in plan.fields if field.selector == "#question_auth")
    assert auth.action == "review"
    assert auth.value is None
    assert not execution.submitted


def test_lever_and_ashby_map_answers(profile: Profile, answers_path: Path) -> None:
    answers = load_answer_file(answers_path)
    lever, lever_run = apply_html(
        _html("lever_form.html"),
        url="https://jobs.lever.co/example/lev-1/apply",
        profile=profile,
        answers=answers,
        cover="",
        resume_path="/tmp/resume.md",
    )
    assert lever.ats == "lever"
    assert lever_run.submitted is False
    filled = {selector: value for action, selector, value in lever_run.actions if action == "fill"}
    assert filled["#name"] == "Avery Shah"
    assert filled["#notice"] == "30 days"

    ashby, ashby_run = apply_html(
        _html("ashby_form.html"),
        url="https://jobs.ashbyhq.com/example/ash-1/application",
        profile=profile,
        answers=answers,
        cover="",
        resume_path="/tmp/resume.md",
    )
    assert ashby.ats == "ashby"
    selected = {selector: value for action, selector, value in ashby_run.actions if action == "select"}
    assert "2020" in (selected["#ashby_python"] or "")
    assert ashby_run.submitted is False


def test_submit_requires_the_confirmation_phrase(profile: Profile) -> None:
    html = """
    <form>
      <label for="email">Email</label>
      <input id="email" type="email" required>
      <label for="resume">Resume/CV</label>
      <input id="resume" type="file" required>
      <button type="submit" id="submit_btn">Submit</button>
    </form>
    """
    url = "https://boards.greenhouse.io/example/jobs/9"
    blocked, blocked_run = apply_html(
        html,
        url=url,
        profile=profile,
        answers=[],
        cover="",
        resume_path="/tmp/resume.pdf",
        mode="submit",
        confirm="yes",
    )
    assert blocked_run.submitted is False
    assert blocked.ats == "greenhouse"
    sent, sent_run = apply_html(
        html,
        url=url,
        profile=profile,
        answers=[],
        cover="",
        resume_path="/tmp/resume.pdf",
        mode="submit",
        confirm=SUBMIT_PHRASE,
    )
    assert sent_run.submitted is True
    assert sent_run.actions[-1][0] == "submit"


def test_workday_captcha_and_login_stop_before_fill(profile: Profile) -> None:
    workday, workday_run = apply_html(
        _html("workday_wall.html"),
        url="https://example.wd5.myworkdayjobs.com/en-US/job/1",
        profile=profile,
        answers=[],
        cover="",
        resume_path="",
    )
    assert workday.supported is False
    assert workday_run.status == "manual"
    assert workday_run.actions == []

    captcha, captcha_run = apply_html(
        _html("captcha_wall.html"),
        url="https://boards.greenhouse.io/example/jobs/1",
        profile=profile,
        answers=[],
        cover="",
        resume_path="",
    )
    assert captcha.human_challenge == "captcha"
    assert captcha_run.status == "needs_human"
    assert captcha_run.actions == []

    login, login_run = apply_html(
        _html("login_wall.html"),
        url="https://jobs.lever.co/example/1",
        profile=profile,
        answers=[],
        cover="",
        resume_path="",
    )
    assert login.human_challenge == "login"
    assert login_run.actions == []
    assert detect_ats("https://boards.greenhouse.io/example/jobs/1", "<p>We use workday internally.</p>").ats == (
        "greenhouse"
    )
