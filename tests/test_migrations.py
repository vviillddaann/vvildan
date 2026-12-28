"""Two branches can each add a migration on the same head, and then `api` does not start."""

import re
from pathlib import Path

from alembic.script import ScriptDirectory

ROOT = Path(__file__).parents[1]


def test_migrations_have_one_head():
    heads = ScriptDirectory(ROOT / "alembic").get_heads()

    assert len(heads) == 1, f"Several heads: {heads}. Join them with `alembic merge heads`."


def test_migrations_add_no_users():
    """A user written into a migration is personal data in a public repository."""
    inserts_user = re.compile(r"insert\s+into\s+users\b", re.IGNORECASE)

    found = [
        path.name
        for path in (ROOT / "alembic" / "versions").glob("*.py")
        if inserts_user.search(path.read_text())
    ]

    assert not found
