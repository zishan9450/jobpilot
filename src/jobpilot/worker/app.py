"""Internal HTTP API. The queue loop is the product; these routes are the edges."""

from __future__ import annotations

import hmac
import threading
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from jobpilot.apply.standing import StandingAnswers, latest_role, sensitive_json
from jobpilot.worker.crypto import decrypt_secret, encrypt_secret, hint
from jobpilot.worker.log import configure_logging, log_event
from jobpilot.worker.queue import process_available
from jobpilot.worker.settings import WorkerSettings, load_worker_settings
from jobpilot.worker.store import Store, connect

_jwks_clients: dict[str, object] = {}
_SECRET_LIMIT = 8
_SECRET_WINDOW_SECONDS = 3600


class SecretBody(BaseModel):
    api_key: str = Field(min_length=12, max_length=300)


class StandingBody(BaseModel):
    links: dict[str, str] = Field(default_factory=dict)
    notice_period: str = ""
    relocate: dict[str, bool] = Field(default_factory=dict)
    pronouns: str = ""
    years_experience: str = ""
    current_ctc: str = ""
    expected_ctc: str = ""
    ctc_currency: str = "INR"
    india_authorized: str = ""
    other_authorization: str = ""
    sponsorship: str = ""
    demographic: dict[str, str] = Field(default_factory=dict)
    current_company: str = ""
    current_title: str = ""
    work_from_office_ok: str = ""


def _limit(store: Store, user_id: str) -> None:
    if not store.allow_rate(user_id, "secret", maximum=_SECRET_LIMIT, window_seconds=_SECRET_WINDOW_SECONDS):
        raise HTTPException(status_code=429, detail="rate limit exceeded")


def _jwks_client(supabase_url: str):
    """One cached JWKS client per project. Supabase signs access tokens with ES256."""
    import jwt

    url = supabase_url.rstrip("/") + "/auth/v1/.well-known/jwks.json"
    client = _jwks_clients.get(url)
    if client is None:
        client = jwt.PyJWKClient(url)
        _jwks_clients[url] = client
    return client


def _user_id(authorization: str | None, settings: WorkerSettings) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    import jwt

    token = authorization.removeprefix("Bearer ").strip()
    try:
        header = jwt.get_unverified_header(token)
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="invalid token") from exc
    algorithm = str(header.get("alg") or "")
    try:
        if algorithm in {"ES256", "RS256"}:
            if not settings.supabase_url:
                raise HTTPException(status_code=503, detail="SUPABASE_URL is not set")
            signing_key = _jwks_client(settings.supabase_url).get_signing_key_from_jwt(token)
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=["ES256", "RS256"],
                audience="authenticated",
            )
        else:
            if not settings.jwt_secret:
                raise HTTPException(status_code=503, detail="SUPABASE_JWT_SECRET is not set")
            payload = jwt.decode(
                token,
                settings.jwt_secret,
                algorithms=["HS256"],
                audience="authenticated",
            )
    except HTTPException:
        raise
    except jwt.PyJWTError as exc:
        raise HTTPException(status_code=401, detail="invalid token") from exc
    subject = payload.get("sub")
    if not subject:
        raise HTTPException(status_code=401, detail="invalid token")
    return str(subject)


def _worker_ok(authorization: str | None, settings: WorkerSettings) -> None:
    if not settings.worker_token or not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="worker token required")
    presented = authorization.removeprefix("Bearer ").strip().encode()
    expected = settings.worker_token.encode()
    if not hmac.compare_digest(presented, expected):
        raise HTTPException(status_code=401, detail="worker token required")


def _loop(stop: threading.Event, settings: WorkerSettings) -> None:
    while not stop.is_set():
        try:
            with connect(settings.database_url) as conn:
                process_available(Store(conn), settings)
        except Exception as exc:
            log_event("loop.error", error=type(exc).__name__)
        stop.wait(2)


@asynccontextmanager
async def _lifespan(app: FastAPI):
    configure_logging()
    settings = load_worker_settings()
    app.state.settings = settings
    stop = threading.Event()
    thread = threading.Thread(target=_loop, args=(stop, settings), name="jobpilot-queue", daemon=True)
    thread.start()
    log_event("worker.start")
    yield
    stop.set()
    thread.join(timeout=5)


app = FastAPI(title="Jobpilot worker", lifespan=_lifespan)


@app.get("/health", response_model=None)
def health() -> dict[str, object] | JSONResponse:
    settings: WorkerSettings = app.state.settings
    try:
        with connect(settings.database_url) as conn:
            conn.execute("select 1")
    except Exception as exc:
        log_event("health.database", error=type(exc).__name__)
        return JSONResponse({"ok": False, "database": "unavailable"}, status_code=503)
    return {"ok": True, "database": "ok"}


@app.post("/v1/run")
def run_once(authorization: str | None = Header(default=None)) -> dict[str, bool]:
    settings: WorkerSettings = app.state.settings
    _worker_ok(authorization, settings)
    with connect(settings.database_url) as conn:
        worked = process_available(Store(conn), settings, worker_id="http")
    return {"worked": worked}


@app.get("/v1/secrets")
def read_secret(authorization: str | None = Header(default=None)) -> dict[str, str | None]:
    settings: WorkerSettings = app.state.settings
    user_id = _user_id(authorization, settings)
    with connect(settings.database_url) as conn:
        stored = Store(conn).key_hint(user_id)
    return {"hint": stored}


@app.post("/v1/secrets")
def write_secret(body: SecretBody, authorization: str | None = Header(default=None)) -> dict[str, str]:
    settings: WorkerSettings = app.state.settings
    user_id = _user_id(authorization, settings)
    if not settings.encryption_key:
        raise HTTPException(status_code=503, detail="APP_ENCRYPTION_KEY is not set")
    ciphertext = encrypt_secret(body.api_key, settings.encryption_key)
    fingerprint = hint(body.api_key)
    with connect(settings.database_url) as conn:
        store = Store(conn)
        _limit(store, user_id)
        store.save_user_key(user_id, ciphertext, fingerprint)
        conn.commit()
        check = decrypt_secret(store.user_key_ciphertext(user_id) or "", settings.encryption_key)
    if check != body.api_key.strip():
        raise HTTPException(status_code=500, detail="secret was not stored")
    log_event("secret.saved", user_id=user_id)
    return {"hint": fingerprint}


def _standing_view(row: dict | None, settings: WorkerSettings) -> dict[str, object]:
    if row is None:
        return {
            "links": {},
            "notice_period": "",
            "relocate": {},
            "pronouns": "",
            "years_experience": "",
            "current_ctc": "",
            "expected_ctc": "",
            "ctc_currency": "INR",
            "india_authorized": "",
            "other_authorization": "",
            "sponsorship": "",
            "demographic": {},
            "current_company": "",
            "current_title": "",
            "work_from_office_ok": "",
        }
    standing = StandingAnswers.from_parts(
        links=row.get("links") if isinstance(row.get("links"), dict) else {},
        notice_period=str(row.get("notice_period") or ""),
        relocate=row.get("relocate") if isinstance(row.get("relocate"), dict) else {},
        pronouns=str(row.get("pronouns") or ""),
        years_experience=str(row.get("years_experience") or ""),
        sensitive={},
        current_company=str(row.get("current_company") or ""),
        current_title=str(row.get("current_title") or ""),
        work_from_office_ok=str(row.get("work_from_office_ok") or ""),
    )
    ciphertext = row.get("sensitive_ciphertext")
    if ciphertext and settings.encryption_key:
        from jobpilot.apply.standing import parse_sensitive

        standing = StandingAnswers.from_parts(
            links=standing.links,
            notice_period=standing.notice_period,
            relocate=standing.relocate,
            pronouns=standing.pronouns,
            years_experience=standing.years_experience,
            sensitive=parse_sensitive(decrypt_secret(str(ciphertext), settings.encryption_key)),
            current_company=standing.current_company,
            current_title=standing.current_title,
            work_from_office_ok=standing.work_from_office_ok,
        )
    return {
        "links": standing.links,
        "notice_period": standing.notice_period,
        "relocate": standing.relocate,
        "pronouns": standing.pronouns,
        "years_experience": standing.years_experience,
        "current_ctc": standing.current_ctc,
        "expected_ctc": standing.expected_ctc,
        "ctc_currency": standing.ctc_currency,
        "india_authorized": standing.india_authorized,
        "other_authorization": standing.other_authorization,
        "sponsorship": standing.sponsorship,
        "demographic": standing.demographic,
        "current_company": standing.current_company,
        "current_title": standing.current_title,
        "work_from_office_ok": standing.work_from_office_ok,
    }


@app.get("/v1/standing")
def read_standing(authorization: str | None = Header(default=None)) -> dict[str, object]:
    settings: WorkerSettings = app.state.settings
    user_id = _user_id(authorization, settings)
    with connect(settings.database_url) as conn:
        store = Store(conn)
        row = store.standing_row(user_id)
        view = _standing_view(row, settings)
        company, title = latest_role(store.load_profile(user_id))
    if not view["current_company"]:
        view["current_company"] = company
    if not view["current_title"]:
        view["current_title"] = title
    return view


@app.post("/v1/standing")
def write_standing(body: StandingBody, authorization: str | None = Header(default=None)) -> dict[str, bool]:
    settings: WorkerSettings = app.state.settings
    user_id = _user_id(authorization, settings)
    standing = StandingAnswers.from_parts(
        links=body.links,
        notice_period=body.notice_period,
        relocate=body.relocate,
        pronouns=body.pronouns,
        years_experience=body.years_experience,
        current_company=body.current_company,
        current_title=body.current_title,
        work_from_office_ok=body.work_from_office_ok,
        sensitive={
            "current_ctc": body.current_ctc,
            "expected_ctc": body.expected_ctc,
            "ctc_currency": body.ctc_currency,
            "india_authorized": body.india_authorized,
            "other_authorization": body.other_authorization,
            "sponsorship": body.sponsorship,
            "demographic": body.demographic,
        },
    )
    sensitive = standing.sensitive_payload()
    has_secret = any(
        str(value).strip()
        for key, value in sensitive.items()
        if key != "demographic" and key != "ctc_currency"
    ) or any(str(value).strip() for value in body.demographic.values())
    ciphertext = None
    if has_secret:
        if not settings.encryption_key:
            raise HTTPException(status_code=503, detail="APP_ENCRYPTION_KEY is not set")
        ciphertext = encrypt_secret(sensitive_json(sensitive), settings.encryption_key)
    with connect(settings.database_url) as conn:
        store = Store(conn)
        store.save_standing(
            user_id,
            links=standing.links,
            notice_period=standing.notice_period,
            relocate=standing.relocate,
            pronouns=standing.pronouns,
            years_experience=standing.years_experience,
            sensitive_ciphertext=ciphertext,
            current_company=standing.current_company,
            current_title=standing.current_title,
            work_from_office_ok=standing.work_from_office_ok,
        )
        store.enqueue_evaluations(user_id)
    log_event("standing.saved", user_id=user_id)
    return {"saved": True}


@app.delete("/v1/secrets")
def delete_secret(authorization: str | None = Header(default=None)) -> dict[str, bool]:
    settings: WorkerSettings = app.state.settings
    user_id = _user_id(authorization, settings)
    with connect(settings.database_url) as conn:
        store = Store(conn)
        _limit(store, user_id)
        store.clear_user_key(user_id)
        conn.commit()
    return {"cleared": True}
