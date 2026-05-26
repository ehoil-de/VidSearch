"""add query indexes

Revision ID: 1f4b6c2d9a10
Revises: 8e312c8452ab
Create Date: 2026-05-26 22:40:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "1f4b6c2d9a10"
down_revision: Union[str, Sequence[str], None] = "8e312c8452ab"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    op.execute("CREATE INDEX IF NOT EXISTS ix_videos_status_created_at ON videos (status, created_at DESC)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_segments_video_id_index ON segments (video_id, index)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_summaries_video_id ON summaries (video_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_videos_filename_trgm ON videos USING gin (filename gin_trgm_ops)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_segments_text_trgm ON segments USING gin (text gin_trgm_ops)")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP INDEX IF EXISTS ix_segments_text_trgm")
    op.execute("DROP INDEX IF EXISTS ix_videos_filename_trgm")
    op.execute("DROP INDEX IF EXISTS ix_summaries_video_id")
    op.execute("DROP INDEX IF EXISTS ix_segments_video_id_index")
    op.execute("DROP INDEX IF EXISTS ix_videos_status_created_at")
