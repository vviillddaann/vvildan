from datetime import datetime, timedelta, timezone

import pytest

from src.database import Request as TravelRequest
from src.database import RequestRole, RequestStatus, async_session_maker


def day(offset):
    if offset is None:
        return None
    return datetime.now(timezone.utc).date() + timedelta(days=offset)


async def add_requests(auth_ac, dates, status=RequestStatus.active):
    """Add requests named in their comment, with opening and closing days from today."""
    async with async_session_maker() as session:
        session.add_all(
            TravelRequest(
                user_id=auth_ac.current_user.id,
                role=RequestRole.sender,
                comment=name,
                date_from=day(opens),
                date_to=day(closes),
                status=status,
            )
            for name, (opens, closes) in dates.items()
        )
        await session.commit()


async def listed(auth_ac, query=""):
    response = await auth_ac.client.get(f"/api/requests{query}")
    assert response.status_code == 200
    return [row["comment"] for row in response.json()["items"]]


@pytest.mark.asyncio
async def test_open_ended_then_not_closed_then_closed(auth_ac):
    await add_requests(
        auth_ac,
        {
            "closed, opened first": (-30, -1),
            "closes later": (0, 20),
            "open-ended since long ago": (-10, None),
            "closes today": (-5, 0),
            "closed, opened later": (-20, -10),
            "open-ended since later": (3, None),
        },
    )

    assert await listed(auth_ac) == [
        "open-ended since later",
        "open-ended since long ago",
        "closes today",
        "closes later",
        "closed, opened later",
        "closed, opened first",
    ]


@pytest.mark.asyncio
async def test_ties_go_by_open_date_with_missing_ones_last(auth_ac):
    await add_requests(
        auth_ac,
        {
            "no open date": (None, 5),
            "earlier": (1, 5),
            "later": (3, 5),
            "later, added after": (3, 5),
            "closed, no open date": (None, -1),
            "closed": (-9, -2),
        },
    )

    assert await listed(auth_ac) == [
        "later, added after",
        "later",
        "earlier",
        "no open date",
        "closed",
        "closed, no open date",
    ]


@pytest.mark.asyncio
async def test_order_holds_across_pages(auth_ac):
    dates = {
        "closed": (-3, -2),
        "far": (0, 9),
        "open-ended": (0, None),
        "near": (0, 1),
    }
    await add_requests(auth_ac, dates)

    pages = [
        await listed(auth_ac, "?size=2&page=1"),
        await listed(auth_ac, "?size=2&page=2"),
    ]

    assert pages == [["open-ended", "near"], ["far", "closed"]]


@pytest.mark.asyncio
async def test_status_does_not_change_the_order(auth_ac):
    await add_requests(auth_ac, {"active": (0, 1)})
    await add_requests(auth_ac, {"cancelled": (0, None)}, RequestStatus.cancelled)

    assert await listed(auth_ac) == ["cancelled", "active"]
