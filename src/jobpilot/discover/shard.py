"""Spread board fetches across the day. Each board belongs to one UTC hour."""

from __future__ import annotations

import hashlib
from collections.abc import Sequence
from typing import TypeVar

SHARDS_PER_DAY = 24

T = TypeVar("T")


def board_shard(board: str, shards: int = SHARDS_PER_DAY) -> int:
    digest = hashlib.sha256(board.strip().casefold().encode()).digest()
    count = shards if shards > 0 else SHARDS_PER_DAY
    return int.from_bytes(digest[:4], "big") % count


def boards_due(boards: Sequence[T], hour: int, *, key, shards: int = SHARDS_PER_DAY) -> list[T]:
    slot = hour % shards
    return [board for board in boards if board_shard(key(board), shards) == slot]
