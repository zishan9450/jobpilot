"""Dedupe, ingest filter, shard, pacing, prepare budget, and re-evaluation planning."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from jobpilot.apply.pacing import hourly_submit_budget, next_submit_at
from jobpilot.db import Database
from jobpilot.discover.boards import Board, select_boards, token_status
from jobpilot.discover.ingest import location_allowed, posting_kept, role_allowed, role_keywords
from jobpilot.discover.shard import board_shard
from jobpilot.models import JobPosting
from jobpilot.worker.budget import prepare_run_limit
from jobpilot.worker.reeval import evaluation_backoff, evaluation_key, plan_reevaluations

UTC = timezone.utc
KOLKATA = "Asia/Kolkata"


def _job(**overrides: object) -> JobPosting:
    base = dict(
        source="greenhouse",
        external_id="1",
        company="Example Co",
        board="example",
        title="Data Engineer",
        location="Bengaluru, India",
        remote=False,
        url="https://boards.greenhouse.io/example/jobs/1",
        description="Python and SQL",
        department="Data",
        posted_at=None,
    )
    base.update(overrides)
    return JobPosting(**base)  # type: ignore[arg-type]


def test_normalized_company_and_city_are_one_posting(tmp_path: Path) -> None:
    db = Database(tmp_path / "jobs.db")
    assert db.upsert_job(_job()) == "inserted"
    duplicate = _job(
        source="lever",
        external_id="other",
        board="copy",
        company="Example Co Inc.",
        location="Bangalore",
        url="https://jobs.lever.co/copy/other",
    )
    assert db.upsert_job(duplicate) == "duplicate"
    assert db.count_jobs() == 1
    db.close()


def test_canonical_apply_url_collapses_tracking_and_application_suffix(tmp_path: Path) -> None:
    db = Database(tmp_path / "jobs.db")
    assert db.upsert_job(_job()) == "inserted"
    same_link = _job(
        source="ashby",
        external_id="ash-9",
        board="other",
        company="Different Name",
        title="Backend Engineer",
        location="Remote, United States",
        url="https://job-boards.greenhouse.io/example/jobs/1/application?gh_src=abc&utm_source=list",
    )
    assert db.upsert_job(same_link) == "duplicate"
    assert db.count_jobs() == 1
    db.close()


def test_location_prefilter_keeps_india_remote_apac_and_anywhere() -> None:
    assert location_allowed("Pune, India", False) is True
    assert location_allowed("Bangalore", False) is True
    assert location_allowed("Remote - APAC", None) is True
    assert location_allowed("Anywhere", False) is True
    assert location_allowed("Work from home", None) is True
    assert location_allowed("New York, NY", False) is False
    assert location_allowed("Indiana, USA", False) is False
    assert location_allowed("United States", True) is True
    assert location_allowed("London", False, extra_places=("London",)) is True


def test_role_prefilter_uses_profile_titles_and_the_data_family() -> None:
    keywords = role_keywords(["Data Engineer"])
    assert role_allowed("Senior Data Engineer", "", keywords) is True
    assert role_allowed("Analytics Engineer", "Data", keywords) is True
    assert role_allowed("Backend Engineer", "Platform", keywords) is True
    assert role_allowed("Support Associate", "Support", keywords) is False
    kept = posting_kept(_job(title="Support Associate", department="Support", location="Pune, India"), keywords)
    assert kept is False
    dropped = posting_kept(_job(location="Austin, TX", remote=False), keywords)
    assert dropped is False
    remote = posting_kept(_job(title="Backend Engineer", location="United States", remote=True), keywords)
    assert remote is True


def test_each_board_is_fetched_in_exactly_one_hour() -> None:
    boards = [f"co-{index}" for index in range(180)]
    seen: list[str] = []
    for hour in range(24):
        due = [board for board in boards if board_shard(board) == hour]
        seen.extend(due)
    assert sorted(seen) == sorted(boards)
    assert len(seen) == len(boards)


def test_hourly_budget_spreads_a_cap_of_20() -> None:
    assert hourly_submit_budget(20) == 2
    assert hourly_submit_budget(12) == 1
    assert hourly_submit_budget(1) == 1
    assert hourly_submit_budget(0) == 0
    assert hourly_submit_budget(25) == 3


def test_pacing_waits_for_the_morning_and_the_next_hour() -> None:
    before = datetime(2026, 12, 16, 3, 0, tzinfo=UTC)  # 08:30 in Kolkata
    opened = next_submit_at(before, KOLKATA, daily_cap=20, queued_in=lambda _start, _end: 0, jitter_seconds=600)
    assert opened is not None
    local = opened.astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert (local.hour, local.minute) == (9, 10)

    at_ten = datetime(2026, 12, 16, 4, 30, tzinfo=UTC)  # 10:00 in Kolkata

    def queued(start: datetime, _end: datetime) -> int:
        hour = start.astimezone(timezone(timedelta(hours=5, minutes=30))).hour
        return 2 if hour == 10 else 0

    later = next_submit_at(at_ten, KOLKATA, daily_cap=20, queued_in=queued, jitter_seconds=300)
    assert later is not None
    later_local = later.astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert later_local.hour == 11
    assert later_local.minute == 5

    evening = datetime(2026, 12, 16, 15, 45, tzinfo=UTC)  # 21:15 in Kolkata
    morning = next_submit_at(evening, KOLKATA, daily_cap=20, queued_in=lambda _start, _end: 0, jitter_seconds=0)
    assert morning is not None
    morning_local = morning.astimezone(timezone(timedelta(hours=5, minutes=30)))
    assert morning_local.day == 17
    assert (morning_local.hour, morning_local.minute) == (9, 0)


def test_prepare_budget_feeds_twenty_submits() -> None:
    assert prepare_run_limit(per_run=24, daily_cap=20, prepared_today=0) == 24
    assert prepare_run_limit(per_run=24, daily_cap=20, prepared_today=24) == 4
    assert prepare_run_limit(per_run=24, daily_cap=20, prepared_today=28) == 0
    assert prepare_run_limit(per_run=8, daily_cap=20, prepared_today=0) == 8


def test_reevaluation_retries_stale_applications_at_most_three_times() -> None:
    now = datetime(2026, 12, 16, 12, tzinfo=UTC)
    old = now - timedelta(hours=5)
    fresh = now - timedelta(minutes=20)
    rows = [
        {
            "id": "app-a",
            "user_id": "user-1",
            "status": "needs_you",
            "attempts": 0,
            "last_evaluated": None,
            "updated_at": old,
            "in_flight": False,
        },
        {
            "id": "app-b",
            "user_id": "user-1",
            "status": "prepared",
            "attempts": 3,
            "last_evaluated": old,
            "updated_at": old,
            "in_flight": False,
        },
        {
            "id": "app-c",
            "user_id": "user-1",
            "status": "approved",
            "attempts": 1,
            "last_evaluated": now - timedelta(hours=1),
            "updated_at": old,
            "in_flight": False,
        },
        {
            "id": "app-d",
            "user_id": "user-1",
            "status": "prepared",
            "attempts": 0,
            "last_evaluated": None,
            "updated_at": fresh,
            "in_flight": False,
        },
        {
            "id": "app-e",
            "user_id": "user-1",
            "status": "needs_you",
            "attempts": 1,
            "last_evaluated": old,
            "updated_at": old,
            "in_flight": True,
        },
        {
            "id": "app-f",
            "user_id": "user-1",
            "status": "submitted",
            "attempts": 0,
            "last_evaluated": None,
            "updated_at": old,
            "in_flight": False,
        },
    ]
    plans = plan_reevaluations(rows, now)
    assert [plan.application_id for plan in plans] == ["app-a"]
    assert plans[0].key == evaluation_key("app-a", 1)
    assert plans[0].run_after == now
    retry = plan_reevaluations(
        [
            {
                "id": "app-a",
                "user_id": "user-1",
                "status": "needs_you",
                "attempts": 1,
                "last_evaluated": old,
                "updated_at": old,
                "in_flight": False,
            }
        ],
        now,
    )
    assert retry[0].key == "reeval:app-a:2"
    assert retry[0].run_after - now == evaluation_backoff(1)
    assert evaluation_backoff(0) == timedelta(0)
    assert evaluation_backoff(2) == timedelta(hours=6)


def test_token_status_drops_only_missing_boards() -> None:
    assert token_status(200) == "keep"
    assert token_status(404) == "drop"
    assert token_status(410) == "drop"
    assert token_status(429) == "retry"
    assert token_status(500) == "retry"


def test_committed_registry_is_a_validated_board_list() -> None:
    from jobpilot.discover.boards import load_boards

    boards = [board for board in load_boards() if board.enabled]
    assert 500 <= len(boards) <= 1000
    assert {board.kind for board in boards} <= {"greenhouse", "lever", "ashby"}
    assert len({(board.kind, board.board) for board in boards}) == len(boards)


def test_select_boards_prefers_priority_and_caps() -> None:
    boards = [
        Board("Zed", "greenhouse", "zed", priority=False),
        Board("Acme", "ashby", "acme", priority=True),
        Board("Bee", "lever", "bee", priority=True),
    ]
    chosen = select_boards(boards, limit=2)
    assert [board.board for board in chosen] == ["acme", "bee"]
