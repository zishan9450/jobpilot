"""Per-tenant pipeline. Scoring, tailoring, and apply call the existing engine."""

from __future__ import annotations

from dataclasses import asdict
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

from jobpilot.answers.bank import AnswerEntry
from jobpilot.apply.detect import detect_ats
from jobpilot.apply.forms import (
    fetch_greenhouse_questions,
    injection_note,
    plan_from_questions,
    redact_sensitive,
    render_page,
    screenshot_b64,
)
from jobpilot.apply.runner import SUBMIT_PHRASE, apply_html, build_plan
from jobpilot.config import CompanySource, FeedSource, ProviderSettings
from jobpilot.discover.pipeline import catalog_rank, discover
from jobpilot.models import JobPosting
from jobpilot.profile import Profile
from jobpilot.score.prefilter import hash_embed, profile_text
from jobpilot.score.providers import LLMProvider, build_provider
from jobpilot.score.rank import score_job
from jobpilot.tailor.pipeline import tailor_job
from jobpilot.textutil import normalize_question, safe_id
from jobpilot.worker.extract import extract_facts, text_from_pdf
from jobpilot.worker.log import log_event
from jobpilot.worker.notify import build_notifier
from jobpilot.worker.settings import WorkerSettings
from jobpilot.worker.store import Store


class _Catalog:
    """The object `discover()` already expects: sources plus `upsert_job`."""

    def __init__(self, store: Store) -> None:
        self.store = store

    def upsert_job(self, job: JobPosting) -> str:
        return self.store.upsert_job(job)


class Metered:
    def __init__(self, inner: LLMProvider) -> None:
        self._inner = inner
        self.name = inner.name
        self.calls = 0
        self.chars = 0

    def complete(self, system: str, user: str) -> str:
        self.calls += 1
        self.chars += len(system) + len(user)
        text = self._inner.complete(system, user)
        self.chars += len(text)
        return text


def provider_for(store: Store, user_id: str, settings: WorkerSettings) -> tuple[Metered | None, str]:
    """Platform keys stop at the monthly cap. A user's own key does not spend that cap."""
    from jobpilot.worker.crypto import decrypt_secret

    tokens, calls, token_cap, call_cap = store.usage(user_id)
    ciphertext = store.user_key_ciphertext(user_id)
    api_key = None
    source = "none"
    if ciphertext and settings.encryption_key:
        api_key = decrypt_secret(ciphertext, settings.encryption_key)
        source = "user"
    elif settings.openai_api_key:
        if tokens >= token_cap or calls >= call_cap:
            log_event("quota.blocked", user_id=user_id, tokens=tokens, calls=calls)
            return None, "quota"
        api_key = settings.openai_api_key
        source = "platform"
    if not api_key:
        return None, source
    inner = build_provider(
        ProviderSettings(
            name="openai",
            model=settings.openai_model,
            base_url=settings.openai_base_url,
            api_key=api_key,
            json_mode=True,
        )
    )
    return Metered(inner), source


def charge(store: Store, user_id: str, provider: Metered | None, source: str) -> None:
    if provider is None or provider.calls == 0:
        return
    tokens = max(1, provider.chars // 4)
    if source == "user":
        store.add_usage(user_id, tokens, provider.calls)
        return
    store.add_usage(user_id, tokens, provider.calls)


def run_discover(store: Store, settings: WorkerSettings, client: Any | None = None) -> dict[str, int]:
    companies: list[CompanySource] = []
    feeds: list[FeedSource] = []
    for source in store.list_sources():
        if source["kind"] in {"greenhouse", "lever", "ashby"}:
            companies.append(CompanySource(name=source["name"], ats=source["kind"], board=source["board"]))
        elif source["kind"] in {"rss", "json"} and source["url"]:
            options = source["options"] if isinstance(source.get("options"), dict) else {}
            feeds.append(
                FeedSource(
                    name=source["name"],
                    kind=source["kind"],
                    url=source["url"],
                    enabled=True,
                    options=options,
                )
            )
    view = SimpleNamespace(
        companies=tuple(companies),
        feeds=tuple(feeds),
        discover_delay=settings.discover_delay,
        user_agent=settings.user_agent,
    )
    stats = discover(
        view,
        _Catalog(store),
        limit=settings.discover_limit,
        client=client,
        rank=catalog_rank,
    )
    store.mark_schedule("discover")
    log_event("discover.done", sources=len(stats.sources), inserted=stats.inserted)
    return {"sources": len(stats.sources), "inserted": stats.inserted}


def score_user(
    store: Store,
    user_id: str,
    settings: WorkerSettings,
    *,
    rescore: bool = False,
) -> dict[str, int]:
    profile = store.load_profile(user_id)
    if profile is None:
        return {"scored": 0, "reason": 0}
    if not rescore:
        rescore = store.preferences_newer_than_scores(user_id)
    embedding = hash_embed(profile_text(profile))
    store.save_profile_embedding(user_id, embedding)
    jobs = store.shortlist_jobs(user_id, embedding, limit=200, rescore=rescore)
    provider, source = provider_for(store, user_id, settings)
    scored = 0
    preliminary = [
        (job, score_job(profile, job, threshold=settings.prefilter_threshold, provider=None)) for job in jobs
    ]
    ranked_ids = [
        job.id
        for job, record in sorted(preliminary, key=lambda item: item[1].final_score, reverse=True)
        if record.label not in {"reject", "filtered"}
    ]
    llm_ids = set(ranked_ids[: settings.llm_shortlist])
    try:
        for job, record in preliminary:
            if provider is not None and job.id in llm_ids:
                record = score_job(profile, job, threshold=settings.prefilter_threshold, provider=provider)
            store.upsert_match(user_id, record)
            scored += 1
    finally:
        charge(store, user_id, provider, source)
    log_event("score.done", user_id=user_id, scored=scored, model=provider.name if provider else "prefilter")
    return {"scored": scored}


def _answers(store: Store, user_id: str) -> list[AnswerEntry]:
    return [
        AnswerEntry(question=question, answer=answer, tags=tuple(tags))
        for question, answer, tags in store.answers(user_id)
    ]


def _review_payload(plan: Any, execution: Any | None = None) -> dict[str, Any]:
    payload: dict[str, Any] = {
        "ats": plan.ats,
        "url": plan.url,
        "supported": plan.supported,
        "manual_reason": plan.manual_reason,
        "human_challenge": plan.human_challenge,
        "unknown_questions": list(plan.unknown_questions),
        "fields": [asdict(item) for item in plan.fields],
    }
    if execution is not None:
        payload["status"] = execution.status
        payload["blocked_reason"] = execution.blocked_reason
        payload["submitted"] = execution.submitted
        payload["actions"] = [
            {"action": action, "selector": selector, "value": value}
            for action, selector, value in execution.actions
        ]
    return payload


def _fetch_html(url: str, settings: WorkerSettings) -> str:
    if not url:
        return ""
    try:
        response = httpx.get(
            url,
            timeout=20,
            follow_redirects=True,
            headers={"User-Agent": settings.user_agent},
        )
        if response.status_code >= 400:
            return ""
        return response.text
    except httpx.HTTPError:
        return ""


def _form_plan(
    job: JobPosting,
    profile: Profile,
    answers: list[AnswerEntry],
    *,
    cover: str,
    resume_path: str,
    html: str,
    settings: WorkerSettings,
) -> tuple[Any, dict[str, Any]]:
    """Build a field plan from a public API, saved HTML, or headless Chromium.

    Never clicks submit. A captcha stops the render.
    """
    plan, _execution = apply_html(
        html,
        url=job.url or "https://example.invalid/apply",
        profile=profile,
        answers=answers,
        cover=cover,
        resume_path=resume_path,
        mode="dry-run",
    )
    notes: dict[str, Any] = {}
    injection = injection_note(html)
    if job.source == "greenhouse" and job.board and job.external_id and len(plan.fields) < 2:
        try:
            from jobpilot.discover.http import HttpxClient

            client = HttpxClient(settings.user_agent)
            try:
                questions = fetch_greenhouse_questions(job.board, job.external_id, client)
            finally:
                client.close()
            if questions:
                plan = redact_sensitive(
                    plan_from_questions(
                        questions,
                        url=job.url,
                        ats="greenhouse",
                        profile=profile,
                        answers=answers,
                        cover=cover,
                        resume_path=resume_path,
                    )
                )
                notes["form_source"] = "greenhouse_questions"
        except Exception as exc:
            log_event("form.api_failed", job_id=job.id, error=type(exc).__name__)
    if not plan.fields and not plan.human_challenge and job.url:
        try:
            rendered, shot, challenge = render_page(job.url)
            page_note = injection_note(rendered)
            injection = injection or page_note
            if challenge:
                plan = redact_sensitive(
                    build_plan(
                        rendered,
                        url=job.url,
                        profile=profile,
                        answers=answers,
                        cover=cover,
                        resume_path=resume_path,
                    )
                )
            else:
                plan, _execution = apply_html(
                    rendered,
                    url=job.url,
                    profile=profile,
                    answers=answers,
                    cover=cover,
                    resume_path=resume_path,
                    mode="dry-run",
                )
            encoded = screenshot_b64(shot)
            if encoded:
                notes["screenshot_jpeg"] = encoded
            notes["form_source"] = notes.get("form_source") or "playwright"
        except Exception as exc:
            log_event("form.browser_failed", job_id=job.id, error=type(exc).__name__)
    if injection:
        notes["prompt_injection"] = injection
    return plan, notes


def prepare_application(
    store: Store,
    user_id: str,
    job: JobPosting,
    settings: WorkerSettings,
    *,
    html: str | None = None,
    provider: Metered | None = None,
    source: str = "none",
) -> str | None:
    profile = store.load_profile(user_id)
    if profile is None or not profile.experience:
        log_event("prepare.skipped", user_id=user_id, job_id=job.id, reason="profile not locked")
        return None
    output = Path("data/tailored") / user_id / safe_id(job.id)
    record = tailor_job(profile, job, output_dir=output, provider=provider, strict=False)
    if record is None or not record.resume_md:
        return None
    page = html if html is not None else _fetch_html(job.url, settings)
    answers = _answers(store, user_id)
    plan, extra = _form_plan(
        job,
        profile,
        answers,
        cover=record.cover_note,
        resume_path=record.resume_path,
        html=page,
        settings=settings,
    )
    review = _review_payload(plan)
    review.update(extra)
    application_id = store.save_application(
        user_id,
        job,
        status="prepared",
        ats=plan.ats,
        notes=plan.manual_reason or plan.human_challenge or "",
        resume_md=record.resume_md,
        cover_note=record.cover_note,
        summary=record.summary,
        validation_ok=record.validation_ok,
        violations=record.violations,
        rejected_drafts=record.rejected_drafts,
        used_fallback=record.used_fallback,
        bullet_ids=record.bullet_ids,
        review=review,
    )
    for question in plan.unknown_questions:
        store.queue_question(user_id, job.id, application_id, question, normalize_question(question))
    if source in {"platform", "user"}:
        charge(store, user_id, provider, source)
    return application_id


def prepare_top(store: Store, user_id: str, settings: WorkerSettings) -> int:
    profile = store.load_profile(user_id)
    if profile is None:
        return 0
    provider, source = provider_for(store, user_id, settings)
    jobs = store.matches_to_prepare(user_id, profile.preferences.min_score, settings.prepare_limit)
    made = 0
    try:
        for job in jobs:
            application_id = prepare_application(
                store, user_id, job, settings, provider=provider, source="none"
            )
            if application_id:
                made += 1
                _maybe_auto_apply(store, user_id, application_id, settings)
    finally:
        charge(store, user_id, provider, source)
    if made:
        _notify_prepared(store, user_id, made, settings)
    return made


def _notify_prepared(store: Store, user_id: str, count: int, settings: WorkerSettings) -> None:
    contact = store.profile_contact(user_id)
    subject = f"{count} application{'s' if count != 1 else ''} ready to review"
    body = (
        "Jobpilot prepared applications from your locked profile. "
        "Open the app to approve, edit, or reject them. Nothing is submitted until you approve."
    )
    channel = "in_app"
    if contact and contact["notify_email"] and contact["email"]:
        try:
            build_notifier(settings).send(contact["email"], subject, body)
            if settings.resend_api_key and settings.resend_from:
                channel = "email"
        except Exception as exc:
            log_event("notify.failed", user_id=user_id, error=type(exc).__name__)
    store.notify(user_id, "matches_ready", {"count": count, "subject": subject}, channel)


def _maybe_auto_apply(store: Store, user_id: str, application_id: str, settings: WorkerSettings) -> None:
    flags = store.preferences_flags(user_id)
    if flags is None or not flags["auto_apply"]:
        return
    cap = int(flags["daily_application_cap"])
    mode = "submit" if settings.allow_live_submit else "dry-run"
    if mode == "submit" and store.submits_today(user_id) >= cap:
        log_event("apply.capped", user_id=user_id)
        return
    store.enqueue(
        "apply",
        user_id,
        {"application_id": application_id, "mode": mode},
        f"apply:{application_id}:{mode}",
    )


def product_status(execution_status: str, *, current: str | None = None) -> str:
    """A dry run stays in review. Only a real submit marks the row approved-or-submitted."""
    if execution_status == "submitted":
        return "submitted"
    if execution_status in {"needs_human", "needs_answers"}:
        return "needs_you"
    if execution_status == "manual":
        return "manual"
    if current == "approved":
        return "approved"
    return "prepared"


def run_apply(
    store: Store,
    user_id: str,
    application_id: str,
    settings: WorkerSettings,
    *,
    mode: str,
    html: str | None = None,
) -> dict[str, Any]:
    application = store.get_application(user_id, application_id)
    if application is None:
        raise RuntimeError("application not found for this user")
    if application["status"] == "submitted":
        return {"status": "submitted", "skipped": True}
    profile = store.load_profile(user_id)
    if profile is None:
        raise RuntimeError("locked profile missing")
    job = store.get_job(application["job_id"]) if application["job_id"] else None
    url = (job.url if job else "") or application["url"]
    page = html if html is not None else _fetch_html(url, settings)
    wanted = mode if mode in {"dry-run", "submit"} else "dry-run"
    if wanted == "submit" and not settings.allow_live_submit:
        wanted = "dry-run"
    flags = store.preferences_flags(user_id)
    cap = int(flags["daily_application_cap"]) if flags else 5
    auto = bool(flags["auto_apply"]) if flags else False
    approved = application["status"] in {"approved", "prepared", "needs_you"}
    if wanted == "submit":
        if not approved or (application["status"] == "prepared" and not auto):
            wanted = "dry-run"
        elif store.submits_today(user_id) >= cap:
            wanted = "dry-run"
    confirm = SUBMIT_PHRASE if wanted == "submit" else None
    detection = detect_ats(url or "", page)
    resume_path = ""
    if application["resume_md"]:
        destination = Path("data/tailored") / user_id / safe_id(application["job_id"] or application_id)
        destination.mkdir(parents=True, exist_ok=True)
        resume_file = destination / "resume.md"
        resume_file.write_text(application["resume_md"], encoding="utf-8")
        resume_path = str(resume_file)
    plan, execution = apply_html(
        page,
        url=url or "https://example.invalid/apply",
        profile=profile,
        answers=_answers(store, user_id),
        cover=application["cover_note"] or "",
        resume_path=resume_path,
        mode=wanted,
        confirm=confirm,
    )
    live_ok = wanted == "submit" and (detection.supported or plan.supported) and not detection.challenge
    if live_ok and not plan.unknown_questions:
        try:
            from jobpilot.apply.browser import run_browser

            browser_settings = SimpleNamespace(
                storage_state_dir=settings.session_dir / user_id,
                apply_timeout_ms=30000,
            )
            plan, execution = run_browser(
                html_path=None,
                url=url,
                profile=profile,
                answers=_answers(store, user_id),
                cover=application["cover_note"] or "",
                resume_path=resume_path,
                settings=browser_settings,  # type: ignore[arg-type]
                mode="submit",
                confirm=SUBMIT_PHRASE,
                headed=False,
                interactive=False,
            )
        except RuntimeError as exc:
            review = _review_payload(plan, execution)
            review["live_error"] = str(exc)
            store.record_apply(
                user_id,
                application_id,
                status="needs_you",
                ats=plan.ats,
                notes=str(exc),
                review=review,
                result=review,
                submitted=False,
            )
            for question in plan.unknown_questions:
                store.queue_question(
                    user_id,
                    application["job_id"] or "",
                    application_id,
                    question,
                    normalize_question(question),
                )
            return {"status": "needs_you", "detail": "playwright-missing"}
        else:
            execution_status = execution.status
    else:
        execution_status = execution.status
    status = product_status(execution_status, current=str(application["status"]))
    review = _review_payload(plan, execution)
    store.record_apply(
        user_id,
        application_id,
        status=status,
        ats=plan.ats,
        notes=execution.blocked_reason or plan.manual_reason or "",
        review=review,
        result=review,
        submitted=execution.submitted,
    )
    for question in plan.unknown_questions:
        store.queue_question(
            user_id,
            application["job_id"] or "",
            application_id,
            question,
            normalize_question(question),
        )
    if plan.human_challenge:
        host = url.split("/")[2] if "://" in url else ""
        if host:
            store.conn.execute(
                """
                insert into browser_sessions (user_id, host, storage_path)
                values (%s, %s, %s)
                on conflict (user_id, host) do update set updated_at = now()
                """,
                (user_id, host, str(settings.session_dir / user_id)),
            )
    log_event("apply.done", user_id=user_id, application_id=application_id, status=status, mode=wanted)
    return {"status": status, "mode": wanted}


def revalidate(store: Store, user_id: str, application_id: str) -> bool:
    from jobpilot.tailor.facts import ProseContext, validate_prose

    application = store.get_application(user_id, application_id)
    profile = store.load_profile(user_id)
    if application is None or profile is None:
        return False
    job = store.get_job(application["job_id"]) if application["job_id"] else None
    context = ProseContext(
        company=job.company if job else application["company"],
        title=job.title if job else application["title"],
    )
    violations = validate_prose(application["cover_note"] or "", profile, context)
    violations.extend(validate_prose(application["summary"] or "", profile, context))
    ok = not violations
    store.conn.execute(
        """
        update applications
        set validation_ok = %s, violations = %s
        where user_id = %s and id = %s
        """,
        (ok, JsonViolations(violations), user_id, application_id),
    )
    return ok


def JsonViolations(violations: list[Any]) -> Any:
    from psycopg.types.json import Json

    return Json([item.as_dict() for item in violations])


def refresh_user(
    store: Store,
    user_id: str,
    settings: WorkerSettings,
    *,
    rescore: bool = False,
) -> dict[str, int]:
    scored = score_user(store, user_id, settings, rescore=rescore)
    prepared = prepare_top(store, user_id, settings)
    return {"scored": int(scored.get("scored", 0)), "prepared": prepared}


def download_resume(settings: WorkerSettings, storage_path: str) -> bytes:
    if not settings.supabase_url or not settings.service_role_key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required to read resumes")
    url = settings.supabase_url.rstrip("/") + "/storage/v1/object/resumes/" + storage_path
    response = httpx.get(
        url,
        headers={"Authorization": f"Bearer {settings.service_role_key}"},
        timeout=30,
    )
    if response.status_code >= 400:
        raise RuntimeError(f"storage HTTP {response.status_code}")
    return response.content


def run_extract(
    store: Store,
    user_id: str,
    resume_id: str,
    settings: WorkerSettings,
    *,
    pdf_bytes: bytes | None = None,
    resume_text: str | None = None,
) -> str:
    row = store.resume_row(user_id, resume_id)
    if row is None:
        raise RuntimeError("resume not found for this user")
    if resume_text is None:
        data = pdf_bytes if pdf_bytes is not None else download_resume(settings, row["storage_path"])
        resume_text = text_from_pdf(data)
    store.mark_resume_text(resume_id, resume_text)
    provider, source = provider_for(store, user_id, settings)
    try:
        facts, method = extract_facts(resume_text, provider)
    finally:
        charge(store, user_id, provider, source)
    store.save_facts(user_id, resume_id, facts, resume_text, "ready", None)
    log_event("extract.done", user_id=user_id, resume_id=resume_id, method=method)
    return method
