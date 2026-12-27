"""Customer topics in the support group, shared by the bot and the API."""

import asyncio
import logging
from html import escape

from aiogram import Bot
from aiogram.enums import ParseMode
from aiogram.exceptions import TelegramAPIError
from sqlalchemy.exc import IntegrityError

from bot.utils import create_customer_tg_topic, get_topic_id_by_customer_chat_id
from src.config import get_settings

TELEGRAM_TEXT_LIMIT = 4096
# Telegram allows 128 characters in a topic name, and the ID follows the person's name.
TOPIC_DISPLAY_NAME_LIMIT = 100
# Two messages from a new customer must not open two topics.
_topic_lock = asyncio.Lock()


async def send_plain_text(
    bot: Bot,
    chat_id: int,
    text: str,
    *,
    message_thread_id: int | None = None,
) -> None:
    for start in range(0, len(text), TELEGRAM_TEXT_LIMIT):
        chunk = text[start : start + TELEGRAM_TEXT_LIMIT]
        if message_thread_id is None:
            # One at a time: the chunks must arrive in order.
            await bot.send_message(chat_id=chat_id, text=chunk, parse_mode=None)  # noqa: WPS476
        else:
            await bot.send_message(  # noqa: WPS476
                chat_id=chat_id,
                message_thread_id=message_thread_id,
                text=chunk,
                parse_mode=None,
            )


def _topic_name(display_name: str, customer_id: int) -> str:
    short_name = display_name[:TOPIC_DISPLAY_NAME_LIMIT]
    return f"{short_name} — {customer_id}"


def _header(
    customer_id: int, display_name: str, username: str | None, language_code: str | None
) -> str:
    shown_username = f"@{username}" if username else "none"
    return (
        f"<b>New support request</b>\n"
        f"Name: {escape(display_name)}\n"
        f"Telegram ID: <code>{customer_id}</code>\n"
        f"Username: {escape(shown_username)}\n"
        f"Language: {escape(language_code or 'unknown')}"
    )


async def get_or_create_topic(
    bot: Bot,
    customer_id: int,
    *,
    display_name: str,
    username: str | None,
    language_code: str | None,
) -> int:
    async with _topic_lock:
        topic_id = await get_topic_id_by_customer_chat_id(customer_id)
        if topic_id:
            return topic_id

        support_group_id = get_settings().SUPPORT_GROUP_ID
        topic = await bot.create_forum_topic(
            chat_id=support_group_id,
            name=_topic_name(display_name, customer_id),
        )
        topic_id = topic.message_thread_id

        try:
            await create_customer_tg_topic(customer_id, topic_id, language_code)
        except IntegrityError:
            # The bot and the API are separate processes, so the other one can be first.
            existing_id = await get_topic_id_by_customer_chat_id(customer_id)
            if not existing_id:
                raise
            return existing_id

        try:
            await bot.send_message(
                chat_id=support_group_id,
                message_thread_id=topic_id,
                text=_header(customer_id, display_name, username, language_code),
                parse_mode=ParseMode.HTML,
            )
        except TelegramAPIError:
            # The message that opened the topic matters more than its header.
            logging.exception("Could not post the header of topic %s", topic_id)

        return topic_id
