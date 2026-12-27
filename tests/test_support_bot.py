import json
from types import SimpleNamespace
from unittest.mock import AsyncMock

import httpx
import pytest
from openai import BadRequestError, OpenAI
from pydantic import SecretStr
from sqlalchemy import select

import bot.main as bot_main
import bot.translation as translation
from bot.utils import create_customer_tg_topic, update_customer_topic_language
from src.database import CustomerTgTopic, User, async_session_maker


@pytest.mark.asyncio
async def test_create_customer_tg_topic_saves_language_code(database) -> None:
    await create_customer_tg_topic(123, 456, "id")

    async with async_session_maker() as session:
        topic = await session.scalar(select(CustomerTgTopic))

    assert topic is not None
    assert topic.customer_chat_id == 123
    assert topic.topic_id == 456
    assert topic.language_code == "id"

    assert await update_customer_topic_language(456, "pt-br") is True
    async with async_session_maker() as session:
        updated_topic = await session.scalar(select(CustomerTgTopic))
    assert updated_topic is not None
    assert updated_topic.language_code == "pt-br"

    assert await update_customer_topic_language(999, "en") is False


@pytest.mark.asyncio
async def test_start_saves_telegram_user_language(factory) -> None:
    user = await factory.User(tg_id=123, language_code=None)
    message = SimpleNamespace(
        chat=SimpleNamespace(id=123, full_name="Test User"),
        from_user=SimpleNamespace(
            full_name="Test User",
            language_code="id",
        ),
        answer=AsyncMock(),
    )

    await bot_main.command_start_handler(message)

    async with async_session_maker() as session:
        stored_user = await session.get(User, user.id)
    assert stored_user.language_code == "id"


@pytest.mark.asyncio
async def test_new_customer_topic_uses_telegram_user_language(monkeypatch) -> None:
    monkeypatch.setattr(
        bot_main,
        "get_topic_id_by_customer_chat_id",
        AsyncMock(return_value=None),
    )
    create_topic_record = AsyncMock(return_value=456)
    monkeypatch.setattr(bot_main, "create_customer_tg_topic", create_topic_record)

    message = SimpleNamespace(
        chat=SimpleNamespace(id=123),
        from_user=SimpleNamespace(
            full_name="Test User",
            username="test_user",
            language_code="id",
        ),
    )
    bot = SimpleNamespace(
        create_forum_topic=AsyncMock(return_value=SimpleNamespace(message_thread_id=456)),
        send_message=AsyncMock(),
    )

    topic_id = await bot_main.get_or_create_customer_topic(message, bot)

    assert topic_id == 456
    create_topic_record.assert_awaited_once_with(123, 456, "id")


@pytest.mark.asyncio
async def test_admin_can_update_customer_topic_language(monkeypatch) -> None:
    update_language = AsyncMock(return_value=True)
    monkeypatch.setattr(bot_main, "update_customer_topic_language", update_language)

    message = SimpleNamespace(
        from_user=SimpleNamespace(id=bot_main.cfg.SUPPORT_GROUP_ADMIN_IDS[0]),
        message_thread_id=456,
        answer=AsyncMock(),
    )

    await bot_main.command_language(message, SimpleNamespace(args=" PT_br "))

    update_language.assert_awaited_once_with(456, "pt-br")
    message.answer.assert_awaited_once_with("Topic language updated to <code>pt-br</code>.")


@pytest.mark.asyncio
async def test_about_lists_available_admin_commands() -> None:
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=bot_main.cfg.SUPPORT_GROUP_ADMIN_IDS[0]),
        answer=AsyncMock(),
    )

    await bot_main.command_about(message)

    message.answer.assert_awaited_once()
    command_list = message.answer.await_args.args[0]
    assert "/about" in command_list
    assert "/id" in command_list
    assert "/language &lt;code&gt;" in command_list


@pytest.mark.asyncio
async def test_customer_message_is_translated_to_russian(monkeypatch) -> None:
    monkeypatch.setattr(
        bot_main,
        "get_or_create_customer_topic",
        AsyncMock(return_value=456),
    )
    monkeypatch.setattr(
        bot_main,
        "get_customer_topic_by_customer_chat_id",
        AsyncMock(return_value=SimpleNamespace(language_code="id")),
    )
    translate = AsyncMock(return_value="Привет")
    monkeypatch.setattr(bot_main, "translate_topic_text", translate)

    message = SimpleNamespace(
        chat=SimpleNamespace(id=123),
        from_user=SimpleNamespace(id=123),
        text="Halo",
        caption=None,
        send_copy=AsyncMock(),
    )
    bot = SimpleNamespace(send_message=AsyncMock())

    await bot_main.customer_message(message, bot)

    translate.assert_awaited_once_with(
        456,
        "Halo",
        source_language="id",
        target_language="ru",
        direction="customer to support",
    )
    bot.send_message.assert_awaited_once_with(
        chat_id=bot_main.cfg.SUPPORT_GROUP_ID,
        message_thread_id=456,
        text="Halo\n\nПривет",
        parse_mode=None,
    )
    message.send_copy.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_reply_is_translated_to_customer_language(monkeypatch) -> None:
    monkeypatch.setattr(
        bot_main,
        "get_customer_topic_by_topic_id",
        AsyncMock(return_value=SimpleNamespace(customer_chat_id=123, language_code="id")),
    )
    translate = AsyncMock(return_value="Selamat datang")
    monkeypatch.setattr(bot_main, "translate_topic_text", translate)

    message = SimpleNamespace(
        from_user=SimpleNamespace(id=bot_main.cfg.SUPPORT_GROUP_ADMIN_IDS[0]),
        message_thread_id=456,
        forum_topic_created=None,
        forum_topic_closed=None,
        text="Добро пожаловать",
        caption=None,
        send_copy=AsyncMock(),
    )
    bot = SimpleNamespace(send_message=AsyncMock())

    await bot_main.admin_reply(message, bot)

    translate.assert_awaited_once_with(
        456,
        "Добро пожаловать",
        source_language="ru",
        target_language="id",
        direction="support to customer",
    )
    bot.send_message.assert_awaited_once_with(
        chat_id=123,
        text="Selamat datang",
        parse_mode=None,
    )
    message.send_copy.assert_not_awaited()


def _openai_stand_in(monkeypatch, *replies: tuple[str, str] | str) -> list[dict]:
    """Answer translation requests in order: with an ID and text, or an error about a field."""
    requests = []
    pending = iter(replies)

    def answer(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        reply = next(pending)
        if isinstance(reply, str):
            return httpx.Response(400, json={"error": {"message": "rejected", "param": reply}})
        response_id, text = reply
        output = {"type": "output_text", "text": text, "annotations": []}
        message = {"type": "message", "role": "assistant", "content": [output]}
        return httpx.Response(200, json={"id": response_id, "output": [message]})

    client = OpenAI(
        api_key="test-key",
        http_client=httpx.Client(transport=httpx.MockTransport(answer)),
    )
    monkeypatch.setattr(translation, "get_openai_client", lambda: client)
    return requests


async def _translate_reply(text: str, target_language: str = "id") -> str:
    return await translation.translate_topic_text(
        456,
        text,
        source_language="ru",
        target_language=target_language,
        direction="support to customer",
    )


async def _last_response_id() -> str | None:
    async with async_session_maker() as session:
        return await session.scalar(select(CustomerTgTopic.last_openai_response_id))


@pytest.mark.asyncio
async def test_translation_continues_from_the_last_response(database, monkeypatch) -> None:
    await create_customer_tg_topic(123, 456, "id")
    requests = _openai_stand_in(
        monkeypatch,
        ("resp_1", "Pertama"),
        ("resp_2", "Kedua"),
        ("resp_3", "Third"),
    )

    assert await _translate_reply("Первое") == "Pertama"
    assert await _translate_reply("Второе") == "Kedua"
    assert await _last_response_id() == "resp_2"
    await update_customer_topic_language(456, "en")
    assert await _translate_reply("Третье", "en") == "Third"

    assert [request.get("previous_response_id") for request in requests] == [None, "resp_1", None]
    assert requests[1]["instructions"] == translation.TRANSLATION_INSTRUCTIONS
    assert requests[1]["input"].endswith("Второе")
    assert requests[1]["truncation"] == "auto"
    assert requests[1]["model"] == translation.get_settings().OPENAI_TRANSLATION_MODEL
    assert await _last_response_id() == "resp_3"


@pytest.mark.asyncio
async def test_translation_starts_over_when_last_response_is_gone(database, monkeypatch) -> None:
    await create_customer_tg_topic(123, 456, "id")
    requests = _openai_stand_in(
        monkeypatch,
        ("resp_old", "Pertama"),
        "previous_response_id",
        ("resp_new", "Kedua"),
    )

    await _translate_reply("Первое")
    assert await _translate_reply("Второе") == "Kedua"

    assert [request.get("previous_response_id") for request in requests] == [None, "resp_old", None]
    assert await _last_response_id() == "resp_new"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("reply", "error"),
    [("model", BadRequestError), (("resp_empty", " "), RuntimeError)],
)
async def test_failed_translation_keeps_the_chain(database, monkeypatch, reply, error) -> None:
    await create_customer_tg_topic(123, 456, "id")
    requests = _openai_stand_in(monkeypatch, ("resp_1", "Pertama"), reply)
    await _translate_reply("Первое")

    with pytest.raises(error):
        await _translate_reply("Второе")

    assert len(requests) == 2
    assert await _last_response_id() == "resp_1"


def test_openai_client_ignores_a_leftover_address(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "http://proxy.test/v1")
    settings = SimpleNamespace(OPENAI_API_KEY=SecretStr("openai-key"))
    monkeypatch.setattr(translation, "get_settings", lambda: settings)
    translation.get_openai_client.cache_clear()

    try:
        client = translation.get_openai_client()
    finally:
        translation.get_openai_client.cache_clear()

    assert str(client.base_url) == "https://api.openai.com/v1/"
    assert client.api_key == "openai-key"


def test_openai_client_needs_a_key(monkeypatch) -> None:
    settings = SimpleNamespace(OPENAI_API_KEY=None)
    monkeypatch.setattr(translation, "get_settings", lambda: settings)
    translation.get_openai_client.cache_clear()

    with pytest.raises(RuntimeError, match="OPENAI_API_KEY"):
        translation.get_openai_client()


@pytest.mark.asyncio
async def test_customer_text_is_resent_when_translation_fails(monkeypatch) -> None:
    monkeypatch.setattr(bot_main, "get_or_create_customer_topic", AsyncMock(return_value=456))
    monkeypatch.setattr(
        bot_main,
        "get_customer_topic_by_customer_chat_id",
        AsyncMock(return_value=SimpleNamespace(language_code="id")),
    )
    monkeypatch.setattr(
        bot_main, "translate_topic_text", AsyncMock(side_effect=RuntimeError("no model"))
    )
    message = SimpleNamespace(
        chat=SimpleNamespace(id=123),
        from_user=SimpleNamespace(id=123),
        text="Halo",
        caption=None,
        send_copy=AsyncMock(),
    )
    bot = SimpleNamespace(send_message=AsyncMock())

    await bot_main.customer_message(message, bot)

    message.send_copy.assert_awaited_once_with(
        chat_id=bot_main.cfg.SUPPORT_GROUP_ID,
        message_thread_id=456,
    )
    bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_text_is_resent_when_translation_fails(monkeypatch) -> None:
    monkeypatch.setattr(
        bot_main,
        "get_customer_topic_by_topic_id",
        AsyncMock(return_value=SimpleNamespace(customer_chat_id=123, language_code="id")),
    )
    monkeypatch.setattr(
        bot_main, "translate_topic_text", AsyncMock(side_effect=RuntimeError("no model"))
    )
    message = SimpleNamespace(
        from_user=SimpleNamespace(id=bot_main.cfg.SUPPORT_GROUP_ADMIN_IDS[0]),
        message_thread_id=456,
        forum_topic_created=None,
        forum_topic_closed=None,
        text="Добро пожаловать",
        caption=None,
        send_copy=AsyncMock(),
    )
    bot = SimpleNamespace(send_message=AsyncMock())

    await bot_main.admin_reply(message, bot)

    message.send_copy.assert_awaited_once_with(chat_id=123)
    bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_customer_audio_is_transcribed_and_translated(monkeypatch) -> None:
    monkeypatch.setattr(
        bot_main,
        "get_or_create_customer_topic",
        AsyncMock(return_value=456),
    )
    monkeypatch.setattr(
        bot_main,
        "get_customer_topic_by_customer_chat_id",
        AsyncMock(return_value=SimpleNamespace(language_code="id")),
    )
    process_media = AsyncMock(return_value=("Halo dari audio", "Привет из аудио"))
    monkeypatch.setattr(bot_main, "transcribe_and_translate_media", process_media)

    message = SimpleNamespace(
        chat=SimpleNamespace(id=123),
        from_user=SimpleNamespace(id=123),
        voice=SimpleNamespace(duration=42),
        text=None,
        caption=None,
        send_copy=AsyncMock(),
    )
    bot = SimpleNamespace(send_message=AsyncMock())

    await bot_main.customer_message(message, bot)

    process_media.assert_awaited_once_with(
        message,
        bot,
        456,
        source_language="id",
        target_language="ru",
        direction="customer to support",
    )
    message.send_copy.assert_awaited_once_with(
        chat_id=bot_main.cfg.SUPPORT_GROUP_ID,
        message_thread_id=456,
    )
    bot.send_message.assert_awaited_once_with(
        chat_id=bot_main.cfg.SUPPORT_GROUP_ID,
        message_thread_id=456,
        text="Halo dari audio\n\nПривет из аудио",
        parse_mode=None,
    )


@pytest.mark.asyncio
async def test_audio_over_ten_minutes_is_resent_without_translation(monkeypatch) -> None:
    monkeypatch.setattr(
        bot_main,
        "get_or_create_customer_topic",
        AsyncMock(return_value=456),
    )
    monkeypatch.setattr(
        bot_main,
        "get_customer_topic_by_customer_chat_id",
        AsyncMock(return_value=SimpleNamespace(language_code="id")),
    )
    process_media = AsyncMock()
    monkeypatch.setattr(bot_main, "transcribe_and_translate_media", process_media)

    message = SimpleNamespace(
        chat=SimpleNamespace(id=123),
        from_user=SimpleNamespace(id=123),
        audio=SimpleNamespace(duration=601),
        text=None,
        caption=None,
        send_copy=AsyncMock(),
    )
    bot = SimpleNamespace(send_message=AsyncMock())

    await bot_main.customer_message(message, bot)

    process_media.assert_not_awaited()
    message.send_copy.assert_awaited_once_with(
        chat_id=bot_main.cfg.SUPPORT_GROUP_ID,
        message_thread_id=456,
    )
    bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_other_message_types_are_resent_without_translation(monkeypatch) -> None:
    monkeypatch.setattr(
        bot_main,
        "get_or_create_customer_topic",
        AsyncMock(return_value=456),
    )
    monkeypatch.setattr(
        bot_main,
        "get_customer_topic_by_customer_chat_id",
        AsyncMock(return_value=SimpleNamespace(language_code="id")),
    )
    translate = AsyncMock()
    monkeypatch.setattr(bot_main, "translate_topic_text", translate)

    message = SimpleNamespace(
        chat=SimpleNamespace(id=123),
        from_user=SimpleNamespace(id=123),
        photo=[SimpleNamespace(file_id="photo")],
        text=None,
        caption="A photo caption",
        send_copy=AsyncMock(),
    )
    bot = SimpleNamespace(send_message=AsyncMock())

    await bot_main.customer_message(message, bot)

    translate.assert_not_awaited()
    message.send_copy.assert_awaited_once_with(
        chat_id=bot_main.cfg.SUPPORT_GROUP_ID,
        message_thread_id=456,
    )
    bot.send_message.assert_not_awaited()


@pytest.mark.asyncio
async def test_admin_video_is_transcribed_and_translated(monkeypatch) -> None:
    monkeypatch.setattr(
        bot_main,
        "get_customer_topic_by_topic_id",
        AsyncMock(return_value=SimpleNamespace(customer_chat_id=123, language_code="id")),
    )
    process_media = AsyncMock(return_value=("Русская речь", "Ucapan Rusia"))
    monkeypatch.setattr(bot_main, "transcribe_and_translate_media", process_media)

    message = SimpleNamespace(
        from_user=SimpleNamespace(id=bot_main.cfg.SUPPORT_GROUP_ADMIN_IDS[0]),
        message_thread_id=456,
        forum_topic_created=None,
        forum_topic_closed=None,
        video=SimpleNamespace(duration=60),
        text=None,
        caption=None,
        send_copy=AsyncMock(),
    )
    bot = SimpleNamespace(send_message=AsyncMock())

    await bot_main.admin_reply(message, bot)

    process_media.assert_awaited_once_with(
        message,
        bot,
        456,
        source_language="ru",
        target_language="id",
        direction="support to customer",
    )
    message.send_copy.assert_awaited_once_with(chat_id=123)
    bot.send_message.assert_awaited_once_with(
        chat_id=123,
        text="Ucapan Rusia",
        parse_mode=None,
    )
