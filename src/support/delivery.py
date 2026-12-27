import asyncio
import logging
from functools import partial

from aiogram import Bot
from aiogram.exceptions import TelegramBadRequest, TelegramRetryAfter
from aiogram.types import BufferedInputFile

from bot import topics
from src.config import get_settings
from src.support import schemas

UPLOAD_TIMEOUT_SECONDS = 180
# Telegram refuses larger photos, so they go as files.
MAX_PHOTO_BYTES = 10_485_760


async def retry_after_flood_limit(make_request, bot: Bot, method):
    """Request middleware: a report is several posts, which can reach Telegram's limit."""
    try:
        return await make_request(bot, method)
    except TelegramRetryAfter as error:
        await asyncio.sleep(error.retry_after)
        return await make_request(bot, method)


async def _send_attachment(bot: Bot, topic_id: int, attachment: schemas.Attachment) -> None:
    document = BufferedInputFile(attachment.file_bytes, filename=attachment.name)
    send_file = partial(bot.send_document, document=document)
    send = send_file
    if attachment.content_type.startswith("video/"):
        send = partial(bot.send_video, video=document)
    elif (
        attachment.content_type.startswith("image/")
        and len(attachment.file_bytes) <= MAX_PHOTO_BYTES
    ):
        send = partial(bot.send_photo, photo=document)

    target = {
        "chat_id": get_settings().SUPPORT_GROUP_ID,
        "message_thread_id": topic_id,
        "request_timeout": UPLOAD_TIMEOUT_SECONDS,
    }
    try:
        await send(**target)
    except TelegramBadRequest:
        # Some formats and sizes are only accepted as plain files.
        logging.warning("Sending an attachment as a file in topic %s", topic_id)
        await send_file(**target)


async def _attachment_was_sent(bot: Bot, topic_id: int, attachment: schemas.Attachment) -> bool:
    try:
        await _send_attachment(bot, topic_id, attachment)
    except Exception:
        logging.exception("Could not send an attachment in topic %s", topic_id)
        return False
    return True


async def send_attachments(bot: Bot, topic_id: int, attachments: list[schemas.Attachment]) -> None:
    failed = 0
    for attachment in attachments:
        # One at a time, to keep the order the user chose.
        sent = await _attachment_was_sent(bot, topic_id, attachment)  # noqa: WPS476
        failed += not sent
    if failed:
        await topics.send_plain_text(
            bot,
            get_settings().SUPPORT_GROUP_ID,
            f"[Could not deliver {failed} of the {len(attachments)} attached files]",
            message_thread_id=topic_id,
        )
