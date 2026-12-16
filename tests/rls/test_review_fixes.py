"""Regressions for submit recording, account deletion, and per-user queue keys."""

from __future__ import annotations

import json
import uuid

import psycopg
import pytest

from jobpilot.worker.store import Store, connect

pytestmark = pytest.mark.rls


def _user(conn, email: str) -> str:
    user_id = str(uuid.uuid4())
    conn.execute(
        "insert into auth.users (id, email) values (%s, %s)",
        (user_id, email),
    )
    conn.commit()
    return user_id


def _as(conn, user_id: str) -> None:
    conn.execute("select set_config('jobpilot.actor', '', false)")
    conn.execute("select set_config('request.jwt.claim.sub', %s, true)", (user_id,))
    conn.execute(
        "select set_config('request.jwt.claims', %s, true)",
        (json.dumps({"sub": user_id, "role": "authenticated"}),),
    )
    conn.execute("set local role authenticated")


def _pipeline(conn, user_id: str, *, status: str = "prepared", validation_ok: bool = True) -> str:
    row = conn.execute(
        """
        insert into applications (
          user_id, company, title, status, source, validation_ok, cover_note, url
        ) values (%s, 'Example', 'Data Engineer', %s, 'pipeline', %s, 'Hello there', 'https://boards.greenhouse.io/example/jobs/1')
        returning id
        """,
        (user_id, status, validation_ok),
    ).fetchone()
    conn.commit()
    return str(row["id"])


def test_autocommit_worker_records_submitted(conn, database_url: str) -> None:
    user_id = _user(conn, "submit-worker@example.com")
    application_id = _pipeline(conn, user_id, status="approved")
    raw = psycopg.connect(database_url, autocommit=True)
    raw.execute("select set_config('jobpilot.actor', 'worker', true)")
    with pytest.raises(psycopg.errors.RaiseException, match="only the apply worker"):
        raw.execute(
            "update applications set status = 'submitted' where id = %s",
            (application_id,),
        )
    raw.close()

    with connect(database_url) as worker:
        Store(worker).record_apply(
            user_id,
            application_id,
            status="submitted",
            ats="greenhouse",
            notes="",
            review={"confirmation": "thanks"},
            result={"submitted": True},
            submitted=True,
        )
    saved = conn.execute(
        "select status, submitted_at is not null as stamped from applications where id = %s",
        (application_id,),
    ).fetchone()
    assert saved["status"] == "submitted"
    assert saved["stamped"] is True

    other_id = _pipeline(conn, user_id, status="approved")
    with connect(database_url) as worker:
        Store(worker).record_apply(
            user_id,
            other_id,
            status="submit_unconfirmed",
            ats="greenhouse",
            notes="confirmation page was not recognised",
            review={},
            result={"submitted": True},
            submitted=True,
        )
    other = conn.execute(
        "select status from applications where id = %s",
        (other_id,),
    ).fetchone()
    assert other["status"] == "submit_unconfirmed"


def test_signed_in_user_cannot_forge_a_submit_by_setting_the_actor(conn) -> None:
    user_id = _user(conn, "forge-submit@example.com")
    application_id = _pipeline(conn, user_id)
    with pytest.raises(psycopg.errors.RaiseException, match="only the apply worker"):
        with conn.transaction():
            _as(conn, user_id)
            conn.execute("select set_config('jobpilot.actor', 'worker', true)")
            conn.execute(
                "update applications set status = 'submitted' where id = %s",
                (application_id,),
            )


def test_delete_account_after_submit(conn) -> None:
    user_id = _user(conn, "delete-after-submit@example.com")
    conn.execute("select set_config('jobpilot.actor', 'worker', false)")
    application_id = _pipeline(conn, user_id, status="submitted")
    conn.execute("select set_config('jobpilot.actor', '', false)")
    conn.execute(
        """
        insert into submit_audit (user_id, application_id, job_id, company, title, outcome)
        values (%s, %s, 'job-1', 'Example', 'Data Engineer', 'submitted')
        """,
        (user_id, application_id),
    )
    conn.commit()
    with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
        with conn.transaction():
            conn.execute("update submit_audit set confirmation = 'tampered' where user_id = %s", (user_id,))
    with pytest.raises(psycopg.errors.RaiseException, match="immutable"):
        with conn.transaction():
            conn.execute("delete from submit_audit where user_id = %s", (user_id,))

    with conn.transaction():
        _as(conn, user_id)
        conn.execute("select delete_my_account()")
    assert conn.execute("select 1 from auth.users where id = %s", (user_id,)).fetchone() is None
    assert conn.execute("select 1 from submit_audit where user_id = %s", (user_id,)).fetchone() is None


def test_deleting_the_user_row_releases_the_audit(conn) -> None:
    user_id = _user(conn, "cascade-audit@example.com")
    conn.execute("select set_config('jobpilot.actor', 'worker', false)")
    application_id = _pipeline(conn, user_id, status="submitted")
    conn.execute("select set_config('jobpilot.actor', '', false)")
    conn.execute(
        """
        insert into submit_audit (user_id, application_id, job_id, company, title, outcome)
        values (%s, %s, 'job-2', 'Example', 'Data Engineer', 'submitted')
        """,
        (user_id, application_id),
    )
    conn.commit()
    conn.execute("delete from auth.users where id = %s", (user_id,))
    conn.commit()
    assert conn.execute("select 1 from submit_audit where application_id = %s", (application_id,)).fetchone() is None


def test_idempotency_keys_are_per_user_and_finished_keys_can_be_reused(conn) -> None:
    first_user = _user(conn, "queue-a@example.com")
    second_user = _user(conn, "queue-b@example.com")
    payload = json.dumps({"job_id": "shared-job"})

    def enqueue(user_id: str) -> str:
        with conn.transaction():
            _as(conn, user_id)
            row = conn.execute(
                "select enqueue_work('prepare_application', %s::jsonb, 'prepare:shared-job') as id",
                (payload,),
            ).fetchone()
        return str(row["id"])

    first = enqueue(first_user)
    second = enqueue(second_user)
    assert first != second
    owners = conn.execute(
        """
        select user_id::text as user_id
        from work_queue
        where idempotency_key = 'prepare:shared-job'
        """
    ).fetchall()
    assert {row["user_id"] for row in owners} == {first_user, second_user}

    conn.execute("update work_queue set status = 'done' where id = %s", (first,))
    conn.commit()
    redone = enqueue(first_user)
    assert redone != first
    again = enqueue(first_user)
    assert again == redone

    store = Store(conn)
    store.enqueue("discover", None, {}, "discover:hour-test")
    conn.execute(
        "update work_queue set status = 'done' where idempotency_key = 'discover:hour-test'"
    )
    store.enqueue("discover", None, {}, "discover:hour-test")
    count = conn.execute(
        "select count(*) as n from work_queue where idempotency_key = 'discover:hour-test'"
    ).fetchone()
    assert count["n"] == 1


def test_cover_edit_clears_validation_before_approval(conn) -> None:
    user_id = _user(conn, "approve@example.com")
    application_id = _pipeline(conn, user_id)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.transaction():
            _as(conn, user_id)
            conn.execute(
                "update applications set validation_ok = true where id = %s",
                (application_id,),
            )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.transaction():
            _as(conn, user_id)
            conn.execute(
                "update applications set review = '{\"submit_claim\": \"mine\"}'::jsonb where id = %s",
                (application_id,),
            )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.transaction():
            _as(conn, user_id)
            conn.execute(
                "update applications set source = 'manual' where id = %s",
                (application_id,),
            )

    with conn.transaction():
        _as(conn, user_id)
        conn.execute("update applications set status = 'approved' where id = %s", (application_id,))
    approved = conn.execute(
        "select status from applications where id = %s",
        (application_id,),
    ).fetchone()
    assert approved["status"] == "approved"
    conn.commit()

    with conn.transaction():
        _as(conn, user_id)
        conn.execute(
            """
            update applications
            set cover_note = 'A new claim', status = 'approved'
            where id = %s
            """,
            (application_id,),
        )
    combined = conn.execute(
        "select cover_note, validation_ok, status from applications where id = %s",
        (application_id,),
    ).fetchone()
    assert combined["cover_note"] == "A new claim"
    assert combined["validation_ok"] is False
    assert combined["status"] == "prepared"
    conn.commit()

    conn.execute(
        """
        update applications
        set cover_note = 'Hello there', status = 'approved', validation_ok = true
        where id = %s
        """,
        (application_id,),
    )
    conn.commit()
    with conn.transaction():
        _as(conn, user_id)
        conn.execute(
            "update applications set cover_note = 'A new claim' where id = %s",
            (application_id,),
        )
    edited = conn.execute(
        "select cover_note, validation_ok, status from applications where id = %s",
        (application_id,),
    ).fetchone()
    assert edited["cover_note"] == "A new claim"
    assert edited["validation_ok"] is False
    assert edited["status"] == "prepared"
    conn.commit()
    with pytest.raises(psycopg.errors.RaiseException, match="approval requires"):
        with conn.transaction():
            _as(conn, user_id)
            conn.execute(
                "update applications set status = 'approved' where id = %s",
                (application_id,),
            )


def test_user_cannot_write_standing_ciphertext(conn) -> None:
    user_id = _user(conn, "standing@example.com")
    with conn.transaction():
        _as(conn, user_id)
        conn.execute(
            "insert into standing_answers (user_id, notice_period) values (%s, '30 days')",
            (user_id,),
        )
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        with conn.transaction():
            _as(conn, user_id)
            conn.execute(
                "update standing_answers set sensitive_ciphertext = 'plaintext' where user_id = %s",
                (user_id,),
            )
    with conn.transaction():
        _as(conn, user_id)
        conn.execute(
            "update standing_answers set notice_period = '60 days' where user_id = %s",
            (user_id,),
        )
    saved = conn.execute(
        "select notice_period, sensitive_ciphertext from standing_answers where user_id = %s",
        (user_id,),
    ).fetchone()
    assert saved["notice_period"] == "60 days"
    assert saved["sensitive_ciphertext"] is None


def test_resume_path_constraint_rejects_traversal(conn) -> None:
    user_id = _user(conn, "resume-path@example.com")
    with pytest.raises(psycopg.errors.CheckViolation):
        with conn.transaction():
            conn.execute(
                """
                insert into resumes (user_id, storage_path, filename)
                values (%s, %s, 'secret.pdf')
                """,
                (user_id, f"{user_id}/../../other/secret.pdf"),
            )
    with pytest.raises(psycopg.errors.CheckViolation):
        with conn.transaction():
            conn.execute(
                """
                insert into resumes (user_id, storage_path, filename)
                values (%s, %s, 'secret.pdf')
                """,
                (user_id, f"{user_id}/%2e%2e/secret.pdf"),
            )
    conn.execute(
        """
        insert into resumes (user_id, storage_path, filename)
        values (%s, %s, 'resume.pdf')
        """,
        (user_id, f"{user_id}/{uuid.uuid4()}.pdf"),
    )
    conn.commit()


def test_last_attempt_crash_is_marked_failed(conn) -> None:
    conn.execute(
        """
        insert into work_queue (kind, idempotency_key, status, attempts, max_attempts, locked_at)
        values
          ('discover', 'stuck-last', 'running', 3, 3, clock_timestamp() - interval '2 hours'),
          ('discover', 'stuck-retry', 'running', 1, 3, clock_timestamp() - interval '2 hours'),
          ('discover', 'still-running', 'running', 3, 3, clock_timestamp())
        """
    )
    conn.commit()
    assert Store(conn).claim("worker") is None
    rows = {
        row["idempotency_key"]: row
        for row in conn.execute(
            """
            select idempotency_key, status, attempts, last_error
            from work_queue
            where idempotency_key in ('stuck-last', 'stuck-retry', 'still-running')
            """
        ).fetchall()
    }
    assert rows["stuck-last"]["status"] == "failed"
    assert "last attempt" in rows["stuck-last"]["last_error"]
    assert rows["stuck-retry"]["status"] == "queued"
    assert rows["stuck-retry"]["attempts"] == 1
    assert rows["still-running"]["status"] == "running"


def test_secret_rate_limit_is_stored(conn) -> None:
    user_id = _user(conn, "rate@example.com")
    store = Store(conn)
    assert store.allow_rate(user_id, "secret", maximum=2, window_seconds=3600) is True
    assert store.allow_rate(user_id, "secret", maximum=2, window_seconds=3600) is True
    assert store.allow_rate(user_id, "secret", maximum=2, window_seconds=3600) is False
    count = conn.execute(
        "select count(*) as n from api_rate_limits where user_id = %s and kind = 'secret'",
        (user_id,),
    ).fetchone()
    assert count["n"] == 2
