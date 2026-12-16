"""Curated Greenhouse, Lever, and Ashby boards loaded into job_sources."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path

from jobpilot.discover.ashby import ashby_url
from jobpilot.discover.greenhouse import greenhouse_url
from jobpilot.discover.lever import lever_url

KINDS = ("greenhouse", "lever", "ashby")


@dataclass(frozen=True)
class Board:
    name: str
    kind: str
    board: str
    enabled: bool = True
    priority: bool = False


def default_path() -> Path:
    return Path(__file__).resolve().parent.parent / "data" / "boards.json"


def source_url(kind: str, board: str) -> str:
    if kind == "greenhouse":
        return greenhouse_url(board)
    if kind == "lever":
        return lever_url(board)
    if kind == "ashby":
        return ashby_url(board)
    raise ValueError(f"unknown ats {kind}")


def validation_url(kind: str, board: str) -> str:
    """Listing URL used to check the token. Greenhouse skips full descriptions."""
    url = source_url(kind, board)
    if kind == "greenhouse":
        return url.split("?", 1)[0]
    return url


def host_of(kind: str) -> str:
    return {
        "greenhouse": "boards-api.greenhouse.io",
        "lever": "api.lever.co",
        "ashby": "api.ashbyhq.com",
    }[kind]


def load_boards(path: Path | None = None) -> list[Board]:
    file = path or default_path()
    if not file.exists():
        return []
    raw = json.loads(file.read_text(encoding="utf-8"))
    if not isinstance(raw, list):
        raise ValueError("board registry must be a JSON list")
    boards: list[Board] = []
    for item in raw:
        if not isinstance(item, dict):
            continue
        kind = str(item.get("kind") or "").strip().casefold()
        token = str(item.get("board") or "").strip()
        if kind not in KINDS or not token:
            continue
        boards.append(
            Board(
                name=str(item.get("name") or token).strip() or token,
                kind=kind,
                board=token,
                enabled=bool(item.get("enabled", True)),
                priority=bool(item.get("priority", False)),
            )
        )
    return boards


def dump_boards(boards: list[Board], path: Path) -> None:
    rows = [
        {"name": board.name, "kind": board.kind, "board": board.board, "enabled": board.enabled}
        for board in boards
    ]
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(rows, indent=2) + "\n", encoding="utf-8")


def token_status(status: int) -> str:
    """keep, drop, or retry. Only a confirmed 404 or 410 is a dead token."""
    if status in {404, 410}:
        return "drop"
    if 200 <= status < 300:
        return "keep"
    return "retry"


def select_boards(boards: list[Board], *, limit: int) -> list[Board]:
    """Prefer the India and remote-friendly priority set, then cap the registry."""
    ordered = sorted(boards, key=lambda board: (0 if board.priority else 1, board.kind, board.board.casefold()))
    if limit > 0:
        ordered = ordered[:limit]
    return sorted(ordered, key=lambda board: (board.kind, board.board.casefold()))
