"""전사 검수·내보내기 API.

Whisper·LLM이 만든 전사 세그먼트를 자동 라벨(auto)로 보고, 사람이 수정(edited)하거나
확인(approved)하는 검수 흐름을 제공한다. 모든 변경은 segment_revisions에 이력으로 남긴다.
검수한 결과는 자막(SRT·VTT)이나 학습용 JSON 데이터셋으로 내보낼 수 있다.
"""

import asyncio
import json
import logging
import uuid
from datetime import datetime
from pathlib import Path
from typing import Literal
from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response
from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.auth import require_user
from backend.db.database import get_db
from backend.db.models import Segment, SegmentRevision, Summary, User, Video
from backend.search import embeddings, indexing

router = APIRouter()
logger = logging.getLogger(__name__)

MAX_SEGMENT_TEXT = 5000
REVIEW_STATUSES = ("auto", "edited", "approved")


class SegmentEdit(BaseModel):
    text: str
    # 편집을 시작할 때 본 텍스트. 그 사이 다른 곳에서 바뀌었으면 덮어쓰지 않고 409를 돌려준다.
    base_text: str | None = None


def utcnow() -> datetime:
    return datetime.utcnow()


def serialize_segment(segment: Segment) -> dict:
    return {
        "id": segment.index,
        "start": segment.start_time,
        "end": segment.end_time,
        "text": segment.text,
        "review_status": segment.review_status or "auto",
        "reviewed_at": segment.reviewed_at.isoformat() if segment.reviewed_at else None,
    }


def review_counts(segments: list[Segment]) -> dict:
    counts = {status: 0 for status in REVIEW_STATUSES}
    for segment in segments:
        counts[segment.review_status or "auto"] += 1
    return {"total": len(segments), **counts}


def serialize_revision(revision: SegmentRevision) -> dict:
    return {
        "id": str(revision.id),
        "action": revision.action,
        "before_text": revision.before_text,
        "after_text": revision.after_text,
        "before_status": revision.before_status,
        "after_status": revision.after_status,
        "user_id": str(revision.user_id) if revision.user_id else None,
        "created_at": revision.created_at.isoformat() if revision.created_at else None,
    }


async def owned_completed_video(db: AsyncSession, video_id: str, user: User) -> Video:
    try:
        video_uuid = uuid.UUID(video_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")
    video = await db.get(Video, video_uuid)
    if not video or video.user_id != user.id:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")
    if video.status != "completed":
        raise HTTPException(status_code=409, detail="분석이 끝난 영상만 검수할 수 있습니다.")
    return video


async def locked_segment(db: AsyncSession, video: Video, index: int) -> Segment:
    segment = (await db.execute(
        select(Segment).where(Segment.video_id == video.id, Segment.index == index).with_for_update()
    )).scalar_one_or_none()
    if segment is None:
        raise HTTPException(status_code=404, detail="세그먼트를 찾을 수 없습니다.")
    return segment


async def video_segments(db: AsyncSession, video: Video) -> list[Segment]:
    return list((await db.execute(select(Segment).where(Segment.video_id == video.id).order_by(Segment.index))).scalars())


async def model_originals(db: AsyncSession, video_ids: list[uuid.UUID]) -> dict[uuid.UUID, str]:
    """세그먼트별 모델 원문. 첫 변경 이력의 before_text이며, 이력이 없으면 현재 텍스트가 곧 원문이다."""
    if not video_ids:
        return {}
    revisions = (await db.execute(
        select(SegmentRevision).where(SegmentRevision.video_id.in_(video_ids)).order_by(SegmentRevision.created_at, SegmentRevision.id)
    )).scalars()
    originals: dict[uuid.UUID, str] = {}
    for revision in revisions:
        originals.setdefault(revision.segment_id, revision.before_text)
    return originals


def record(db: AsyncSession, segment: Segment, user: User, action: str, after_text: str, after_status: str) -> None:
    db.add(SegmentRevision(
        segment_id=segment.id, video_id=segment.video_id, user_id=user.id, action=action,
        before_text=segment.text, after_text=after_text, before_status=segment.review_status or "auto", after_status=after_status,
    ))
    segment.text, segment.review_status, segment.reviewed_at = after_text, after_status, utcnow()


async def commit_text_change(db: AsyncSession, video: Video) -> list[Segment]:
    """세그먼트 텍스트가 바뀌면 전체 텍스트와 검색 문서를 같은 트랜잭션에서 맞춘다."""
    await db.flush()
    segments = await video_segments(db, video)
    video.full_text = "\n".join(segment.text.strip() for segment in segments if segment.text.strip())
    reindex = embeddings.enabled()
    if reindex:
        await indexing.sync_video_documents(db, video)
    await db.commit()
    if reindex:
        try:
            asyncio.create_task(indexing.index_pending(video_id=video.id))
        except Exception:
            logger.warning("embedding refresh was not scheduled for video %s", video.id, exc_info=True)
    return segments


def response(segment: Segment, segments: list[Segment]) -> dict:
    return {"segment": serialize_segment(segment), "review": review_counts(segments)}


@router.patch("/videos/{video_id}/segments/{index}")
async def edit_segment(video_id: str, index: int, payload: SegmentEdit, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    text = payload.text.strip()
    if not text:
        raise HTTPException(status_code=400, detail="세그먼트 텍스트를 입력하세요.")
    if len(text) > MAX_SEGMENT_TEXT:
        raise HTTPException(status_code=400, detail=f"세그먼트 텍스트는 {MAX_SEGMENT_TEXT}자 이하여야 합니다.")
    video = await owned_completed_video(db, video_id, user)
    segment = await locked_segment(db, video, index)
    if payload.base_text is not None and payload.base_text.strip() != segment.text.strip():
        raise HTTPException(status_code=409, detail="다른 곳에서 먼저 수정된 세그먼트입니다. 새로고침 후 다시 시도하세요.")
    if text == segment.text.strip():
        return response(segment, await video_segments(db, video))
    record(db, segment, user, "edit", text, "edited")
    segments = await commit_text_change(db, video)
    return response(segment, segments)


@router.post("/videos/{video_id}/segments/{index}/approve")
async def approve_segment(video_id: str, index: int, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    video = await owned_completed_video(db, video_id, user)
    segment = await locked_segment(db, video, index)
    if segment.review_status != "approved":
        record(db, segment, user, "approve", segment.text, "approved")
        await db.commit()
    return response(segment, await video_segments(db, video))


@router.post("/videos/{video_id}/segments/{index}/revert")
async def revert_segment(video_id: str, index: int, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    """모델이 처음 만든 텍스트로 되돌리고 상태를 auto로 돌린다. 되돌린 기록도 이력에 남는다."""
    video = await owned_completed_video(db, video_id, user)
    segment = await locked_segment(db, video, index)
    first = (await db.execute(
        select(SegmentRevision).where(SegmentRevision.segment_id == segment.id).order_by(SegmentRevision.created_at, SegmentRevision.id).limit(1)
    )).scalar_one_or_none()
    if first is None:
        return response(segment, await video_segments(db, video))
    original = first.before_text
    if segment.text == original and segment.review_status == "auto":
        return response(segment, await video_segments(db, video))
    text_changed = segment.text != original
    record(db, segment, user, "revert", original, "auto")
    segment.reviewed_at = None
    if text_changed:
        segments = await commit_text_change(db, video)
    else:
        await db.commit()
        segments = await video_segments(db, video)
    return response(segment, segments)


@router.get("/videos/{video_id}/segments/{index}/revisions")
async def list_segment_revisions(video_id: str, index: int, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    video = await owned_completed_video(db, video_id, user)
    segment = (await db.execute(select(Segment).where(Segment.video_id == video.id, Segment.index == index))).scalar_one_or_none()
    if segment is None:
        raise HTTPException(status_code=404, detail="세그먼트를 찾을 수 없습니다.")
    revisions = (await db.execute(
        select(SegmentRevision).where(SegmentRevision.segment_id == segment.id).order_by(SegmentRevision.created_at.desc(), SegmentRevision.id)
    )).scalars().all()
    return {"segment": serialize_segment(segment), "revisions": [serialize_revision(revision) for revision in revisions]}


# ── 내보내기 ──────────────────────────────────────────────

DATASET_SCHEMA = "vidsearch.transcript.v1"
EXPORT_MEDIA_TYPES = {
    "srt": "application/x-subrip; charset=utf-8",
    "vtt": "text/vtt; charset=utf-8",
    "json": "application/json; charset=utf-8",
}


def format_timestamp(seconds: float, separator: str) -> str:
    milliseconds = max(0, round(seconds * 1000))
    hours, rest = divmod(milliseconds, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, millis = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{separator}{millis:03d}"


def cue_text(text: str) -> str:
    """자막 큐 안에서 빈 줄과 '-->'는 형식을 깨뜨리므로 정리한다."""
    lines = [line.strip() for line in text.replace("-->", "->").splitlines()]
    return "\n".join(line for line in lines if line)


def format_srt(segments: list[Segment]) -> str:
    blocks = []
    for number, segment in enumerate(segments, start=1):
        start, end = format_timestamp(segment.start_time, ","), format_timestamp(segment.end_time, ",")
        blocks.append(f"{number}\n{start} --> {end}\n{cue_text(segment.text)}\n")
    return "\n".join(blocks)


def format_vtt(segments: list[Segment]) -> str:
    blocks = ["WEBVTT\n"]
    for segment in segments:
        start, end = format_timestamp(segment.start_time, "."), format_timestamp(segment.end_time, ".")
        blocks.append(f"{segment.index}\n{start} --> {end}\n{cue_text(segment.text)}\n")
    return "\n".join(blocks)


def build_dataset(video: Video, summary: Summary | None, segments: list[Segment], all_segments: list[Segment], originals: dict[uuid.UUID, str], approved_only: bool) -> dict:
    """사람이 검수한 라벨과 모델 원본을 함께 담은 학습·평가용 데이터셋."""
    return {
        "schema": DATASET_SCHEMA,
        "exported_at": utcnow().isoformat() + "Z",
        "video": {
            "id": str(video.id),
            "filename": video.filename,
            "duration": video.duration,
            "language": video.language,
            "width": video.width,
            "height": video.height,
        },
        "annotations": {
            "summary": summary.summary if summary else None,
            "keywords": (summary.keywords or []) if summary else [],
            "mvk": (summary.mvk or []) if summary else [],
        },
        "review": {**review_counts(all_segments), "approved_only": approved_only},
        "segments": [
            {
                "index": segment.index,
                "start": segment.start_time,
                "end": segment.end_time,
                "text": segment.text,
                "review_status": segment.review_status or "auto",
                "reviewed_at": segment.reviewed_at.isoformat() if segment.reviewed_at else None,
                # 사람이 고친 구간은 모델이 처음 만든 텍스트도 남겨 모델 오류 분석에 쓸 수 있게 한다.
                "model_text": originals.get(segment.id, segment.text),
            }
            for segment in segments
        ],
    }


def content_disposition(filename: str, extension: str) -> str:
    """한글 파일명은 RFC 5987(filename*)로, 구형 클라이언트용 ASCII 이름도 함께 보낸다."""
    stem = Path(filename).stem or "transcript"
    ascii_stem = "".join(char if char.isascii() and (char.isalnum() or char in "-_.") else "_" for char in stem).strip("._") or "transcript"
    return f"attachment; filename=\"{ascii_stem}.{extension}\"; filename*=UTF-8''{quote(f'{stem}.{extension}')}"


@router.get("/videos/{video_id}/export")
async def export_transcript(
    video_id: str,
    format: Literal["srt", "vtt", "json"] = "srt",
    approved_only: bool = False,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_user),
):
    video = await owned_completed_video(db, video_id, user)
    all_segments = await video_segments(db, video)
    segments = [segment for segment in all_segments if not approved_only or segment.review_status == "approved"]
    if format == "srt":
        body = format_srt(segments)
    elif format == "vtt":
        body = format_vtt(segments)
    else:
        summary = (await db.execute(select(Summary).where(Summary.video_id == video.id))).scalar_one_or_none()
        originals = await model_originals(db, [video.id])
        body = json.dumps(build_dataset(video, summary, segments, all_segments, originals, approved_only), ensure_ascii=False, indent=2)
    return Response(
        content=body,
        media_type=EXPORT_MEDIA_TYPES[format],
        headers={"Content-Disposition": content_disposition(video.filename, format), "Cache-Control": "private, no-store"},
    )
