from __future__ import annotations

from pathlib import Path

from jobpilot.answers.bank import AnswerEntry, add_answer, import_answers, match_question
from jobpilot.db import Database


def _bank() -> list[AnswerEntry]:
    return [
        AnswerEntry("Are you authorized to work in India?", "Yes. I am an Indian citizen."),
        AnswerEntry("Are you authorized to work in Germany?", "No."),
        AnswerEntry("How many years of experience do you have with Python?", "Since 2020."),
        AnswerEntry("What is your notice period?", "30 days"),
    ]


def test_paraphrase_matches_and_country_conflict_does_not() -> None:
    entries = _bank()
    india = match_question("Are you legally authorized to work in India?", entries)
    assert india is not None
    assert "Indian citizen" in india.answer
    germany = match_question("Are you authorized to work in Germany?", entries)
    assert germany is not None
    assert germany.answer == "No."
    assert match_question("Tell us about a distributed systems migration you led.", entries) is None


def test_ambiguous_pair_is_queued_instead_of_guessed() -> None:
    entries = [
        AnswerEntry("How many years of experience do you have with Python?", "3"),
        AnswerEntry("How many years of experience do you have with SQL?", "3"),
    ]
    assert match_question("How many years of experience do you have?", entries) is None


def test_unknown_question_is_stored_once(tmp_path: Path, answers_path: Path) -> None:
    db = Database(tmp_path / "jobs.db")
    imported = import_answers(db, answers_path)
    assert imported >= 4
    from jobpilot.answers.bank import resolve_question

    assert resolve_question(db, "job-1", "Are you authorized to work in India?") is not None
    assert resolve_question(db, "job-1", "What is your favorite editor theme?") is None
    assert resolve_question(db, "job-1", "What is your favorite editor theme?") is None
    pending = db.list_pending()
    assert len(pending) == 1
    assert pending[0]["question"] == "What is your favorite editor theme?"
    db.close()


def test_add_answer_round_trip(tmp_path: Path) -> None:
    db = Database(tmp_path / "jobs.db")
    path = tmp_path / "answers.yaml"
    path.write_text("answers: []\n", encoding="utf-8")
    add_answer(db, path, "Can you work from Bengaluru?", "Yes.")
    assert "Bengaluru" in path.read_text(encoding="utf-8")
    found = match_question("Can you work from Bengaluru?", [])
    assert found is None
    from jobpilot.answers.bank import entries_from_db

    found = match_question("Can you work from Bengaluru?", entries_from_db(db))
    assert found is not None
    assert found.answer == "Yes."
    db.close()
