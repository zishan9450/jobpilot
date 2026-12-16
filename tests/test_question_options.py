"""Greenhouse questions, choice options, and what still counts as unanswered."""

from __future__ import annotations

from jobpilot.answers.bank import AnswerEntry
from jobpilot.apply.forms import plan_from_questions
from jobpilot.apply.mapping import field_needs_answer, is_option_only, map_fields, match_option
from jobpilot.apply.standing import StandingAnswers, answer_for_label
from jobpilot.profile import profile_from_mapping

CHOICES = """
<form>
  <div class="application-question">
    <div class="application-label"><div class="text">Are you willing to relocate to Bangalore?</div></div>
    <label><input type="radio" name="rel" id="rel_yes"> Yes</label>
    <label><input type="radio" name="rel" id="rel_no"> No</label>
  </div>
  <div class="application-question">
    <div class="application-label"><div class="text">Are you based out of Bangalore?</div></div>
    <label><input type="radio" name="base" id="base_yes"> Yes</label>
    <label><input type="radio" name="base" id="base_no"> No</label>
  </div>
  <div class="application-question">
    <div class="application-label"><div class="text">Total Years of experience</div></div>
    <label><input type="radio" name="yrs" id="y0"> 0 to 4 yrs</label>
    <label><input type="radio" name="yrs" id="y4"> 4 yrs to 6 yrs</label>
    <label><input type="radio" name="yrs" id="y6"> 6+ yrs</label>
  </div>
  <div class="application-question">
    <div class="application-label"><div class="text">Notice Period (In days)</div></div>
    <label><input type="radio" name="notice" id="n30"> 0 to 30 days</label>
    <label><input type="radio" name="notice" id="n60"> 30 to 60 days</label>
    <label><input type="radio" name="notice" id="n90"> 60 days</label>
  </div>
  <div class="application-question">
    <div class="application-label"><div class="text">Gender</div></div>
    <label><input type="radio" name="gender" id="g_m"> Male</label>
    <label><input type="radio" name="gender" id="g_f"> Female</label>
    <label><input type="radio" name="gender" id="g_d"> Prefer not to say</label>
  </div>
  <label for="over18">Are you over the age of 18?</label>
  <input id="over18" type="checkbox">
  <label for="privacy">I agree to the privacy policy</label>
  <input id="privacy" type="checkbox" required>
  <label for="why">Why this team?</label>
  <textarea id="why"></textarea>
</form>
"""


def _profile():
    return profile_from_mapping(
        {
            "person": {
                "name": "Avery Shah",
                "email": "avery@example.com",
                "location": "Pune, India",
                "links": {"website": ""},
            },
            "experience": [
                {
                    "company": "Contoso",
                    "title": "Data Engineer",
                    "start": "Nov 2025",
                    "end": "Present",
                    "bullets": [{"text": "Shipped pipelines."}],
                }
            ],
        }
    )


def _standing() -> StandingAnswers:
    return StandingAnswers(
        links={"portfolio": "https://avery.example", "twitter": "https://x.com/avery"},
        notice_period="60",
        relocate={"Yes": True},
        years_experience="4",
        sponsorship="no",
        india_authorized="yes",
    )


def test_greenhouse_uses_profile_history_and_standing_answers() -> None:
    profile = _profile()
    plan = plan_from_questions(
        [
            {
                "label": "Who is your current or previous employer?",
                "fields": [{"name": "employer", "type": "input_text"}],
            },
            {
                "label": "What is your current or previous job title?",
                "fields": [{"name": "title", "type": "input_text"}],
            },
            {
                "label": "Have you ever been employed by Stripe or a Stripe affiliate?",
                "fields": [
                    {
                        "name": "stripe",
                        "type": "multi_value_single_select",
                        "values": [{"label": "Yes"}, {"label": "No"}],
                    }
                ],
            },
            {"label": "Website", "fields": [{"name": "website", "type": "input_text"}]},
            {"label": "Twitter URL", "fields": [{"name": "twitter", "type": "input_text"}]},
            {"label": "What is your notice period?", "fields": [{"name": "notice", "type": "input_text"}]},
            {
                "label": "Are you authorized to work in the location(s) you selected?",
                "fields": [
                    {
                        "name": "auth",
                        "type": "multi_value_single_select",
                        "values": [{"label": "Yes"}, {"label": "No"}],
                    }
                ],
            },
            {
                "label": "Will you require sponsorship for a work permit?",
                "fields": [
                    {
                        "name": "sponsor",
                        "type": "multi_value_single_select",
                        "values": [{"label": "Yes"}, {"label": "No"}],
                    }
                ],
            },
            {
                "label": "Are you authorized to work in the location(s) you selected in your previous response?",
                "fields": [
                    {
                        "name": "auth2",
                        "type": "multi_value_single_select",
                        "values": [{"label": "Yes"}, {"label": "No"}],
                    }
                ],
            },
            {
                "label": (
                    "Will you require Stripe to sponsor you for a work permit now or in the future "
                    "for the location(s) you selected in in your previous response?"
                ),
                "fields": [
                    {
                        "name": "sponsor2",
                        "type": "multi_value_single_select",
                        "values": [{"label": "Yes"}, {"label": "No"}],
                    }
                ],
            },
        ],
        url="https://boards.greenhouse.io/stripe/jobs/1",
        ats="greenhouse",
        profile=profile,
        answers=[],
        cover="",
        resume_path="/tmp/resume.md",
        standing=_standing(),
    )
    by_label = {field.label: field for field in plan.fields}
    assert by_label["Who is your current or previous employer?"].value == "Contoso"
    assert by_label["What is your current or previous job title?"].value == "Data Engineer"
    assert by_label["Have you ever been employed by Stripe or a Stripe affiliate?"].value == "No"
    assert by_label["Have you ever been employed by Stripe or a Stripe affiliate?"].action == "select"
    assert by_label["Website"].value == "https://avery.example"
    assert by_label["Twitter URL"].value == "https://x.com/avery"
    assert by_label["What is your notice period?"].value == "60"
    assert by_label["Are you authorized to work in the location(s) you selected?"].value == "Yes"
    assert by_label["Will you require sponsorship for a work permit?"].value == "No"
    assert (
        by_label["Are you authorized to work in the location(s) you selected in your previous response?"].value
        == "Yes"
    )
    stripe_sponsor = (
        "Will you require Stripe to sponsor you for a work permit now or in the future "
        "for the location(s) you selected in in your previous response?"
    )
    assert by_label[stripe_sponsor].value == "No"
    assert stripe_sponsor not in plan.unknown_questions


def test_choice_fields_map_onto_options_or_stay_blank() -> None:
    plan = map_fields(
        CHOICES,
        _profile(),
        [],
        url="https://jobs.lever.co/example/1/apply",
        ats="lever",
        supported=True,
        manual_reason=None,
        challenge=None,
        cover="",
        resume_path="",
        standing=_standing(),
    )
    by_label = {field.label: field for field in plan.fields if field.label}
    assert by_label["Are you willing to relocate to Bangalore?"].value == "Yes"
    assert by_label["Are you based out of Bangalore?"].value == "No"
    assert by_label["Total Years of experience"].value == "4 yrs to 6 yrs"
    assert by_label["Notice Period (In days)"].value == "60 days"
    assert by_label["Gender"].value == "Prefer not to say"
    assert by_label["Are you over the age of 18?"].action == "check"
    assert by_label["I agree to the privacy policy"].action == "check"
    assert by_label["Why this team?"].action == "skip"
    assert by_label["Why this team?"].required is False
    assert match_option("2", ["0 to 4 yrs", "4 yrs to 6 yrs", "6+ yrs"]) == "0 to 4 yrs"
    assert match_option("9", ["Below 7 yrs", "7 yrs to 16 yrs", "16+ yrs"]) == "7 yrs to 16 yrs"
    assert match_option("3", ["Yes", "No"]) is None
    assert "0 to 4 yrs" not in plan.unknown_questions
    assert "Attach" not in plan.unknown_questions


def test_duration_and_attach_captions_are_not_questions() -> None:
    for label in ("0 to 4 yrs", "4 yrs to 6 yrs", "6 yrs", "16 yrs", "60 days", "6+ yrs", "Attach", "Not Applicable ✱"):
        assert is_option_only(label), label
    assert not is_option_only("Naukri URL")
    assert not is_option_only("Additional Attachments")
    assert not is_option_only("Current company")


def test_blank_labels_and_consent_prose_do_not_block_a_finished_form() -> None:
    from jobpilot.apply.mapping import FieldPlan

    blank = FieldPlan("#x", "", "file", "review", None, "unmapped")
    prose = FieldPlan(
        "#p",
        "I agree to the privacy policy and the terms of processing.",
        "textarea",
        "review",
        None,
        "needs you",
    )
    optional = FieldPlan("#c", "I agree to the privacy policy", "checkbox", "consent", None, "human")
    required = FieldPlan("#c", "I agree to the privacy policy", "checkbox", "consent", None, "human", required=True)
    checked = FieldPlan("#c", "I agree to the privacy policy", "checkbox", "check", "Yes", "consent", required=True)
    real = FieldPlan("#q", "Why this team?", "textarea", "queue", None, "queued", required=True)
    optional_text = FieldPlan("#n", "Nickname", "text", "queue", None, "queued", required=False)
    assert field_needs_answer(blank) is False
    assert field_needs_answer(prose) is False
    assert field_needs_answer(optional) is False
    assert field_needs_answer(required) is True
    assert field_needs_answer(checked) is False
    assert field_needs_answer(real) is True
    assert field_needs_answer(optional_text) is False


REMOTE = "If this role offers the option to work from a remote location, do you plan to work remotely?"
REMOTE_OPTIONS = [
    {"label": "Yes, I intend to work remotely."},
    {"label": "No, I intend to work from an office location."},
]


def test_inbox_yes_no_maps_onto_the_long_remote_options() -> None:
    question = {
        "label": REMOTE,
        "required": True,
        "fields": [{"name": "remote", "type": "multi_value_single_select", "values": REMOTE_OPTIONS}],
    }
    yes = plan_from_questions(
        [question],
        url="https://boards.greenhouse.io/stripe/jobs/1",
        ats="greenhouse",
        profile=_profile(),
        answers=[AnswerEntry(question=REMOTE, answer="Yes")],
        cover="",
        resume_path="",
    )
    no = plan_from_questions(
        [question],
        url="https://boards.greenhouse.io/stripe/jobs/1",
        ats="greenhouse",
        profile=_profile(),
        answers=[AnswerEntry(question=REMOTE, answer="No")],
        cover="",
        resume_path="",
        standing=StandingAnswers(work_from_office_ok="office"),
    )
    assert yes.fields[0].action == "select"
    assert yes.fields[0].value == "Yes, I intend to work remotely."
    assert yes.fields[0].source == "answer_bank"
    assert yes.unknown_questions == []
    assert no.fields[0].value == "No, I intend to work from an office location."
    assert no.unknown_questions == []


def test_named_city_relocation_is_no_when_only_another_city_is_listed() -> None:
    standing = StandingAnswers(relocate={"Pune": True})
    assert answer_for_label(standing, "Are you willing to relocate to Bangalore?") == "No"
    open_anywhere = StandingAnswers(relocate={"Yes": True})
    assert answer_for_label(open_anywhere, "Are you willing to relocate to Bangalore?") == "Yes"
