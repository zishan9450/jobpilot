"""Repeated questions, checkbox answers, and conditional follow-ups."""

from __future__ import annotations

from jobpilot.answers.bank import AnswerEntry, match_question
from jobpilot.apply.forms import plan_from_questions
from jobpilot.apply.mapping import FieldPlan, field_needs_answer, map_fields
from jobpilot.apply.questions import answers_compatible, encode_choices, followup_applies
from jobpilot.apply.runner import SUBMIT_PHRASE, ApplyPlan, MemoryFiller, execute_plan
from jobpilot.profile import profile_from_mapping
from jobpilot.textutil import normalize_question
from jobpilot.worker.pipeline import _fan_out_resolved

PRIOR = "Which of the following apply to you?"
FOLLOW = (
    "If you selected a response to the prior question other than 'none of the above,' "
    "please confirm whether any of the following also applies to you."
)


def _profile():
    return profile_from_mapping(
        {
            "person": {"name": "Avery Shah", "email": "avery@example.com", "location": "Pune, India"},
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


def _plan(questions: list[dict], answers: list[AnswerEntry] | None = None):
    return plan_from_questions(
        questions,
        url="https://boards.greenhouse.io/databricks/jobs/1",
        ats="greenhouse",
        profile=_profile(),
        answers=answers or [],
        cover="",
        resume_path="",
        company="Databricks",
    )


def _choice(label: str, options: list[str], *, kind: str = "multi_value_single_select", required: bool = True) -> dict:
    return {
        "label": label,
        "required": required,
        "fields": [
            {
                "name": label,
                "type": kind,
                "values": [{"label": option} for option in options],
            }
        ],
    }


def test_normalize_ignores_punctuation_and_required_markers() -> None:
    plain = normalize_question("Are you authorized to work in the US?")
    assert normalize_question("Are you authorized to work in the US? *") == plain
    assert normalize_question("Are you authorized to work in the US? (required)") == plain


def test_company_specific_answers_do_not_cross_companies() -> None:
    here = AnswerEntry("Why do you want to work here?", "The lakehouse.", tags=("company:Databricks",))
    named = AnswerEntry("Why do you want to work at Anthropic?", "The research.", tags=("company:Anthropic",))
    assert match_question("Why do you want to work here?", [here], company="Databricks") is not None
    assert match_question("Why do you want to work here?", [here], company="Anthropic") is None
    assert match_question("Why do you want to work at Databricks?", [named], company="Databricks") is None
    found = match_question("Why do you want to work at Anthropic?", [named], company="Anthropic")
    assert found is not None and found.answer == "The research."
    assert answers_compatible(
        "Will you require sponsorship?",
        "Supabase",
        "Will you require sponsorship?",
        "Power Digital",
    )


def test_same_answer_text_at_two_companies_prefers_this_company() -> None:
    rows = [
        AnswerEntry("Why do you want to work here?", "Anthropic research.", tags=("company:Anthropic",)),
        AnswerEntry("Why do you want to work here?", "The lakehouse.", tags=("company:Databricks",)),
    ]
    found = match_question("Why do you want to work here?", rows, company="Databricks")
    assert found is not None
    assert found.answer == "The lakehouse."


def test_follow_up_is_not_required_when_the_prior_answer_is_none() -> None:
    plan = _plan(
        [
            _choice(PRIOR, ["Veteran", "None of the above"], kind="multi_value_multi_select"),
            _choice(FOLLOW, ["Disability", "None of these"], kind="multi_value_multi_select"),
        ],
        [AnswerEntry(PRIOR, encode_choices(["None of the above"]))],
    )
    follow = next(field for field in plan.fields if field.label == FOLLOW)
    assert follow.action == "skip"
    assert follow.conditional is True
    assert follow.context == PRIOR
    assert FOLLOW not in plan.unknown_questions
    assert field_needs_answer(follow) is False
    assert followup_applies(FOLLOW, "None of the above") is False


def test_follow_up_stays_with_context_when_the_prior_answer_reveals_it() -> None:
    plan = _plan(
        [
            _choice(PRIOR, ["Veteran", "None of the above"], kind="multi_value_multi_select"),
            _choice(FOLLOW, ["Disability", "None of these"], kind="multi_value_multi_select"),
        ],
        [AnswerEntry(PRIOR, encode_choices(["Veteran"]))],
    )
    follow = next(field for field in plan.fields if field.label == FOLLOW)
    assert follow.conditional is True
    assert follow.context == PRIOR
    assert follow.options == ["Disability", "None of these"]
    assert follow.multi is True
    assert FOLLOW in plan.unknown_questions
    assert field_needs_answer(follow) is True


def test_unanswered_prior_does_not_block_on_a_hidden_follow_up() -> None:
    plan = _plan(
        [
            _choice(PRIOR, ["Veteran", "None of the above"]),
            _choice(FOLLOW, ["Disability", "None of these"]),
        ]
    )
    assert PRIOR in plan.unknown_questions
    assert FOLLOW not in plan.unknown_questions
    follow = next(field for field in plan.fields if field.label == FOLLOW)
    assert follow.action == "skip"
    assert field_needs_answer(follow) is False
    assert followup_applies(FOLLOW, None) is None


def test_if_yes_follow_up_is_skipped_when_the_prior_answer_is_no() -> None:
    label = "If yes, describe the sponsorship you need."
    plan = _plan(
        [
            _choice("Will you require sponsorship?", ["Yes", "No"]),
            {
                "label": label,
                "required": True,
                "fields": [{"name": "detail", "type": "textarea"}],
            },
        ],
        [AnswerEntry("Will you require sponsorship?", "No")],
    )
    follow = next(field for field in plan.fields if field.label == label)
    assert follow.action == "skip"
    assert label not in plan.unknown_questions
    assert plan.fields[0].value == "No"
    revealed = _plan(
        [
            _choice("Will you require sponsorship?", ["Yes", "No"]),
            {
                "label": label,
                "required": True,
                "fields": [{"name": "detail", "type": "textarea"}],
            },
        ],
        [AnswerEntry("Will you require sponsorship?", "Yes")],
    )
    shown = next(field for field in revealed.fields if field.label == label)
    assert shown.action == "review"
    assert shown.context == "Will you require sponsorship?"
    assert shown.required is True
    assert label in revealed.unknown_questions


def test_multi_select_round_trips_into_checkbox_checks() -> None:
    html = """
    <form>
      <div class="application-question">
        <div class="application-label"><div class="text">Which sources apply?</div></div>
        <label><input type="checkbox" name="src[]" id="src_a" required> Naukri</label>
        <label><input type="checkbox" name="src[]" id="src_b" required> Glassdoor</label>
      </div>
      <button type="submit" id="submit">Submit</button>
    </form>
    """
    question = "Which sources apply?"
    saved = encode_choices(["Naukri", "Glassdoor"])
    plan = map_fields(
        html,
        _profile(),
        [AnswerEntry(question, saved)],
        url="https://jobs.lever.co/example/1/apply",
        ats="lever",
        supported=True,
        manual_reason=None,
        challenge=None,
        cover="",
        resume_path="",
    )
    field = next(item for item in plan.fields if item.label == question)
    assert field.multi is True
    assert field.options == ["Naukri", "Glassdoor"]
    assert field.action == "check"
    assert question not in plan.unknown_questions
    _execution = execute_plan(plan, MemoryFiller(), mode="dry-run", confirm=None)
    checks = [selector for action, selector, _value in _execution.actions if action == "check"]
    assert checks == ["#src_a", "#src_b"]

    blank = map_fields(
        html,
        _profile(),
        [],
        url="https://jobs.lever.co/example/1/apply",
        ats="lever",
        supported=True,
        manual_reason=None,
        challenge=None,
        cover="",
        resume_path="",
    )
    waiting = next(item for item in blank.fields if item.label == question)
    assert waiting.action == "review"
    assert waiting.options == ["Naukri", "Glassdoor"]
    assert question in blank.unknown_questions


def test_greenhouse_multi_select_uses_the_saved_options() -> None:
    plan = _plan(
        [_choice("Which languages do you use?", ["Python", "SQL", "Go"], kind="multi_value_multi_select")],
        [AnswerEntry("Which languages do you use?", encode_choices(["Python", "SQL"]))],
    )
    field = plan.fields[0]
    assert field.multi is True
    assert field.action == "check"
    assert field.value == encode_choices(["Python", "SQL"])
    assert plan.unknown_questions == []


def test_hidden_conditional_is_not_treated_as_required() -> None:
    html = """
    <form>
      <label for="name">First Name</label>
      <input id="name" required>
      <div class="application-question" style="display: none">
        <div class="application-label"><div class="text">If you selected yes, explain the circumstances.</div></div>
        <textarea id="hidden_follow" required></textarea>
      </div>
    </form>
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
        resume_path="",
    )
    assert all("explain the circumstances" not in (field.label or "") for field in plan.fields)
    assert not any("explain" in question for question in plan.unknown_questions)


def test_filler_checks_the_prior_question_before_the_follow_up() -> None:
    plan = ApplyPlan(
        ats="lever",
        url="https://jobs.lever.co/example/1/apply",
        supported=True,
        manual_reason=None,
        human_challenge=None,
        fields=[
            FieldPlan(
                "#follow",
                "If yes, explain",
                "textarea",
                "fill",
                "Because",
                "answer_bank",
                conditional=True,
                context="Any of these?",
            ),
            FieldPlan("#prior", "Any of these?", "choice", "check", "Yes", "answer_bank"),
        ],
        unknown_questions=[],
        submit_selector="#submit",
    )
    execution = execute_plan(plan, MemoryFiller(), mode="dry-run", confirm=None)
    assert [(action, selector) for action, selector, _value in execution.actions] == [
        ("check", "#prior"),
        ("fill", "#follow"),
    ]


def test_a_follow_up_revealed_after_filling_blocks_submit_until_it_is_answered() -> None:
    plan = ApplyPlan(
        ats="greenhouse",
        url="https://boards.greenhouse.io/databricks/jobs/1",
        supported=True,
        manual_reason=None,
        human_challenge=None,
        fields=[
            FieldPlan(
                "#none",
                PRIOR,
                "choice",
                "check",
                "Veteran",
                "answer_bank",
                required=True,
            )
        ],
        unknown_questions=[],
        submit_selector="#submit",
    )

    def reveal() -> list[FieldPlan]:
        return [
            FieldPlan(
                "#follow",
                FOLLOW,
                "textarea",
                "review",
                None,
                "needs you",
                required=True,
                conditional=True,
                context=PRIOR,
            )
        ]

    execution = execute_plan(plan, MemoryFiller(), mode="submit", confirm=SUBMIT_PHRASE, reveal=reveal)
    assert execution.submitted is False
    assert execution.status == "needs_answers"
    assert FOLLOW in plan.unknown_questions
    assert [action for action, _selector, _value in execution.actions] == ["check"]


def test_replan_fans_out_to_matching_applications_only() -> None:
    queued: list[str] = []

    class _Store:
        def answers(self, user_id: str):
            return [("Are you authorized to work in India?", "Yes", [])]

        def enqueue(self, kind: str, user_id: str, payload: dict, key: str) -> None:
            queued.append(payload["application_id"])

    _fan_out_resolved(
        _Store(),
        "user-1",
        "app-src",
        "Databricks",
        ["Why do you want to work here?", "Are you authorized to work in India?"],
        [
            {"application_id": "app-src", "question": "Why do you want to work here?", "company": "Databricks"},
            {"application_id": "same", "question": "Why do you want to work here?", "company": "Databricks"},
            {"application_id": "other", "question": "Why do you want to work here?", "company": "Anthropic"},
            {
                "application_id": "sponsor",
                "question": "Will you require sponsorship? *",
                "company": "Supabase",
            },
            {
                "application_id": "paraphrase",
                "question": "Are you legally authorized to work in India?",
                "company": "Power Digital",
            },
        ],
    )
    assert queued == ["same", "paraphrase"]
