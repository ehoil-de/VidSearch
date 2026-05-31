"""add clip library selection reason

Revision ID: b6e2a91f4c07
Revises: a4f1c8d2e903
Create Date: 2026-05-30 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "b6e2a91f4c07"
down_revision: Union[str, Sequence[str], None] = "a4f1c8d2e903"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("ALTER TABLE clip_libraries ADD COLUMN IF NOT EXISTS selection_reason TEXT NULL")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("ALTER TABLE clip_libraries DROP COLUMN IF EXISTS selection_reason")
