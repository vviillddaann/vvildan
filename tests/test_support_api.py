import asyncio
from unittest.mock import AsyncMock

import pytest

from src import background
from src.support import schemas, service

PHOTO = ("files", ("photo.jpg", b"photo bytes", "image/jpeg"))


@pytest.mark.asyncio
async def test_answer_does_not_wait_for_telegram(auth_ac, monkeypatch) -> None:
    telegram_answers = asyncio.Event()
    monkeypatch.setattr(service, "deliver_support_message", lambda *args: telegram_answers.wait())

    response = await asyncio.wait_for(
        auth_ac.client.post("/api/support", data={"kind": "help", "body": "Hi"}), 5
    )

    assert response.status_code == 202
    telegram_answers.set()
    await asyncio.gather(*background._tasks)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("form", "files", "status_code"),
    [
        ({"kind": "help", "body": "   "}, [], 422),
        ({"kind": "help", "body": "x" * 2001}, [], 422),
        ({"kind": "other", "body": "Hi"}, [], 422),
        ({"kind": "help", "body": "Hi"}, [("files", ("a.exe", b"x", "application/exe"))], 415),
        ({"kind": "help", "body": "Hi"}, [("files", ("a.jpg", b"", "image/jpeg"))], 422),
        ({"kind": "help", "body": "Hi"}, [PHOTO for _ in range(6)], 422),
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
        ("Hi", [("files", ("IMG.HEIC", b"x", "application/octet-stream"))]),
    ],
)
async def test_message_the_app_allows_is_accepted(auth_ac, monkeypatch, body, files) -> None:
    deliver = AsyncMock()
    monkeypatch.setattr(service, "deliver_support_message", deliver)

    response = await auth_ac.client.post(
        "/api/support", data={"kind": "help", "body": body}, files=files or None
    )

    assert response.status_code == 202
    await asyncio.gather(*background._tasks)
    assert "\r" not in deliver.await_args.args[1].body


@pytest.mark.asyncio
async def test_attachments_over_the_total_limit_are_refused(auth_ac, monkeypatch) -> None:
    monkeypatch.setattr(schemas, "MAX_ATTACHMENTS_BYTES", len(b"photo bytes") * 2 - 1)

    response = await auth_ac.client.post(
        "/api/support", data={"kind": "help", "body": "Hi"}, files=[PHOTO, PHOTO]
    )

    assert response.status_code == 413


@pytest.mark.asyncio
async def test_signed_out_user_cannot_write_to_support(client) -> None:
    response = await client.post("/api/support", data={"kind": "help", "body": "Hi"})

    assert response.status_code == 401
