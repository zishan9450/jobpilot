"""Fuzzy matching for screening questions. Unknown questions are queued, not invented."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path

import yaml
from rapidfuzz import fuzz

from jobpilot.db import Database
from jobpilot.textutil import normalize_question, tokens

# Tokens that change the meaning of an otherwise similar question.
# "authorized to work in India" must not reuse an answer about Germany.
DIFFERENTIATORS = frozenset(
    {
        "india",
        "germany",
        "canada",
        "usa",
        "uk",
        "europe",
        "singapore",
        "python",
        "java",
        "sql",
        "spark",
        "pyspark",
        "typescript",
        "scala",
        "night",
        "day",
        "weekend",
        "visa",
        "sponsorship",
    }
)


@dataclass(frozen=True)
class AnswerEntry:
    question: str
    answer: str
    tags: tuple[str, ...] = ()

    @property
    def normalized(self) -> str:
        return normalize_question(self.question)


@dataclass(frozen=True)
class Match:
    question: str
    answer: str
    score: float


def _choose_exact(entries: list[AnswerEntry], company: str | None) -> AnswerEntry | None:
    """One saved row when several share the question text. Same answer, or this company."""
    from jobpilot.apply.questions import entry_company

    if not entries:
        return None
    if len(entries) == 1:
        return entries[0]
    pool = entries
    if company:
        wanted = normalize_question(company)
        scoped = [entry for entry in entries if normalize_question(entry_company(entry.tags) or "") == wanted]
        if len(scoped) == 1:
            return scoped[0]
        if scoped:
            pool = scoped
    answers = {entry.answer.strip() for entry in pool}
    if len(answers) == 1:
        return pool[0]
    return None


def _conflict(left: str, right: str) -> bool:
    left_marks = set(tokens(left)) & DIFFERENTIATORS
    right_marks = set(tokens(right)) & DIFFERENTIATORS
    return bool(left_marks and right_marks and left_marks != right_marks)


def match_question(
    question: str,
    entries: list[AnswerEntry],
    *,
    threshold: float = 88,
    margin: float = 8,
    company: str | None = None,
) -> Match | None:
    from jobpilot.apply.questions import answers_compatible, entry_company

    normalized = normalize_question(question)
    if not normalized:
        return None
    usable = [
        entry
        for entry in entries
        if answers_compatible(question, company, entry.question, entry_company(entry.tags))
    ]
    exact = [entry for entry in usable if entry.normalized == normalized]
    chosen = _choose_exact(exact, company)
    if chosen is not None:
        return Match(chosen.question, chosen.answer, 100.0)
    if exact:
        return None
    if len(normalized) < 12:
        return None

    scored: list[tuple[float, AnswerEntry]] = []
    for entry in usable:
        if _conflict(normalized, entry.normalized):
            continue
        score = max(
            float(fuzz.token_set_ratio(normalized, entry.normalized)),
            float(fuzz.token_sort_ratio(normalized, entry.normalized)),
        )
        scored.append((score, entry))
    scored.sort(key=lambda item: item[0], reverse=True)
    if not scored or scored[0][0] < threshold:
        return None
    if len(scored) > 1 and scored[1][0] >= threshold and scored[0][0] - scored[1][0] < margin:
        return None
    best_score, best = scored[0]
    return Match(best.question, best.answer, best_score)


def load_answer_file(path: Path) -> list[AnswerEntry]:
    if not path.exists():
        return []
    loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    rows = loaded.get("answers") if isinstance(loaded, dict) else None
    entries: list[AnswerEntry] = []
    if not isinstance(rows, list):
        return entries
    for item in rows:
        if not isinstance(item, dict):
            continue
        question = str(item.get("question") or "").strip()
        answer = str(item.get("answer") or "").strip()
        if not question or not answer:
            continue
        tags_raw = item.get("tags") or []
        tags = tuple(str(tag) for tag in tags_raw) if isinstance(tags_raw, list) else ()
        entries.append(AnswerEntry(question=question, answer=answer, tags=tags))
    return entries


def import_answers(db: Database, path: Path) -> int:
    entries = load_answer_file(path)
    for entry in entries:
        db.upsert_answer(entry.question, entry.normalized, entry.answer, list(entry.tags))
    return len(entries)


def entries_from_db(db: Database) -> list[AnswerEntry]:
    entries: list[AnswerEntry] = []
    for row in db.list_answers():
        tags = yaml.safe_load(row["tags"] or "[]")
        tag_tuple = tuple(str(tag) for tag in tags) if isinstance(tags, list) else ()
        entries.append(AnswerEntry(question=row["question"], answer=row["answer"], tags=tag_tuple))
    return entries


def add_answer(db: Database, path: Path, question: str, answer: str, tags: list[str] | None = None) -> None:
    entry = AnswerEntry(question=question.strip(), answer=answer.strip(), tags=tuple(tags or ()))
    db.upsert_answer(entry.question, entry.normalized, entry.answer, list(entry.tags))
    current = load_answer_file(path)
    kept = [item for item in current if item.normalized != entry.normalized]
    kept.append(entry)
    path.parent.mkdir(parents=True, exist_ok=True)
    payload = {
        "answers": [
            {"question": item.question, "answer": item.answer, "tags": list(item.tags)}
            for item in kept
        ]
    }
    path.write_text(yaml.safe_dump(payload, sort_keys=False, allow_unicode=True), encoding="utf-8")


def resolve_question(db: Database, job_id: str, question: str) -> Match | None:
    found = match_question(question, entries_from_db(db))
    if found is None:
        db.enqueue_question(job_id, question.strip(), normalize_question(question))
    return found
