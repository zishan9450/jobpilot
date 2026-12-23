"""Per-tenant pipeline. Scoring, tailoring, and apply call the existing engine."""

from __future__ import annotations

import random
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx

from jobpilot.answers.bank import AnswerEntry
from jobpilot.apply.audit import redact_audit_fields
from jobpilot.apply.confirm import (
    ats_probe_url,
    classify_submit_outcome,
    confirmation_text,
    job_still_open,
    posting_is_closed,
)
from jobpilot.apply.detect import detect_ats
from jobpilot.apply.forms import (
    application_url,
    dedupe_fields,
    fetch_greenhouse_questions,
    injection_note,
    missing_core_fields,
    plan_from_questions,
    redact_sensitive,
    render_page,
    resolve_form_url,
    screenshot_b64,
)
from jobpilot.apply.mapping import FieldPlan, field_needs_answer, is_option_only, resume_upload_ready
from jobpilot.apply.open_ended import fill_open_ended, llm_submit_block
from jobpilot.apply.pacing import next_submit_at
from jobpilot.apply.policy import SubmitContext, decide
from jobpilot.apply.questions import answers_compatible, is_company_specific, question_detail
from jobpilot.apply.runner import SUBMIT_PHRASE, MemoryFiller, apply_html, execute_plan
from jobpilot.apply.standing import StandingAnswers, parse_sensitive
from jobpilot.config import CompanySource, FeedSource, ProviderSettings
from jobpilot.copilot import (
    Copilot,
    apply_screening,
    choose_copilot,
    copilot_from_row,
    match_floor,
    profile_for_copilots,
    relax_internship_block,
)
from jobpilot.discover.ashby import parse_ashby
from jobpilot.discover.boards import host_of, source_url
from jobpilot.discover.greenhouse import parse_greenhouse
from jobpilot.discover.http import FetchResult, HttpxClient
from jobpilot.discover.ingest import posting_kept, role_keywords
from jobpilot.discover.lever import parse_lever
from jobpilot.discover.pipeline import catalog_rank, discover
from jobpilot.discover.shard import SHARDS_PER_DAY, board_shard
from jobpilot.models import JobPosting
from jobpilot.profile import Profile
from jobpilot.score.fit import title_fits
from jobpilot.score.places import location_hits
from jobpilot.score.prefilter import hash_embed, profile_text, title_score
from jobpilot.score.providers import LLMProvider, build_provider
from jobpilot.score.rank import score_job
from jobpilot.tailor.pdf import uploadable_resume
from jobpilot.tailor.pipeline import tailor_job
from jobpilot.textutil import normalize_question, safe_id
from jobpilot.worker.budget import prepare_run_limit
from jobpilot.worker.crypto import EncryptionError, decrypt_secret
from jobpilot.worker.extract import extract_facts, text_from_pdf
from jobpilot.worker.log import log_event
from jobpilot.worker.notify import build_notifier
from jobpilot.worker.paths import quote_storage_path, safe_resume_path
from jobpilot.worker.reeval import captcha_hold
from jobpilot.worker.safehttp import UnsafeURL, is_public_http_url, public_get
from jobpilot.worker.settings import WorkerSettings, platform_token_cap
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

    tokens, calls, stored_cap, call_cap = store.usage(user_id)
    token_cap = platform_token_cap(stored_cap, settings.monthly_token_cap)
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
    store.add_usage(user_id, tokens, provider.calls, byo=source == "user")


HOST_CONCURRENCY = 4
BOARD_TIMEOUT = 20.0


def _fetch_board(
    company: CompanySource,
    limit: int,
    user_agent: str,
    *,
    keep,
    etag: str | None,
    modified: str | None,
) -> tuple[CompanySource, list[JobPosting], str | None, FetchResult | None]:
    http = HttpxClient(user_agent, timeout=BOARD_TIMEOUT)
    try:
        fetched = http.fetch(source_url(company.ats, company.board), etag=etag, modified=modified)
        if fetched.not_modified or fetched.missing:
            return company, [], None, fetched
        if company.ats == "greenhouse":
            postings = parse_greenhouse(fetched.payload, company)
        elif company.ats == "lever":
            postings = parse_lever(fetched.payload, company)
        elif company.ats == "ashby":
            postings = parse_ashby(fetched.payload, company)
        else:
            raise ValueError(f"unknown ats {company.ats}")
        from jobpilot.discover.pipeline import _prefer

        kept = [posting for posting in postings if keep(posting)]
        return company, _prefer(kept, limit, None, catalog_rank), None, fetched
    except Exception as exc:
        return company, [], f"{type(exc).__name__}: {exc}", None
    finally:
        http.close()


def run_discover(
    store: Store,
    settings: WorkerSettings,
    client: Any | None = None,
    *,
    queue_id: str | None = None,
) -> dict[str, int]:
    if client is None:
        store.ensure_board_sources()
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
    titles, places = store.ingest_hints()
    keywords = role_keywords(titles)
    extra_places = tuple(places)

    def keep(posting: JobPosting) -> bool:
        return posting_kept(posting, keywords, extra_places=extra_places)

    if client is not None:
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
            keep=keep,
        )
        store.mark_schedule("discover")
        return {"sources": len(stats.sources), "inserted": stats.inserted}

    hour = datetime.now(timezone.utc).hour
    pending = [company for company in companies if board_shard(company.board or company.name) == hour % SHARDS_PER_DAY]
    inserted = 0
    catalog = _Catalog(store)
    state = {(source["kind"], source["board"]): source for source in store.list_sources()}

    def beat() -> None:
        if queue_id:
            store.touch_lock(queue_id)

    by_host: dict[str, list[CompanySource]] = defaultdict(list)
    for company in pending:
        try:
            host = host_of(company.ats)
        except KeyError:
            continue
        by_host[host].append(company)
    futures = []
    pools: list[ThreadPoolExecutor] = []
    for group in by_host.values():
        pool = ThreadPoolExecutor(max_workers=HOST_CONCURRENCY)
        pools.append(pool)
        for company in group:
            meta = state.get((company.ats, company.board), {})
            futures.append(
                pool.submit(
                    _fetch_board,
                    company,
                    settings.discover_limit,
                    settings.user_agent,
                    keep=keep,
                    etag=meta.get("http_etag"),
                    modified=meta.get("http_modified"),
                )
            )
    try:
        for future in as_completed(futures):
            company, postings, error, fetched = future.result()
            beat()
            if error:
                log_event("discover.source_failed", source=company.name, error=error)
                continue
            if fetched is not None and fetched.missing:
                store.disable_source(company.ats, company.board)
                log_event("discover.source_missing", source=company.name, status=fetched.status)
                continue
            if fetched is not None:
                store.mark_source_fetched(company.ats, company.board, etag=fetched.etag, modified=fetched.modified)
            if fetched is not None and fetched.not_modified:
                continue
            for posting in postings:
                if catalog.upsert_job(posting) == "inserted":
                    inserted += 1
    finally:
        for pool in pools:
            pool.shutdown(wait=True)
    if feeds:
        view = SimpleNamespace(
            companies=(),
            feeds=tuple(feeds),
            discover_delay=0,
            user_agent=settings.user_agent,
        )
        feed_stats = discover(view, catalog, limit=settings.discover_limit, rank=catalog_rank, keep=keep)
        inserted += feed_stats.inserted
    beat()
    store.mark_schedule("discover")
    log_event(
        "discover.done",
        sources=len(pending),
        inserted=inserted,
        skipped=len(companies) - len(pending),
        shard=hour,
    )
    return {"sources": len(pending), "inserted": inserted}


def _rank_survivors(profile: Profile, preliminary: list[tuple[JobPosting, Any]], limit: int) -> list[str]:
    """Title and city first, then score. The caller already ran the cheap prefilter on every job."""
    survivors = [item for item in preliminary if item[1].label not in {"reject", "filtered"}]

    def _score_value(record: Any) -> float:
        value = getattr(record, "final_score", None)
        if value is None:
            value = getattr(record, "score", 0.0)
        return float(value)

    survivors.sort(
        key=lambda item: (
            title_score(profile.preferences.target_titles, item[0].title),
            1 if location_hits(profile.preferences.locations, f"{item[0].location}\n{item[0].title}") else 0,
            _score_value(item[1]),
        ),
        reverse=True,
    )
    return [job.id for job, _record in survivors[:limit]]


def _active_copilots(store: Store, user_id: str) -> list[Copilot]:
    loader = getattr(store, "active_copilots", None)
    if loader is None:
        return []
    return [copilot_from_row(row) for row in (loader(user_id) or [])]


def _has_copilots(store: Store, user_id: str) -> bool:
    counter = getattr(store, "copilot_count", None)
    if counter is None:
        return False
    return int(counter(user_id) or 0) > 0


def _bound_copilot(
    store: Store,
    user_id: str,
    *,
    job_id: str = "",
    application: dict[str, Any] | None = None,
) -> Copilot | None:
    loader = getattr(store, "load_copilot", None)
    if loader is None:
        return None
    copilot_id = ""
    if application and application.get("copilot_id"):
        copilot_id = str(application["copilot_id"])
    elif job_id and hasattr(store, "match_copilot_id"):
        copilot_id = str(store.match_copilot_id(user_id, job_id) or "")
    if not copilot_id:
        return None
    row = loader(user_id, copilot_id)
    if not row:
        return None
    return copilot_from_row(row)


def _label_rank(label: str) -> int:
    return {"filtered": 0, "reject": 0, "weak": 1, "partial": 2, "strong": 3}.get(label, 0)


def _overlay_copilot(
    store: Store,
    user_id: str,
    profile: Profile,
    standing: StandingAnswers | None,
    *,
    job_id: str = "",
    application: dict[str, Any] | None = None,
) -> tuple[Profile, StandingAnswers | None, Copilot | None]:
    copilot = _bound_copilot(store, user_id, job_id=job_id, application=application)
    if copilot is None:
        return profile, standing, None
    profile, standing = apply_screening(profile, standing, copilot.screening_overrides)
    return profile, standing, copilot


def _generic_cover_text(store: Store, user_id: str, settings: WorkerSettings, copilot: Copilot) -> str:
    path = (copilot.cover_letter_path or "").strip()
    if not path:
        return ""
    try:
        blob = download_resume(settings, user_id, path)
    except Exception:
        return ""
    if not blob or blob.startswith(b"%PDF"):
        return ""
    return blob.decode("utf-8", errors="ignore").strip()[:8000]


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
    gated = _has_copilots(store, user_id)
    active = _active_copilots(store, user_id) if gated else []
    scoring_profile = profile_for_copilots(profile, active) if active else profile
    embedding = hash_embed(profile_text(scoring_profile))
    store.save_profile_embedding(user_id, embedding)
    # shortlist_jobs stays unused: the prefilter has to see every unscored posting,
    # and a vector neighborhood would drop keyword matches.
    jobs = store.jobs_for_scoring(user_id, rescore=rescore)
    provider, source = provider_for(store, user_id, settings)
    scored = 0
    preliminary = [
        (job, score_job(scoring_profile, job, threshold=settings.prefilter_threshold, provider=None))
        for job in jobs
    ]
    claimed: dict[str, str | None] = {}
    if gated:
        gated_rows = []
        for job, record in preliminary:
            record = relax_internship_block(record, job, active)
            chosen = choose_copilot(active, job, record.label, record.final_score)
            if chosen is None:
                record.reasons = list(record.reasons) + ["no active copilot matched this job"]
                record.label = "filtered"
                record.final_score = 0.0
                claimed[job.id] = None
            else:
                claimed[job.id] = chosen.id
            gated_rows.append((job, record))
        preliminary = gated_rows
    llm_ids = set(_rank_survivors(scoring_profile, preliminary, settings.llm_shortlist))
    try:
        for job, record in preliminary:
            if provider is not None and job.id in llm_ids and record.label != "filtered":
                record = score_job(scoring_profile, job, threshold=settings.prefilter_threshold, provider=provider)
                if gated:
                    chosen = choose_copilot(active, job, record.label, record.final_score)
                    if chosen is None:
                        record.reasons = list(record.reasons) + ["no active copilot matched this job"]
                        record.label = "filtered"
                        record.final_score = 0.0
                        claimed[job.id] = None
                    else:
                        claimed[job.id] = chosen.id
            store.upsert_match(
                user_id,
                record,
                copilot_id=claimed.get(job.id),
                set_copilot=gated,
            )
            scored += 1
    finally:
        charge(store, user_id, provider, source)
    log_event("score.done", user_id=user_id, scored=scored, model=provider.name if provider else "prefilter")
    return {"scored": scored}


def _llm_answer_entries(plan: Any) -> list[AnswerEntry]:
    """Drafts the live page should reuse. The browser rebuilds the plan from HTML."""
    entries: list[AnswerEntry] = []
    for field in plan.fields:
        if field.source != "llm" or field.action not in {"fill", "select", "check"}:
            continue
        value = (field.value or "").strip()
        question = (field.question or field.label or "").strip()
        if value and question:
            entries.append(AnswerEntry(question=question, answer=value, tags=()))
    return entries


def _answers(store: Store, user_id: str) -> list[AnswerEntry]:
    return [
        AnswerEntry(question=question, answer=answer, tags=tuple(tags))
        for question, answer, tags in store.answers(user_id)
    ]


def _queue_unknowns(
    store: Any,
    user_id: str,
    job_id: str,
    application_id: str,
    plan: Any,
    company: str,
    title: str,
) -> None:
    """Queue each unanswered question with the options and follow-up context."""
    fields_by_label: dict[str, Any] = {}
    for field in plan.fields:
        label = (field.question or field.label or "").strip()
        if label and label not in fields_by_label:
            fields_by_label[label] = field
    for question in plan.unknown_questions:
        field = fields_by_label.get(str(question).strip())
        store.queue_question(
            user_id,
            job_id,
            application_id,
            question,
            normalize_question(question),
            detail=question_detail(field, company, title),
        )


def _review_payload(plan: Any, execution: Any | None = None) -> dict[str, Any]:
    fields = []
    for item in plan.fields:
        data = asdict(item)
        # Option lists (a full country dropdown) are only needed while answering.
        data.pop("options", None)
        fields.append(data)
    payload: dict[str, Any] = {
        "ats": plan.ats,
        "url": plan.url,
        "supported": plan.supported,
        "manual_reason": plan.manual_reason,
        "human_challenge": plan.human_challenge,
        "unknown_questions": list(plan.unknown_questions),
        "fields": fields,
    }
    if execution is not None:
        payload["status"] = execution.status
        payload["blocked_reason"] = execution.blocked_reason
        payload["submitted"] = execution.submitted
        payload["actions"] = [
            {"action": action, "selector": selector, "value": value} for action, selector, value in execution.actions
        ]
        if getattr(execution, "post_url", ""):
            payload["post_url"] = execution.post_url
        errors = list(getattr(execution, "validation_errors", []) or [])
        if errors:
            payload["validation_errors"] = errors
    return payload


CLOSED_REASON = "the job is no longer open"


def _cover_file(destination: Path, note: str) -> str:
    if not note.strip():
        return ""
    cover_file = destination / "cover.md"
    cover_file.parent.mkdir(parents=True, exist_ok=True)
    cover_file.write_text(note, encoding="utf-8")
    return str(cover_file)


def _fetch_page(url: str, settings: WorkerSettings) -> tuple[int, str]:
    if not url:
        return 0, ""
    try:
        response = public_get(url, timeout=20, headers={"User-Agent": settings.user_agent})
    except (httpx.HTTPError, UnsafeURL):
        return 0, ""
    return response.status_code, response.text or ""


def _fetch_html(url: str, settings: WorkerSettings) -> str:
    status, text = _fetch_page(url, settings)
    if status >= 400:
        return ""
    return text


def _load_posting(job: JobPosting, settings: WorkerSettings) -> tuple[int, str, bool]:
    """Page status, body, and whether the posting is confirmed closed.

    Greenhouse, Ashby, and Lever removals are a 404 or 410 on the posting or
    on the public job API. A company careers shell that still returns 200 is
    not used once that API says the job is gone.
    """
    status, text = _fetch_page(job.url or "", settings)
    if posting_is_closed(status, text):
        return status, text, True
    probe = ats_probe_url(job.source, job.board, job.external_id, job.url)
    if probe:
        probed_status, probed_text = _fetch_page(probe, settings)
        if posting_is_closed(probed_status, probed_text):
            return probed_status, probed_text, True
    return status, text, False


def load_standing(store: Store, user_id: str, settings: WorkerSettings) -> StandingAnswers | None:
    """Decrypt standing answers in memory. The ciphertext and the values are not logged."""
    row = store.standing_row(user_id)
    if row is None:
        return None
    sensitive: dict[str, object] = {}
    ciphertext = row.get("sensitive_ciphertext")
    if ciphertext and settings.encryption_key:
        try:
            sensitive = parse_sensitive(decrypt_secret(str(ciphertext), settings.encryption_key))
        except EncryptionError:
            sensitive = {}
    links = row.get("links") if isinstance(row.get("links"), dict) else {}
    relocate = row.get("relocate") if isinstance(row.get("relocate"), dict) else {}
    return StandingAnswers.from_parts(
        links=links,
        notice_period=str(row.get("notice_period") or ""),
        relocate=relocate,
        pronouns=str(row.get("pronouns") or ""),
        years_experience=str(row.get("years_experience") or ""),
        sensitive=sensitive,
        current_company=str(row.get("current_company") or ""),
        current_title=str(row.get("current_title") or ""),
        work_from_office_ok=str(row.get("work_from_office_ok") or ""),
    )


def _attach_render(
    job: JobPosting,
    plan: Any,
    notes: dict[str, Any],
    profile: Profile,
    answers: list[AnswerEntry],
    cover: str,
    resume_path: str,
    standing: StandingAnswers | None = None,
) -> Any:
    """Open the real application URL for a screenshot, and for fields when the API had none."""
    target = resolve_form_url(application_url(job.source, job.url), "", job.source)
    if not target or not is_public_http_url(target):
        return plan
    try:
        rendered, shot, challenge = render_page(target, source=job.source)
    except Exception as exc:
        log_event("form.browser_failed", job_id=job.id, error=type(exc).__name__)
        return plan
    page_note = injection_note(rendered)
    if page_note:
        notes["prompt_injection"] = notes.get("prompt_injection") or page_note
    encoded = screenshot_b64(shot)
    if encoded:
        notes["screenshot_jpeg"] = encoded
    resolved = resolve_form_url(target, rendered, job.source)
    rendered_plan, _execution = apply_html(
        rendered,
        url=resolved,
        profile=profile,
        answers=answers,
        cover=cover,
        resume_path=resume_path,
        mode="dry-run",
        standing=standing,
        company=job.company,
    )
    rendered_plan.fields = dedupe_fields(rendered_plan.fields)
    thin = len(plan.fields) < 2 or job.source == "ashby" or missing_core_fields(plan) is not None
    if thin and len(rendered_plan.fields) >= len(plan.fields):
        plan = rendered_plan
        notes["form_source"] = "playwright"
    if challenge:
        notes["human_challenge"] = challenge
        plan.human_challenge = plan.human_challenge or challenge
    return plan


def _form_plan(
    job: JobPosting,
    profile: Profile,
    answers: list[AnswerEntry],
    *,
    cover: str,
    resume_path: str,
    cover_path: str,
    html: str,
    settings: WorkerSettings,
    render: bool = True,
    standing: StandingAnswers | None = None,
) -> tuple[Any, dict[str, Any]]:
    """Build a field plan from a public API, saved HTML, or headless Chromium.

    Never clicks submit. A captcha stops the render but keeps API fields.
    """
    notes: dict[str, Any] = {}
    injection = injection_note(html)
    plan = None
    if job.source == "greenhouse" and job.board and job.external_id:
        try:
            from jobpilot.discover.http import HttpxClient

            client = HttpxClient(settings.user_agent)
            try:
                questions = fetch_greenhouse_questions(job.board, job.external_id, client)
            finally:
                client.close()
            if questions:
                plan = plan_from_questions(
                    questions,
                    url=job.url,
                    ats="greenhouse",
                    profile=profile,
                    answers=answers,
                    cover=cover,
                    resume_path=resume_path,
                    cover_path=cover_path,
                    standing=standing,
                    company=job.company,
                )
                notes["form_source"] = "greenhouse_questions"
        except Exception as exc:
            log_event("form.api_failed", job_id=job.id, error=type(exc).__name__)
    page_url = resolve_form_url(job.url, html, job.source) or job.url or "https://example.invalid/apply"
    if plan is None or len(plan.fields) < 2:
        plan, _execution = apply_html(
            html,
            url=page_url,
            profile=profile,
            answers=answers,
            cover=cover,
            resume_path=resume_path,
            mode="dry-run",
            standing=standing,
            company=job.company,
        )
        plan.fields = dedupe_fields(plan.fields)
        notes.setdefault("form_source", "html")
    else:
        plan = redact_sensitive(plan)
    embedded = page_url.rstrip("/") != (application_url(job.source, job.url) or job.url).rstrip("/")
    needs_browser = len(plan.fields) < 2 or job.source == "ashby" or embedded or missing_core_fields(plan) is not None
    if render and job.url and needs_browser:
        plan = _attach_render(job, plan, notes, profile, answers, cover, resume_path, standing)
    if injection:
        notes["prompt_injection"] = notes.get("prompt_injection") or injection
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
    if html is None:
        _status, page, closed = _load_posting(job, settings)
    else:
        page = html
        closed = posting_is_closed(200, html)
    if closed:
        application_id = _save_closed(store, user_id, job)
        if hasattr(store, "resolve_pending"):
            store.resolve_pending(user_id, application_id, set())
        log_event("prepare.closed", user_id=user_id, job_id=job.id, application_id=application_id)
        return application_id
    output = Path("data/tailored") / user_id / safe_id(job.id)
    answers = _answers(store, user_id)
    standing = load_standing(store, user_id, settings)
    profile, standing, copilot = _overlay_copilot(store, user_id, profile, standing, job_id=job.id)
    style = copilot.writing_style if copilot else ""
    record = tailor_job(
        profile, job, output_dir=output, provider=provider, strict=False, writing_style=style
    )
    if record is None or not record.resume_md:
        log_event(
            "prepare.resume_rejected",
            user_id=user_id,
            job_id=job.id,
            reason="tailored resume empty or rejected",
            validation_ok=bool(record.validation_ok) if record is not None else False,
            used_fallback=bool(record.used_fallback) if record is not None else False,
            violation_count=len(record.violations) if record is not None else 0,
            violations=(record.violations[:8] if record is not None else []),
        )
        return None
    if copilot and copilot.cover_letter_mode == "generic":
        generic = _generic_cover_text(store, user_id, settings, copilot)
        if generic:
            record.cover_note = generic
    cover_file = Path(record.cover_path) if record.cover_path else output / "cover.md"
    if record.cover_note and not cover_file.exists():
        cover_file.parent.mkdir(parents=True, exist_ok=True)
        cover_file.write_text(record.cover_note, encoding="utf-8")
    original = _original_pdf(
        store,
        user_id,
        settings,
        storage_path=copilot.resume_path if copilot and copilot.resume_path else None,
        filename=copilot.resume_filename if copilot else None,
    )
    resume_path = uploadable_resume(output, record.resume_md, original) or record.resume_path
    if str(resume_path).casefold().endswith(".md"):
        resume_path = ""
    plan, extra = _form_plan(
        job,
        profile,
        answers,
        cover=record.cover_note,
        resume_path=resume_path,
        cover_path=str(cover_file),
        html=page,
        settings=settings,
        render=html is None,
        standing=standing,
    )
    draft_cache: dict[str, Any] = {}
    if provider is not None:
        draft_cache = fill_open_ended(
            plan,
            profile=profile,
            company=job.company,
            title=job.title,
            description=job.description,
            resume_text=record.resume_md,
            standing=standing,
            provider=provider,
            allow=_allow_llm(store, user_id),
            writing_style=style,
        )
    review = _review_payload(plan)
    if draft_cache:
        review["llm_drafts"] = draft_cache
    review.update(extra)
    gap = _form_gap(plan, str(extra.get("form_source") or ""))
    wall = f"{plan.human_challenge} detected" if plan.human_challenge else ""
    if not wall and not plan.supported:
        wall = plan.manual_reason or "this ATS is not supported"
    status = "needs_you" if gap or wall else "prepared"
    if gap:
        review["hold_reason"] = gap
    elif wall:
        review["hold_reason"] = wall
    application_id = store.save_application(
        user_id,
        job,
        status=status,
        ats=plan.ats,
        notes=gap or wall or "",
        resume_md=record.resume_md,
        cover_note=record.cover_note,
        summary=record.summary,
        validation_ok=record.validation_ok,
        violations=record.violations,
        rejected_drafts=record.rejected_drafts,
        used_fallback=record.used_fallback,
        bullet_ids=record.bullet_ids,
        review=review,
        copilot_id=copilot.id if copilot else None,
    )
    _queue_unknowns(store, user_id, job.id, application_id, plan, job.company, job.title)
    if source in {"platform", "user"}:
        charge(store, user_id, provider, source)
    return application_id


def prepare_top(store: Store, user_id: str, settings: WorkerSettings) -> int:
    profile = store.load_profile(user_id)
    if profile is None:
        return 0
    flags = store.preferences_flags(user_id) or {}
    active = _active_copilots(store, user_id)
    gated = _has_copilots(store, user_id)
    cap = int(flags.get("daily_application_cap") or profile.preferences.daily_application_cap or 5)
    if active:
        cap = max(item.daily_application_cap for item in active)
    tz = str(flags.get("timezone") or "Asia/Kolkata")
    run_limit = prepare_run_limit(
        per_run=settings.prepare_limit,
        daily_cap=cap,
        prepared_today=store.prepared_today(user_id, tz),
    )
    if run_limit <= 0:
        return 0
    provider, source = provider_for(store, user_id, settings)
    floor = profile.preferences.prepare_min_score
    if active and any(not item.job_match_enabled for item in active):
        floor = 0.0
    jobs = []
    for job in store.matches_to_prepare(user_id, floor, run_limit * 5):
        if gated:
            copilot_id = store.match_copilot_id(user_id, job.id) if hasattr(store, "match_copilot_id") else None
            if copilot_id:
                jobs.append(job)
            continue
        if title_fits(profile.preferences.target_titles, job.title):
            jobs.append(job)
    jobs = jobs[:run_limit]
    made = 0
    try:
        for job in jobs:
            application_id = prepare_application(store, user_id, job, settings, provider=provider, source="none")
            if application_id:
                made += 1
                _maybe_auto_apply(store, user_id, application_id, settings)
    finally:
        charge(store, user_id, provider, source)
    if made:
        _notify_prepared(
            store,
            user_id,
            made,
            settings,
            auto=any(item.apply_mode == "full_auto" for item in active),
        )
    return made


def _notify_prepared(store: Store, user_id: str, count: int, settings: WorkerSettings, *, auto: bool = False) -> None:
    contact = store.profile_contact(user_id)
    subject = f"{count} application{'s' if count != 1 else ''} ready to review"
    if auto:
        body = (
            "Jobpilot prepared applications from your locked profile. "
            "Full auto-apply copilots submit only after the live-submit switch, daily cap, and safety checks pass. "
            "Manual-review copilots stay in the app until you approve them."
        )
    else:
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


def _save_closed(store: Store, user_id: str, job: JobPosting) -> str:
    review = {"hold_reason": CLOSED_REASON, "closed": True, "ats": job.source}
    application_id = store.save_application(
        user_id,
        job,
        status="rejected",
        ats=job.source or "",
        notes=CLOSED_REASON,
        resume_md="",
        cover_note="",
        summary="",
        validation_ok=False,
        violations=[],
        rejected_drafts=[],
        used_fallback=False,
        bullet_ids=[],
        review=review,
    )
    # save_application only overwrites matched or prepared rows. A posting that
    # was already parked in needs_you still has to become rejected.
    current = store.get_application(user_id, application_id) if hasattr(store, "get_application") else None
    if current is not None and current.get("status") not in {
        "rejected",
        "submitted",
        "submit_unconfirmed",
        "withdrawn",
    }:
        _record_closed(store, user_id, application_id, current, job.source or "")
    return application_id


def _record_closed(store: Store, user_id: str, application_id: str, application: dict[str, Any], ats: str) -> None:
    review = application.get("review") if isinstance(application.get("review"), dict) else {}
    review = {**review, "hold_reason": CLOSED_REASON, "closed": True}
    store.record_apply(
        user_id,
        application_id,
        status="rejected",
        ats=ats or str(application.get("ats") or ""),
        notes=CLOSED_REASON,
        review=review,
        result=review,
        submitted=False,
    )


def _remember_hold(store: Store, user_id: str, application: dict[str, Any], reason: str) -> None:
    review = application.get("review") if isinstance(application.get("review"), dict) else {}
    review = {**review, "hold_reason": reason}
    store.record_apply(
        user_id,
        str(application["id"]),
        status=str(application["status"]),
        ats=str(application.get("ats") or ""),
        notes=str(application.get("notes") or ""),
        review=review,
        result=application.get("apply_result") if isinstance(application.get("apply_result"), dict) else review,
        submitted=False,
    )


def _posting_open(url: str, settings: WorkerSettings) -> bool:
    if not url:
        return False
    try:
        response = public_get(url, timeout=20, headers={"User-Agent": settings.user_agent})
    except (httpx.HTTPError, UnsafeURL):
        return False
    return job_still_open(response.status_code, response.text)


def _submit_decision(
    store: Store,
    user_id: str,
    application: dict[str, Any],
    settings: WorkerSettings,
    *,
    source: str,
    page: str,
    plan: Any | None = None,
    job_open: bool = True,
    form_source: str = "",
) -> tuple[bool, str]:
    flags = store.preferences_flags(user_id) or {}
    review = application.get("review") if isinstance(application.get("review"), dict) else {}
    challenge = None
    if plan is not None and plan.human_challenge:
        challenge = str(plan.human_challenge)
    elif review.get("human_challenge"):
        challenge = str(review.get("human_challenge"))
    fields = list(plan.fields) if plan is not None else []
    if plan is None and review.get("fields"):
        fields = [
            FieldPlan(
                str(item.get("selector") or ""),
                str(item.get("label") or ""),
                str(item.get("kind") or ""),
                str(item.get("action") or ""),
                item.get("value") if isinstance(item.get("value"), str) else None,
                str(item.get("source") or ""),
                required=bool(item.get("required")),
                confidence=float(item["confidence"]) if isinstance(item.get("confidence"), (int, float)) else None,
            )
            for item in review.get("fields") or []
            if isinstance(item, dict)
        ]
    unanswered = sum(1 for field in fields if field_needs_answer(field) and field.source != "llm")
    if plan is None and not fields and review.get("unknown_questions"):
        unanswered = sum(1 for item in review.get("unknown_questions") or [] if not is_option_only(str(item)))
    allow_llm = flags.get("auto_submit_allow_llm_answers")
    llm_block = llm_submit_block(fields, allow=True if allow_llm is None else bool(allow_llm)) if fields else ""
    source_name = form_source or str(review.get("form_source") or "")
    form_gap = _form_gap(plan, source_name) if plan is not None else ""
    match = store.match_verdict(user_id, str(application.get("job_id") or "")) if application.get("job_id") else None
    label = str(match["label"]) if match else "partial"
    score = float(match["final_score"]) if match and match["final_score"] is not None else 0.0
    allowlist = tuple(str(item) for item in (flags.get("ats_allowlist") or ["greenhouse", "ashby", "lever"]))
    company = str(application.get("company") or "")
    days = int(flags.get("company_cooldown_days") or 30)
    job_id = str(application.get("job_id") or "")
    already = application.get("status") in {"submitted", "submit_unconfirmed"} or (
        bool(job_id) and store.has_submit_audit(user_id, job_id)
    )
    tz = str(flags.get("timezone") or "Asia/Kolkata")
    min_label = str(flags.get("auto_submit_min_label") or "partial")
    if min_label not in {"strong", "partial"}:
        min_label = "partial"
    application_id = str(application.get("id") or "")
    copilot = _bound_copilot(store, user_id, application=application)
    policy_on = bool(flags.get("auto_submit"))
    daily_cap = int(flags.get("daily_application_cap") or 5)
    min_score = 0.65 if flags.get("auto_submit_min_score") is None else float(flags["auto_submit_min_score"])
    if copilot is not None:
        policy_on = copilot.apply_mode == "full_auto"
        daily_cap = int(copilot.daily_application_cap or daily_cap)
        if copilot.job_match_enabled:
            level_label, level_score = match_floor(copilot.match_level)
            if _label_rank(level_label) > _label_rank(min_label):
                min_label = level_label
            min_score = max(min_score, level_score)
    ctx = SubmitContext(
        source=source,
        policy_on=policy_on,
        pause_all=bool(flags.get("pause_all")),
        global_live=bool(settings.allow_live_submit),
        label=label,
        score=score,
        min_score=min_score,
        unanswered=unanswered,
        challenge=challenge,
        prompt_injection=bool(review.get("prompt_injection") or injection_note(page)),
        validation_ok=bool(application.get("validation_ok")),
        submits_today=store.submits_today(user_id, tz, exclude_application_id=application_id),
        daily_cap=daily_cap,
        company_recent=store.company_recent(user_id, company, days) if company else False,
        ats=str(application.get("ats") or (plan.ats if plan is not None else "")),
        allowlist=allowlist,
        job_open=job_open,
        already_submitted=already,
        strong_only=bool(flags.get("auto_submit_strong_only")),
        form_gap=form_gap or "",
        llm_block=llm_block,
        min_label=min_label,
        company_today=store.company_submitted_today(
            user_id, company, tz, exclude_application_id=application_id
        )
        if company
        else False,
    )
    return decide(ctx)


def _maybe_auto_apply(store: Store, user_id: str, application_id: str, settings: WorkerSettings) -> None:
    """Queue a live submit only when the policy already looks satisfied. The worker rechecks."""
    flags = store.preferences_flags(user_id) or {}
    application = store.get_application(user_id, application_id)
    if application is None or application["status"] in {
        "submitted",
        "submit_unconfirmed",
        "rejected",
        "withdrawn",
    }:
        return
    if captcha_hold(application):
        return
    copilot = _bound_copilot(store, user_id, application=application)
    manual_review = copilot is not None and copilot.apply_mode != "full_auto"
    if (flags.get("auto_apply") or manual_review) and not flags.get("pause_all"):
        store.enqueue(
            "apply",
            user_id,
            {"application_id": application_id, "mode": "dry-run", "source": "auto"},
            f"apply:{application_id}:dry-run",
        )
    if manual_review:
        return
    allowed, reason = _submit_decision(store, user_id, application, settings, source="auto", page="")
    if not allowed:
        _remember_hold(store, user_id, application, reason)
        return
    tz = str(flags.get("timezone") or "Asia/Kolkata")
    cap = int(copilot.daily_application_cap) if copilot is not None else int(flags.get("daily_application_cap") or 5)
    when = next_submit_at(
        datetime.now(timezone.utc),
        tz,
        daily_cap=cap,
        queued_in=lambda start, end: store.submit_count_between(user_id, start, end),
        jitter_seconds=random.SystemRandom().randrange(0, 15 * 60),
    )
    if when is None:
        _remember_hold(store, user_id, application, "no open hour left under the daily cap")
        return
    store.enqueue(
        "apply",
        user_id,
        {"application_id": application_id, "mode": "submit", "source": "auto"},
        f"apply:{application_id}:submit",
        run_after=when,
        active_only=True,
    )


def _allow_llm(store: Store, user_id: str) -> bool:
    if not hasattr(store, "preferences_flags"):
        return True
    flags = store.preferences_flags(user_id) or {}
    raw = flags.get("auto_submit_allow_llm_answers")
    return True if raw is None else bool(raw)


def _form_gap(plan: Any, form_source: str) -> str:
    """Empty rendered forms block. Greenhouse's question API does not list name or email."""
    if plan is None or not plan.supported or plan.human_challenge:
        return ""
    if not plan.fields:
        return missing_core_fields(plan) or ""
    if form_source == "greenhouse_questions":
        # The questions API omits name and email, but a skipped resume still blocks.
        resume_fields = [field for field in plan.fields if field.kind == "file" or field.action == "upload"]
        if resume_fields and not resume_upload_ready(
            plan.fields, ats=plan.ats or "greenhouse", require_field=False
        ):
            return "resume upload is required before submit"
        return ""
    if form_source in {"html", "playwright"}:
        return missing_core_fields(plan) or ""
    return ""


def _takeover_reason(plan: Any, execution: Any) -> str:
    if plan.human_challenge:
        return f"{plan.human_challenge} detected"
    if getattr(execution, "status", "") == "needs_human":
        reason = execution.blocked_reason or "login"
        return reason if "detected" in str(reason) else f"{reason} detected"
    if getattr(execution, "status", "") == "manual" or (not plan.supported and plan.manual_reason):
        return plan.manual_reason or "this ATS is not supported"
    return ""


def _original_pdf(
    store: Store,
    user_id: str,
    settings: WorkerSettings,
    *,
    storage_path: str | None = None,
    filename: str | None = None,
) -> bytes | None:
    if storage_path:
        name = f"{filename or ''} {storage_path}".casefold()
        if "pdf" not in name:
            return None
        try:
            return download_resume(settings, user_id, storage_path)
        except Exception:
            return None
    if not hasattr(store, "primary_resume"):
        return None
    row = store.primary_resume(user_id)
    if not row:
        return None
    name = f"{row.get('filename') or ''} {row.get('mime_type') or ''}".casefold()
    if "pdf" not in name:
        return None
    try:
        return download_resume(settings, user_id, str(row["storage_path"]))
    except Exception:
        return None


def _draft_answers(
    store: Store,
    user_id: str,
    settings: WorkerSettings,
    plan: Any,
    profile: Profile,
    *,
    company: str,
    title: str,
    description: str,
    resume_text: str,
    standing: StandingAnswers | None = None,
    writing_style: str = "",
    draft_cache: dict[str, Any] | None = None,
) -> dict[str, Any]:
    prior = dict(draft_cache or {})
    if not hasattr(store, "usage"):
        return prior
    provider, source = provider_for(store, user_id, settings)
    if provider is None:
        return prior
    try:
        return fill_open_ended(
            plan,
            profile=profile,
            company=company,
            title=title,
            description=description,
            resume_text=resume_text,
            standing=standing if standing is not None else load_standing(store, user_id, settings),
            provider=provider,
            allow=_allow_llm(store, user_id),
            writing_style=writing_style,
            draft_cache=prior,
        )
    finally:
        charge(store, user_id, provider, source)


def submit_eligible(store: Store, user_id: str, settings: WorkerSettings) -> dict[str, int]:
    """Submit every open application that passes the same policy as auto-submit."""
    submitted = 0
    held = 0
    for row in store.open_applications(user_id):
        application = store.get_application(user_id, str(row["id"]))
        if captcha_hold(application):
            held += 1
            continue
        result = run_apply(store, user_id, str(row["id"]), settings, mode="submit", source="bulk")
        if result.get("status") == "submitted":
            submitted += 1
        else:
            held += 1
    return {"submitted": submitted, "held": held}


def product_status(execution_status: str, *, current: str | None = None) -> str:
    """A dry run stays in review. Only a real submit marks the row approved-or-submitted."""
    if execution_status == "submitted":
        return "submitted"
    if execution_status == "submit_unconfirmed":
        return "submit_unconfirmed"
    if execution_status in {"needs_human", "needs_answers", "manual"}:
        return "needs_you"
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
    source: str = "manual",
) -> dict[str, Any]:
    application = store.get_application(user_id, application_id)
    if application is None:
        raise RuntimeError("application not found for this user")
    if application["status"] in {"submitted", "submit_unconfirmed"}:
        return {"status": application["status"], "skipped": True}
    if source in {"auto", "bulk"} and captcha_hold(application):
        return {"status": application["status"], "skipped": True, "detail": "captcha"}
    profile = store.load_profile(user_id)
    if profile is None:
        raise RuntimeError("locked profile missing")
    job = store.get_job(application["job_id"]) if application["job_id"] else None
    url = (job.url if job else "") or application["url"]
    if job is None:
        job = JobPosting(
            source=application["ats"] or "manual",
            external_id=application_id,
            company=application["company"],
            board="",
            title=application["title"],
            location="",
            remote=None,
            url=url,
            description="",
            department="",
            posted_at=None,
        )
    if html is None:
        _page_status, page, closed = _load_posting(job, settings)
    else:
        page = html
        closed = posting_is_closed(200, html)
    if closed:
        _record_closed(store, user_id, application_id, application, job.source or str(application.get("ats") or ""))
        log_event("apply.closed", user_id=user_id, application_id=application_id)
        return {"status": "rejected", "mode": "dry-run"}
    wanted = mode if mode in {"dry-run", "submit"} else "dry-run"
    if wanted == "submit" and source not in {"auto", "bulk"} and application["status"] != "approved":
        wanted = "dry-run"
    confirm = SUBMIT_PHRASE if wanted == "submit" else None
    detection = detect_ats(url or "", page)
    standing = load_standing(store, user_id, settings)
    profile, standing, copilot = _overlay_copilot(store, user_id, profile, standing, application=application)
    style = copilot.writing_style if copilot else ""
    destination = Path("data/tailored") / user_id / safe_id(application["job_id"] or application_id)
    resume_path = uploadable_resume(
        destination,
        application.get("resume_md") or "",
        _original_pdf(
            store,
            user_id,
            settings,
            storage_path=copilot.resume_path if copilot and copilot.resume_path else None,
            filename=copilot.resume_filename if copilot else None,
        ),
    )
    cover_path = _cover_file(destination, str(application.get("cover_note") or ""))
    plan, extra = _form_plan(
        job,
        profile,
        _answers(store, user_id),
        cover=application["cover_note"] or "",
        resume_path=resume_path,
        cover_path=cover_path,
        html=page,
        settings=settings,
        render=html is None,
        standing=standing,
    )
    previous_review = application["review"] if isinstance(application.get("review"), dict) else {}
    draft_cache = _draft_answers(
        store,
        user_id,
        settings,
        plan,
        profile,
        company=job.company,
        title=job.title,
        description=job.description,
        resume_text=application.get("resume_md") or "",
        standing=standing,
        writing_style=style,
        draft_cache=previous_review.get("llm_drafts") if isinstance(previous_review.get("llm_drafts"), dict) else {},
    )
    hold_reason = ""
    if wanted == "submit":
        posting_open = job_still_open(200, page) if html is not None else _posting_open(url, settings)
        allowed, hold_reason = _submit_decision(
            store,
            user_id,
            application,
            settings,
            source=source,
            page=page,
            plan=plan,
            job_open=posting_open,
            form_source=str(extra.get("form_source") or ""),
        )
        if not allowed:
            wanted = "dry-run"
            confirm = None
    execution = execute_plan(plan, MemoryFiller(), mode=wanted, confirm=confirm)
    live_ok = wanted == "submit" and (detection.supported or plan.supported) and not detection.challenge
    if live_ok and not is_public_http_url(url):
        live_ok = False
        hold_reason = hold_reason or "application URL is not a public address"
    if live_ok and not resume_upload_ready(
        plan.fields,
        ats=plan.ats or job.source,
        resume_path=resume_path,
        require_field=(plan.ats or job.source) == "greenhouse",
    ):
        live_ok = False
        hold_reason = hold_reason or "resume upload is required before submit"
        wanted = "dry-run"
        confirm = None
    if live_ok and not any(field_needs_answer(field) for field in plan.fields):
        try:
            from jobpilot.apply.browser import run_browser

            drafted = _llm_answer_entries(plan)
            browser_settings = SimpleNamespace(
                storage_state_dir=settings.session_dir / user_id,
                apply_timeout_ms=30000,
            )
            if not store.claim_submit(user_id, application_id, application_id):
                return {"status": application["status"], "skipped": True}
            plan, execution = run_browser(
                html_path=None,
                url=url,
                profile=profile,
                answers=_answers(store, user_id) + drafted,
                cover=application["cover_note"] or "",
                resume_path=resume_path,
                settings=browser_settings,  # type: ignore[arg-type]
                mode="submit",
                confirm=SUBMIT_PHRASE,
                headed=False,
                interactive=False,
                standing=standing,
                company=str(application.get("company") or ""),
            )
        except RuntimeError as exc:
            store.clear_submit_claim(user_id, application_id)
            review = _review_payload(plan, execution)
            review["live_error"] = str(exc)
            review["hold_reason"] = str(exc)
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
            _queue_unknowns(
                store,
                user_id,
                application["job_id"] or "",
                application_id,
                plan,
                str(application.get("company") or ""),
                str(application.get("title") or ""),
            )
            return {"status": "needs_you", "detail": "playwright-missing"}
        else:
            execution_status = execution.status
    else:
        execution_status = execution.status
    confirmation = confirmation_text(execution.confirmation_html) if execution.submitted else None
    post_url = str(getattr(execution, "post_url", "") or "")
    if execution.submitted:
        outcome, outcome_reason = classify_submit_outcome(post_url, execution.confirmation_html)
        execution_status = outcome
        if outcome == "submitted":
            confirmation = confirmation or outcome_reason
            hold_reason = ""
        else:
            hold_reason = outcome_reason
            confirmation = None
    status = product_status(execution_status, current=str(application["status"]))
    live_source = "playwright" if execution.submitted or getattr(execution, "post_url", "") else str(
        extra.get("form_source") or ""
    )
    gap = _form_gap(plan, live_source if plan.fields else str(extra.get("form_source") or ""))
    if execution.submitted and not resume_upload_ready(
        plan.fields,
        ats=plan.ats or job.source,
        resume_path=resume_path,
        require_field=(plan.ats or job.source) == "greenhouse",
    ):
        status = "needs_you"
        hold_reason = "resume upload is required before submit"
        gap = hold_reason
    wall = _takeover_reason(plan, execution)
    if gap and status not in {"submitted", "submit_unconfirmed"}:
        status = "needs_you"
        hold_reason = gap
    elif wall and status not in {"submitted", "submit_unconfirmed"}:
        status = "needs_you"
        hold_reason = hold_reason or wall
    previous = application["review"] if isinstance(application["review"], dict) else {}
    review = {**previous, **_review_payload(plan, execution)}
    if draft_cache:
        review["llm_drafts"] = draft_cache
    if post_url:
        review["post_url"] = post_url
    errors = list(getattr(execution, "validation_errors", []) or [])
    if errors:
        review["validation_errors"] = errors
    for key in ("screenshot_jpeg", "form_source", "prompt_injection", "human_challenge"):
        if extra.get(key):
            review[key] = extra[key]
        elif previous.get(key):
            review[key] = previous[key]
    if hold_reason:
        review["hold_reason"] = hold_reason
        if review.get("blocked_reason") in {None, "", "dry-run stops before submit"}:
            review["blocked_reason"] = hold_reason
    elif status in {"submitted", "submit_unconfirmed"}:
        review.pop("hold_reason", None)
    if execution.screenshot:
        encoded = screenshot_b64(execution.screenshot)
        if encoded:
            review["screenshot_jpeg"] = encoded
    if confirmation:
        review["confirmation"] = confirmation
    if status in {"submitted", "submit_unconfirmed"} and not store.has_submit_audit(
        user_id, str(application.get("job_id") or application_id)
    ):
        store.insert_audit(
            user_id,
            application_id,
            str(application.get("job_id") or ""),
            str(application.get("company") or ""),
            str(application.get("title") or ""),
            url,
            redact_audit_fields([asdict(item) for item in plan.fields]),
            confirmation or review.get("hold_reason") or "",
            "submitted" if status == "submitted" else "submit_unconfirmed",
        )
        _notify_submitted(
            store,
            user_id,
            str(application.get("company") or ""),
            str(application.get("title") or ""),
            status,
            settings,
        )
    store.record_apply(
        user_id,
        application_id,
        status=status,
        ats=plan.ats,
        notes=hold_reason or execution.blocked_reason or plan.manual_reason or "",
        review=review,
        result=review,
        submitted=status == "submitted",
    )
    if status not in {"submitted", "submit_unconfirmed"}:
        store.clear_submit_claim(user_id, application_id)
    _queue_unknowns(
        store,
        user_id,
        application["job_id"] or "",
        application_id,
        plan,
        str(application.get("company") or ""),
        str(application.get("title") or ""),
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


def _notify_submitted(
    store: Store,
    user_id: str,
    company: str,
    title: str,
    status: str,
    settings: WorkerSettings,
) -> None:
    subject = f"Application {status.replace('_', ' ')}: {title} at {company}"
    body = f"{title} at {company} is {status.replace('_', ' ')}. Open Jobpilot for the confirmation."
    channel = "in_app"
    contact = store.profile_contact(user_id)
    if contact and contact["notify_email"] and contact["email"]:
        try:
            build_notifier(settings).send(contact["email"], subject, body)
            if settings.resend_api_key and settings.resend_from:
                channel = "email"
        except Exception as exc:
            log_event("notify.failed", user_id=user_id, error=type(exc).__name__)
    store.notify(user_id, "application_submitted", {"company": company, "title": title, "status": status}, channel)


def _fan_out_resolved(
    store: Any,
    user_id: str,
    application_id: str,
    company: str,
    resolved: list[str],
    open_rows: list[dict[str, Any]],
) -> None:
    """Replan other applications that ask a question this answer just cleared."""
    if not resolved or not hasattr(store, "enqueue"):
        return
    from jobpilot.answers.bank import match_question

    entries = _answers(store, user_id) if hasattr(store, "answers") else []
    resolved_norms = {normalize_question(question) for question in resolved if question}
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d%H%M")
    seen: set[str] = set()
    for row in open_rows:
        app_id = str(row.get("application_id") or "")
        if not app_id or app_id == application_id or app_id in seen:
            continue
        question = str(row.get("question") or "")
        row_company = str(row.get("company") or "")
        exact = any(
            normalize_question(question) == normalize_question(saved)
            and answers_compatible(question, row_company, saved, company)
            for saved in resolved
            if saved
        )
        fuzzy = False
        if not exact and entries and not is_company_specific(question):
            found = match_question(question, entries, company=row_company or None)
            fuzzy = found is not None and normalize_question(found.question) in resolved_norms
        if not exact and not fuzzy:
            continue
        seen.add(app_id)
        store.enqueue(
            "replan_application",
            user_id,
            {"application_id": app_id},
            f"replan:{app_id}:{stamp}",
        )


def replan_application(store: Store, user_id: str, application_id: str, settings: WorkerSettings) -> str:
    """Rebuild a form plan after a standing answer arrives. Does not delete the application."""
    application = store.get_application(user_id, application_id)
    profile = store.load_profile(user_id)
    if application is None or profile is None:
        log_event("replan.finished", user_id=user_id, application_id=application_id, outcome="missing", wrote=False)
        return "missing"
    if application["status"] in {"submitted", "submit_unconfirmed"}:
        log_event(
            "replan.finished",
            user_id=user_id,
            application_id=application_id,
            outcome=str(application["status"]),
            wrote=False,
        )
        return application["status"]
    job = store.get_job(application["job_id"]) if application["job_id"] else None
    if job is None:
        log_event("replan.finished", user_id=user_id, application_id=application_id, outcome="missing", wrote=False)
        return "missing"
    _page_status, page, closed = _load_posting(job, settings)
    if closed:
        _record_closed(store, user_id, application_id, application, job.source)
        if hasattr(store, "resolve_pending"):
            store.resolve_pending(user_id, application_id, set())
        log_event("replan.finished", user_id=user_id, application_id=application_id, outcome="rejected", wrote=True)
        return "rejected"
    standing = load_standing(store, user_id, settings)
    profile, standing, copilot = _overlay_copilot(store, user_id, profile, standing, application=application)
    style = copilot.writing_style if copilot else ""
    destination = Path("data/tailored") / user_id / safe_id(application["job_id"] or application_id)
    resume_path = uploadable_resume(
        destination,
        application.get("resume_md") or "",
        _original_pdf(
            store,
            user_id,
            settings,
            storage_path=copilot.resume_path if copilot and copilot.resume_path else None,
            filename=copilot.resume_filename if copilot else None,
        ),
    )
    cover_path = _cover_file(destination, str(application.get("cover_note") or ""))
    plan, extra = _form_plan(
        job,
        profile,
        _answers(store, user_id),
        cover=application["cover_note"] or "",
        resume_path=resume_path,
        cover_path=cover_path,
        html=page,
        settings=settings,
        render=True,
        standing=standing,
    )
    previous_review = application["review"] if isinstance(application.get("review"), dict) else {}
    draft_cache = _draft_answers(
        store,
        user_id,
        settings,
        plan,
        profile,
        company=job.company,
        title=job.title,
        description=job.description,
        resume_text=str(application.get("resume_md") or ""),
        standing=standing,
        writing_style=style,
        draft_cache=previous_review.get("llm_drafts") if isinstance(previous_review.get("llm_drafts"), dict) else {},
    )
    gap = _form_gap(plan, str(extra.get("form_source") or ""))
    challenge = plan.human_challenge or (extra.get("human_challenge") if isinstance(extra, dict) else None)
    wall = f"{challenge} detected" if challenge else ""
    if not wall and not plan.supported:
        wall = plan.manual_reason or "this ATS is not supported"
    blocked = bool(gap or wall or any(field_needs_answer(field) for field in plan.fields))
    status = "needs_you" if blocked else "prepared"
    review = application["review"] if isinstance(application["review"], dict) else {}
    review = {**review, **_review_payload(plan)}
    review.update(extra)
    if draft_cache:
        review["llm_drafts"] = draft_cache
    if gap:
        review["hold_reason"] = gap
    elif wall:
        review["hold_reason"] = wall
    elif status == "needs_you":
        llm_reason = llm_submit_block(plan.fields, allow=_allow_llm(store, user_id))
        review["hold_reason"] = llm_reason or "unanswered required field"
    else:
        review.pop("hold_reason", None)
    store.record_apply(
        user_id,
        application_id,
        status=status,
        ats=plan.ats,
        notes=str(review.get("hold_reason") or ""),
        review=review,
        result=review,
        submitted=False,
    )
    still_pending = {normalize_question(question) for question in plan.unknown_questions}
    open_rows = store.open_questions(user_id) if hasattr(store, "open_questions") else []
    mine = [row for row in open_rows if str(row.get("application_id") or "") == application_id]
    store.resolve_pending(user_id, application_id, still_pending)
    _queue_unknowns(store, user_id, job.id, application_id, plan, job.company, job.title)
    resolved = [
        str(row.get("question") or "")
        for row in mine
        if {str(row.get("normalized") or ""), normalize_question(str(row.get("question") or ""))}.isdisjoint(
            still_pending
        )
    ]
    _fan_out_resolved(store, user_id, application_id, job.company, resolved, open_rows)
    if status == "prepared":
        _maybe_auto_apply(store, user_id, application_id, settings)
    log_event(
        "replan.finished",
        user_id=user_id,
        application_id=application_id,
        outcome=status,
        wrote=True,
        unanswered=len(still_pending),
    )
    return status


def send_digest(store: Store, user_id: str, settings: WorkerSettings) -> int:
    rows = store.submissions_today(user_id)
    if not rows:
        return 0
    lines = [f"- {row['title']} at {row['company']} ({row['outcome']})" for row in rows]
    body = "Applications today:\n" + "\n".join(lines)
    store.notify(user_id, "daily_digest", {"count": len(rows)}, "in_app")
    contact = store.profile_contact(user_id)
    if contact and contact["notify_email"] and contact["email"] and settings.resend_api_key:
        try:
            build_notifier(settings).send(contact["email"], "Jobpilot daily digest", body)
        except Exception as exc:
            log_event("notify.failed", user_id=user_id, error=type(exc).__name__)
    return len(rows)


def refresh_user(
    store: Store,
    user_id: str,
    settings: WorkerSettings,
    *,
    rescore: bool = False,
) -> dict[str, int]:
    scored = score_user(store, user_id, settings, rescore=rescore)
    # New matches only. Applications already prepared stay where they are.
    prepared = prepare_top(store, user_id, settings)
    return {"scored": int(scored.get("scored", 0)), "prepared": prepared}


def download_resume(settings: WorkerSettings, user_id: str, storage_path: str) -> bytes:
    if not settings.supabase_url or not settings.service_role_key:
        raise RuntimeError("SUPABASE_URL and SUPABASE_SERVICE_ROLE_KEY are required to read resumes")
    path = quote_storage_path(safe_resume_path(user_id, storage_path))
    url = settings.supabase_url.rstrip("/") + "/storage/v1/object/resumes/" + path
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
        data = pdf_bytes if pdf_bytes is not None else download_resume(settings, user_id, row["storage_path"])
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
