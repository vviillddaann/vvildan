"""add user email and make tg_id optional

A user can be reached by email when the bot cannot write to them. The downgrade fails while a
user has no tg_id: removing or filling such rows is left to a person.

Revision ID: 3b9f1c7d2e58
Revises: 07fbfe38b82a
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "3b9f1c7d2e58"
down_revision: Union[str, None] = "07fbfe38b82a"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("users", sa.Column("email", sa.String(254), nullable=True))
    op.alter_column("users", "tg_id", existing_type=sa.BigInteger(), nullable=True)


def downgrade() -> None:
    op.alter_column("users", "tg_id", existing_type=sa.BigInteger(), nullable=False)
    op.drop_column("users", "email")
