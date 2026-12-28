import asyncio
import logging
import re
import sys
from contextlib import suppress

from aiogram import Bot, Dispatcher, F, Router
from aiogram.client.default import DefaultBotProperties
from aiogram.enums import ChatType, ParseMode
from aiogram.exceptions import TelegramBadRequest, TelegramForbiddenError
from aiogram.filters import Command, CommandObject, CommandStart
from aiogram.types import Message
from aiogram.utils.markdown import hbold

from bot.backup import run_daily_backups
from bot.media import (
    get_transcribable_media,
    media_is_within_duration_limit,
    transcribe_and_translate_media,
)
from bot.topics import get_or_create_topic, send_plain_text
from bot.translation import needs_translation, translate_topic_text
from bot.translations import get_welcome_message
from bot.utils import (
    get_customer_topic_by_customer_chat_id,
    get_customer_topic_by_topic_id,
    update_customer_topic_language,
)
from src.alerts.service import start_alerts
from src.config import Settings, get_settings
from src.database import CustomerTgTopic, User, async_session_maker, get_or_create

cfg: Settings = get_settings()
form_router = Router()
# Keep download, synchronous model calls, translation history, and delivery ordered.
_message_translation_lock = asyncio.Lock()
UNDELIVERED_REPLY = (
    "⚠️ Not delivered: the bot cannot message this user. "
    "They have not started it, or have blocked it."
)


@form_router.message(CommandStart(), F.chat.type == ChatType.PRIVATE)
async def command_start_handler(message: Message) -> None:
    user = message.from_user
    language_code = user.language_code if user else None
    if language_code:
        language_code = language_code.lower().replace("_", "-")[:16]
    full_name = user.full_name if user else message.chat.full_name

    async with async_session_maker() as session:
        stored_user, _ = await get_or_create(
            session,
            User,
            defaults={"name": full_name, "language_code": language_code},
            tg_id=message.chat.id,
        )
        if language_code and stored_user.language_code != language_code:
            stored_user.language_code = language_code.lower().replace("_", "-")[:16]
            await session.commit()

    await message.answer(
        get_welcome_message(
            language_code,
            hbold(full_name),
        )
    )


@form_router.message(Command("id"))
async def command_id(message: Message) -> None:
    await message.answer(
        f"Chat ID: {message.chat.id}\n"
        f"Thread ID: {message.message_thread_id or 'none'}\n"
        f"User ID: {message.from_user.id if message.from_user else 'none'}",
    )


async def get_or_create_customer_topic(message: Message, bot: Bot) -> int:
    user = message.from_user
    return await get_or_create_topic(
        bot,
        message.chat.id,
        display_name=user.full_name if user else str(message.chat.id),
        username=user.username if user else None,
        language_code=user.language_code if user else None,
    )


@form_router.message(F.chat.type == ChatType.PRIVATE)
async def customer_message(message: Message, bot: Bot) -> None:
    if message.from_user and message.from_user.id in cfg.SUPPORT_GROUP_ADMIN_IDS:
        return

    topic_id = await get_or_create_customer_topic(message, bot)

    topic = await get_customer_topic_by_customer_chat_id(message.chat.id)
    language_code = topic.language_code if topic else None
    transcribable_media = get_transcribable_media(message)
    if (
        needs_translation(language_code)
        and transcribable_media
        and media_is_within_duration_limit(message)
    ):
        async with _message_translation_lock:
            try:
                original_text, translated = await transcribe_and_translate_media(
                    message,
                    bot,
                    topic_id,
                    source_language=language_code,
                    target_language="ru",
                    direction="customer to support",
                )
            except Exception:
                logging.exception("Could not translate customer media in topic %s", topic_id)
            else:
                await message.send_copy(
                    chat_id=cfg.SUPPORT_GROUP_ID,
                    message_thread_id=topic_id,
                )
                await send_plain_text(
                    bot,
                    cfg.SUPPORT_GROUP_ID,
                    f"{original_text}\n\n{translated}",
                    message_thread_id=topic_id,
                )
                return

    original_text = message.text
    if needs_translation(language_code) and original_text:
        async with _message_translation_lock:
            try:
                translated = await translate_topic_text(
                    topic_id,
                    original_text,
                    source_language=language_code,
                    target_language="ru",
                    direction="customer to support",
                )
            except Exception:
                logging.exception("Could not translate customer text in topic %s", topic_id)
            else:
                await send_plain_text(
                    bot,
                    cfg.SUPPORT_GROUP_ID,
                    f"{original_text}\n\n{translated}",
                    message_thread_id=topic_id,
                )
                return

    try:
        await message.send_copy(
            chat_id=cfg.SUPPORT_GROUP_ID,
            message_thread_id=topic_id,
        )
    except TypeError:
        await bot.send_message(
            chat_id=cfg.SUPPORT_GROUP_ID,
            message_thread_id=topic_id,
            text="[This message type cannot be copied]",
        )


@form_router.message(Command("language"), F.chat.id == cfg.SUPPORT_GROUP_ID)
async def command_language(message: Message, command: CommandObject) -> None:
    if not message.from_user or message.from_user.id not in cfg.SUPPORT_GROUP_ADMIN_IDS:
        return

    topic_id = message.message_thread_id
    if topic_id is None:
        await message.answer("Use /language &lt;code&gt; inside a customer topic.")
        return

    language_code = (command.args or "").strip().lower().replace("_", "-")
    if not re.fullmatch(r"[a-z]{2,3}(?:-[a-z0-9]{2,8})*", language_code):
        await message.answer("Usage: /language &lt;code&gt; (for example, /language en)")
        return

    updated = await update_customer_topic_language(topic_id, language_code)
    if not updated:
        await message.answer(f"Topic <code>{topic_id}</code> was not found in the database.")
        return

    await message.answer(f"Topic language updated to <code>{language_code}</code>.")


@form_router.message(Command("about"), F.chat.id == cfg.SUPPORT_GROUP_ID)
async def command_about(message: Message) -> None:
    if not message.from_user or message.from_user.id not in cfg.SUPPORT_GROUP_ADMIN_IDS:
        return

    await message.answer(
        "<b>Available admin commands</b>\n\n"
        "/about — Show this command list.\n"
        "/id — Show the current chat, topic, and user IDs.\n"
        "/language &lt;code&gt; — Change the customer's language for the current topic "
        "(for example, /language en)."
    )


@form_router.message(F.chat.id == cfg.SUPPORT_GROUP_ID)
async def admin_reply(message: Message, bot: Bot) -> None:
    if not message.from_user or message.from_user.id not in cfg.SUPPORT_GROUP_ADMIN_IDS:
        return

    topic_id = message.message_thread_id
    if topic_id is None:
        return

    topic = await get_customer_topic_by_topic_id(topic_id)
    if topic is None:
        await bot.send_message(
            chat_id=cfg.SUPPORT_GROUP_ID,
            message_thread_id=topic_id,
            text=f"[topic id {topic_id} not found in db]",
        )
        return

    if message.forum_topic_created or message.forum_topic_closed:
        return

    try:
        await _deliver_reply(message, bot, topic_id, topic)
    except (TelegramBadRequest, TelegramForbiddenError) as error:
        if not _cannot_message_customer(error):
            raise
        logging.warning("A support reply was not delivered in topic %s", topic_id)
        await bot.send_message(
            chat_id=cfg.SUPPORT_GROUP_ID,
            message_thread_id=topic_id,
            text=UNDELIVERED_REPLY,
            parse_mode=None,
        )


def _cannot_message_customer(error: TelegramBadRequest | TelegramForbiddenError) -> bool:
    """Whether Telegram refuses the chat itself: not started, blocked or deleted."""
    return isinstance(error, TelegramForbiddenError) or "chat not found" in error.message


async def _deliver_reply(message: Message, bot: Bot, topic_id: int, topic: CustomerTgTopic) -> None:
    customer_id = topic.customer_chat_id
    transcribable_media = get_transcribable_media(message)
    if (
        needs_translation(topic.language_code)
        and transcribable_media
        and media_is_within_duration_limit(message)
    ):
        async with _message_translation_lock:
            try:
                _, translated = await transcribe_and_translate_media(
                    message,
                    bot,
                    topic_id,
                    source_language="ru",
                    target_language=topic.language_code,
                    direction="support to customer",
                )
            except Exception:
                logging.exception("Could not translate admin media in topic %s", topic_id)
            else:
                await message.send_copy(chat_id=customer_id)
                await send_plain_text(bot, customer_id, translated)
                return

    original_text = message.text
    if needs_translation(topic.language_code) and original_text:
        async with _message_translation_lock:
            try:
                translated = await translate_topic_text(
                    topic_id,
                    original_text,
                    source_language="ru",
                    target_language=topic.language_code,
                    direction="support to customer",
                )
            except Exception:
                logging.exception("Could not translate admin text in topic %s", topic_id)
            else:
                await send_plain_text(bot, customer_id, translated)
                return

    try:
        await message.send_copy(chat_id=customer_id)
    except TypeError:
        await bot.send_message(
            chat_id=customer_id,
            text=message.text or message.caption or "Support sent a message.",
        )


async def main() -> None:
    bot = Bot(
        token=cfg.BOT_TOKEN.get_secret_value(),
        default=DefaultBotProperties(parse_mode=ParseMode.HTML),
    )
    dp = Dispatcher()
    dp.include_router(form_router)
    backups = asyncio.create_task(run_daily_backups(cfg))
    try:
        await dp.start_polling(bot)
    finally:
        backups.cancel()
        with suppress(asyncio.CancelledError):
            await backups
        await bot.session.close()


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, stream=sys.stdout)
    start_alerts("bot")
    try:
        asyncio.run(main())
    except Exception:
        logging.exception("Bot stopped")
        raise
