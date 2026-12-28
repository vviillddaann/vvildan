"""A stand-in for Telegram's Bot API, and the bot pointed at it."""

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from functools import partial
from itertools import count
from unittest.mock import AsyncMock

from aiogram import Bot, Dispatcher
from aiogram.client.session.aiohttp import AiohttpSession
from aiogram.client.telegram import TelegramAPIServer
from aiohttp import test_utils, web

from bot import main as bot_main
from src.config import get_settings

cfg = get_settings()
CUSTOMER_ID = 123
TOPIC_ID = 456
FILE_BYTES = b"voice" * 100_000
_WAIT_SECONDS = 5
_BOT_USER = (
    ("id", 1),
    ("is_bot", True),
    ("first_name", "Bot"),
    ("username", "test_bot"),
)
_CUSTOMER_CHAT = (
    ("id", CUSTOMER_ID),
    ("type", "private"),
    ("username", "customer"),
    ("accent_color_id", 0),
    ("max_reaction_count", 1),
    (
        "accepted_gift_types",
        {
            "unlimited_gifts": False,
            "limited_gifts": False,
            "unique_gifts": False,
            "premium_subscription": False,
            "gifts_from_channels": False,
        },
    ),
)
_VOICE_FILE = (
    ("file_id", "voice"),
    ("file_unique_id", "voice"),
    ("file_path", "voice.ogg"),
)
# Answered without being recorded as something the bot sent.
_LOOKUPS = (("getMe", _BOT_USER), ("getFile", _VOICE_FILE), ("getChat", _CUSTOMER_CHAT))


class FakeTelegram:
    """Hands queued updates to the bot and records what the bot calls."""

    def __init__(self) -> None:
        self._updates: asyncio.Queue[dict] = asyncio.Queue()
        self._calls: asyncio.Queue[tuple[str, dict]] = asyncio.Queue()
        self._ids = count(1)
        # Chats Telegram refuses to send to, each with its error code and description.
        self.refusals: dict[int, tuple[int, str]] = {}

    def app(self) -> web.Application:
        """Routes for API methods and for downloading a file."""
        app = web.Application()
        app.router.add_post("/bot{token}/{method}", self._call_method)
        app.router.add_get("/file/bot{token}/voice.ogg", self._send_file)
        return app

    def receive(self, chat_id: int, **fields) -> None:
        """Queue a message from the customer or, in the support group, from an admin."""
        update_id = next(self._ids)
        in_group = chat_id == cfg.SUPPORT_GROUP_ID
        sender_id = cfg.SUPPORT_GROUP_ADMIN_IDS[0] if in_group else CUSTOMER_ID
        sender = {"id": sender_id, "is_bot": False, "first_name": "Test", "language_code": "en"}
        message = {
            "message_id": update_id,
            "date": 1,
            "chat": {"id": chat_id, "type": "supergroup" if in_group else "private"},
            "from": sender,
            **fields,
        }
        if in_group:
            message["message_thread_id"] = TOPIC_ID
        self._updates.put_nowait({"update_id": update_id, "message": message})

    async def sent(self, method: str, chat_id: int, **expected: str) -> dict:
        """Take the bot's next call, check what it was and return its form fields."""
        called, form = await asyncio.wait_for(self._calls.get(), _WAIT_SECONDS)
        expected["chat_id"] = str(chat_id)
        fields = {key: form.get(key) for key in expected}
        assert (called, fields) == (method, expected)
        return form

    async def _call_method(self, request: web.Request) -> web.Response:
        method = request.match_info["method"]
        if method == "getUpdates":
            return _ok(await self._next_updates())
        lookup = dict(_LOOKUPS).get(method)
        if lookup:
            return _ok(dict(lookup))
        fields = await request.post()
        form = {key: _read_upload(fields[key]) for key in fields}
        self._calls.put_nowait((method, form))
        if method == "createForumTopic":
            return _ok({"message_thread_id": TOPIC_ID, "name": form["name"], "icon_color": 1})
        refusal = self.refusals.get(int(form["chat_id"]))
        if refusal:
            return _refused(*refusal)
        chat = {"id": int(form["chat_id"]), "type": "private"}
        return _ok({"message_id": next(self._ids), "date": 1, "chat": chat})

    async def _next_updates(self) -> list[dict]:
        try:
            return [await asyncio.wait_for(self._updates.get(), timeout=0.1)]
        except TimeoutError:
            return []

    async def _send_file(self, request: web.Request) -> web.Response:
        return web.Response(body=FILE_BYTES)


def start_bot(monkeypatch, api_url: str) -> tuple[Dispatcher, asyncio.Task]:
    """Run the bot's own main() against the stand-in at api_url."""
    session = AiohttpSession(api=TelegramAPIServer.from_base(api_url))
    dispatcher = Dispatcher()
    monkeypatch.setattr(bot_main, "Bot", partial(Bot, session=session))
    monkeypatch.setattr(bot_main, "Dispatcher", lambda: dispatcher)
    monkeypatch.setattr(bot_main, "run_daily_backups", AsyncMock())
    # A router can be attached once; this is undone after the test.
    monkeypatch.setattr(bot_main.form_router, "_parent_router", None)
    return dispatcher, asyncio.create_task(bot_main.main())


def _read_upload(field):
    """Uploaded files are closed with the request, so their bytes are read now."""
    if isinstance(field, web.FileField):
        return field.filename, field.file.read()
    return field


@asynccontextmanager
async def serve() -> AsyncIterator[tuple]:
    """Serve a stand-in, with a replacement for `Bot` that talks to it."""
    fake = FakeTelegram()
    async with test_utils.TestServer(fake.app()) as server:
        api = TelegramAPIServer.from_base(str(server.make_url("")))
        yield fake, partial(Bot, session=AiohttpSession(api=api))


def _refused(code: int, description: str) -> web.Response:
    return web.json_response(
        {"ok": False, "error_code": code, "description": description},
        status=code,
    )


def _ok(payload) -> web.Response:
    return web.json_response({"ok": True, "result": payload})
