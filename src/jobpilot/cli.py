"""Command line for discover, score, tailor, apply, track, and run."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
from pathlib import Path

from jobpilot import __version__
from jobpilot.answers.bank import add_answer, entries_from_db, import_answers
from jobpilot.apply.runner import SUBMIT_PHRASE, apply_job, record_outcome
from jobpilot.config import Settings, load_settings
from jobpilot.db import Database
from jobpilot.discover.pipeline import discover
from jobpilot.models import JobPosting
from jobpilot.profile import load_profile
from jobpilot.score.rank import score_jobs
from jobpilot.tailor.pipeline import tailor_jobs
from jobpilot.track.gmail import fetch_recent, ingest_messages
from jobpilot.track.report import write_report

STATUSES = (
    "discovered",
    "scored",
    "tailored",
    "ready",
    "dry_run",
    "needs_human",
    "needs_answers",
    "manual",
    "submitted",
    "interview",
    "rejected",
    "offer",
    "withdrawn",
)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jobpilot",
        description="Self-hosted job search and apply pipeline. Submit is never the default.",
    )
    parser.add_argument("--config", help="Path to jobpilot YAML. Defaults to config/jobpilot.yaml.")
    parser.add_argument("--verbose", action="store_true")
    parser.add_argument("--version", action="version", version=f"jobpilot {__version__}")
    commands = parser.add_subparsers(dest="command", required=True)

    discover_cmd = commands.add_parser("discover", help="Pull public boards and optional feeds into SQLite")
    discover_cmd.add_argument("--limit", type=int, default=0, help="Max postings stored per source (0 = all)")

    score_cmd = commands.add_parser("score", help="Rank stored postings against the locked profile")
    score_cmd.add_argument("--limit", type=int, default=20)
    score_cmd.add_argument("--rescore", action="store_true")
    score_cmd.add_argument("--no-llm", action="store_true", help="Use only the keyword and embedding pre-filter")

    tailor_cmd = commands.add_parser("tailor", help="Write a fact-locked resume and cover note")
    tailor_cmd.add_argument("--job-id")
    tailor_cmd.add_argument("--min-score", type=float)
    tailor_cmd.add_argument("--limit", type=int, default=10)
    tailor_cmd.add_argument("--strict", action="store_true", help="Drop the job if a draft invents a fact")
    tailor_cmd.add_argument("--no-llm", action="store_true")

    answers = commands.add_parser("answers", help="Screening-question bank")
    answer_cmds = answers.add_subparsers(dest="answers_cmd", required=True)
    answer_cmds.add_parser("import", help="Load answers YAML into SQLite")
    answer_cmds.add_parser("list")
    answer_cmds.add_parser("pending", help="Questions that still need an answer")
    add = answer_cmds.add_parser("add")
    add.add_argument("--question", required=True)
    add.add_argument("--answer", required=True)

    apply_cmd = commands.add_parser("apply", help="Fill an application. Dry-run unless you confirm SUBMIT")
    apply_cmd.add_argument("--job-id")
    apply_cmd.add_argument("--fixture", help="Local HTML file instead of a live application page")
    apply_cmd.add_argument("--url", help="Application URL, required with --fixture when it is not in the database")
    apply_cmd.add_argument("--title", default="Data Engineer")
    apply_cmd.add_argument("--company", default="Example Company")
    apply_cmd.add_argument("--mode", choices=["dry-run", "submit"])
    apply_cmd.add_argument("--confirm", help="Must be the word SUBMIT to click submit")
    apply_cmd.add_argument("--browser", action="store_true", help="Drive the form with Playwright")
    apply_cmd.add_argument("--headed", action="store_true")

    track = commands.add_parser("track", help="Statuses, the HTML report, and optional Gmail sync")
    track_cmds = track.add_subparsers(dest="track_cmd", required=True)
    track_cmds.add_parser("list")
    update = track_cmds.add_parser("update")
    update.add_argument("--job-id", required=True)
    update.add_argument("--status", required=True, choices=STATUSES)
    update.add_argument("--notes", default="")
    report = track_cmds.add_parser("report")
    report.add_argument("--out")
    track_cmds.add_parser("gmail", help="Classify replies with a read-only Gmail token")

    run_cmd = commands.add_parser("run", help="Discover, score, tailor, and write a review report")
    run_cmd.add_argument("--limit", type=int, default=5)
    run_cmd.add_argument("--no-llm", action="store_true")
    return parser


def _open(args: argparse.Namespace) -> tuple[Settings, Database]:
    settings = load_settings(args.config)
    if "example" in settings.config_path.name:
        print(f"Using {settings.config_path}. Copy it to config/jobpilot.yaml to customize.")
    return settings, Database(settings.database)


def _print_rows(db: Database, limit: int = 20) -> None:
    rows = db.dashboard_rows()[:limit]
    if not rows:
        print("No postings stored.")
        return
    print(f"{'score':>5}  {'status':<14}  {'label':<10}  role")
    for row in rows:
        score = row["final_score"]
        score_text = "  -  " if score is None else f"{float(score):.2f}"
        status = row["status"] or "discovered"
        label = row["label"] or ""
        print(f"{score_text:>5}  {status:<14}  {label:<10}  {row['title']} @ {row['company']}")


def cmd_discover(args: argparse.Namespace) -> int:
    settings, db = _open(args)
    try:
        profile = load_profile(settings.profile_path) if settings.profile_path.exists() else None
        stats = discover(settings, db, limit=args.limit, profile=profile)
    finally:
        db.close()
    for source in stats.sources:
        if source.error:
            print(f"{source.name} ({source.ats}): ERROR {source.error}")
        else:
            print(
                f"{source.name} ({source.ats}): fetched {source.fetched}, "
                f"inserted {source.inserted}, updated {source.updated}, "
                f"duplicates {source.duplicates}"
            )
    if stats.ok == 0 and stats.sources:
        return 1
    return 0


def cmd_score(args: argparse.Namespace) -> int:
    settings, db = _open(args)
    try:
        profile = load_profile(settings.profile_path)
        stats = score_jobs(
            settings,
            db,
            profile,
            limit=args.limit,
            rescore=args.rescore,
            use_llm=not args.no_llm,
        )
        print(
            f"Scored {stats.scored} with {stats.model}. "
            f"Rejected {stats.rejected}. Filtered {stats.filtered}. LLM errors {stats.llm_errors}."
        )
        _print_rows(db, limit=args.limit or 20)
    finally:
        db.close()
    return 0


def cmd_tailor(args: argparse.Namespace) -> int:
    settings, db = _open(args)
    try:
        profile = load_profile(settings.profile_path)
        stats = tailor_jobs(
            settings,
            db,
            profile,
            job_id=args.job_id,
            min_score=args.min_score,
            limit=args.limit,
            strict=args.strict,
            use_llm=not args.no_llm,
        )
    finally:
        db.close()
    print(f"Wrote {stats.written} resume(s). Fallbacks {stats.fallbacks}. Rejected drafts {stats.rejected}.")
    for error in stats.errors:
        print(error)
    if args.strict and stats.rejected:
        return 2
    return 0


def cmd_answers(args: argparse.Namespace) -> int:
    settings, db = _open(args)
    try:
        if args.answers_cmd == "import":
            count = import_answers(db, settings.answers_path)
            print(f"Imported {count} answers from {settings.answers_path}")
        elif args.answers_cmd == "list":
            import_answers(db, settings.answers_path)
            for entry in entries_from_db(db):
                print(f"Q: {entry.question}\nA: {entry.answer}\n")
        elif args.answers_cmd == "pending":
            rows = db.list_pending()
            if not rows:
                print("No questions waiting.")
            for row in rows:
                print(f"{row['job_id']}: {row['question']}")
        elif args.answers_cmd == "add":
            add_answer(db, settings.answers_path, args.question, args.answer)
            print("Saved the answer in SQLite and the YAML file.")
        else:
            return 2
    finally:
        db.close()
    return 0


def _fixture_job(args: argparse.Namespace) -> JobPosting:
    url = args.url or "https://boards.greenhouse.io/example/jobs/fixture"
    return JobPosting(
        source="fixture",
        external_id=Path(args.fixture).stem,
        company=args.company,
        board="fixture",
        title=args.title,
        location="",
        remote=None,
        url=url,
        description="",
        department="",
        posted_at=None,
    )


def cmd_apply(args: argparse.Namespace) -> int:
    settings, db = _open(args)
    mode = args.mode or settings.apply_mode
    if mode not in {"dry-run", "submit"}:
        print("apply.mode must be dry-run or submit")
        db.close()
        return 2
    if mode == "submit" and args.confirm != SUBMIT_PHRASE:
        print("Refusing to submit. Review a dry-run, then re-run with --mode submit --confirm SUBMIT.")
        db.close()
        return 2
    try:
        profile = load_profile(settings.profile_path)
        import_answers(db, settings.answers_path)
        html = ""
        if args.job_id:
            found = db.get_job(args.job_id)
            if found is None:
                print(f"Unknown job {args.job_id}")
                return 2
            job = found
        elif args.fixture:
            job = _fixture_job(args)
            if db.upsert_job(job) == "duplicate":
                stored = db.find_duplicate(job)
                if stored is not None:
                    job = stored
        else:
            print("Pass --fixture or --job-id.")
            return 2
        if args.fixture:
            html = Path(args.fixture).read_text(encoding="utf-8")
        elif not args.browser:
            import httpx

            response = httpx.get(
                job.url,
                headers={"User-Agent": settings.user_agent},
                timeout=30,
                follow_redirects=True,
            )
            response.raise_for_status()
            html = response.text[:2_000_000]
            print("Mapped the static HTML. Use --browser if the form is rendered by JavaScript.")

        if mode == "submit":
            today = datetime.now(timezone.utc).date().isoformat()
            row = db.conn.execute(
                """
                SELECT COUNT(*) AS n FROM applications
                WHERE status = 'submitted' AND submitted_at >= ?
                """,
                (today,),
            ).fetchone()
            if row and int(row["n"]) >= settings.apply_max_per_run:
                print(
                    f"Daily submit cap is {settings.apply_max_per_run}. "
                    "Jobpilot will not send more applications today."
                )
                return 2
        tailored = db.get_tailored(job.id)
        cover = str(tailored["cover_note"] or "") if tailored else ""
        resume_path = str(tailored["resume_path"] or "") if tailored else ""
        if args.browser:
            from jobpilot.apply.browser import run_browser

            plan, execution = run_browser(
                html_path=Path(args.fixture) if args.fixture else None,
                url=job.url,
                profile=profile,
                answers=entries_from_db(db),
                cover=cover,
                resume_path=resume_path,
                settings=settings,
                mode=mode,
                confirm=args.confirm,
                headed=args.headed,
            )
            review = record_outcome(settings, db, job, plan, execution)
        else:
            _plan, execution, review = apply_job(
                settings,
                db,
                profile,
                job,
                html,
                mode=mode,
                confirm=args.confirm,
            )
        print(f"{execution.status}: {review}")
        if execution.blocked_reason:
            print(execution.blocked_reason)
        if execution.submitted:
            print("Submitted one application after confirmation.")
        else:
            print("Did not click submit.")
    finally:
        db.close()
    return 0


def cmd_track(args: argparse.Namespace) -> int:
    settings, db = _open(args)
    try:
        if args.track_cmd == "list":
            _print_rows(db, limit=50)
        elif args.track_cmd == "update":
            if db.get_job(args.job_id) is None:
                print(f"Unknown job {args.job_id}")
                return 2
            db.update_status(args.job_id, args.status, args.notes)
            print(f"{args.job_id} -> {args.status}")
        elif args.track_cmd == "report":
            path = write_report(db, Path(args.out) if args.out else settings.report_path)
            print(path)
        elif args.track_cmd == "gmail":
            import os

            token = os.environ.get("GMAIL_ACCESS_TOKEN", "").strip()
            if not token:
                print(
                    "Set GMAIL_ACCESS_TOKEN to an OAuth token whose only scope is "
                    "https://www.googleapis.com/auth/gmail.readonly"
                )
                return 2
            messages = fetch_recent(
                token,
                query="newer_than:30d (application OR interview OR offer OR recruiter)",
            )
            updated = ingest_messages(db, db.list_jobs(), messages)
            print(f"Read {len(messages)} messages. Updated {updated} application statuses.")
        else:
            return 2
    finally:
        db.close()
    return 0


def cmd_run(args: argparse.Namespace) -> int:
    print(
        "Review mode: discover, score, and tailor. "
        f"At most {args.limit} tailored roles are queued. Nothing is submitted."
    )
    settings, db = _open(args)
    try:
        profile = load_profile(settings.profile_path) if settings.profile_path.exists() else None
        stats = discover(settings, db, limit=args.limit, profile=profile)
        for source in stats.sources:
            label = source.error or f"inserted {source.inserted}"
            print(f"discover {source.name}: {label}")
        profile = load_profile(settings.profile_path)
        scored = score_jobs(
            settings,
            db,
            profile,
            limit=max(args.limit * 4, args.limit),
            use_llm=not args.no_llm,
        )
        print(f"score: {scored.scored} via {scored.model}")
        tailored = tailor_jobs(
            settings,
            db,
            profile,
            job_id=None,
            min_score=None,
            limit=args.limit,
            strict=False,
            use_llm=not args.no_llm,
        )
        print(f"tailor: wrote {tailored.written}")
        for job, _row in db.ranked_jobs(limit=args.limit, min_score=profile.preferences.min_score):
            tailored_row = db.get_tailored(job.id)
            if tailored_row is None or not tailored_row["validation_ok"]:
                continue
            db.update_status(job.id, "ready", notes="Run jobpilot apply --job-id after you read the resume.")
        path = write_report(db, settings.report_path)
        print(f"report: {path}")
        _print_rows(db, limit=args.limit)
    finally:
        db.close()
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    try:
        args = parser.parse_args(argv)
    except SystemExit as exc:
        code = exc.code
        return int(code) if isinstance(code, int) else 0
    if args.verbose:
        import logging

        logging.basicConfig(level=logging.INFO)
    handlers = {
        "discover": cmd_discover,
        "score": cmd_score,
        "tailor": cmd_tailor,
        "answers": cmd_answers,
        "apply": cmd_apply,
        "track": cmd_track,
        "run": cmd_run,
    }
    handler = handlers.get(args.command)
    if handler is None:
        parser.print_help()
        return 2
    return handler(args)


def console() -> None:
    raise SystemExit(main())


if __name__ == "__main__":
    console()
