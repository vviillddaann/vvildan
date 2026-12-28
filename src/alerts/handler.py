"""A logging handler that limits the alerts and sends them without making anyone wait."""

import json
import logging
import queue
import threading
import time
from collections.abc import Callable
from contextlib import suppress
from pathlib import Path

from src.alerts.describe import describe

REPEAT_SECONDS = 1800  # between alerts about the same error
HOUR_SECONDS = 3600
HOURLY_LIMIT = 10  # alerts about all errors together
FLUSH_SECONDS = 10

logger = logging.getLogger(__name__)


class Throttle:
    """At most one alert per error in REPEAT_SECONDS, and HOURLY_LIMIT alerts an hour in all.

    What was sent is kept in a file, so a service that restarts in a loop does not repeat it.
    """

    def __init__(self, state: Path | None = None) -> None:
        self._state = state
        self._sent: list[tuple[float, str]] = []  # when, and the alert
        self._held = 0
        if state:
            with suppress(OSError, ValueError):
                self._sent = json.loads(state.read_text())

    def admit(self, alert: str) -> int | None:
        """How many alerts were held back before this one, or None to hold this one too."""
        now = time.time()
        hour_ago = now - HOUR_SECONDS
        self._sent = [sent for sent in self._sent if sent[0] > hour_ago]
        if len(self._sent) >= HOURLY_LIMIT or self._sent_lately(alert, now):
            self._held += 1
            return None
        self._remember(alert, now)
        held = self._held
        self._held = 0
        return held

    def _sent_lately(self, alert: str, now: float) -> bool:
        recent = (text for at, text in self._sent if now - at < REPEAT_SECONDS)
        return alert in recent

    def _remember(self, alert: str, now: float) -> None:
        self._sent.append((now, alert))
        if self._state:
            with suppress(OSError):
                self._state.write_text(json.dumps(self._sent))


class AlertHandler(logging.Handler):
    """Queue an alert for each error. A thread sends them, so no caller waits for Telegram."""

    def __init__(self, source: str, send: Callable[[str], None], throttle: Throttle) -> None:
        super().__init__(logging.ERROR)
        self._source = source
        self._send = send
        self._throttle = throttle
        self._queue: queue.Queue[str] = queue.Queue()
        threading.Thread(target=self._send_queued, daemon=True).start()

    def emit(self, record: logging.LogRecord) -> None:
        try:
            self._enqueue(describe(record))
        except Exception:
            self.handleError(record)

    def flush(self) -> None:
        """Wait for the queued alerts. Python calls this at exit, so that a crash is reported."""
        with self._queue.all_tasks_done:
            self._queue.all_tasks_done.wait_for(
                lambda: not self._queue.unfinished_tasks,
                FLUSH_SECONDS,
            )

    def _enqueue(self, alert: str) -> None:
        held = self._throttle.admit(alert)
        if held is None:
            return
        note = f"\n\nHeld back since the last alert: {held}" if held else ""
        self._queue.put(f"{self._source}\n{alert}{note}")

    def _send_queued(self) -> None:
        while True:
            alert = self._queue.get()
            try:
                self._send(alert)
            except Exception as error:
                # Only the type and status: the error itself could name the URL with the token.
                status = getattr(error, "code", "")
                logger.warning("Could not send an alert: %s %s", type(error).__name__, status)
            finally:
                self._queue.task_done()
