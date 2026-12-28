"""The migration has to give back exactly what was typed before the comment was escaped."""

from html import escape
from pathlib import Path

import pytest
from sqlalchemy import select, text

from alembic.script import ScriptDirectory
from src.database import Request, async_session_maker
from tests.factories import FactoryNamespace

ROOT = Path(__file__).parent.parent
migration = ScriptDirectory(ROOT / "alembic").get_revision("c7a1e5d9b243").module


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "typed",
    ['Rock & roll <fragile> "glass" isn\'t', "&lt; &amp; &#x27;", "Plain", None],
)
async def test_saved_comment_becomes_what_was_typed(
    factory: FactoryNamespace,
    typed: str | None,
) -> None:
    await factory.Request(comment=typed and escape(typed))

    async with async_session_maker() as session:
        await session.execute(text(migration.UNESCAPE_COMMENTS))
        await session.commit()
        stored = await session.scalar(select(Request.comment))

    assert stored == typed
