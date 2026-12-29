import asyncio
from datetime import datetime, timedelta, timezone
from unittest.mock import AsyncMock, Mock

import pytest

from src import main
from src.alerts import service as alerts
from src.database import Request as TravelRequest
from src.database import RequestRole, RequestStatus, async_session_maker
from src.requests import service

TODAY = datetime.now(timezone.utc).date()
YESTERDAY = TODAY - timedelta(days=1)
LAST_MONTH = TODAY - timedelta(days=30)


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("initial", "date_from", "closes_in_days", "expected"),
    [
        (RequestStatus.active, LAST_MONTH, -1, RequestStatus.expired),
        (RequestStatus.active, None, -1, RequestStatus.expired),
        (RequestStatus.active, LAST_MONTH, 0, RequestStatus.active),
        (RequestStatus.active, LAST_MONTH, None, RequestStatus.active),
        (RequestStatus.cancelled, LAST_MONTH, -1, RequestStatus.cancelled),
        (RequestStatus.completed, LAST_MONTH, -1, RequestStatus.completed),
    ],
)
async def test_only_active_requests_past_their_closing_date_expire(
    factory, initial, date_from, closes_in_days, expected
):
    # Read now, not at import: a run that crosses midnight UTC would take today for yesterday.
    today = datetime.now(timezone.utc).date()
    date_to = None if closes_in_days is None else today + timedelta(days=closes_in_days)
    request = await factory.Request(status=initial, date_from=date_from, date_to=date_to)

    await service.expire_past_requests()

    async with async_session_maker() as session:
        saved = await session.get(TravelRequest, request.id)
    assert saved.status == expected


@pytest.mark.asyncio
async def test_expired_request_stops_matching(auth_ac, factory):
    city = await factory.City()
    route = {"departure_cities": [city], "arrival_cities": [city]}
    owner = auth_ac.current_user
    await factory.Request(user=owner, date_from=LAST_MONTH, date_to=None, **route)
    courier = RequestRole.courier
    await factory.Request(role=courier, date_from=YESTERDAY, date_to=YESTERDAY, **route)
    before = await auth_ac.client.get("/api/matches")

    await service.expire_past_requests()

    after = await auth_ac.client.get("/api/matches")
    assert len(before.json()) == 1
    assert not after.json()


@pytest.mark.asyncio
async def test_owner_sees_an_expired_request_without_status_actions(auth_ac, factory):
    await factory.Request(user=auth_ac.current_user, date_from=None, date_to=YESTERDAY)

    await service.expire_past_requests()

    response = await auth_ac.client.get("/api/requests", params={"status": "expired"})
    listed = response.json()["items"][0]
    assert listed["status"] == "expired"
    assert not listed["can_cancel"]
    assert not listed["can_reactivate"]


@pytest.mark.asyncio
async def test_expiry_keeps_running_after_a_failure(monkeypatch, caplog):
    # The third run stops the endless loop.
    runs = [OSError("database is down"), None, asyncio.CancelledError()]
    expire = AsyncMock(side_effect=runs)
    monkeypatch.setattr(service, "expire_past_requests", expire)
    monkeypatch.setattr(service, "EXPIRY_INTERVAL_SECONDS", 0)

    with pytest.raises(asyncio.CancelledError):
        await service.run_request_expiry()

    assert expire.await_count == 3
    assert "Could not expire past requests" in caplog.text


@pytest.mark.asyncio
async def test_expiry_runs_while_the_app_does(monkeypatch):
    expire = AsyncMock()
    monkeypatch.setattr(service, "expire_past_requests", expire)
    monkeypatch.setattr(alerts, "start_alerts", Mock(return_value=False))

    async with main.app.router.lifespan_context(main.app):
        await asyncio.sleep(0)
        expire.assert_awaited_once()

    assert asyncio.all_tasks() == {asyncio.current_task()}
