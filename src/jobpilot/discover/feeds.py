"""Optional RSS and JSON feeds. Disabled sources are skipped by the pipeline."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from datetime import datetime
from email.utils import parsedate_to_datetime
from typing import Any

from jobpilot.config import FeedSource
from jobpilot.discover.common import as_text, remote_from_location
from jobpilot.models import JobPosting


def _local(tag: str) -> str:
    if "}" in tag:
        return tag.rsplit("}", 1)[1]
    return tag


def _child_text(node: ET.Element, name: str) -> str:
    for child in list(node):
        if _local(child.tag) == name and child.text:
            return child.text.strip()
    return ""


def _posted(value: str) -> str | None:
    if not value:
        return None
    try:
        return parsedate_to_datetime(value).isoformat()
    except (TypeError, ValueError, IndexError):
        pass
    try:
        return datetime.fromisoformat(value.replace("Z", "+00:00")).isoformat()
    except ValueError:
        return value


def parse_rss(xml_text: str, source: FeedSource) -> list[JobPosting]:
    root = ET.fromstring(xml_text)
    items: list[ET.Element] = []
    for node in root.iter():
        if _local(node.tag) in {"item", "entry"}:
            items.append(node)
    split = bool(source.options.get("title_company_split"))
    postings: list[JobPosting] = []
    for index, item in enumerate(items):
        title_raw = _child_text(item, "title")
        link = _child_text(item, "link")
        if not link:
            for child in list(item):
                if _local(child.tag) == "link":
                    link = (child.attrib.get("href") or child.text or "").strip()
                    if link:
                        break
        description = as_text(
            _child_text(item, "description")
            or _child_text(item, "summary")
            or _child_text(item, "content")
        )
        guid = _child_text(item, "guid") or _child_text(item, "id") or link or f"{index}"
        company = source.name
        title = title_raw
        if split and ":" in title_raw:
            company, title = (part.strip() for part in title_raw.split(":", 1))
        location = _child_text(item, "location") or "Remote"
        if not title:
            continue
        postings.append(
            JobPosting(
                source="rss",
                external_id=guid,
                company=company,
                board=source.name,
                title=title,
                location=location,
                remote=remote_from_location(location),
                url=link,
                description=description,
                department="",
                posted_at=_posted(
                    _child_text(item, "pubDate")
                    or _child_text(item, "updated")
                    or _child_text(item, "published")
                ),
                raw={"title": title_raw},
            )
        )
    return postings


def _dig(payload: Any, path: str | None) -> Any:
    if not path:
        return payload
    current = payload
    for part in path.split("."):
        if isinstance(current, dict):
            current = current.get(part)
        else:
            return None
    return current


def parse_json_feed(payload: Any, source: FeedSource) -> list[JobPosting]:
    options = source.options
    items_path = str(options.get("items_path") or "")
    rows = _dig(payload, items_path) if items_path else payload
    if isinstance(rows, dict):
        rows = rows.get("jobs") or rows.get("items") or rows.get("data")
    if not isinstance(rows, list):
        raise ValueError(f"JSON feed {source.name} did not resolve to a list")

    def field(item: dict[str, Any], key: str, default: str = "") -> str:
        name = str(options.get(key) or default)
        if not name:
            return ""
        value = item.get(name)
        if value is None:
            return ""
        return as_text(value) if key == "description_field" else str(value).strip()

    postings: list[JobPosting] = []
    for index, item in enumerate(rows):
        if not isinstance(item, dict):
            continue
        title = field(item, "title_field", "title")
        company = field(item, "company_field", "company") or source.name
        url = field(item, "url_field", "url")
        external_id = field(item, "id_field", "id") or url or f"{index}"
        location = field(item, "location_field", "location")
        description = field(item, "description_field", "description")
        if not title:
            continue
        postings.append(
            JobPosting(
                source="json",
                external_id=external_id,
                company=company,
                board=source.name,
                title=title,
                location=location,
                remote=remote_from_location(location) if location else True,
                url=url,
                description=description,
                department=field(item, "department_field", ""),
                posted_at=field(item, "date_field", "") or None,
                raw={"id": external_id},
            )
        )
    return postings
