"""Fetch application pages without following them into the private network.

Greenhouse, Lever, and Ashby hosts are ordinary public names. They are not
exempt: a private, loopback, or link-local address is refused, including when
a public page redirects there. Other public career pages stay reachable.
"""

from __future__ import annotations

import ipaddress
import socket
from typing import Any
from urllib.parse import urlparse

import httpx

_BLOCKED_HOSTS = frozenset(
    {
        "localhost",
        "localhost.localdomain",
        "metadata.google.internal",
        "metadata.goog",
    }
)

_V4_BLOCK = tuple(
    ipaddress.ip_network(cidr)
    for cidr in (
        "0.0.0.0/8",
        "10.0.0.0/8",
        "100.64.0.0/10",
        "127.0.0.0/8",
        "169.254.0.0/16",
        "172.16.0.0/12",
        "192.0.0.0/24",
        "192.0.2.0/24",
        "192.168.0.0/16",
        "198.18.0.0/15",
        "198.51.100.0/24",
        "203.0.113.0/24",
        "224.0.0.0/4",
        "240.0.0.0/4",
    )
)
_V6_BLOCK = tuple(
    ipaddress.ip_network(cidr)
    for cidr in (
        "::/128",
        "::1/128",
        "fc00::/7",
        "fe80::/10",
        "fec0::/10",
        "ff00::/8",
        "100::/64",
        "2001:db8::/32",
    )
)
_NAT64 = (
    ipaddress.ip_network("64:ff9b::/96"),
    ipaddress.ip_network("64:ff9b:1::/48"),
)
_SIXTO4 = ipaddress.ip_network("2002::/16")


class UnsafeURL(ValueError):
    """The URL is not an http(s) address on the public internet."""


def is_public_http_url(url: str) -> bool:
    try:
        assert_public_http_url(url)
    except UnsafeURL:
        return False
    return True


def assert_public_http_url(url: str) -> None:
    if not url or any(char.isspace() or ord(char) < 32 for char in url) or "\\" in url:
        raise UnsafeURL("blocked application URL")
    try:
        parsed = urlparse(url)
        port = parsed.port
    except ValueError as exc:
        raise UnsafeURL("blocked application URL") from exc
    if parsed.scheme not in {"http", "https"} or port is None and parsed.netloc == "":
        raise UnsafeURL("blocked application URL")
    if parsed.username or parsed.password:
        raise UnsafeURL("blocked application URL")
    host = parsed.hostname
    if not host or _host_blocked(host):
        raise UnsafeURL("blocked application URL")
    try:
        addresses = _addresses(host)
    except OSError as exc:
        raise UnsafeURL("blocked application URL") from exc
    if not addresses or any(_blocked(ip) for ip in addresses):
        raise UnsafeURL("blocked application URL")


class GuardedTransport(httpx.BaseTransport):
    """Check every request, including the ones produced by a redirect."""

    def __init__(self, inner: httpx.BaseTransport) -> None:
        self._inner = inner

    def handle_request(self, request: httpx.Request) -> httpx.Response:
        assert_public_http_url(str(request.url))
        return self._inner.handle_request(request)

    def close(self) -> None:
        self._inner.close()


def install_public_route(page: Any) -> None:
    """Abort Playwright requests that leave the public internet, including redirects."""

    def handle(route: Any) -> None:
        url = getattr(route.request, "url", "")
        if isinstance(url, str) and is_public_http_url(url):
            route.continue_()
            return
        route.abort()

    page.route("**/*", handle)


def public_get(
    url: str,
    *,
    timeout: float,
    headers: dict[str, str] | None = None,
    transport: httpx.BaseTransport | None = None,
) -> httpx.Response:
    assert_public_http_url(url)
    inner = transport or httpx.HTTPTransport()
    with httpx.Client(
        transport=GuardedTransport(inner),
        follow_redirects=True,
        timeout=timeout,
        headers=headers,
    ) as client:
        return client.get(url)


def _host_blocked(host: str) -> bool:
    name = host.rstrip(".").lower()
    if name in _BLOCKED_HOSTS:
        return True
    return name.endswith(".localhost") or name.endswith(".local") or name.endswith(".internal")


def _addresses(host: str) -> list[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    literal = _literal(host)
    if literal is not None:
        return [literal]
    found: list[ipaddress.IPv4Address | ipaddress.IPv6Address] = []
    for info in socket.getaddrinfo(host, None, type=socket.SOCK_STREAM):
        found.append(ipaddress.ip_address(info[4][0]))
    return found


def _literal(host: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        return ipaddress.ip_address(host)
    except ValueError:
        return None


def _embedded_v4(ip: ipaddress.IPv6Address) -> ipaddress.IPv4Address | None:
    if ip.ipv4_mapped is not None:
        return ip.ipv4_mapped
    raw = int(ip)
    if ip in _SIXTO4:
        return ipaddress.IPv4Address((raw >> 80) & 0xFFFFFFFF)
    if any(ip in network for network in _NAT64):
        return ipaddress.IPv4Address(raw & 0xFFFFFFFF)
    return None


def _blocked(ip: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if isinstance(ip, ipaddress.IPv6Address):
        embedded = _embedded_v4(ip)
        if embedded is not None:
            return _blocked(embedded)
        if any(ip in network for network in _V6_BLOCK):
            return True
    else:
        if ip in ipaddress.ip_network("255.255.255.255/32"):
            return True
        if any(ip in network for network in _V4_BLOCK):
            return True
    return bool(
        ip.is_multicast
        or ip.is_private
        or ip.is_loopback
        or ip.is_link_local
        or ip.is_reserved
        or ip.is_unspecified
        or not ip.is_global
    )
