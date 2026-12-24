"""Get the GOOGLE_REFRESH_TOKEN that lets the bot upload backups to Google Drive.

Run on your own computer, with GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env:

    uv run python scripts/google_drive_auth.py
"""

import secrets
from http.server import BaseHTTPRequestHandler, HTTPServer
from urllib.parse import parse_qs, urlencode, urlsplit

import httpx

from bot.drive import TOKEN_URL, check
from src.config import get_settings

PORT = 8765
# Must be listed as a redirect URI of the OAuth client.
REDIRECT_URI = f"http://localhost:{PORT}/callback"
# Access to the files this app creates, and nothing else on the Drive.
SCOPE = "https://www.googleapis.com/auth/drive.file"


class CallbackHandler(BaseHTTPRequestHandler):
    query: dict[str, list[str]] = {}

    def do_GET(self) -> None:
        url = urlsplit(self.path)
        if url.path == "/callback":
            CallbackHandler.query = parse_qs(url.query)
        self.send_response(200)
        self.send_header("Content-Type", "text/plain")
        self.end_headers()
        self.wfile.write(b"Done. Return to the terminal.")

    def log_message(self, format: str, *args: object) -> None:
        pass  # The default log would print the authorization code.


def main() -> None:
    cfg = get_settings()
    if not (cfg.GOOGLE_CLIENT_ID and cfg.GOOGLE_CLIENT_SECRET):
        raise SystemExit("Set GOOGLE_CLIENT_ID and GOOGLE_CLIENT_SECRET in .env first.")

    state = secrets.token_urlsafe(16)
    parameters = {
        "client_id": cfg.GOOGLE_CLIENT_ID,
        "redirect_uri": REDIRECT_URI,
        "response_type": "code",
        "scope": SCOPE,
        "state": state,
        # Both are needed for Google to return a refresh token.
        "access_type": "offline",
        "prompt": "consent",
    }
    with HTTPServer(("localhost", PORT), CallbackHandler) as server:
        print("Open this link and allow access:\n")
        print(f"https://accounts.google.com/o/oauth2/v2/auth?{urlencode(parameters)}\n")
        while CallbackHandler.query.get("state") != [state]:
            server.handle_request()

    if "code" not in CallbackHandler.query:
        raise SystemExit(f"Access was not granted: {CallbackHandler.query.get('error')}")

    response = check(
        httpx.post(
            TOKEN_URL,
            data={
                "client_id": cfg.GOOGLE_CLIENT_ID,
                "client_secret": cfg.GOOGLE_CLIENT_SECRET.get_secret_value(),
                "code": CallbackHandler.query["code"][0],
                "redirect_uri": REDIRECT_URI,
                "grant_type": "authorization_code",
            },
        )
    )
    print("Add this line to .env on the server. It is a secret.\n")
    print(f"GOOGLE_REFRESH_TOKEN={response.json()['refresh_token']}")


if __name__ == "__main__":
    main()
