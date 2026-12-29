"""The nonce of a browser sign-in, kept in the session until Telegram has answered."""

import secrets
import time
from typing import Any

from src.auth.telegram_login import authenticate_telegram_id_token, reject_telegram_login

PENDING_LOGIN_KEY = "telegram_login"
NONCE_BYTES = 32


def issue_login_nonce(session: dict[str, Any]) -> str:
    """The nonce for a new login page.

    All tabs of a browser share the session, so a new page must not replace the nonce that an open
    one was given. The nonce has no age limit of its own, since a page may be left open for long
    before the sign-in: the ID token's age is limited instead.
    """
    pending = session.get(PENDING_LOGIN_KEY)
    nonce = pending["nonce"] if pending else secrets.token_urlsafe(NONCE_BYTES)
    # `created_at` is for the previous version, which fails without it after a rollback.
    # Its new value on each load also renews the session cookie.
    session[PENDING_LOGIN_KEY] = {"nonce": nonce, "created_at": time.time()}
    return nonce


async def authenticate_browser_login(session: dict[str, Any], id_token: str) -> dict[str, Any]:
    # Kept when the attempt fails, as another tab may be waiting with the same nonce.
    pending = session.get(PENDING_LOGIN_KEY)
    if not pending:
        reject_telegram_login("missing_browser_session")
    token_pair = await authenticate_telegram_id_token(id_token, pending["nonce"])
    session.pop(PENDING_LOGIN_KEY, None)
    return token_pair
