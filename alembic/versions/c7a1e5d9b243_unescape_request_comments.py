"""unescape request comments

Request comments used to be saved HTML-escaped. They are now saved as typed.

Revision ID: c7a1e5d9b243
Revises: 11e6a7c91f34
"""

from typing import Sequence, Union

import sqlalchemy as sa

from alembic import op

revision: str = "c7a1e5d9b243"
down_revision: Union[str, None] = "11e6a7c91f34"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None

# The reverse of html.escape(). "&amp;" goes last, so that a typed "&lt;" stays as it is.
UNESCAPE_COMMENTS = """
UPDATE requests
SET comment = replace(replace(replace(replace(replace(
    comment, '&lt;', '<'), '&gt;', '>'), '&quot;', '"'), '&#x27;', ''''), '&amp;', '&')
WHERE comment LIKE '%&%'
"""


def upgrade() -> None:
    op.execute(sa.text(UNESCAPE_COMMENTS))


def downgrade() -> None:
    """Keep the comments as typed: the older code shows them correctly."""
