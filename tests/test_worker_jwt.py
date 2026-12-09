"""Access tokens from this Supabase project are ES256. HS256 remains the fallback."""

from __future__ import annotations

from types import SimpleNamespace

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi import HTTPException

from jobpilot.worker.app import _jwks_clients, _user_id
from jobpilot.worker.settings import WorkerSettings


def _settings(**overrides: object) -> WorkerSettings:
    values = dict(
        database_url="postgresql://localhost/jobpilot",
        supabase_url="https://example.supabase.co",
        service_role_key=None,
        jwt_secret="hs256-test-secret-is-long-enough-ok",
        worker_token=None,
        encryption_key=None,
        openai_api_key=None,
        openai_base_url="https://api.openai.com/v1",
        openai_model="gpt-4o-mini",
        resend_api_key=None,
        resend_from=None,
        allow_live_submit=False,
        discover_limit=1,
        prepare_limit=1,
        llm_shortlist=0,
        discover_delay=0,
        prefilter_threshold=0.18,
    )
    values.update(overrides)
    return WorkerSettings(**values)  # type: ignore[arg-type]


def test_es256_token_is_verified_with_the_jwks(monkeypatch: pytest.MonkeyPatch) -> None:
    private = ec.generate_private_key(ec.SECP256R1())
    token = jwt.encode(
        {"sub": "user-es256", "aud": "authenticated", "role": "authenticated"},
        private,
        algorithm="ES256",
        headers={"kid": "test-key"},
    )
    _jwks_clients.clear()
    seen: dict[str, str] = {}

    class _Client:
        def __init__(self, url: str) -> None:
            seen["url"] = url

        def get_signing_key_from_jwt(self, raw: str):
            assert raw == token
            return SimpleNamespace(key=private.public_key())

    monkeypatch.setattr(jwt, "PyJWKClient", _Client)
    user_id = _user_id(f"Bearer {token}", _settings())
    assert user_id == "user-es256"
    assert seen["url"] == "https://example.supabase.co/auth/v1/.well-known/jwks.json"


def test_hs256_token_still_uses_the_jwt_secret() -> None:
    token = jwt.encode(
        {"sub": "user-hs256", "aud": "authenticated"},
        "hs256-test-secret-is-long-enough-ok",
        algorithm="HS256",
    )
    assert _user_id(f"Bearer {token}", _settings(supabase_url=None)) == "user-hs256"


def test_es256_without_the_project_url_is_rejected() -> None:
    private = ec.generate_private_key(ec.SECP256R1())
    token = jwt.encode(
        {"sub": "user-es256", "aud": "authenticated"},
        private,
        algorithm="ES256",
    )
    with pytest.raises(HTTPException) as caught:
        _user_id(f"Bearer {token}", _settings(supabase_url=None))
    assert caught.value.status_code == 503
