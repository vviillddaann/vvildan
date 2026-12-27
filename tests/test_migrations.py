"""Two branches can each add a migration on the same head, and then `api` does not start."""

from pathlib import Path

from alembic.script import ScriptDirectory

ROOT = Path(__file__).parents[1]


def test_migrations_have_one_head():
    heads = ScriptDirectory(ROOT / "alembic").get_heads()

    assert len(heads) == 1, f"Several heads: {heads}. Join them with `alembic merge heads`."
