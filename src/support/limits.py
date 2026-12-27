"""A message is held in memory until Telegram has it, so only a few may be on their way."""

from collections import Counter

from fastapi import HTTPException, status

MAX_PENDING_PER_USER = 2
# With 50 MB a message, this is the most memory that waiting files can take: 400 MB.
MAX_PENDING = 8

_pending: Counter = Counter()


def reserve(user_id: int) -> None:
    if _pending[user_id] >= MAX_PENDING_PER_USER or _pending.total() >= MAX_PENDING:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Earlier messages are still being sent",
        )
    _pending[user_id] += 1


def release(user_id: int) -> None:
    _pending[user_id] -= 1
    if not _pending[user_id]:
        _pending.pop(user_id)
