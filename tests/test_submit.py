"""Auto-submit gates, redacted audit, encrypted standing answers, and confirmation pages."""

from __future__ import annotations

from pathlib import Path

import pytest
from cryptography.fernet import Fernet

from jobpilot.apply.audit import redact_audit_fields
from jobpilot.apply.confirm import confirmation_text, job_still_open
from jobpilot.apply.limits import SubmitEvent, counts_toward_cap
from jobpilot.apply.policy import SubmitContext, decide
from jobpilot.apply.standing import StandingAnswers, answer_for_label, sensitive_json
from jobpilot.worker.crypto import decrypt_secret, encrypt_secret

ROOT = Path(__file__).resolve().parents[1]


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


def test_every_auto_submit_gate() -> None:
    assert decide(_ctx()) == (True, "")
    gates = {
        "already_submitted": "already submitted",
        "pause_all": "pause all",
        "global_live": "live submit is off",
        "challenge": "captcha detected",
        "prompt_injection": "instructions aimed at a model",
        "validation_ok": "fact validation",
        "unanswered": "no saved answer",
        "job_open": "no longer open",
        "policy_on": "auto-submit is off",
        "label": "not strong or partial",
        "score": "below 0.70",
        "ats": "not on the allowlist",
        "submits_today": "daily application cap",
        "company_recent": "cooldown",
    }
    samples = {
        "already_submitted": True,
        "pause_all": True,
        "global_live": False,
        "challenge": "captcha",
        "prompt_injection": True,
        "validation_ok": False,
        "unanswered": 2,
        "job_open": False,
        "policy_on": False,
        "label": "weak",
        "score": 0.4,
        "ats": "workday",
        "submits_today": 5,
        "company_recent": True,
    }
    for name, expected in gates.items():
        allowed, reason = decide(_ctx(**{name: samples[name]}))
        assert allowed is False, name
        assert expected in reason, name


def test_hold_reason_names_auto_submit_off_and_live_submit_off() -> None:
    off, auto_reason = decide(_ctx(policy_on=False, global_live=False))
    live, live_reason = decide(_ctx(policy_on=True, global_live=False))
    assert off is False
    assert auto_reason == "auto-submit is off"
    assert live is False
    assert live_reason == "live submit is off"


def test_partial_at_the_threshold_can_submit() -> None:
    assert decide(_ctx(label="partial", score=0.70))[0] is True
    assert decide(_ctx(label="partial", score=0.69))[0] is False


def test_min_label_strong_blocks_a_partial_match() -> None:
    blocked, reason = decide(_ctx(label="partial", score=0.9, min_label="strong", strong_only=False))
    assert blocked is False
    assert "not strong" in reason
    allowed, _why = decide(_ctx(label="partial", score=0.9, min_label="partial", strong_only=False))
    assert allowed is True


def test_strong_only_still_requires_a_strong_label() -> None:
    blocked, reason = decide(_ctx(label="partial", score=0.9, strong_only=True, min_label="partial"))
    assert blocked is False
    assert "not strong" in reason


def test_one_application_per_company_per_day() -> None:
    blocked, reason = decide(_ctx(company_today=True))
    assert blocked is False
    assert "already has an application today" in reason
    assert decide(_ctx(source="manual", company_today=True))[0] is True


def test_manual_submit_skips_the_score_gate() -> None:
    allowed, reason = decide(_ctx(source="manual", label="weak", score=0.1, policy_on=False))
    assert allowed is True
    assert reason == ""
    blocked, why = decide(_ctx(source="manual", challenge="login"))
    assert blocked is False
    assert "login" in why


def test_idempotent_submit_refuses_a_second_time() -> None:
    first, _ = decide(_ctx())
    second, reason = decide(_ctx(already_submitted=True))
    assert first is True
    assert second is False
    assert "will not be sent again" in reason
    unconfirmed, why = decide(_ctx(already_submitted=True, label="strong"))
    assert unconfirmed is False
    assert "already submitted" in why


def test_audit_redacts_sensitive_values() -> None:
    fields = redact_audit_fields(
        [
            {"label": "Email", "action": "fill", "source": "profile", "value": "avery@example.com"},
            {"label": "Current CTC", "action": "fill", "source": "standing", "value": "1800000 INR"},
            {"label": "Gender", "action": "select", "source": "standing", "value": "Prefer not to say"},
            {"label": "Work authorisation", "action": "fill", "source": "standing", "value": "Yes"},
            {"label": "Resume", "action": "upload", "source": "profile", "value": "/tmp/resume.md"},
        ]
    )
    blob = str(fields)
    assert "1800000" not in blob
    assert "avery@example.com" in blob
    assert "[redacted]" in blob
    assert "[file]" in blob


def test_sensitive_answers_are_encrypted() -> None:
    key = Fernet.generate_key().decode("ascii")
    standing = StandingAnswers(
        current_ctc="1800000",
        expected_ctc="2400000",
        ctc_currency="INR",
        india_authorized="Yes",
    )
    ciphertext = encrypt_secret(sensitive_json(standing.sensitive_payload()), key)
    assert "1800000" not in ciphertext
    assert "2400000" not in ciphertext
    restored = decrypt_secret(ciphertext, key)
    assert "1800000" in restored
    assert answer_for_label(standing, "Expected CTC") == "2400000 INR"
    assert answer_for_label(standing, "Are you authorized to work in India?") == "Yes"
    assert answer_for_label(StandingAnswers(), "Current CTC") is None


def test_confirmation_pages_for_each_ats() -> None:
    greenhouse = (ROOT / "tests" / "fixtures" / "confirm_greenhouse.html").read_text(encoding="utf-8")
    ashby = (ROOT / "tests" / "fixtures" / "confirm_ashby.html").read_text(encoding="utf-8")
    lever = (ROOT / "tests" / "fixtures" / "confirm_lever.html").read_text(encoding="utf-8")
    assert confirmation_text(greenhouse)
    assert confirmation_text(ashby)
    assert confirmation_text(lever)
    assert confirmation_text("<p>Still filling the form</p>") is None
    assert counts_toward_cap(
        SubmitEvent(application_id="a", application_status="submit_unconfirmed", kind="submission")
    ) is False
    assert counts_toward_cap(
        SubmitEvent(application_id="a", application_status="submitted", kind="submission")
    ) is True
    assert job_still_open(200, "<p>Open role</p>") is True
    assert job_still_open(404, "") is False
    assert job_still_open(200, "This position has been filled") is False


def test_decline_to_self_identify() -> None:
    standing = StandingAnswers(demographic={"decline": "yes", "gender": "hidden"})
    assert answer_for_label(standing, "Gender") == "Prefer not to say"


@pytest.mark.parametrize("ats", ["greenhouse", "ashby", "lever"])
def test_allowlist_default_includes_the_three_boards(ats: str) -> None:
    assert decide(_ctx(ats=ats))[0] is True
