import asyncio
import threading
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from aiogram.exceptions import (
    TelegramBadRequest,
    TelegramNetworkError,
    TelegramRetryAfter,
)
from sqlalchemy.exc import IntegrityError

from bot import topics, translation, utils
from src import background, database
from src.support import delivery, schemas, service
from tests import fake_telegram

GROUP_ID = fake_telegram.cfg.SUPPORT_GROUP_ID
TOPIC_ID = fake_telegram.TOPIC_ID
PHOTO_BYTES = b"\xff\xd8\xff photo bytes"
VIDEO_BYTES = b"\x00\x00\x00\x18ftypmp42 video bytes"
PHOTO = ("files", ("holiday.jpg", PHOTO_BYTES, "image/jpeg"))
VIDEO = ("files", ("clip.mp4", VIDEO_BYTES, "video/mp4"))


@pytest_asyncio.fixture
async def telegram(monkeypatch):
    async with fake_telegram.serve() as (fake, bot_factory):
        monkeypatch.setattr(service, "Bot", bot_factory)
        yield fake
        await asyncio.gather(*background._tasks)


async def _sent_to_support(telegram, method: str = "sendMessage") -> dict:
    return await telegram.sent(method, GROUP_ID, message_thread_id=str(TOPIC_ID))


async def _set_language(auth_ac, language_code: str) -> None:
    """Give the signed-in user a language and a topic."""
    async with database.async_session_maker() as session:
        user = await session.get(database.User, auth_ac.current_user.id)
        user.language_code = language_code
        await session.commit()
    await utils.create_customer_tg_topic(user.tg_id, TOPIC_ID, language_code)


@pytest.mark.asyncio
async def test_help_request_opens_a_topic_and_is_translated(auth_ac, telegram, monkeypatch) -> None:
    # The "translation" names the thread it ran on.
    monkeypatch.setattr(
        translation,
        "translate_text",
        lambda *args, **kwargs: (threading.current_thread().name, "response-1"),
    )
    monkeypatch.setattr(translation, "needs_translation", bool)
    await _set_language(auth_ac, "de")

    response = await auth_ac.client.post(
        "/api/support",
        data={"body": "  <Where> is it?  "},
    )

    assert response.status_code == 202
    message = await _sent_to_support(telegram)
    heading, body, translated = message["text"].split("\n\n")
    assert (heading, body) == ("🆘 Help request (web app)", "<Where> is it?")
    assert "parse_mode" not in message
    # The blocking translation must not hold up the API's event loop.
    assert translated != threading.main_thread().name


@pytest.mark.asyncio
async def test_first_message_opens_a_topic(auth_ac, telegram) -> None:
    await auth_ac.client.post("/api/support", data={"body": "Hi"})

    await telegram.sent("createForumTopic", GROUP_ID)
    header = await _sent_to_support(telegram)
    assert "New support request" in header["text"]
    # Telegram's username, not the admin page's login name.
    assert "Username: @customer" in header["text"]
    topic_id = await utils.get_topic_id_by_customer_chat_id(auth_ac.current_user.tg_id)
    assert topic_id == TOPIC_ID


@pytest.mark.asyncio
async def test_photos_and_videos_follow_the_text(auth_ac, telegram) -> None:
    await _set_language(auth_ac, "ru")

    response = await auth_ac.client.post(
        "/api/support", data={"body": "Look"}, files=[PHOTO, VIDEO]
    )

    assert response.status_code == 202
    await _sent_to_support(telegram)
    photo = await _sent_to_support(telegram, "sendPhoto")
    assert ("photo-1.jpg", PHOTO_BYTES) in photo.values()
    video = await _sent_to_support(telegram, "sendVideo")
    assert ("video-2.mp4", VIDEO_BYTES) in video.values()


@pytest.mark.asyncio
async def test_failed_translation_sends_the_original(auth_ac, telegram, monkeypatch) -> None:
    await _set_language(auth_ac, "de")
    failure = AsyncMock(side_effect=RuntimeError)
    monkeypatch.setattr(translation, "translate_topic_text", failure)

    await auth_ac.client.post("/api/support", data={"body": "Hallo"})

    message = await _sent_to_support(telegram)
    assert message["text"] == "🆘 Help request (web app)\n\nHallo"


@pytest.mark.asyncio
async def test_lost_attachment_is_reported_in_the_topic(auth_ac, telegram, monkeypatch) -> None:
    await _set_language(auth_ac, "ru")
    monkeypatch.setattr(delivery, "_send_attachment", AsyncMock(side_effect=RuntimeError))

    form = {"body": "Look"}

    await auth_ac.client.post("/api/support", data=form, files=[PHOTO])

    await _sent_to_support(telegram)
    note = await _sent_to_support(telegram)
    assert note["text"] == "[Could not deliver 1 of the 1 attached files]"


@pytest.mark.asyncio
async def test_photo_that_telegram_refuses_goes_as_a_file() -> None:
    refusal = TelegramBadRequest(method=None, message="PHOTO_INVALID_DIMENSIONS")
    bot = SimpleNamespace(send_photo=AsyncMock(side_effect=refusal), send_document=AsyncMock())
    photo = schemas.Attachment("tall.png", "image/png", b"x")

    await delivery._send_attachment(bot, TOPIC_ID, photo)

    bot.send_document.assert_awaited_once()


@pytest.mark.asyncio
async def test_large_photo_goes_as_a_file(monkeypatch) -> None:
    monkeypatch.setattr(delivery, "MAX_PHOTO_BYTES", 1)
    bot = SimpleNamespace(send_photo=AsyncMock(), send_document=AsyncMock())

    await delivery._send_attachment(bot, TOPIC_ID, schemas.Attachment("a.jpg", "image/jpeg", b"xx"))

    bot.send_photo.assert_not_awaited()
    bot.send_document.assert_awaited_once()


@pytest.mark.asyncio
async def test_request_over_the_flood_limit_is_repeated(monkeypatch) -> None:
    pause = AsyncMock()
    monkeypatch.setattr(delivery.asyncio, "sleep", pause)
    flood = TelegramRetryAfter(method=None, message="Too Many Requests", retry_after=7)
    make_request = AsyncMock(side_effect=[flood, "sent"])

    assert await delivery.retry_after_flood_limit(make_request, None, None) == "sent"

    pause.assert_awaited_once_with(7)


@pytest.mark.asyncio
async def test_topic_that_the_bot_opened_meanwhile_is_used(monkeypatch) -> None:
    taken = IntegrityError("insert", None, Exception())
    monkeypatch.setattr(topics, "create_customer_tg_topic", AsyncMock(side_effect=taken))
    monkeypatch.setattr(
        topics, "get_topic_id_by_customer_chat_id", AsyncMock(side_effect=[None, TOPIC_ID])
    )
    created = SimpleNamespace(message_thread_id=TOPIC_ID + 1)
    bot = SimpleNamespace(create_forum_topic=AsyncMock(return_value=created))

    topic_id = await topics.get_or_create_topic(
        bot, 1, display_name="User", username=None, language_code=None
    )

    assert topic_id == TOPIC_ID


@pytest.mark.asyncio
async def test_new_topic_takes_any_name(database) -> None:
    created = SimpleNamespace(message_thread_id=TOPIC_ID)
    bot = SimpleNamespace(
        create_forum_topic=AsyncMock(return_value=created), send_message=AsyncMock()
    )

    await topics.get_or_create_topic(
        bot, 1, display_name="<" * 300, username=None, language_code=None
    )

    assert len(bot.create_forum_topic.await_args.kwargs["name"]) <= 128
    assert "Name: &lt;&lt;" in bot.send_message.await_args.kwargs["text"]


@pytest.mark.asyncio
async def test_message_survives_a_failed_topic_header(database) -> None:
    created = SimpleNamespace(message_thread_id=TOPIC_ID)
    failure = TelegramNetworkError(method=None, message="timed out")
    bot = SimpleNamespace(
        create_forum_topic=AsyncMock(return_value=created),
        send_message=AsyncMock(side_effect=failure),
    )

    topic_id = await topics.get_or_create_topic(
        bot, 1, display_name="User", username=None, language_code=None
    )

    assert topic_id == TOPIC_ID


@pytest.mark.asyncio
@pytest.mark.usefixtures("database")
async def test_failed_username_lookup_still_opens_a_topic() -> None:
    unknown = TelegramBadRequest(method=None, message="chat not found")
    bot = SimpleNamespace(
        get_chat=AsyncMock(side_effect=unknown),
        create_forum_topic=AsyncMock(return_value=SimpleNamespace(message_thread_id=TOPIC_ID)),
        send_message=AsyncMock(),
    )
    user = database.User(tg_id=1, name="User")

    assert await service._topic_of(bot, user) == TOPIC_ID
    assert "Username: none" in bot.send_message.await_args.kwargs["text"]
