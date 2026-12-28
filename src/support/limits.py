"""A message is held in memory until Telegram has it, so only a few may be on their way.

A user's place is taken before the upload is received. Room in memory is taken only once it
has arrived, so that slow uploads cannot keep everyone else out. The counts are kept by this
process alone, and start again with it.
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

# Messages of each user that are arriving or being delivered.
_pending: Counter = Counter()
# Messages of all users that have arrived and are not delivered yet.
_held: Counter = Counter()
# When each user's latest messages were let in.
_recent: dict[int, list[float]] = {}


def _refuse_if(too_many: bool) -> None:
    if too_many:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS,
            "Too many messages. Try again later",
        )


def _recent_of(user_id: int, now: float) -> list[float]:
    window_start = now - WINDOW_SECONDS
    return [sent for sent in _recent.get(user_id, ()) if sent > window_start]


def reserve(user_id: int) -> None:
    """Take one of the user's places, before the upload is received."""
    now = monotonic()
    recent = _recent_of(user_id, now)
    _refuse_if(len(recent) >= MAX_PER_WINDOW)
    _refuse_if(_pending[user_id] >= MAX_PENDING_PER_USER)
    # Refused now rather than after the upload, if there is no room already.
    _refuse_if(_held.total() >= MAX_PENDING)
    _recent[user_id] = [*recent, now]
    _pending[user_id] += 1


def release(user_id: int) -> None:
    _pending[user_id] -= 1
    if not _pending[user_id]:
        _pending.pop(user_id)


def reserve_room(user_id: int) -> None:
    """Take room in memory for a message that has arrived."""
    _refuse_if(_held.total() >= MAX_PENDING)
    _held[user_id] += 1


def release_room(user_id: int) -> None:
    _held[user_id] -= 1
    if not _held[user_id]:
        _held.pop(user_id)


def clear() -> None:
    _pending.clear()
    _held.clear()
    _recent.clear()
