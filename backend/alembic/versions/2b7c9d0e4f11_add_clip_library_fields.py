"""add clip library fields

Revision ID: 2b7c9d0e4f11
Revises: 1f4b6c2d9a10
Create Date: 2026-05-29 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa


# revision identifiers, used by Alembic.
revision: str = "2b7c9d0e4f11"
down_revision: Union[str, Sequence[str], None] = "1f4b6c2d9a10"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.add_column("clips", sa.Column("transcript_text", sa.Text(), nullable=True))
    op.add_column("clips", sa.Column("title", sa.Text(), nullable=True))
    op.add_column("clips", sa.Column("description", sa.Text(), nullable=True))
    op.add_column("clips", sa.Column("keywords", sa.ARRAY(sa.Text()), nullable=True))
    op.add_column("clips", sa.Column("generation_source", sa.Text(), nullable=True))
    op.add_column("clips", sa.Column("generated_at", sa.DateTime(), nullable=True))


def downgrade() -> None:
    """Downgrade schema."""
    op.drop_column("clips", "generated_at")
    op.drop_column("clips", "generation_source")
    op.drop_column("clips", "keywords")
    op.drop_column("clips", "description")
    op.drop_column("clips", "title")
    op.drop_column("clips", "transcript_text")
