"""add folders

Revision ID: 9a3d7e5b8c20
Revises: 2b7c9d0e4f11
Create Date: 2026-05-30 00:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "9a3d7e5b8c20"
down_revision: Union[str, Sequence[str], None] = "2b7c9d0e4f11"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    op.execute("""
        CREATE TABLE IF NOT EXISTS folders (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            name TEXT NOT NULL,
            parent_id UUID NULL,
            sort_order INTEGER NOT NULL DEFAULT 0,
            created_at TIMESTAMP NOT NULL DEFAULT now(),
            updated_at TIMESTAMP NOT NULL DEFAULT now()
        )
    """)
    op.execute("ALTER TABLE folders ALTER COLUMN id SET DEFAULT gen_random_uuid()")
    op.execute("ALTER TABLE folders ALTER COLUMN sort_order SET DEFAULT 0")
    op.execute("UPDATE folders SET created_at = now() WHERE created_at IS NULL")
    op.execute("UPDATE folders SET updated_at = now() WHERE updated_at IS NULL")
    op.execute("ALTER TABLE folders ALTER COLUMN created_at SET NOT NULL")
    op.execute("ALTER TABLE folders ALTER COLUMN updated_at SET NOT NULL")

    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint c
                JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
                WHERE c.conrelid = 'folders'::regclass
                  AND c.contype = 'f'
                  AND a.attname = 'parent_id'
            ) THEN
                ALTER TABLE folders
                ADD CONSTRAINT fk_folders_parent_id_folders
                FOREIGN KEY (parent_id) REFERENCES folders(id) ON DELETE CASCADE;
            END IF;
        END
        $$;
    """)

    op.execute("""
        ALTER TABLE videos
        ADD COLUMN IF NOT EXISTS folder_id UUID NULL
    """)
    op.execute("""
        ALTER TABLE clips
        ADD COLUMN IF NOT EXISTS folder_id UUID NULL
    """)
    op.execute("""
        DO $$
        BEGIN
            IF NOT EXISTS (
                SELECT 1
                FROM pg_constraint c
                JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
                WHERE c.conrelid = 'videos'::regclass
                  AND c.contype = 'f'
                  AND a.attname = 'folder_id'
            ) THEN
                ALTER TABLE videos
                ADD CONSTRAINT fk_videos_folder_id_folders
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
                FROM pg_constraint c
                JOIN pg_attribute a ON a.attrelid = c.conrelid AND a.attnum = ANY(c.conkey)
                WHERE c.conrelid = 'clips'::regclass
                  AND c.contype = 'f'
                  AND a.attname = 'folder_id'
            ) THEN
                ALTER TABLE clips
                ADD CONSTRAINT fk_clips_folder_id_folders
                FOREIGN KEY (folder_id) REFERENCES folders(id) ON DELETE SET NULL;
            END IF;
        END
        $$;
    """)

    op.execute("CREATE INDEX IF NOT EXISTS ix_folders_parent_id_sort_order ON folders (parent_id, sort_order, name)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_videos_folder_id_created_at ON videos (folder_id, created_at DESC)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_clips_folder_id_created_at ON clips (folder_id, created_at DESC)")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP INDEX IF EXISTS ix_clips_folder_id_created_at")
    op.execute("DROP INDEX IF EXISTS ix_videos_folder_id_created_at")
    op.execute("DROP INDEX IF EXISTS ix_folders_parent_id_sort_order")
    op.execute("ALTER TABLE clips DROP COLUMN IF EXISTS folder_id")
    op.execute("ALTER TABLE videos DROP COLUMN IF EXISTS folder_id")
    op.execute("DROP TABLE IF EXISTS folders")
