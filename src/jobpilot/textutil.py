"""Small text helpers shared by discovery, scoring, and fact checks."""

from __future__ import annotations

import hashlib
import html
import re
from html.parser import HTMLParser
from urllib.parse import parse_qsl, urlsplit, urlunsplit

TOKEN_RE = re.compile(r"[a-z0-9+#]+")
WHITESPACE_RE = re.compile(r"[ \t]+")
BLANK_RE = re.compile(r"\n{3,}")


class _HTMLText(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in {"script", "style"}:
            self._skip += 1
        if tag in {"p", "br", "li", "div", "tr", "h1", "h2", "h3", "h4", "section"}:
            self.parts.append("\n")

    def handle_endtag(self, tag: str) -> None:
        if tag in {"script", "style"} and self._skip:
            self._skip -= 1
        if tag in {"p", "li", "div", "h1", "h2", "h3", "h4"}:
            self.parts.append("\n")

    def handle_data(self, data: str) -> None:
        if not self._skip:
            self.parts.append(data)


def html_to_text(value: str | None) -> str:
    if not value:
        return ""
    parser = _HTMLText()
    parser.feed(value)
    parser.close()
    text = html.unescape("".join(parser.parts))
    text = WHITESPACE_RE.sub(" ", text)
    text = BLANK_RE.sub("\n\n", text)
    return text.strip()


def tokens(text: str) -> list[str]:
    return TOKEN_RE.findall(text.casefold())


def token_set(text: str) -> set[str]:
    return set(tokens(text))


def overlap(left: str, right: str) -> float:
    a = token_set(left)
    b = token_set(right)
    if not a or not b:
        return 0.0
    return len(a & b) / len(a)


_COMPANY_SUFFIX = re.compile(
    r"\b(incorporated|inc|llc|ltd|limited|pvt|private|corp|corporation|plc|gmbh|company)\b"
)
_LOCATION_NOISE = re.compile(
    r"\b(india|usa|us|uk|united states|united kingdom|singapore|uae|apac|remote|hybrid|onsite|on site)\b"
)
_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_content",
    "utm_term",
    "gh_src",
    "lever-source",
    "lever_source",
}


def _basic_identity(value: str) -> str:
    text = value.casefold().replace("&", " and ")
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_company(name: str) -> str:
    basic = _basic_identity(name)
    stripped = re.sub(r"\s+", " ", _COMPANY_SUFFIX.sub(" ", basic)).strip()
    return stripped or basic


def normalize_title(title: str) -> str:
    return _basic_identity(title)


def normalize_location(location: str) -> str:
    from jobpilot.score.places import canonicalize_places

    text = _basic_identity(canonicalize_places(location))
    text = re.sub(r"\s+", " ", _LOCATION_NOISE.sub(" ", text)).strip()
    return text


def content_hash(company: str, title: str, location: str) -> str:
    raw = "|".join(
        (
            normalize_company(company),
            normalize_title(title),
            normalize_location(location),
        )
    )
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def canonical_apply_url(url: str) -> str:
    """Same posting, ignoring tracking params, www, and an /application suffix."""
    text = url.strip()
    if not text or "://" not in text:
        return ""
    parsed = urlsplit(text)
    host = parsed.netloc.casefold()
    if host.startswith("www."):
        host = host[4:]
    if host.startswith("job-boards."):
        host = "boards." + host[len("job-boards.") :]
    path = parsed.path.rstrip("/")
    for suffix in ("/application", "/apply"):
        if path.endswith(suffix):
            path = path[: -len(suffix)]
    if not path:
        path = "/"
    query = [
        (key, value)
        for key, value in parse_qsl(parsed.query, keep_blank_values=False)
        if key.casefold() not in _TRACKING_PARAMS
    ]
    query.sort()
    scheme = "https" if parsed.scheme.casefold() in {"http", "https"} else parsed.scheme.casefold()
    encoded = "&".join(f"{key}={value}" for key, value in query)
    return urlunsplit((scheme, host, path, encoded, ""))


def normalize_question(question: str) -> str:
    """Lowercase key for a screening question.

    Punctuation, a trailing asterisk, and a trailing "required" marker do not
    make a second copy of the same question.
    """
    text = question.casefold()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    text = re.sub(r"\s+", " ", text).strip()
    return re.sub(r"(?:\s+required|\s+mandatory)$", "", text).strip()


def excerpt(text: str, limit: int = 6000) -> str:
    cleaned = text.strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: limit - 1].rstrip() + "…"


def safe_id(value: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", value)


def phrase_hit(phrase: str, text: str) -> bool:
    parts = [re.escape(part) for part in phrase.casefold().split()]
    if not parts:
        return False
    parts[-1] = parts[-1] + "s?"
    pattern = r"\b" + r"\s+".join(parts) + r"\b"
    return re.search(pattern, text.casefold()) is not None


def parse_json_object(text: str) -> dict[str, object]:
    import json

    cleaned = text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        start = cleaned.find("{")
        end = cleaned.rfind("}")
        if start < 0 or end <= start:
            raise
        data = json.loads(cleaned[start : end + 1])
    if not isinstance(data, dict):
        raise ValueError("expected a JSON object")
    return data
