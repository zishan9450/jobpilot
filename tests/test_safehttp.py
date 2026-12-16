"""Application fetches stay on public addresses, including after redirects."""

from __future__ import annotations

import socket

import httpx
import pytest

from jobpilot.worker.safehttp import (
    UnsafeURL,
    assert_public_http_url,
    install_public_route,
    is_public_http_url,
    public_get,
)


def test_private_loopback_and_link_local_urls_are_blocked() -> None:
    blocked = [
        "http://127.0.0.1/latest/meta-data",
        "http://127.0.0.1:80/",
        "http://10.1.2.3/admin",
        "http://192.168.0.5/",
        "http://172.16.0.4/",
        "http://169.254.169.254/latest/meta-data",
        "http://0.0.0.0/",
        "http://[::1]/",
        "http://[::ffff:127.0.0.1]/",
        "http://[fd00::1]/",
        "http://[fe80::1]/",
        "http://localhost/secret",
        "http://metadata.google.internal/",
        "file:///etc/passwd",
        "http://user:pass@1.1.1.1/",
        "http://jobs.example/apply\\@127.0.0.1",
        "gopher://1.1.1.1/",
    ]
    for url in blocked:
        assert not is_public_http_url(url), url


def test_public_literal_and_ats_name_resolving_publicly_are_allowed(monkeypatch: pytest.MonkeyPatch) -> None:
    assert_public_http_url("https://1.1.1.1/jobs/1")

    def resolve(host: str, _port, *_args, **_kwargs):
        if host == "boards.greenhouse.io":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 0))]
        raise socket.gaierror(host)

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    assert_public_http_url("https://boards.greenhouse.io/example/jobs/1")


def test_ats_host_pointing_at_link_local_is_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve(host: str, _port, *_args, **_kwargs):
        if host == "boards.greenhouse.io":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("169.254.169.254", 0))]
        raise socket.gaierror(host)

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    with pytest.raises(UnsafeURL):
        assert_public_http_url("https://boards.greenhouse.io/example/jobs/1")


def test_unresolved_host_fails_closed(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve(host: str, _port, *_args, **_kwargs):
        raise socket.gaierror(host)

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    assert not is_public_http_url("https://jobs.example/apply")


def test_redirect_to_loopback_is_blocked(monkeypatch: pytest.MonkeyPatch) -> None:
    def resolve(host: str, _port, *_args, **_kwargs):
        if host == "jobs.example":
            return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("1.1.1.1", 0))]
        raise socket.gaierror(host)

    monkeypatch.setattr(socket, "getaddrinfo", resolve)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "jobs.example":
            return httpx.Response(302, headers={"location": "http://127.0.0.1/latest/meta-data"})
        return httpx.Response(200, text="secret")

    with pytest.raises(UnsafeURL):
        public_get(
            "http://jobs.example/apply",
            timeout=5,
            transport=httpx.MockTransport(handler),
        )


def test_nat64_loopback_is_blocked() -> None:
    assert not is_public_http_url("http://[64:ff9b::7f00:1]/")


def test_browser_route_aborts_a_private_redirect() -> None:
    seen: list[tuple[str, str]] = []

    class Route:
        def __init__(self, url: str) -> None:
            self.request = type("Request", (), {"url": url})()

        def continue_(self) -> None:
            seen.append(("continue", self.request.url))

        def abort(self) -> None:
            seen.append(("abort", self.request.url))

    class Page:
        def route(self, _pattern: str, handler) -> None:  # type: ignore[no-untyped-def]
            self.handler = handler

    page = Page()
    install_public_route(page)
    page.handler(Route("https://1.1.1.1/jobs/1"))
    page.handler(Route("http://169.254.169.254/latest/meta-data"))
    assert seen == [
        ("continue", "https://1.1.1.1/jobs/1"),
        ("abort", "http://169.254.169.254/latest/meta-data"),
    ]
