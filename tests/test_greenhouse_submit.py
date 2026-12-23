"""Greenhouse resume, consent mapping, submit gates, and post-click classification."""

from __future__ import annotations

from pathlib import Path

from jobpilot.apply.confirm import classify_submit_outcome
from jobpilot.apply.forms import plan_from_questions
from jobpilot.apply.mapping import field_needs_answer, map_fields
from jobpilot.apply.runner import SUBMIT_PHRASE, MemoryFiller, apply_html, execute_plan, submit_allowed
from jobpilot.profile import profile_from_mapping

ROOT = Path(__file__).resolve().parents[1]
BOARD = (ROOT / "tests" / "fixtures" / "greenhouse_job_board.html").read_text(encoding="utf-8")
URL = "https://job-boards.greenhouse.io/vercel/jobs/1"


def _profile():
    return profile_from_mapping(
        {
            "person": {
                "name": "Avery Shah",
                "email": "avery@example.com",
                "phone": "917752899706",
                "location": "Bengaluru",
                "links": {},
            }
        }
    )


def _plan(resume_path: str = "/tmp/resume.pdf"):
    return map_fields(
        BOARD,
        _profile(),
        [],
        url=URL,
        ats="greenhouse",
        supported=True,
        manual_reason=None,
        challenge=None,
        cover="",
        resume_path=resume_path,
    )


def test_greenhouse_resume_attach_control_is_uploaded_and_required() -> None:
    plan = _plan()
    resume = next(field for field in plan.fields if field.selector == "#resume")
    assert resume.label == "Resume/CV"
    assert resume.action == "upload"
    assert resume.value == "/tmp/resume.pdf"
    assert resume.required is True
    skipped = _plan(resume_path="")
    empty = next(field for field in skipped.fields if field.selector == "#resume")
    assert field_needs_answer(empty) is True
    allowed, reason = submit_allowed("submit", SUBMIT_PHRASE, skipped)
    assert allowed is False
    assert "resume" in (reason or "") or "required field" in (reason or "")


def test_live_submit_is_blocked_when_resume_was_skipped() -> None:
    plan = _plan()
    resume = next(field for field in plan.fields if field.selector == "#resume")
    resume.action = "skip"
    resume.value = None
    filler = MemoryFiller()
    execution = execute_plan(plan, filler, mode="submit", confirm=SUBMIT_PHRASE)
    assert execution.submitted is False
    assert filler.submitted is False
    assert "resume" in (execution.blocked_reason or "") or "required field" in (execution.blocked_reason or "")


def test_required_privacy_acknowledgement_blocks_submit_until_selected() -> None:
    plan = _plan()
    privacy = next(field for field in plan.fields if "Privacy Notice" in field.label)
    assert privacy.kind == "select"
    assert privacy.action == "select"
    assert privacy.value
    assert "917752899706" not in (privacy.value or "")
    privacy.action = "review"
    privacy.value = None
    assert field_needs_answer(privacy) is True
    allowed, reason = submit_allowed("submit", SUBMIT_PHRASE, plan)
    assert allowed is False
    assert reason == "a required field has no saved answer"


def test_sms_consent_is_yes_no_not_the_phone_number() -> None:
    plan = _plan()
    sms = next(field for field in plan.fields if "SMS" in field.label)
    assert sms.kind == "select"
    assert sms.action == "select"
    assert sms.value == "Yes"
    assert sms.value != "917752899706"
    api = plan_from_questions(
        [
            {
                "label": (
                    "By selecting YES, I consent to receive recruiting SMS messages "
                    "at the phone number provided above."
                ),
                "required": True,
                "fields": [
                    {
                        "name": "question_sms",
                        "type": "multi_value_single_select",
                        "values": [{"label": "Yes"}, {"label": "No"}],
                    }
                ],
            },
            {
                "label": "Resume/CV",
                "required": False,
                "fields": [{"name": "resume", "type": "input_file", "values": []}],
            },
        ],
        url=URL,
        ats="greenhouse",
        profile=_profile(),
        answers=[],
        cover="",
        resume_path="/tmp/resume.pdf",
    )
    mapped = next(field for field in api.fields if "SMS" in field.label)
    assert mapped.value == "Yes"
    assert mapped.value != _profile().person.phone
    resume = next(field for field in api.fields if field.label == "Resume/CV")
    assert resume.action == "upload"
    assert resume.required is True


def test_post_click_confirmation_url_or_copy_is_submitted() -> None:
    status, reason = classify_submit_outcome(
        "https://job-boards.greenhouse.io/vercel/jobs/1/confirmation",
        "<p>Thanks</p>",
    )
    assert status == "submitted"
    status, _reason = classify_submit_outcome(
        URL,
        "<h1>Thank you for applying</h1>",
    )
    assert status == "submitted"
    assert reason


def test_post_click_security_code_is_needs_you() -> None:
    html = """
    <h1>Enter the 8-character security code we emailed you</h1>
    <input id="security_code" name="security_code" maxlength="8">
    """
    status, reason = classify_submit_outcome(URL, html)
    assert status == "needs_you"
    assert reason == "verification code required"


def test_post_click_form_still_open_or_validation_error_is_needs_you() -> None:
    html = """
    <form>
      <div class="error">This field is required</div>
      <button type="submit">Submit application</button>
    </form>
    """
    status, reason = classify_submit_outcome(URL, html)
    assert status == "needs_you"
    assert "required" in reason.casefold() or "form" in reason.casefold()
    still = classify_submit_outcome(
        URL,
        '<form><input id="email"><button type="submit">Submit application</button></form>',
    )
    assert still[0] == "needs_you"


def test_ambiguous_transition_is_submit_unconfirmed() -> None:
    status, reason = classify_submit_outcome(
        "https://job-boards.greenhouse.io/vercel/jobs/1/applied",
        "<p>Please wait while we process this.</p>",
    )
    assert status == "submit_unconfirmed"
    assert "confirmation" in reason


def test_greenhouse_dry_run_uploads_resume_from_job_board_html() -> None:
    filler = MemoryFiller()
    plan, execution = apply_html(
        BOARD,
        url=URL,
        profile=_profile(),
        answers=[],
        cover="",
        resume_path="/tmp/resume.pdf",
        filler=filler,
    )
    actions = {selector: action for action, selector, _value in execution.actions}
    assert actions["#resume"] == "upload"
    sms = next(field for field in plan.fields if "SMS" in field.label)
    assert sms.value == "Yes"
    assert execution.submitted is False
