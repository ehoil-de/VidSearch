"""Add segment review status and revision history."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision = "h5c1d9e3f702"
down_revision = "g3d8e6a12c90"
branch_labels = None
depends_on = None


def upgrade():
    # 기존 세그먼트는 모두 모델이 만든 자동 라벨(auto) 상태로 시작한다.
    op.add_column("segments", sa.Column("review_status", sa.Text(), nullable=False, server_default="auto"))
    op.add_column("segments", sa.Column("reviewed_at", sa.DateTime()))
    op.create_check_constraint("ck_segments_review_status", "segments", "review_status IN ('auto', 'edited', 'approved')")
    op.create_table(
        "segment_revisions",
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("segment_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("segments.id", ondelete="CASCADE"), nullable=False),
        sa.Column("video_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("videos.id", ondelete="CASCADE"), nullable=False),
        sa.Column("user_id", postgresql.UUID(as_uuid=True), sa.ForeignKey("users.id", ondelete="SET NULL")),
        sa.Column("action", sa.Text(), nullable=False),
        sa.Column("before_text", sa.Text(), nullable=False),
        sa.Column("after_text", sa.Text(), nullable=False),
        sa.Column("before_status", sa.Text(), nullable=False),
        sa.Column("after_status", sa.Text(), nullable=False),
        sa.Column("created_at", sa.DateTime(), nullable=False, server_default=sa.func.now()),
        sa.CheckConstraint("action IN ('edit', 'approve', 'revert')", name="ck_segment_revisions_action"),
    )
    op.create_index("ix_segment_revisions_segment_created", "segment_revisions", ["segment_id", "created_at"])
    op.create_index("ix_segment_revisions_video_id", "segment_revisions", ["video_id"])


def downgrade():
    op.drop_index("ix_segment_revisions_video_id", table_name="segment_revisions")
    op.drop_index("ix_segment_revisions_segment_created", table_name="segment_revisions")
    op.drop_table("segment_revisions")
    op.drop_constraint("ck_segments_review_status", "segments", type_="check")
    op.drop_column("segments", "reviewed_at")
    op.drop_column("segments", "review_status")
