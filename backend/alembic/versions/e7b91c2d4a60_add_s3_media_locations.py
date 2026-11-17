"""add s3 media locations"""

from alembic import op
import sqlalchemy as sa

revision = "e7b91c2d4a60"
down_revision = "d0f7a2c8b4e1"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("videos", sa.Column("storage_bucket", sa.Text(), nullable=True))
    op.add_column("videos", sa.Column("source_object_key", sa.Text(), nullable=True))
    op.add_column("videos", sa.Column("thumbnail_object_key", sa.Text(), nullable=True))


def downgrade() -> None:
    op.drop_column("videos", "thumbnail_object_key")
    op.drop_column("videos", "source_object_key")
    op.drop_column("videos", "storage_bucket")
