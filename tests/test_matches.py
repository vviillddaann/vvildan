import asyncio
from datetime import date
from types import SimpleNamespace
from unittest.mock import AsyncMock

import pytest
from httpx import AsyncClient
from pydantic import SecretStr
from sqlalchemy import select

from src.database import CityName, Match, RequestRole, User, async_session_maker
from src.matches.service import (
    get_user_matches,
    notify_match_users,
    notify_request_candidates,
)
from tests.conftest import AuthenticatedClient
from tests.factories import FactoryNamespace


@pytest.mark.asyncio
async def test_get_matches_returns_only_current_users_matches(
    auth_ac: AuthenticatedClient,
    factory: FactoryNamespace,
) -> None:
    courier = await factory.User(name="Matching Courier", username="courier")
    other_user = await factory.User()
    departure = await factory.City(name="Jakarta")
    arrival = await factory.City(name="Singapore")
    sender_request = await factory.Request(
        user=auth_ac.current_user,
        role=RequestRole.sender,
        departure_cities=[departure],
        arrival_cities=[arrival],
        comment="Small parcel",
    )
    courier_request = await factory.Request(
        user=courier,
        role=RequestRole.courier,
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 1),
        departure_cities=[departure],
        arrival_cities=[arrival],
    )
    match = await factory.Match(
        sender_request=sender_request,
        courier_request=courier_request,
    )
    unrelated_sender = await factory.Request(user=other_user, role=RequestRole.sender)
    unrelated_courier = await factory.Request(role=RequestRole.courier)
    await factory.Match(
        sender_request=unrelated_sender,
        courier_request=unrelated_courier,
    )

    response = await auth_ac.client.get("/api/matches")

    assert response.status_code == 200
    assert len(response.json()) == 1
    body = response.json()[0]
    assert body["id"] == match.id
    assert body["is_new"] is True
    assert body["is_candidate"] is False
    assert body["own_request"]["id"] == sender_request.id
    assert body["matching_request"]["id"] == courier_request.id
    assert body["matching_user"] == {"name": "Matching Courier", "username": "courier"}


@pytest.mark.asyncio
async def test_mark_matches_seen_updates_only_current_users_side(
    auth_ac: AuthenticatedClient,
    factory: FactoryNamespace,
) -> None:
    sender_request = await factory.Request(user=auth_ac.current_user, role=RequestRole.sender)
    courier_request = await factory.Request(role=RequestRole.courier)
    match = await factory.Match(
        sender_request=sender_request,
        courier_request=courier_request,
    )

    response = await auth_ac.client.post("/api/matches/seen")

    assert response.status_code == 204
    async with async_session_maker() as session:
        stored = (await session.scalars(select(Match).where(Match.id == match.id))).one()
        assert stored.sender_seen_at is not None
        assert stored.courier_seen_at is None
        stored_user = await session.get(User, auth_ac.current_user.id)
        assert stored_user.matches_seen_at is not None

    matches_response = await auth_ac.client.get("/api/matches")
    assert matches_response.json()[0]["is_new"] is False


@pytest.mark.asyncio
async def test_matches_require_authentication(client: AsyncClient) -> None:
    assert (await client.get("/api/matches")).status_code == 401
    assert (await client.post("/api/matches/seen")).status_code == 401


@pytest.mark.asyncio
async def test_get_matches_includes_compatible_candidate_requests(
    auth_ac: AuthenticatedClient,
    factory: FactoryNamespace,
) -> None:
    departure = await factory.City(name="Moscow")
    arrival = await factory.City(name="Istanbul")
    other_arrival = await factory.City(name="Paris")
    sender_request = await factory.Request(
        user=auth_ac.current_user,
        role=RequestRole.sender,
        date_from=date(2026, 9, 12),
        date_to=None,
        departure_cities=[departure],
        arrival_cities=[arrival],
    )
    courier = await factory.User(name="Candidate Courier", username="candidate")
    candidate_request = await factory.Request(
        user=courier,
        role=RequestRole.courier,
        date_from=date(2026, 9, 13),
        date_to=date(2026, 9, 13),
        departure_cities=[departure],
        arrival_cities=[arrival],
        comment="Electronics only",
    )
    await factory.Request(
        role=RequestRole.courier,
        date_from=date(2026, 9, 11),
        date_to=date(2026, 9, 11),
        departure_cities=[departure],
        arrival_cities=[arrival],
    )
    await factory.Request(
        role=RequestRole.courier,
        date_from=date(2026, 9, 13),
        date_to=date(2026, 9, 13),
        departure_cities=[departure],
        arrival_cities=[other_arrival],
    )

    response = await auth_ac.client.get("/api/matches")

    assert response.status_code == 200
    assert len(response.json()) == 1
    body = response.json()[0]
    assert body["id"] == candidate_request.id
    assert body["is_candidate"] is True
    assert body["is_new"] is True
    assert body["own_request"]["id"] == sender_request.id
    assert body["matching_user"]["name"] == "Candidate Courier"

    assert (await auth_ac.client.post("/api/matches/seen")).status_code == 204
    assert (await auth_ac.client.get("/api/matches")).json()[0]["is_new"] is False


@pytest.mark.asyncio
async def test_courier_sees_compatible_sender_candidate(
    factory: FactoryNamespace,
) -> None:
    departure = await factory.City(name="Moscow")
    arrival = await factory.City(name="Istanbul")
    sender = await factory.User(name="Candidate Sender")
    sender_request = await factory.Request(
        user=sender,
        role=RequestRole.sender,
        date_from=date(2026, 9, 12),
        date_to=None,
        departure_cities=[departure],
        arrival_cities=[arrival],
    )
    courier = await factory.User(name="Courier")
    courier_request = await factory.Request(
        user=courier,
        role=RequestRole.courier,
        date_from=date(2026, 9, 13),
        date_to=date(2026, 9, 13),
        departure_cities=[departure],
        arrival_cities=[arrival],
    )

    matches = await get_user_matches(courier.id)

    assert len(matches) == 1
    assert matches[0].is_candidate is True
    assert matches[0].own_request.id == courier_request.id
    assert matches[0].matching_request.id == sender_request.id


@pytest.mark.asyncio
async def test_notify_match_users_sends_details_and_webapp_button(
    factory: FactoryNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sender = await factory.User(tg_id=1001, name="Sender")
    courier = await factory.User(tg_id=1002, name="Courier")
    departure = await factory.City(name="Jakarta")
    arrival = await factory.City(name="Singapore")
    sender_request = await factory.Request(
        user=sender,
        role=RequestRole.sender,
        departure_cities=[departure],
        arrival_cities=[arrival],
    )
    courier_request = await factory.Request(
        user=courier,
        role=RequestRole.courier,
        date_from=date(2026, 9, 1),
        date_to=date(2026, 9, 1),
        departure_cities=[departure],
        arrival_cities=[arrival],
        comment="Documents",
    )
    match = await factory.Match(
        sender_request=sender_request,
        courier_request=courier_request,
    )

    fake_bot = SimpleNamespace(
        send_message=AsyncMock(),
        session=SimpleNamespace(close=AsyncMock()),
    )
    monkeypatch.setattr("src.matches.service.Bot", lambda token: fake_bot)
    settings = SimpleNamespace(
        BOT_TOKEN=SecretStr("123:test"),
        WEBAPP_URL="https://example.com/custom-app/",
    )

    await notify_match_users(match.id, settings)

    assert fake_bot.send_message.await_count == 2
    sender_message = fake_bot.send_message.await_args_list[0].kwargs
    assert sender_message["chat_id"] == sender.tg_id
    assert "Courier" in sender_message["text"]
    assert "Jakarta → Singapore" in sender_message["text"]
    assert "Documents" in sender_message["text"]
    assert sender_message["text"].startswith(
        "A new match was found for your request:\n"
        "Jakarta → Singapore, 2026-09-01 – 2026-09-02\n\n"
    )
    assert "#" not in sender_message["text"]
    courier_message = fake_bot.send_message.await_args_list[1].kwargs
    assert courier_message["text"].startswith(
        "A new match was found for your request:\nJakarta → Singapore, 2026-09-01\n\n"
    )
    button = sender_message["reply_markup"].inline_keyboard[0][0]
    assert button.text == "Open matches"
    assert button.web_app.url == (
        f"https://example.com/custom-app/?tab=matches&candidate={courier_request.id}"
    )
    fake_bot.session.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_notify_match_users_writes_in_each_recipient_language(
    factory: FactoryNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sender = await factory.User(tg_id=1101, name="Sender", language_code="ru-RU")
    courier = await factory.User(tg_id=1102, name="Courier", language_code="id")
    departure = await factory.City(name="Moscow")
    arrival = await factory.City(name="Istanbul")
    async with async_session_maker() as session:
        session.add_all(
            [
                CityName(city_id=departure.id, language_code="ru", name="Москва"),
                CityName(city_id=arrival.id, language_code="ru", name="Стамбул"),
                CityName(city_id=departure.id, language_code="id", name="Moskwa"),
            ]
        )
        await session.commit()
    sender_request = await factory.Request(
        user=sender,
        role=RequestRole.sender,
        date_from=date(2026, 9, 12),
        date_to=None,
        departure_cities=[departure],
        arrival_cities=[arrival],
        comment=None,
    )
    courier_request = await factory.Request(
        user=courier,
        role=RequestRole.courier,
        date_from=date(2026, 9, 13),
        date_to=date(2026, 9, 13),
        departure_cities=[departure],
        arrival_cities=[arrival],
        comment="Documents",
    )
    match = await factory.Match(
        sender_request=sender_request,
        courier_request=courier_request,
    )
    fake_bot = SimpleNamespace(
        send_message=AsyncMock(),
        session=SimpleNamespace(close=AsyncMock()),
    )
    monkeypatch.setattr("src.matches.service.Bot", lambda token: fake_bot)
    settings = SimpleNamespace(
        BOT_TOKEN=SecretStr("123:test"),
        WEBAPP_URL="https://example.com/custom-app/",
    )

    await notify_match_users(match.id, settings)

    to_sender, to_courier = [call.kwargs for call in fake_bot.send_message.await_args_list]
    sender_rows = to_sender["reply_markup"].inline_keyboard
    courier_rows = to_courier["reply_markup"].inline_keyboard
    assert to_sender["text"] == (
        "Найдено новое совпадение для вашего запроса:\n"
        "Москва → Стамбул, 12.09.2026 – без даты окончания\n\n"
        "Совпадение с: Courier\n"
        "Москва → Стамбул\n"
        "Дата: 13.09.2026\n"
        "Комментарий: Documents\n\n"
        "Нажмите «Открыть совпадения», чтобы увидеть его в приложении."
    )
    assert sender_rows[0][0].text == "Открыть совпадения"
    assert to_courier["text"] == (
        "Kecocokan baru ditemukan untuk permintaan Anda:\n"
        "Moskwa → Istanbul, 2026-09-13\n\n"
        "Cocok dengan: Sender\n"
        "Moskwa → Istanbul\n"
        "Tanggal: 2026-09-12 – tanpa tanggal akhir\n\n"
        "Klik Buka kecocokan untuk melihatnya di aplikasi web."
    )
    assert courier_rows[0][0].text == "Buka kecocokan"


@pytest.mark.asyncio
async def test_notify_request_candidates_sends_new_request_and_matches_link(
    factory: FactoryNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sender = await factory.User(tg_id=2001, name="Sender", language_code="ru-RU")
    courier = await factory.User(tg_id=2002, name="New Courier")
    departure = await factory.City(name="Moscow")
    arrival = await factory.City(name="Istanbul")
    await factory.Request(
        user=sender,
        role=RequestRole.sender,
        date_from=date(2026, 9, 12),
        date_to=None,
        departure_cities=[departure],
        arrival_cities=[arrival],
    )
    courier_request = await factory.Request(
        user=courier,
        role=RequestRole.courier,
        date_from=date(2026, 9, 13),
        date_to=date(2026, 9, 13),
        departure_cities=[departure],
        arrival_cities=[arrival],
        comment="Electronics only",
    )
    fake_bot = SimpleNamespace(
        send_message=AsyncMock(),
        session=SimpleNamespace(close=AsyncMock()),
    )
    monkeypatch.setattr("src.matches.service.Bot", lambda token: fake_bot)
    settings = SimpleNamespace(
        BOT_TOKEN=SecretStr("123:test"),
        WEBAPP_URL="https://example.com/custom-app/",
    )

    await notify_request_candidates(courier_request.id, settings)

    fake_bot.send_message.assert_awaited_once()
    notification = fake_bot.send_message.await_args.kwargs
    assert notification["chat_id"] == sender.tg_id
    assert notification["text"].startswith(
        "Новый кандидат подходит для ваших запросов:\n"
        "Moscow → Istanbul, 12.09.2026 – без даты окончания\n\n"
    )
    assert "#" not in notification["text"]
    assert "Кандидат: New Courier" in notification["text"]
    assert "Moscow → Istanbul" in notification["text"]
    assert "Electronics only" in notification["text"]
    button = notification["reply_markup"].inline_keyboard[0][0]
    assert button.text == "Открыть совпадения"
    assert button.web_app.url == (
        f"https://example.com/custom-app/?tab=matches&candidate={courier_request.id}"
    )
    fake_bot.session.close.assert_awaited_once()


@pytest.mark.asyncio
async def test_notify_request_candidates_lists_each_own_request_in_recipient_language(
    factory: FactoryNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    sender = await factory.User(tg_id=3001, language_code="ru")
    moscow = await factory.City(name="Moscow")
    kazan = await factory.City(name="Kazan")
    istanbul = await factory.City(name="Istanbul")
    async with async_session_maker() as session:
        session.add_all(
            [
                CityName(city_id=city.id, language_code="ru", name=name)
                for city, name in ((moscow, "Москва"), (kazan, "Казань"), (istanbul, "Стамбул"))
            ]
        )
        await session.commit()
    await factory.Request(
        user=sender,
        date_from=date(2026, 9, 13),
        date_to=date(2026, 9, 13),
        departure_cities=[moscow],
        arrival_cities=[istanbul],
    )
    await factory.Request(
        user=sender,
        date_from=date(2026, 9, 12),
        date_to=None,
        departure_cities=[kazan],
        arrival_cities=[istanbul],
    )
    courier_request = await factory.Request(
        role=RequestRole.courier,
        date_from=date(2026, 9, 13),
        date_to=date(2026, 9, 13),
        departure_cities=[moscow, kazan],
        arrival_cities=[istanbul],
    )
    fake_bot = SimpleNamespace(
        send_message=AsyncMock(),
        session=SimpleNamespace(close=AsyncMock()),
    )
    monkeypatch.setattr("src.matches.service.Bot", lambda token: fake_bot)
    settings = SimpleNamespace(
        BOT_TOKEN=SecretStr("123:test"),
        WEBAPP_URL="https://example.com/custom-app/",
    )

    await notify_request_candidates(courier_request.id, settings)

    fake_bot.send_message.assert_awaited_once()
    text = fake_bot.send_message.await_args.kwargs["text"]
    own_lines = text.split("\n\n")[0].split("\n")[1:]
    assert sorted(own_lines) == [
        "Казань → Стамбул, 12.09.2026 – без даты окончания",
        "Москва → Стамбул, 13.09.2026",
    ]


@pytest.mark.asyncio
async def test_comment_reaches_notification_and_web_app_as_typed(
    auth_ac: AuthenticatedClient,
    factory: FactoryNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    typed = 'Rock & roll <fragile> "glass" isn\'t &amp;'
    sender = await factory.User(tg_id=4001)
    departure = await factory.City()
    arrival = await factory.City()
    await factory.Request(
        user=sender,
        role=RequestRole.sender,
        date_from=date(2026, 9, 12),
        date_to=None,
        departure_cities=[departure],
        arrival_cities=[arrival],
    )
    fake_bot = SimpleNamespace(
        send_message=AsyncMock(),
        session=SimpleNamespace(close=AsyncMock()),
    )
    monkeypatch.setattr("src.matches.service.Bot", lambda token: fake_bot)
    monkeypatch.setattr("src.matches.service.notify_request_candidates", AsyncMock())

    response = await auth_ac.client.post(
        "/api/requests",
        json={
            "role": "courier",
            "dateFrom": "2026-09-13",
            "dateTo": "2026-09-13",
            "departureCityIds": [departure.id],
            "arrivalCityIds": [arrival.id],
            "baggageComments": typed,
        },
    )
    await notify_request_candidates(response.json()["id"])

    assert response.json()["comment"] == typed
    assert f"Comment: {typed}\n" in fake_bot.send_message.await_args.kwargs["text"]


@pytest.mark.asyncio
async def test_creating_request_triggers_candidate_notifications(
    auth_ac: AuthenticatedClient,
    factory: FactoryNamespace,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    departure = await factory.City(name="Moscow")
    arrival = await factory.City(name="Istanbul")
    notify = AsyncMock()
    monkeypatch.setattr("src.matches.service.notify_request_candidates", notify)

    response = await auth_ac.client.post(
        "/api/requests",
        json={
            "role": "courier",
            "dateFrom": "2026-09-13",
            "dateTo": "2026-09-13",
            "departureCityIds": [departure.id],
            "arrivalCityIds": [arrival.id],
            "baggageComments": "Electronics only",
        },
    )

    assert response.status_code == 201
    await asyncio.sleep(0)
    notify.assert_awaited_once_with(response.json()["id"])
