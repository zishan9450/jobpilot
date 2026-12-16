#!/usr/bin/env python3
"""Check Greenhouse, Lever, and Ashby tokens and drop ones that 404.

Reads a JSON list of boards and writes back only the tokens that answer HTTP 200.
A 404 or 410 is removed. Timeouts and 429s are retried, then left out of the file
so a dead token is not stored as live. This script only GETs public listing URLs.
It does not submit applications.

Usage:
  python scripts/validate_boards.py candidates.json --out src/jobpilot/data/boards.json
  python scripts/validate_boards.py --in-place
"""

from __future__ import annotations

import argparse
import sys
from collections import defaultdict
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from jobpilot.discover.boards import (  # noqa: E402
    Board,
    default_path,
    dump_boards,
    host_of,
    load_boards,
    select_boards,
    token_status,
    validation_url,
)

USER_AGENT = "jobpilot-board-check/0.1 (public token check; no applications)"


def _check(board: Board, timeout: float) -> tuple[Board, str]:
    url = validation_url(board.kind, board.board)
    headers = {"User-Agent": USER_AGENT, "Accept": "application/json"}
    try:
        with httpx.Client(timeout=timeout, follow_redirects=True, headers=headers) as client:
            response = client.get(url)
    except httpx.HTTPError:
        return board, "retry"
    return board, token_status(response.status_code)


def validate(boards: list[Board], *, per_host: int, timeout: float) -> tuple[list[Board], list[Board]]:
    """Return (kept, dropped). Uncertain tokens are retried once, then dropped."""
    pending = list(boards)
    kept: list[Board] = []
    dropped: list[Board] = []
    for _attempt in range(2):
        if not pending:
            break
        again: list[Board] = []
        by_host: dict[str, list[Board]] = defaultdict(list)
        for board in pending:
            by_host[host_of(board.kind)].append(board)
        futures = []
        pools: list[ThreadPoolExecutor] = []
        for group in by_host.values():
            pool = ThreadPoolExecutor(max_workers=max(1, per_host))
            pools.append(pool)
            futures.extend(pool.submit(_check, board, timeout) for board in group)
        try:
            for future in as_completed(futures):
                board, status = future.result()
                if status == "keep":
                    kept.append(board)
                elif status == "drop":
                    dropped.append(board)
                else:
                    again.append(board)
        finally:
            for pool in pools:
                pool.shutdown(wait=True)
        pending = again
    dropped.extend(pending)
    return kept, dropped


def main() -> int:
    parser = argparse.ArgumentParser(description="Drop board tokens that return HTTP 404 or 410.")
    parser.add_argument("candidates", nargs="?", type=Path, help="JSON list to check")
    parser.add_argument("--out", type=Path, default=None)
    parser.add_argument("--in-place", action="store_true", help="Rewrite the installed registry")
    parser.add_argument("--per-host", type=int, default=4)
    parser.add_argument("--timeout", type=float, default=12.0)
    parser.add_argument("--limit", type=int, default=1000)
    args = parser.parse_args()
    source = args.candidates
    if args.in_place or source is None:
        source = default_path()
    out = args.out or (source if args.in_place or args.candidates is None else default_path())
    boards = load_boards(source)
    kept, dropped = validate(boards, per_host=args.per_host, timeout=args.timeout)
    chosen = select_boards(kept, limit=args.limit)
    dump_boards(chosen, out)
    print(f"checked={len(boards)} kept={len(chosen)} dropped={len(dropped)} written={out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
