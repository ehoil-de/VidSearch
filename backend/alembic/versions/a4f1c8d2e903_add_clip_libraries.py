"""add clip libraries

Revision ID: a4f1c8d2e903
Revises: 9a3d7e5b8c20
Create Date: 2026-05-30 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "a4f1c8d2e903"
down_revision: Union[str, Sequence[str], None] = "9a3d7e5b8c20"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    op.execute("""
        CREATE TABLE IF NOT EXISTS clip_libraries (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            folder_id UUID NULL,
            title TEXT NOT NULL,
            description TEXT NULL,
            keywords TEXT[] NULL,
            generation_source TEXT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT now(),
            updated_at TIMESTAMP NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS clip_library_items (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            library_id UUID NOT NULL,
            video_id UUID NOT NULL,
            position INTEGER NOT NULL DEFAULT 0,
            start_time DOUBLE PRECISION NOT NULL,
            end_time DOUBLE PRECISION NOT NULL,
            transcript_text TEXT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint c
                JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
                WHERE c.conrelid = 'clip_libraries'::regclass
                  AND c.contype = 'f'
                  AND a.attname = 'folder_id'
            ) THEN
                ALTER TABLE clip_libraries
                ADD CONSTRAINT fk_clip_libraries_folder_id_folders
                FOREIGN KEY (folder_id) REFERENCES folders(id) ON DELETE SET NULL;
            END IF;
        END
        $$;
    """)
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint
                WHERE conrelid = 'clip_library_items'::regclass
                  AND conname = 'fk_clip_library_items_library_id_clip_libraries'
            ) THEN
                ALTER TABLE clip_library_items
                ADD CONSTRAINT fk_clip_library_items_library_id_clip_libraries
                FOREIGN KEY (library_id) REFERENCES clip_libraries(id) ON DELETE CASCADE;
            END IF;
        END
        $$;
    """)
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint
                WHERE conrelid = 'clip_library_items'::regclass
                  AND conname = 'fk_clip_library_items_video_id_videos'
            ) THEN
                ALTER TABLE clip_library_items
                ADD CONSTRAINT fk_clip_library_items_video_id_videos
                FOREIGN KEY (video_id) REFERENCES videos(id) ON DELETE CASCADE;
            END IF;
        END
        $$;
    """)
    op.execute("CREATE INDEX IF NOT EXISTS ix_clip_libraries_folder_id_created_at ON clip_libraries (folder_id, created_at DESC)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_clip_library_items_library_id_position ON clip_library_items (library_id, position)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_clip_library_items_video_id ON clip_library_items (video_id)")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP INDEX IF EXISTS ix_clip_library_items_video_id")
    op.execute("DROP INDEX IF EXISTS ix_clip_library_items_library_id_position")
    op.execute("DROP INDEX IF EXISTS ix_clip_libraries_folder_id_created_at")
    op.execute("DROP TABLE IF EXISTS clip_library_items")
    op.execute("DROP TABLE IF EXISTS clip_libraries")
