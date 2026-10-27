"""add google auth users

Revision ID: d0f7a2c8b4e1
Revises: b6e2a91f4c07
Create Date: 2026-10-12 22:00:00.000000

"""
from typing import Sequence, Union

from alembic import op


# revision identifiers, used by Alembic.
revision: str = "d0f7a2c8b4e1"
down_revision: Union[str, Sequence[str], None] = "b6e2a91f4c07"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    """Upgrade schema."""
    op.execute("CREATE EXTENSION IF NOT EXISTS pgcrypto")
    op.execute("""
        CREATE TABLE IF NOT EXISTS users (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            google_sub TEXT NOT NULL UNIQUE,
            email TEXT NOT NULL,
            name TEXT NULL,
            picture_url TEXT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT now(),
            updated_at TIMESTAMP NOT NULL DEFAULT now()
        )
    """)
    op.execute("""
        CREATE TABLE IF NOT EXISTS auth_sessions (
            id UUID PRIMARY KEY DEFAULT gen_random_uuid(),
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            token_hash TEXT NOT NULL UNIQUE,
            expires_at TIMESTAMP NOT NULL,
            created_at TIMESTAMP NOT NULL DEFAULT now()
        )
    """)

    for table in ("videos", "folders", "clips", "clip_libraries", "cloud_tokens"):
        op.execute(f"ALTER TABLE {table} ADD COLUMN IF NOT EXISTS user_id UUID NULL")
        op.execute(f"""
            DO $$
            BEGIN
                IF NOT EXISTS (
                    SELECT 1
                    FROM pg_constraint
                    WHERE conrelid = '{table}'::regclass
                      AND conname = 'fk_{table}_user_id_users'
                ) THEN
                    ALTER TABLE {table}
                    ADD CONSTRAINT fk_{table}_user_id_users
                    FOREIGN KEY (user_id) REFERENCES users(id) ON DELETE CASCADE;
                END IF;
            END
            $$;
        """)

    op.execute("CREATE INDEX IF NOT EXISTS ix_auth_sessions_token_hash ON auth_sessions (token_hash)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_videos_user_id_status_created_at ON videos (user_id, status, created_at DESC)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_folders_user_id ON folders (user_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_clips_user_id ON clips (user_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_clip_libraries_user_id ON clip_libraries (user_id)")
    op.execute("CREATE INDEX IF NOT EXISTS ix_cloud_tokens_user_provider ON cloud_tokens (user_id, provider)")


def downgrade() -> None:
    """Downgrade schema."""
    op.execute("DROP INDEX IF EXISTS ix_cloud_tokens_user_provider")
    op.execute("DROP INDEX IF EXISTS ix_clip_libraries_user_id")
    op.execute("DROP INDEX IF EXISTS ix_clips_user_id")
    op.execute("DROP INDEX IF EXISTS ix_folders_user_id")
    op.execute("DROP INDEX IF EXISTS ix_videos_user_id_status_created_at")
    op.execute("DROP INDEX IF EXISTS ix_auth_sessions_token_hash")

    for table in ("cloud_tokens", "clip_libraries", "clips", "folders", "videos"):
        op.execute(f"ALTER TABLE {table} DROP CONSTRAINT IF EXISTS fk_{table}_user_id_users")
        op.execute(f"ALTER TABLE {table} DROP COLUMN IF EXISTS user_id")

    op.execute("DROP TABLE IF EXISTS auth_sessions")
    op.execute("DROP TABLE IF EXISTS users")
