from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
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


@pytest.mark.asyncio
async def test_translation_sends_earlier_turns_of_the_same_language(database, monkeypatch) -> None:
    translation._history.clear()
    await create_customer_tg_topic(123, 456, "id")
    replies = iter(["Первое", "Kedua", "Third"])
    requests = []

    def create(*, model, messages):
        requests.append(messages)
        reply = SimpleNamespace(content=next(replies))
        return SimpleNamespace(choices=[SimpleNamespace(message=reply)])

    client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=create)))
    monkeypatch.setattr(translation, "get_translation_client", lambda: client)

    async def translate(text: str, target_language: str) -> str:
        return await translation.translate_topic_text(
            456,
            text,
            source_language="ru",
            target_language=target_language,
            direction="support to customer",
        )

    assert await translate("Pertama", "id") == "Первое"
    assert await translate("Второе", "id") == "Kedua"
    await update_customer_topic_language(456, "en")
    assert await translate("Третье", "en") == "Third"

    assert [message["role"] for message in requests[0]] == ["system", "user"]
    assert [message["role"] for message in requests[1]] == ["system", "user", "assistant", "user"]
    assert requests[1][1]["content"].endswith("Pertama")
    assert requests[1][2]["content"] == "Первое"
    assert [message["role"] for message in requests[2]] == ["system", "user"]


def test_translation_needs_an_address(monkeypatch) -> None:
    settings = SimpleNamespace(OPENAI_BASE_URL="", OPENAI_KEY=SecretStr("translation-key"))
    monkeypatch.setattr(translation, "get_settings", lambda: settings)
    translation.get_translation_client.cache_clear()

    with pytest.raises(RuntimeError, match="OPENAI_BASE_URL"):
        translation.get_translation_client()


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


def test_transcription_ignores_the_translation_address(monkeypatch) -> None:
    monkeypatch.setenv("OPENAI_BASE_URL", "http://proxy.test/v1")
    settings = SimpleNamespace(
        OPENAI_BASE_URL="http://proxy.test/v1",
        OPENAI_KEY=SecretStr("translation-key"),
        OPENAI_TRANSCRIPTION_KEY=SecretStr("transcription-key"),
    )
    monkeypatch.setattr(translation, "get_settings", lambda: settings)
    translation.get_translation_client.cache_clear()
    translation.get_transcription_client.cache_clear()
    try:
        translating = translation.get_translation_client()
        transcribing = translation.get_transcription_client()
    finally:
        translation.get_translation_client.cache_clear()
        translation.get_transcription_client.cache_clear()

    assert str(translating.base_url) == "http://proxy.test/v1/"
    assert translating.api_key == "translation-key"
    assert str(transcribing.base_url) == "https://api.openai.com/v1/"
    assert transcribing.api_key == "transcription-key"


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
