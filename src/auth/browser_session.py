"""The nonce of a browser sign-in, kept in the session until Telegram has answered."""

import secrets
import time
from typing import Any

from src.auth.telegram_login import authenticate_telegram_id_token, reject_telegram_login
from src.config import get_settings

PENDING_LOGIN_KEY = "telegram_login"
NONCE_BYTES = 32


def _login_expired(pending: dict[str, Any]) -> bool:
    max_age = get_settings().TELEGRAM_AUTH_MAX_AGE_SECONDS
    return not 0 <= time.time() - pending["created_at"] <= max_age


def issue_login_nonce(session: dict[str, Any]) -> str:
    """The nonce for a new login page.

    All tabs of a browser share the session, so a new page must not replace the nonce that an open
    one was given.
    """
    pending = session.get(PENDING_LOGIN_KEY)
    if not pending or _login_expired(pending):
        pending = {"nonce": secrets.token_urlsafe(NONCE_BYTES)}
    session[PENDING_LOGIN_KEY] = {**pending, "created_at": time.time()}
    return pending["nonce"]


async def authenticate_browser_login(session: dict[str, Any], id_token: str) -> dict[str, Any]:
    # Kept when the attempt fails, as another tab may be waiting with the same nonce.
    pending = session.get(PENDING_LOGIN_KEY)
    if not pending:
        reject_telegram_login("missing_browser_session")
    if _login_expired(pending):
        reject_telegram_login("expired_browser_session")
    token_pair = await authenticate_telegram_id_token(id_token, pending["nonce"])
    session.pop(PENDING_LOGIN_KEY, None)
    return token_pair
