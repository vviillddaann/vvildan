import logging

from aiogram import Bot
from fastapi import HTTPException, status

from bot import topics, translation, utils
from src.background import run_in_background
from src.config import get_settings
from src.database import User
from src.support import schemas
from src.support.attachments import read_attachments
from src.support.delivery import retry_after_flood_limit, send_attachments

HEADINGS = (
    (schemas.SupportKind.help, "🆘 Help request (web app)"),
    (schemas.SupportKind.error, "🐞 Error report (web app)"),
)
# A large video takes much longer to upload than the other Telegram calls.
DELIVERY_TIMEOUT_SECONDS = 600


async def send_support_message(user: User, form: schemas.SupportForm) -> None:
    form.body = form.body.strip()
    if not form.body:
        raise HTTPException(status.HTTP_422_UNPROCESSABLE_CONTENT, "Message cannot be empty")
    attachments = await read_attachments(form.files)
    run_in_background(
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


def _device_details(user: User, form: schemas.SupportForm) -> str:
    page = form.page or "unknown"
    language = user.language_code or "unknown"
    device = form.device or "unknown"
    return "\n".join((f"Page: {page}", f"Language: {language}", f"Device: {device}"))


async def _compose_text(topic_id: int, user: User, form: schemas.SupportForm) -> str:
    parts = [dict(HEADINGS)[form.kind], form.body]
    translated = await _translate_body(topic_id, form.body)
    if translated:
        parts.append(translated)
    if form.kind is schemas.SupportKind.error:
        parts.append(_device_details(user, form))
    return "\n\n".join(parts)


async def _topic_of(bot: Bot, user: User) -> int:
    topic_id = await utils.get_topic_id_by_customer_chat_id(user.tg_id)
    if topic_id:
        return topic_id

    # `user.username` is a login name for the admin page, so Telegram is asked for its own.
    chat = await bot.get_chat(user.tg_id)
    return await topics.get_or_create_topic(
        bot,
        user.tg_id,
        display_name=user.name,
        username=chat.username,
        language_code=user.language_code,
    )


async def _post_to_topic(
    bot: Bot,
    user: User,
    form: schemas.SupportForm,
    attachments: list[schemas.Attachment],
) -> None:
    topic_id = await _topic_of(bot, user)
    text = await _compose_text(topic_id, user, form)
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
