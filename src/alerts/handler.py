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
RETRY_SECONDS = 60  # before an alert that did not arrive is sent again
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
        self._lock = threading.Lock()  # alerts are admitted and fail in different threads
        if state:
            with suppress(OSError, ValueError):
                self._sent = json.loads(state.read_text())

    def admit(self, alert: str) -> int | None:
        """How many alerts were held back before this one, or None to hold this one too."""
        with self._lock:
            now = time.time()
            hour_ago = now - HOUR_SECONDS
            self._sent = [sent for sent in self._sent if sent[0] > hour_ago]
            if len(self._sent) >= HOURLY_LIMIT or self._sent_lately(alert, now):
                self._held += 1
                return None
            self._sent.append((now, alert))
            self._save()
            held = self._held
            self._held = 0
            return held

    def failed(self, alert: str) -> None:
        """Let an alert that did not arrive be sent again soon, when its error comes back."""
        with self._lock:
            # As if it was sent long enough ago to be repeated after RETRY_SECONDS.
            retry = time.time() + RETRY_SECONDS - REPEAT_SECONDS
            others = [sent for sent in self._sent if sent[1] != alert]
            self._sent = [*others, (retry, alert)]
            self._save()

    def _sent_lately(self, alert: str, now: float) -> bool:
        recent = (text for at, text in self._sent if now - at < REPEAT_SECONDS)
        return alert in recent

    def _save(self) -> None:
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
        self._queue: queue.Queue = queue.Queue()  # of (alert, message)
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
        message = "\n".join((self._source, alert)) + note
        self._queue.put((alert, message))

    def _send_queued(self) -> None:
        while True:
            alert, message = self._queue.get()
            try:
                self._send(message)
            except Exception as error:
                self._throttle.failed(alert)
                # Only the type and status: the error itself could name the URL with the token.
                status = getattr(error, "code", "")
                logger.warning("Could not send an alert: %s %s", type(error).__name__, status)
            finally:
                self._queue.task_done()
