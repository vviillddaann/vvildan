import asyncio
import logging
from collections.abc import Coroutine
from typing import Any

_tasks: set[asyncio.Task] = set()


def run_in_background(coro: Coroutine[Any, Any, Any], timeout: float = 30) -> asyncio.Task:
    """Run a coroutine without making the caller wait for it.

    Used for Telegram calls: Telegram is blocked for some users (e.g. in Russia),
    so requests must never wait on it. Failures and timeouts are only logged.
    """

    async def runner() -> None:
        try:
            await asyncio.wait_for(coro, timeout)
        except Exception:
            logging.exception("Background task failed")

    task = asyncio.create_task(runner())
    _tasks.add(task)  # keep a reference so the task is not garbage collected
    task.add_done_callback(_tasks.discard)
    return task
