"""How often the web app can write to support, and that a refused upload is not received."""

import asyncio
from unittest.mock import AsyncMock

import pytest

from src import background
from src.support import limits, service


async def _body(asked_for: list):
    asked_for.append(True)
    yield b"--x--\r\n"


async def _send_unread(client) -> tuple[int, bool]:
    """Send a form, and tell whether the server asked for its body."""
    asked_for: list = []
    headers = {"Content-Type": "multipart/form-data; boundary=x"}
    response = await client.post("/api/support", content=_body(asked_for), headers=headers)
    return response.status_code, bool(asked_for)


async def _slow_form(asked_for: asyncio.Event, finish: asyncio.Event):
    asked_for.set()
    await finish.wait()
    yield b'--x\r\nContent-Disposition: form-data; name="body"\r\n\r\nHi\r\n--x--\r\n'


async def _start_slow_upload(client) -> tuple[asyncio.Task, asyncio.Event]:
    """Start sending a message whose body stays on its way until `finish` is set."""
    asked_for, finish = asyncio.Event(), asyncio.Event()
    headers = {"Content-Type": "multipart/form-data; boundary=x"}
    form = _slow_form(asked_for, finish)
    upload = asyncio.create_task(client.post("/api/support", content=form, headers=headers))
    await asyncio.wait_for(asked_for.wait(), 5)
    return upload, finish


async def _send_and_deliver(client) -> int:
    response = await client.post("/api/support", data={"body": "Hi"})
    await asyncio.gather(*background._tasks)
    return response.status_code


@pytest.fixture
def delivery(monkeypatch) -> None:
    monkeypatch.setattr(service, "deliver_support_message", AsyncMock())


@pytest.mark.asyncio
@pytest.mark.parametrize("headers", [{}, {"Authorization": "Bearer not-a-token"}])
async def test_signed_out_upload_is_refused_unread(client, headers) -> None:
    client.headers.update(headers)

    assert await _send_unread(client) == (401, False)


@pytest.mark.asyncio
async def test_upload_past_the_pending_limit_is_refused_unread(auth_ac, monkeypatch) -> None:
    monkeypatch.setattr(limits, "MAX_PENDING", 0)

    assert await _send_unread(auth_ac.client) == (429, False)


@pytest.mark.asyncio
async def test_user_can_send_only_so_often(auth_ac, monkeypatch, delivery) -> None:
    now = 1000.0
    monkeypatch.setattr(limits, "monotonic", lambda: now)
    for _ in range(limits.MAX_PER_WINDOW):
        assert await _send_and_deliver(auth_ac.client) == 202  # noqa: WPS476

    refused = await _send_unread(auth_ac.client)
    now += limits.WINDOW_SECONDS

    assert refused == (429, False)
    assert await _send_and_deliver(auth_ac.client) == 202


@pytest.mark.asyncio
async def test_unreadable_form_does_not_count_as_pending(auth_ac, delivery) -> None:
    headers = {"Content-Type": "multipart/form-data"}
    for _ in range(limits.MAX_PENDING_PER_USER):
        broken = await auth_ac.client.post(  # noqa: WPS476
            "/api/support", content=b"x", headers=headers
        )
        assert broken.status_code == 400

    assert await _send_and_deliver(auth_ac.client) == 202


@pytest.mark.asyncio
async def test_upload_still_arriving_takes_no_room(auth_ac, monkeypatch, delivery) -> None:
    monkeypatch.setattr(limits, "MAX_PENDING", 1)
    upload, finish = await _start_slow_upload(auth_ac.client)

    meanwhile = await _send_and_deliver(auth_ac.client)
    finish.set()

    assert meanwhile == 202
    assert (await upload).status_code == 202
    await asyncio.gather(*background._tasks)


@pytest.mark.asyncio
async def test_upload_is_refused_if_room_ran_out_meanwhile(auth_ac, monkeypatch) -> None:
    monkeypatch.setattr(limits, "MAX_PENDING", 1)
    telegram_answers = asyncio.Event()
    monkeypatch.setattr(service, "deliver_support_message", lambda *args: telegram_answers.wait())
    upload, finish = await _start_slow_upload(auth_ac.client)

    meanwhile = await auth_ac.client.post("/api/support", data={"body": "Hi"})
    finish.set()

    assert meanwhile.status_code == 202
    assert (await upload).status_code == 429
    telegram_answers.set()
    await asyncio.gather(*background._tasks)
