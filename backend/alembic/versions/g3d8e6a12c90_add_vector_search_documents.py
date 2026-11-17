"""Add tenant-scoped, retryable vector search documents."""

from alembic import op

revision = "g3d8e6a12c90"
down_revision = "f2a8c91d6b30"
branch_labels = None
depends_on = None


def upgrade():
    op.execute("CREATE EXTENSION IF NOT EXISTS vector")
    op.execute("""
        CREATE TABLE search_documents (
            id UUID PRIMARY KEY,
            video_id UUID NOT NULL REFERENCES videos(id) ON DELETE CASCADE,
            user_id UUID NOT NULL REFERENCES users(id) ON DELETE CASCADE,
            segment_id UUID REFERENCES segments(id) ON DELETE CASCADE,
            kind TEXT NOT NULL,
            source_key TEXT NOT NULL,
            content TEXT NOT NULL,
            content_hash TEXT NOT NULL,
            model TEXT NOT NULL,
            embedding vector(1536),
            state TEXT NOT NULL,
            attempts INTEGER NOT NULL,
            available_at TIMESTAMP NOT NULL,
            lease_token UUID,
            lease_expires_at TIMESTAMP,
            last_error TEXT,
            created_at TIMESTAMP NOT NULL,
            updated_at TIMESTAMP NOT NULL,
            CONSTRAINT uq_search_documents_source UNIQUE (video_id, source_key)
        )
    """)
    op.execute("CREATE INDEX ix_search_documents_video_id ON search_documents (video_id)")
    op.execute("CREATE INDEX ix_search_documents_state ON search_documents (state)")
    op.execute("""
        CREATE INDEX ix_search_documents_cosine
        ON search_documents USING hnsw (embedding vector_cosine_ops)
        WHERE state = 'ready' AND embedding IS NOT NULL
    """)


def downgrade():
    op.execute("DROP INDEX IF EXISTS ix_search_documents_cosine")
    op.execute("DROP INDEX IF EXISTS ix_search_documents_state")
    op.execute("DROP INDEX IF EXISTS ix_search_documents_video_id")
    op.execute("DROP TABLE IF EXISTS search_documents")
