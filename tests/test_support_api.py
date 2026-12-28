import asyncio
from unittest.mock import AsyncMock

import pytest

from src import background
from src.database import User, async_session_maker
from src.support import limits, schemas, service

PHOTO_BYTES = b"\xff\xd8\xff photo bytes"
PHOTO = ("files", ("photo.jpg", PHOTO_BYTES, "image/jpeg"))


async def _send(client, body: str = "Hi", files=()):
    form = {"body": body}
    return await client.post("/api/support", data=form, files=list(files) or None)


@pytest.mark.asyncio
async def test_answer_does_not_wait_for_telegram(auth_ac, monkeypatch) -> None:
    telegram_answers = asyncio.Event()
    monkeypatch.setattr(service, "deliver_support_message", lambda *args: telegram_answers.wait())

    response = await asyncio.wait_for(_send(auth_ac.client), 5)

    assert response.status_code == 202
    telegram_answers.set()
    await asyncio.gather(*background._tasks)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("form", "files", "status_code"),
    [
        ({"body": "   "}, [], 422),
        ({"body": "x" * 2001}, [], 422),
        ({"body": "Hi"}, [("files", ("a.exe", b"x", "application/exe"))], 415),
        ({"body": "Hi"}, [("files", ("a.jpg", b"", "image/jpeg"))], 422),
        ({"body": "Hi"}, [PHOTO for _ in range(6)], 422),
    ],
)
async def test_unacceptable_message_is_refused(
    auth_ac, monkeypatch, form, files, status_code
) -> None:
    deliver = AsyncMock()
    monkeypatch.setattr(service, "deliver_support_message", deliver)

    response = await auth_ac.client.post("/api/support", data=form, files=files or None)

    assert response.status_code == status_code
    deliver.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("body", "files"),
    [
        # As long as the text field allows: there a line break counts once.
        ("\r\n".join("x" for _ in range(1000)), []),
        ("Hi", [("files", ("IMG.HEIC", b"\x00\x00\x00\x18ftypheic", "application/octet-stream"))]),
    ],
)
async def test_message_the_app_allows_is_accepted(auth_ac, monkeypatch, body, files) -> None:
    deliver = AsyncMock()
    monkeypatch.setattr(service, "deliver_support_message", deliver)

    response = await _send(auth_ac.client, body, files)

    assert response.status_code == 202
    await asyncio.gather(*background._tasks)
    assert "\r" not in deliver.await_args.args[1].body


@pytest.mark.asyncio
async def test_attachments_over_the_total_limit_are_refused(auth_ac, monkeypatch) -> None:
    monkeypatch.setattr(schemas, "MAX_ATTACHMENTS_BYTES", len(PHOTO_BYTES) * 2 - 1)

    response = await _send(auth_ac.client, files=[PHOTO, PHOTO])

    assert response.status_code == 413


@pytest.mark.asyncio
async def test_only_a_few_messages_can_be_on_their_way(auth_ac, monkeypatch) -> None:
    telegram_answers = asyncio.Event()
    monkeypatch.setattr(service, "deliver_support_message", lambda *args: telegram_answers.wait())
    sent = await asyncio.gather(
        *[_send(auth_ac.client) for _ in range(limits.MAX_PENDING_PER_USER)]
    )

    refused = await _send(auth_ac.client)
    telegram_answers.set()
    await asyncio.gather(*background._tasks)
    later = await _send(auth_ac.client)

    assert [response.status_code for response in sent] == [202, 202]
    assert (refused.status_code, later.status_code) == (429, 202)
    await asyncio.gather(*background._tasks)


@pytest.mark.asyncio
async def test_everyone_together_is_limited_too(auth_ac, monkeypatch) -> None:
    monkeypatch.setattr(limits, "MAX_PENDING", 0)

    response = await _send(auth_ac.client)

    assert response.status_code == 429


@pytest.mark.asyncio
async def test_refused_files_do_not_count_as_pending(auth_ac, monkeypatch) -> None:
    deliver = AsyncMock()
    monkeypatch.setattr(service, "deliver_support_message", deliver)
    program = ("files", ("a.jpg", b"MZ", "image/jpeg"))
    attempts = range(limits.MAX_PENDING_PER_USER)
    refused = [_send(auth_ac.client, files=[program]) for _ in attempts]
    await asyncio.gather(*refused)

    response = await _send(auth_ac.client)

    assert response.status_code == 202
    await asyncio.gather(*background._tasks)


@pytest.mark.asyncio
async def test_signed_out_user_cannot_write_to_support(client) -> None:
    response = await _send(client)

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_help_form_needs_a_telegram_account(auth_ac, monkeypatch) -> None:
    deliver = AsyncMock()
    monkeypatch.setattr(service, "deliver_support_message", deliver)
    async with async_session_maker() as session:
        user = await session.get(User, auth_ac.current_user.id)
        user.tg_id = None
        await session.commit()

    response = await _send(auth_ac.client)

    assert response.status_code == 409
    deliver.assert_not_called()
