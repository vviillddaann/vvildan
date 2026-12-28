import logging
from contextlib import suppress

from aiogram import Bot
from aiogram.exceptions import TelegramAPIError
from fastapi import HTTPException, status

from bot import topics, translation, utils
from src.background import run_in_background
from src.config import get_settings
from src.database import User
from src.support import limits, schemas
from src.support.attachments import read_attachments
from src.support.delivery import retry_after_flood_limit, send_attachments

HEADING = "🆘 Help request (web app)"
# Longer than five uploads that each time out, are refused and are sent again as files.
DELIVERY_TIMEOUT_SECONDS = 2100


async def send_support_message(user: User, form: schemas.SupportForm):
    """Check the message and return the task that delivers it, which outlives the request."""
    # A topic belongs to a Telegram chat, so support has nowhere to reply to anyone else.
    if user.tg_id is None:
        raise HTTPException(status.HTTP_409_CONFLICT, "Support needs a Telegram account")
    form.body = form.body.strip()
    if not form.body:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Message cannot be empty")
    # Before the files are read into memory.
    limits.reserve_room(user.id)
    try:
        delivery = await _start_delivery(user, form)
    except Exception:
        limits.release_room(user.id)
        raise
    delivery.add_done_callback(lambda _: limits.release_room(user.id))
    return delivery


async def _start_delivery(user: User, form: schemas.SupportForm):
    attachments = await read_attachments(form.files)
    return run_in_background(
        deliver_support_message(user, form, attachments),
        timeout=DELIVERY_TIMEOUT_SECONDS,
    )


async def _translate_body(topic_id: int, body: str) -> str | None:
    topic = await utils.get_customer_topic_by_topic_id(topic_id)
    if topic is None or not translation.needs_translation(topic.language_code):
        return None
    try:
        return await translation.translate_topic_text(
            topic_id,
            body,
            source_language=topic.language_code,
            target_language="ru",
            direction="customer to support",
            in_thread=True,
        )
    except Exception:
        logging.exception("Could not translate a web support message in topic %s", topic_id)
        return None


async def _compose_text(topic_id: int, body: str) -> str:
    translated = await _translate_body(topic_id, body)
    return "\n\n".join(part for part in (HEADING, body, translated) if part)


async def _topic_of(bot: Bot, user: User) -> int:
    topic_id = await utils.get_topic_id_by_customer_chat_id(user.tg_id)
    if topic_id:
        return topic_id

    # `user.username` is a login name for the admin page, so Telegram is asked for its own.
    username = None
    # It is only shown in the topic header, so the message goes on without it.
    with suppress(TelegramAPIError):
        username = (await bot.get_chat(user.tg_id)).username
    return await topics.get_or_create_topic(
        bot,
        user.tg_id,
        display_name=user.name,
        username=username,
        language_code=user.language_code,
    )


async def _post_to_topic(
    bot: Bot,
    user: User,
    form: schemas.SupportForm,
    attachments: list[schemas.Attachment],
) -> None:
    topic_id = await _topic_of(bot, user)
    text = await _compose_text(topic_id, form.body)
    support_group_id = get_settings().SUPPORT_GROUP_ID
    await topics.send_plain_text(bot, support_group_id, text, message_thread_id=topic_id)
    await send_attachments(bot, topic_id, attachments)


async def deliver_support_message(
    user: User,
    form: schemas.SupportForm,
    attachments: list[schemas.Attachment],
) -> None:
    """Post a web app user's message in their topic, where support can reply to it."""
    async with Bot(token=get_settings().BOT_TOKEN.get_secret_value()).context() as bot:
        bot.session.middleware(retry_after_flood_limit)
        await _post_to_topic(bot, user, form, attachments)
