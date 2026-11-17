import asyncio
import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select

from backend.db.database import AsyncSessionLocal
from backend.db.models import SearchDocument, Segment, Summary, Video
from backend.search import embeddings

logger = logging.getLogger(__name__)


def now():
    return datetime.now(UTC).replace(tzinfo=None)


async def sync_video_documents(db, video, *, retry_errors=False):
    """同じトランザクションで分析結果と検索原稿を保存する。外部 API は呼ばない。"""
    if video.user_id is None:
        return 0
    await db.flush()
    current = (await db.execute(select(Video).where(Video.id == video.id, Video.user_id == video.user_id, Video.status == "completed").with_for_update())).scalar_one_or_none()
    if current is None:
        return 0
    segments = (await db.execute(select(Segment).where(Segment.video_id == video.id).order_by(Segment.index))).scalars().all()
    summary = (await db.execute(select(Summary).where(Summary.video_id == video.id))).scalar_one_or_none()
    existing = {row.source_key: row for row in (await db.execute(select(SearchDocument).where(SearchDocument.video_id == video.id))).scalars()}
    sources = [("segment", str(segment.id), segment.id, f"{video.filename}\n{segment.text}") for segment in segments if segment.text.strip()]
    metadata = [video.filename]
    if summary:
        metadata += [summary.summary, " ".join(summary.keywords or []), " ".join(summary.mvk or [])]
    sources.append(("summary" if summary else "filename", "metadata", None, "\n".join(part for part in metadata if part)))
    changed = 0
    for kind, source, segment_id, content in sources:
        for index, chunk in enumerate(embeddings.split_text(content)):
            key = f"{source}:{index}"
            digest = hashlib.sha256(f"{kind}\0{embeddings.model_name()}\0{chunk}".encode()).hexdigest()
            row = existing.pop(key, None)
            if row and row.content_hash == digest and row.user_id == video.user_id and not (retry_errors and row.state == "error"):
                continue
            if row is None:
                row = SearchDocument(id=uuid.uuid4(), video_id=video.id, source_key=key)
                db.add(row)
            row.user_id, row.segment_id, row.kind = video.user_id, segment_id, kind
            row.content, row.content_hash, row.model = chunk, digest, embeddings.model_name()
            row.embedding, row.state, row.attempts = None, "pending", 0
            row.available_at, row.lease_token, row.lease_expires_at, row.last_error = now(), None, None, None
            changed += 1
    for obsolete in existing.values():
        await db.delete(obsolete)
    return changed


async def index_pending(*, video_id=None):
    if not embeddings.provider_ready():
        return {"claimed": 0, "ready": 0, "tokens": 0}
    token = uuid.uuid4()
    async with AsyncSessionLocal() as db:
        statement = select(SearchDocument).join(Video, Video.id == SearchDocument.video_id).where(
            Video.user_id == SearchDocument.user_id, Video.status == "completed",
            SearchDocument.model == embeddings.model_name(), SearchDocument.attempts < 3,
            or_((SearchDocument.state == "pending") & (SearchDocument.available_at <= now()), (SearchDocument.state == "processing") & (SearchDocument.lease_expires_at <= now())),
        ).order_by(SearchDocument.created_at, SearchDocument.id).limit(embeddings.BATCH_SIZE).with_for_update(of=SearchDocument, skip_locked=True)
        if video_id:
            statement = statement.where(SearchDocument.video_id == video_id)
        rows = (await db.execute(statement)).scalars().all()
        claims = []
        for row in rows:
            row.state, row.lease_token = "processing", token
            row.attempts += 1
            row.lease_expires_at = now() + timedelta(seconds=180)
            claims.append((row.id, row.user_id, row.content_hash, row.content))
        await db.commit()
    if not claims:
        return {"claimed": 0, "ready": 0, "tokens": 0}
    failure, result = None, None
    try:
        result = await embeddings.embed_texts([claim[3] for claim in claims])
    except embeddings.EmbeddingError as exc:
        failure = str(exc)
    ready = 0
    async with AsyncSessionLocal() as db:
        for index, (document_id, owner, digest, _) in enumerate(claims):
            row = (await db.execute(select(SearchDocument).join(Video, Video.id == SearchDocument.video_id).where(
                SearchDocument.id == document_id, SearchDocument.user_id == owner, Video.user_id == owner,
                Video.status == "completed", SearchDocument.content_hash == digest,
                SearchDocument.state == "processing", SearchDocument.lease_token == token, SearchDocument.lease_expires_at > now(),
            ).with_for_update(of=SearchDocument))).scalar_one_or_none()
            if row is None:
                continue
            if failure:
                row.state = "error" if row.attempts >= 3 else "pending"
                row.available_at, row.last_error = now() + timedelta(seconds=30 * row.attempts), failure
            else:
                row.embedding, row.state, row.last_error = result.vectors[index], "ready", None
                ready += 1
            row.lease_token, row.lease_expires_at = None, None
        await db.commit()
    tokens = result.tokens if result else 0
    logger.info("embedding_batch claimed=%d ready=%d tokens=%d", len(claims), ready, tokens)
    return {"claimed": len(claims), "ready": ready, "tokens": tokens}


async def run():
    from backend.db.database import engine
    try:
        while (await index_pending())["claimed"]:
            await asyncio.sleep(0)
    finally:
        await engine.dispose()


if __name__ == "__main__":
    asyncio.run(run())
