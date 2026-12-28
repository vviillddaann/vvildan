"""A message is held in memory until Telegram has it, so only a few may be on their way.

The counts are kept by this process alone, and start again with it.
"""

from collections import Counter
from time import monotonic

from fastapi import HTTPException, status

MAX_PENDING_PER_USER = 2
# With 50 MB a message, this is the most memory that waiting files can take: 400 MB.
MAX_PENDING = 8
# How often one user may send, however fast their messages are delivered.
MAX_PER_WINDOW = 10
WINDOW_SECONDS = 600

_pending: Counter = Counter()
# When each user's latest messages were let in.
_recent: dict[int, list[float]] = {}


def _refuse() -> None:
    raise HTTPException(
        status.HTTP_429_TOO_MANY_REQUESTS,
        "Too many messages. Try again later",
    )


def _recent_of(user_id: int, now: float) -> list[float]:
    window_start = now - WINDOW_SECONDS
    return [sent for sent in _recent.get(user_id, ()) if sent > window_start]


def reserve(user_id: int) -> None:
    now = monotonic()
    recent = _recent_of(user_id, now)
    if len(recent) >= MAX_PER_WINDOW:
        _refuse()
    all_taken = _pending.total() >= MAX_PENDING
    if all_taken or _pending[user_id] >= MAX_PENDING_PER_USER:
        _refuse()
    _recent[user_id] = [*recent, now]
    _pending[user_id] += 1


def release(user_id: int) -> None:
    _pending[user_id] -= 1
    if not _pending[user_id]:
        _pending.pop(user_id)


def clear() -> None:
    _pending.clear()
    _recent.clear()
