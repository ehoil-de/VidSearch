"""검수 결과로 모델 전사 품질을 측정한다.

사람이 확인한 구간(edited·approved)만 대상으로, 모델이 처음 만든 텍스트와 사람이 확정한
텍스트를 비교한다. 아직 검수하지 않은 auto 구간은 정답을 알 수 없으므로 제외한다.

- 글자 오류율(CER): 편집 거리 합 / 확정 텍스트 글자 수 합. 한국어는 단어보다 글자 단위가 적합하다.
- 정규화 CER: 공백·문장부호·대소문자 차이를 무시한 CER. 표기 습관이 아닌 내용 오류만 본다.
- 오류 유형: spacing(띄어쓰기만), punctuation(문장부호·대소문자만), number(숫자), latin(영문),
  other(그 밖의 글자). 내용 오류는 여러 유형에 동시에 해당할 수 있다. 예를 들어 "에스쓰리"를
  "S3"로 고치면 latin·number·other가 함께 잡힌다.
"""

import re
import unicodedata
import uuid
from collections import Counter

from fastapi import APIRouter, Depends
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.api.auth import require_user
from backend.api.review import model_originals, owned_completed_video, video_segments
from backend.db.database import get_db
from backend.db.models import Segment, User, Video

router = APIRouter()

CATEGORIES = ("spacing", "punctuation", "number", "latin", "other")
REVIEWED_STATUSES = ("edited", "approved")
NUMBER = re.compile(r"\d+(?:[.,]\d+)*")
LATIN = re.compile(r"[A-Za-z]+")


def edit_distance(a: str, b: str) -> int:
    """글자 단위 레벤슈타인 거리(삽입·삭제·치환 각 1)."""
    if len(a) < len(b):
        a, b = b, a
    previous = list(range(len(b) + 1))
    for i, char_a in enumerate(a, 1):
        current = [i]
        for j, char_b in enumerate(b, 1):
            current.append(min(previous[j] + 1, current[j - 1] + 1, previous[j - 1] + (char_a != char_b)))
        previous = current
    return previous[-1]


def normalize(text: str) -> str:
    """공백·문장부호·기호를 지우고 대소문자를 맞춘다."""
    return "".join(char for char in text.casefold() if not char.isspace() and unicodedata.category(char)[0] not in "PS")


def remainder(text: str) -> str:
    """숫자·영문을 뺀 나머지 글자(한글 등)."""
    return normalize(LATIN.sub("", NUMBER.sub("", text)))


def classify(model_text: str, final_text: str) -> list[str]:
    if model_text == final_text:
        return []
    if "".join(model_text.split()) == "".join(final_text.split()):
        return ["spacing"]
    if normalize(model_text) == normalize(final_text):
        return ["punctuation"]
    categories = []
    if Counter(NUMBER.findall(model_text)) != Counter(NUMBER.findall(final_text)):
        categories.append("number")
    if Counter(LATIN.findall(model_text)) != Counter(LATIN.findall(final_text)):
        categories.append("latin")
    if remainder(model_text) != remainder(final_text):
        categories.append("other")
    return categories or ["other"]


def compare(model_text: str, final_text: str) -> dict:
    model_text, final_text = model_text.strip(), final_text.strip()
    distance = edit_distance(model_text, final_text)
    normalized_model, normalized_final = normalize(model_text), normalize(final_text)
    return {
        "model_text": model_text,
        "text": final_text,
        "changed": model_text != final_text,
        "edit_distance": distance,
        "reference_chars": len(final_text),
        "normalized_edit_distance": edit_distance(normalized_model, normalized_final),
        "normalized_reference_chars": len(normalized_final),
        "categories": classify(model_text, final_text),
    }


def rate(numerator: int, denominator: int) -> float | None:
    return round(numerator / denominator, 4) if denominator else None


def aggregate(comparisons: list[dict]) -> dict:
    changed = [item for item in comparisons if item["changed"]]
    categories = {category: 0 for category in CATEGORIES}
    for item in changed:
        for category in item["categories"]:
            categories[category] += 1
    reference = sum(item["reference_chars"] for item in comparisons)
    normalized_reference = sum(item["normalized_reference_chars"] for item in comparisons)
    return {
        "reviewed": len(comparisons),
        "changed": len(changed),
        "segment_error_rate": rate(len(changed), len(comparisons)),
        "cer": rate(sum(item["edit_distance"] for item in comparisons), reference),
        "normalized_cer": rate(sum(item["normalized_edit_distance"] for item in comparisons), normalized_reference),
        "reference_chars": reference,
        "categories": categories,
    }


def reviewed_comparisons(segments: list[Segment], originals: dict[uuid.UUID, str]) -> list[tuple[Segment, dict]]:
    return [
        (segment, compare(originals.get(segment.id, segment.text), segment.text))
        for segment in segments
        if segment.review_status in REVIEWED_STATUSES
    ]


@router.get("/videos/{video_id}/review/metrics")
async def video_review_metrics(video_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    video = await owned_completed_video(db, video_id, user)
    segments = await video_segments(db, video)
    pairs = reviewed_comparisons(segments, await model_originals(db, [video.id]))
    return {
        "video_id": str(video.id),
        "total_segments": len(segments),
        **aggregate([comparison for _, comparison in pairs]),
        "segments": [
            {
                "index": segment.index,
                "start": segment.start_time,
                "end": segment.end_time,
                "review_status": segment.review_status,
                "model_text": comparison["model_text"],
                "text": comparison["text"],
                "cer": rate(comparison["edit_distance"], comparison["reference_chars"]),
                "categories": comparison["categories"],
            }
            for segment, comparison in pairs
            if comparison["changed"]
        ],
    }


@router.get("/review/metrics")
async def user_review_metrics(db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    """로그인 사용자의 모든 완료 영상을 합친 지표와 영상별 요약."""
    rows = (await db.execute(
        select(Segment, Video.filename)
        .join(Video, Video.id == Segment.video_id)
        .where(Video.user_id == user.id, Video.status == "completed", Segment.review_status.in_(REVIEWED_STATUSES))
        .order_by(Video.created_at, Segment.video_id, Segment.index)
    )).all()
    originals = await model_originals(db, list({segment.video_id for segment, _ in rows}))
    by_video: dict[uuid.UUID, tuple[str, list[dict]]] = {}
    comparisons = []
    for segment, filename in rows:
        comparison = compare(originals.get(segment.id, segment.text), segment.text)
        comparisons.append(comparison)
        by_video.setdefault(segment.video_id, (filename, []))[1].append(comparison)
    return {
        **aggregate(comparisons),
        "videos": [
            {"video_id": str(video_id), "filename": filename, **aggregate(items)}
            for video_id, (filename, items) in by_video.items()
        ],
    }
