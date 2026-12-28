"""Turn on alerts: ERROR logs of `api` and `bot` go to the Telegram chat ALERT_CHAT_ID."""

import logging
import tempfile
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from pathlib import Path
from urllib.parse import urlencode, urlsplit
from urllib.request import urlopen

from src.alerts.handler import AlertHandler, Throttle
from src.config import Settings, get_settings

SEND_TIMEOUT = 10
MESSAGE_LIMIT = 4000  # Telegram refuses longer messages


def send_message(token: str, chat_id: int, text: str) -> None:
    """Send one Telegram message, blocking until Telegram answers. A refusal raises."""
    # Not httpx or aiogram: httpx logs request URLs, which here hold the token, and aiogram
    # needs the event loop, which may be what failed.
    form = urlencode({"chat_id": chat_id, "text": text[:MESSAGE_LIMIT]})
    url = f"https://api.telegram.org/bot{token}/sendMessage"
    with urlopen(url, data=form.encode(), timeout=SEND_TIMEOUT) as response:
        response.read()


def _telegram_handler(service: str, settings: Settings, remember: bool) -> AlertHandler:
    token = settings.BOT_TOKEN.get_secret_value()
    state = Path(tempfile.gettempdir()) / f"courier-alerts-{service}.json"
    host = urlsplit(settings.WEBAPP_URL).hostname
    return AlertHandler(
        f"{service} on {host}",
        partial(send_message, token, settings.ALERT_CHAT_ID),
        Throttle(state if remember else None),
    )


def start_alerts(service: str, *, remember: bool = True) -> bool:
    """Alert about the errors this process logs from now on. False if alerts are off.

    With `remember`, what was sent counts against the limits after a restart too.
    """
    settings = get_settings()
    if settings.ALERT_CHAT_ID is None:
        return False
    root = logging.getLogger()
    if not root.handlers:
        # Without handlers Python prints warnings and errors itself. Adding ours would stop that.
        logging.basicConfig()
    alerts = _telegram_handler(service, settings, remember)
    # uvicorn keeps its records from the root logger, unhandled errors of requests among them.
    for target in (root, logging.getLogger("uvicorn")):
        target.addHandler(alerts)
    return True


@asynccontextmanager
async def api_lifespan(_: object) -> AsyncIterator[None]:
    """Turn on the alerts of `api` when the server starts, after it has set up its logging."""
    start_alerts("api")
    yield
