import os
from dataclasses import dataclass

from sqlalchemy import select, text

from backend.db.models import SearchDocument, Video
from backend.search import embeddings


@dataclass(frozen=True)
class SemanticHit:
    video_id: object
    segment_id: object | None
    kind: str
    similarity: float


def scope(user_id, folder_id, folder_uuid):
    conditions = [Video.user_id == user_id, Video.status == "completed", SearchDocument.user_id == user_id,
                  SearchDocument.state == "ready", SearchDocument.embedding.is_not(None), SearchDocument.model == embeddings.model_name()]
    if folder_id == "unfiled":
        conditions.append(Video.folder_id.is_(None))
    elif folder_uuid is not None:
        conditions.append(Video.folder_id == folder_uuid)
    return conditions


async def semantic_hits(db, user_id, query, folder_id, folder_uuid):
    conditions = scope(user_id, folder_id, folder_uuid)
    eligible = (await db.execute(select(SearchDocument.id).join(Video, Video.id == SearchDocument.video_id).where(*conditions).limit(1))).scalar_one_or_none()
    if eligible is None:
        return []
    vector = await embeddings.query_vector(user_id, query)
    # フィルター後の候補が不足しないよう pgvector 0.8+ の反復走査を使う。
    await db.execute(text("SET LOCAL hnsw.iterative_scan = 'strict_order'"))
    distance = SearchDocument.embedding.cosine_distance(vector)
    minimum = float(os.getenv("SEARCH_MIN_SIMILARITY", "0.35"))
    if not 0 <= minimum <= 1:
        raise embeddings.EmbeddingError("検索類似度の設定が正しくありません。")
    rows = (await db.execute(select(SearchDocument.video_id, SearchDocument.segment_id, SearchDocument.kind, distance.label("distance"))
                            .join(Video, Video.id == SearchDocument.video_id).where(*conditions)
                            .order_by(distance).limit(100))).all()
    return [SemanticHit(row.video_id, row.segment_id, row.kind, 1 - float(row.distance)) for row in rows if row.distance is not None and 1 - float(row.distance) >= minimum]


def fuse_ranks(keyword_ids, semantic_ids):
    scores = {}
    for ranking in (keyword_ids, semantic_ids):
        for rank, video_id in enumerate(dict.fromkeys(ranking), 1):
            scores[video_id] = scores.get(video_id, 0.0) + 1.0 / (60 + rank)
    return scores
