"""soft discard of documents (plan 0008 BE2)

Adds the nullable ``documents.discarded_at``. NULL means the document is live;
nothing is backfilled and nothing is ever hard-deleted (ADR-0022).

Downgrade drops the column, so discarded documents show up again.

Revision ID: b3f7a9d21c84
Revises: a8c4e1f6b250
Create Date: 2026-11-30 20:00:00
"""
from __future__ import annotations

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

# revision identifiers, used by Alembic.
revision: str = 'b3f7a9d21c84'
down_revision: Union[str, None] = 'a8c4e1f6b250'
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column('documents',
                  sa.Column('discarded_at', sa.DateTime(timezone=True)))


def downgrade() -> None:
    op.drop_column('documents', 'discarded_at')
