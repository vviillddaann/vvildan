"""empty revision

Changes nothing. It stays because databases and the next migration refer to its id.

Revision ID: 7d9ab3c1f2e4
Revises: f81445165daa
Create Date: 2026-08-16 00:00:00.000000

"""
from typing import Sequence, Union

# revision identifiers, used by Alembic.
revision: str = "7d9ab3c1f2e4"
down_revision: Union[str, None] = "f81445165daa"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    pass


def downgrade() -> None:
    pass
