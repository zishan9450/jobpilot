"""Standing answers, past employers, relocation, and Lever option grouping."""

from __future__ import annotations

from jobpilot.apply.mapping import extract_controls, is_option_only, map_fields, past_employer_answer
from jobpilot.apply.standing import StandingAnswers, answer_for_label, latest_role
from jobpilot.profile import profile_from_mapping

LEVER = """
<form class="lever-application">
  <div class="application-question">
    <div class="application-label"><div class="text">Have you ever been employed by Stripe?</div></div>
    <label><input type="radio" name="cards[stripe]" id="stripe_yes"> Yes</label>
    <label><input type="radio" name="cards[stripe]" id="stripe_no"> No</label>
  </div>
  <div class="application-question">
    <div class="application-label"><div class="text">How did you hear about this role?</div></div>
    <label><input type="checkbox" name="cards[src][0]" id="src_naukri"> Naukri</label>
    <label><input type="checkbox" name="cards[src][1]" id="src_glass"> Glassdoor</label>
  </div>
  <label for="naukri">Naukri URL</label>
  <input id="naukri" name="naukri" type="text">
  <label for="other">Other URL</label>
  <input id="other" name="other" type="text">
  <label for="company">Current company</label>
  <input id="company" name="company" type="text">
  <label for="office">Are you able to work from the office 3 days a week?</label>
  <input id="office" name="office" type="text">
</form>
"""


def _profile():
    return profile_from_mapping(
        {
            "person": {"name": "Avery Shah", "email": "avery@example.com", "location": "Pune"},
            "experience": [
                {
                    "company": "Northwind",
                    "title": "Data Engineer",
                    "start": "Feb 2025",
                    "end": "Nov 2025",
                    "bullets": [{"text": "Built pipelines."}],
                },
                {
                    "company": "Contoso",
                    "title": "Software Engineer",
                    "start": "Nov 2025",
                    "end": "Present",
                    "bullets": [{"text": "Shipped jobs."}],
                },
            ],
        }
    )


def test_current_role_defaults_and_can_be_overridden() -> None:
    profile = _profile()
    assert latest_role(profile) == ("Contoso", "Software Engineer")
    assert answer_for_label(None, "Current company", profile) == "Contoso"
    assert answer_for_label(None, "Most recently worked at", profile) == "Contoso"
    assert answer_for_label(None, "Current employer", profile) == "Contoso"
    assert answer_for_label(None, "What is your current or previous job title?", profile) == "Software Engineer"
    overridden = StandingAnswers(current_company="Acme", current_title="Analyst")
    assert answer_for_label(overridden, "Current company", profile) == "Acme"
    assert answer_for_label(overridden, "Current title", profile) == "Analyst"


def test_naukri_and_other_url_map_to_links() -> None:
    standing = StandingAnswers(links={"naukri": "https://naukri.example/avery", "other": "https://avery.example"})
    assert answer_for_label(standing, "Naukri URL") == "https://naukri.example/avery"
    assert answer_for_label(standing, "Other URL") == "https://avery.example"
    assert answer_for_label(standing, "Website") == "https://avery.example"
    portfolio = StandingAnswers(links={"portfolio": "https://portfolio.example", "other": "https://avery.example"})
    assert answer_for_label(portfolio, "Website") == "https://portfolio.example"


def test_past_employer_is_yes_only_for_a_real_employer() -> None:
    profile = _profile()
    assert past_employer_answer(profile, "Have you ever been employed by Contoso?") == "Yes"
    assert past_employer_answer(profile, "Have you previously worked at Stripe?") == "No"
    assert past_employer_answer(profile, "Do you currently or have you previously worked for Databricks?") == "No"
    assert past_employer_answer(profile, "Have you ever interviewed at Anthropic before?") is None


def test_yes_alone_means_open_to_relocation() -> None:
    standing = StandingAnswers(relocate={"Yes": True})
    assert answer_for_label(standing, "Are you open to relocation for this role?") == "Yes, open to relocation"
    cities = StandingAnswers(relocate={"Pune": True, "Hyderabad": True})
    assert answer_for_label(cities, "Willing to relocate") == "Yes, Pune, Hyderabad"


def test_office_attendance_uses_the_standing_answer() -> None:
    standing = StandingAnswers(work_from_office_ok="yes")
    question = "Are you able to work from the office 3 days a week?"
    assert answer_for_label(standing, question) == "Yes"
    assert answer_for_label(standing, "Are you open to working in-person in one of our offices?") == "Yes"


def test_lever_options_attach_to_the_parent_question() -> None:
    controls, _submit = extract_controls(LEVER)
    labels = [control.label for control in controls]
    assert "Yes" not in labels
    assert "Naukri" not in labels
    assert "Have you ever been employed by Stripe?" in labels
    heard = next(control for control in controls if control.label.startswith("How did you hear"))
    assert heard.options == ["Naukri", "Glassdoor"]
    profile = _profile()
    plan = map_fields(
        LEVER,
        profile,
        [],
        url="https://jobs.lever.co/example/1/apply",
        ats="lever",
        supported=True,
        manual_reason=None,
        challenge=None,
        cover="",
        resume_path="",
        standing=StandingAnswers(
            links={"naukri": "https://naukri.example/avery", "other": "https://avery.example"},
            work_from_office_ok="no",
        ),
    )
    assert "Yes" not in plan.unknown_questions
    assert "Naukri" not in plan.unknown_questions
    assert "Glassdoor" not in plan.unknown_questions
    by_label = {field.label: field for field in plan.fields}
    assert by_label["Have you ever been employed by Stripe?"].value == "No"
    assert by_label["Naukri URL"].value == "https://naukri.example/avery"
    assert by_label["Other URL"].value == "https://avery.example"
    assert by_label["Current company"].value == "Contoso"
    assert by_label["Are you able to work from the office 3 days a week?"].value == "No"
    assert is_option_only("Yes")
    assert is_option_only("Female")
    assert not is_option_only("Naukri URL")
    assert not is_option_only("Current company")
