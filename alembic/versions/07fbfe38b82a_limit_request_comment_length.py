"""limit request comment length

The model and the web API limit a comment to 512 characters, but the column had no limit.
If a comment is already longer, PostgreSQL refuses the change and every row stays as it is:
cutting users' text is left to a person.

Revision ID: 07fbfe38b82a
Revises: c7a1e5d9b243
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "07fbfe38b82a"
down_revision: Union[str, None] = "c7a1e5d9b243"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.alter_column("requests", "comment", existing_type=sa.String(), type_=sa.String(512))


def downgrade() -> None:
    op.alter_column("requests", "comment", existing_type=sa.String(512), type_=sa.String())
