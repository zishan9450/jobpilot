"""Internal HTTP API. The queue loop is the product; these routes are the edges."""

from __future__ import annotations

import hmac
import threading
import time
from collections import defaultdict
from contextlib import asynccontextmanager

from fastapi import FastAPI, Header, HTTPException
from pydantic import BaseModel, Field

from jobpilot.worker.crypto import decrypt_secret, encrypt_secret, hint
from jobpilot.worker.log import configure_logging, log_event
from jobpilot.worker.queue import process_available
from jobpilot.worker.settings import WorkerSettings, load_worker_settings
from jobpilot.worker.store import Store, connect

_secret_hits: dict[str, list[float]] = defaultdict(list)


class SecretBody(BaseModel):
    api_key: str = Field(min_length=12, max_length=300)


def _limit(user_id: str, maximum: int = 8, window: float = 3600) -> None:
    now = time.time()
    hits = [stamp for stamp in _secret_hits[user_id] if now - stamp < window]
    if len(hits) >= maximum:
        raise HTTPException(status_code=429, detail="rate limit exceeded")
    hits.append(now)
    _secret_hits[user_id] = hits


def _user_id(authorization: str | None, settings: WorkerSettings) -> str:
    if not authorization or not authorization.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="missing bearer token")
    if not settings.jwt_secret:
        raise HTTPException(status_code=503, detail="SUPABASE_JWT_SECRET is not set")
    import jwt

    token = authorization.removeprefix("Bearer ").strip()
    try:
        payload = jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=["HS256"],
            audience="authenticated",
        )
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


@app.get("/health")
def health() -> dict[str, bool]:
    settings: WorkerSettings = app.state.settings
    with connect(settings.database_url) as conn:
        conn.execute("select 1")
    return {"ok": True}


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
    _limit(user_id)
    if not settings.encryption_key:
        raise HTTPException(status_code=503, detail="APP_ENCRYPTION_KEY is not set")
    ciphertext = encrypt_secret(body.api_key, settings.encryption_key)
    fingerprint = hint(body.api_key)
    with connect(settings.database_url) as conn:
        store = Store(conn)
        store.save_user_key(user_id, ciphertext, fingerprint)
        conn.commit()
        check = decrypt_secret(store.user_key_ciphertext(user_id) or "", settings.encryption_key)
    if check != body.api_key.strip():
        raise HTTPException(status_code=500, detail="secret was not stored")
    log_event("secret.saved", user_id=user_id)
    return {"hint": fingerprint}


@app.delete("/v1/secrets")
def delete_secret(authorization: str | None = Header(default=None)) -> dict[str, bool]:
    settings: WorkerSettings = app.state.settings
    user_id = _user_id(authorization, settings)
    _limit(user_id)
    with connect(settings.database_url) as conn:
        Store(conn).clear_user_key(user_id)
        conn.commit()
    return {"cleared": True}
