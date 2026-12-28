"""The support chat against a stand-in for Telegram's Bot API, over real HTTP.

The other bot tests replace the Bot object. These send and receive through aiogram, aiohttp and
multidict as production does, so they check upgrades of these libraries.
"""

from collections.abc import AsyncIterator
from pathlib import Path
from unittest.mock import AsyncMock

import pytest
import pytest_asyncio
from aiohttp.test_utils import TestServer

from bot import main as bot_main
from bot import media
from tests import fake_telegram as fake
from tests.fake_telegram import CUSTOMER_ID, FakeTelegram

GROUP_ID = fake.cfg.SUPPORT_GROUP_ID
THREAD = str(fake.TOPIC_ID)
DOCUMENT = (("file_id", "doc"), ("file_unique_id", "doc"))
VOICE = (("file_id", "voice"), ("file_unique_id", "voice"), ("duration", 1))


async def _transcribe(topic_id: int, path: Path, **kwargs) -> tuple[str, str]:
    assert path.read_bytes() == fake.FILE_BYTES
    return "original", "translated audio"


@pytest_asyncio.fixture
async def telegram(monkeypatch) -> AsyncIterator[FakeTelegram]:
    """A running bot, with only the translation models replaced."""
    monkeypatch.setattr(bot_main, "translate_topic_text", AsyncMock(return_value="translated"))
    monkeypatch.setattr(media, "translate_topic_audio", _transcribe)
    stand_in = FakeTelegram()
    async with TestServer(stand_in.app()) as server:
        dispatcher, polling = fake.start_bot(monkeypatch, str(server.make_url("")))
        yield stand_in
        await dispatcher.stop_polling()
        await polling


@pytest_asyncio.fixture
async def chat(telegram: FakeTelegram) -> FakeTelegram:
    """A customer has started the bot and written to support."""
    telegram.receive(CUSTOMER_ID, text="/start")
    welcome = await telegram.sent("sendMessage", CUSTOMER_ID, parse_mode="HTML")
    assert "Test" in welcome["text"]

    telegram.receive(CUSTOMER_ID, text="Привет")
    await telegram.sent("createForumTopic", GROUP_ID)
    await telegram.sent("sendMessage", GROUP_ID, message_thread_id=THREAD)
    await telegram.sent(
        "sendMessage", GROUP_ID, message_thread_id=THREAD, text="Привет\n\ntranslated"
    )
    return telegram


@pytest.mark.asyncio
async def test_admin_text_reaches_the_customer(chat: FakeTelegram) -> None:
    chat.receive(GROUP_ID, text="Ответ")

    await chat.sent("sendMessage", CUSTOMER_ID, text="translated")


@pytest.mark.asyncio
async def test_files_go_both_ways(chat: FakeTelegram) -> None:
    chat.receive(CUSTOMER_ID, document=dict(DOCUMENT), caption="файл")
    await chat.sent("sendDocument", GROUP_ID, message_thread_id=THREAD, document="doc")

    chat.receive(GROUP_ID, document=dict(DOCUMENT), caption="ответ")
    await chat.sent("sendDocument", CUSTOMER_ID, document="doc", caption="ответ")


@pytest.mark.asyncio
async def test_voice_is_downloaded_and_goes_both_ways(chat: FakeTelegram) -> None:
    chat.receive(CUSTOMER_ID, voice=dict(VOICE))
    await chat.sent("sendVoice", GROUP_ID, message_thread_id=THREAD, voice="voice")
    await chat.sent("sendMessage", GROUP_ID, text="original\n\ntranslated audio")

    chat.receive(GROUP_ID, voice=dict(VOICE))
    await chat.sent("sendVoice", CUSTOMER_ID, voice="voice")
    await chat.sent("sendMessage", CUSTOMER_ID, text="translated audio")


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "refusal",
    [
        (403, "Forbidden: bot can't initiate conversation with a user"),
        (403, "Forbidden: bot was blocked by the user"),
        (400, "Bad Request: chat not found"),
    ],
)
@pytest.mark.parametrize(
    ("reply", "method"),
    [
        ({"text": "Ответ"}, "sendMessage"),
        ({"document": dict(DOCUMENT)}, "sendDocument"),
        ({"voice": dict(VOICE)}, "sendVoice"),
    ],
)
async def test_support_is_told_that_a_reply_cannot_arrive(
    chat: FakeTelegram, reply, method, refusal
) -> None:
    chat.refusals[CUSTOMER_ID] = refusal

    chat.receive(GROUP_ID, **reply)

    await chat.sent(method, CUSTOMER_ID)
    await chat.sent(
        "sendMessage", GROUP_ID, message_thread_id=THREAD, text=bot_main.UNDELIVERED_REPLY
    )


@pytest.mark.asyncio
async def test_another_refusal_is_not_reported_as_an_unreachable_user(
    chat: FakeTelegram, caplog
) -> None:
    chat.refusals[CUSTOMER_ID] = (400, "Bad Request: message is too long")

    chat.receive(GROUP_ID, text="Ответ")
    await chat.sent("sendMessage", CUSTOMER_ID)
    # The next reply arrives first if nothing was posted about the refused one.
    chat.refusals.clear()
    chat.receive(GROUP_ID, document=dict(DOCUMENT))

    await chat.sent("sendDocument", CUSTOMER_ID, document="doc")
    assert "message is too long" in caplog.text
