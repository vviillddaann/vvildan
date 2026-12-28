import pytest
from httpx import AsyncClient

from src.database import (
    Match,
    MatchStatus,
    Request,
    RequestRole,
    User,
    async_session_maker,
)
from tests.factories import FactoryNamespace


async def _sign_in(client: AsyncClient, factory: FactoryNamespace) -> None:
    await factory.User(
        username="admin",
        password_hash=User.hash_password("test-password"),
        is_superuser=True,
    )
    response = await client.post(
        "/admin/login", data={"username": "admin", "password": "test-password"}
    )
    assert response.status_code == 302


@pytest.mark.asyncio
async def test_admin_cannot_create_a_match(
    client: AsyncClient,
    factory: FactoryNamespace,
) -> None:
    await _sign_in(client, factory)
    sender_request = await factory.Request(role=RequestRole.sender)
    courier_request = await factory.Request(role=RequestRole.courier)

    page = await client.get("/admin/match/create")
    submitted = await client.post(
        "/admin/match/create",
        data={
            "sender_request": str(sender_request.id),
            "courier_request": str(courier_request.id),
            "status": MatchStatus.proposed.name,
        },
    )

    assert page.status_code == 403
    assert submitted.status_code == 403


@pytest.mark.asyncio
async def test_admin_edits_a_match_status_but_not_its_requests(
    client: AsyncClient,
    factory: FactoryNamespace,
) -> None:
    await _sign_in(client, factory)
    match = await factory.Match()
    other_sender = await factory.Request(role=RequestRole.sender)
    other_courier = await factory.Request(role=RequestRole.courier)

    page = await client.get(f"/admin/match/edit/{match.id}")
    saved = await client.post(
        f"/admin/match/edit/{match.id}",
        data={
            "sender_request": str(other_sender.id),
            "courier_request": str(other_courier.id),
            "status": MatchStatus.rejected.name,
            "created_at": match.created_at.isoformat(sep=" "),
        },
    )

    assert page.status_code == 200
    assert 'name="status"' in page.text
    assert 'name="sender_request"' not in page.text
    assert 'name="courier_request"' not in page.text
    assert saved.status_code == 302
    async with async_session_maker() as session:
        stored = await session.get(Match, match.id)
    assert stored.status == MatchStatus.rejected
    assert stored.sender_request_id == match.sender_request_id
    assert stored.courier_request_id == match.courier_request_id


@pytest.mark.asyncio
async def test_admin_cannot_move_a_match_through_a_request(
    client: AsyncClient,
    factory: FactoryNamespace,
) -> None:
    await _sign_in(client, factory)
    match = await factory.Match()
    city = await factory.City()
    other = await factory.Request(
        role=RequestRole.sender,
        departure_cities=[city],
        arrival_cities=[city],
    )

    page = await client.get(f"/admin/request/edit/{other.id}")
    saved = await client.post(
        f"/admin/request/edit/{other.id}",
        data={
            "sender_matches": [str(match.id)],
            "user": str(other.user_id),
            "role": RequestRole.sender.name,
            "date_from": other.date_from.isoformat(),
            "date_to": other.date_to.isoformat(),
            "departure_cities": [str(city.id)],
            "arrival_cities": [str(city.id)],
            "comment": "Edited",
            "status": other.status.name,
            "created_at": other.created_at.isoformat(sep=" "),
        },
    )

    assert page.status_code == 200
    assert 'name="sender_matches"' not in page.text
    assert 'name="courier_matches"' not in page.text
    assert saved.status_code == 302
    async with async_session_maker() as session:
        stored_match = await session.get(Match, match.id)
        stored_request = await session.get(Request, other.id)
    assert stored_request.comment == "Edited"
    assert stored_match.sender_request_id == match.sender_request_id
