"""Small text helpers shared by discovery, scoring, and fact checks."""

from __future__ import annotations

import hashlib
import html
import re
from html.parser import HTMLParser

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


def content_hash(company: str, title: str, location: str) -> str:
    raw = "|".join(
        part.casefold().strip()
        for part in (company, title, location)
    )
    return hashlib.sha256(raw.encode()).hexdigest()[:24]


def normalize_question(question: str) -> str:
    text = question.casefold()
    text = re.sub(r"[^a-z0-9\s]", " ", text)
    return re.sub(r"\s+", " ", text).strip()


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
