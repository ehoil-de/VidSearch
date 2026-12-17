"""영상 단위 저장 규칙.

객체 키는 서버가 사용자·영상 ID로 만들며(users/{user_id}/videos/{video_id}/...),
DB에 기록된 키도 같은 영상의 경로인지 검증한 뒤에만 읽기·서명·삭제한다.
"""

import asyncio
import logging
import uuid
from pathlib import Path

from backend.storage import S3Storage, backend_name, get_storage, local_storage
from backend.storage.base import MediaObjectNotFound, MediaStorageError
from backend.storage.s3 import s3_client

__all__ = [
    "MediaObjectNotFound", "MediaStorageError", "artifacts_prefix", "attempt_prefix", "delete_artifacts", "delete_local_thumbnail",
    "delete_media", "download_source", "local_thumbnail_path", "object_prefix", "s3_client", "storage_enabled", "store_artifacts",
    "store_source", "store_thumbnail", "thumbnail_url", "validate_object_key",
]

logger = logging.getLogger(__name__)

# 로컬 모드 썸네일은 기존 경로(backend/uploads/images/{video_id}.jpg)와 /images/{파일명} URL을 유지한다.
LOCAL_THUMBNAIL_PREFIX = "images/"

# analyze_video() 결과 중 다시 쓸 가치가 있는 파생 데이터만 보관한다. 오디오 청크는 임시 파일로 남긴다.
ARTIFACT_FILES = (
    ("metadata_path", "metadata.json", "application/json"),
    ("transcript_path", "transcript.txt", "text/plain; charset=utf-8"),
    ("transcript_segments_path", "segments.json", "application/json"),
)


def storage_enabled() -> bool:
    """원본·썸네일을 오브젝트 스토리지(S3·MinIO)에 보관하는지 여부."""
    return backend_name() == "s3"


def object_prefix(video) -> str:
    if video.user_id is None or video.id is None:
        raise MediaStorageError("소유자가 없는 영상은 S3에 저장할 수 없습니다.")
    return f"users/{video.user_id}/videos/{video.id}/"


def validate_object_key(video, key: str) -> None:
    if not key.startswith(object_prefix(video)) or ".." in key.split("/"):
        raise MediaStorageError("영상 소유권과 S3 객체 경로가 일치하지 않습니다.")


def attempt_prefix(attempt_id) -> str:
    return f"attempts/{uuid.UUID(str(attempt_id))}/" if attempt_id else ""


def _object_storage(video) -> S3Storage:
    if not video.storage_bucket:
        raise MediaStorageError("영상의 S3 버킷 정보가 없습니다.")
    return S3Storage(video.storage_bucket)


async def _upload(video, path: Path, name: str, content_type: str) -> str | None:
    if not storage_enabled():
        return None
    key = object_prefix(video) + name
    storage = get_storage(video.storage_bucket)
    await asyncio.to_thread(storage.put, key, path, content_type)
    video.storage_bucket = storage.bucket
    return key


async def store_source(video, path: Path, *, attempt_id=None) -> None:
    key = await _upload(video, path, f"{attempt_prefix(attempt_id)}source{path.suffix.lower()}", "application/octet-stream")
    if key:
        video.source_object_key = key


async def store_thumbnail(video, path: Path, *, attempt_id=None) -> None:
    if not storage_enabled():
        await asyncio.to_thread(local_storage().put, f"{LOCAL_THUMBNAIL_PREFIX}{video.id}.jpg", path, "image/jpeg")
        return
    key = await _upload(video, path, f"{attempt_prefix(attempt_id)}thumbnail.jpg", "image/jpeg")
    if key:
        video.thumbnail_object_key = key


def local_thumbnail_path(filename: str) -> Path:
    return local_storage().path(LOCAL_THUMBNAIL_PREFIX + filename)


def delete_local_thumbnail(video) -> None:
    """로컬 모드에서 만든 썸네일을 지운다. S3에 기록된 썸네일은 delete_media가 담당한다."""
    if video.thumbnail_object_key:
        return
    filename = Path(video.thumbnail_url).name if video.thumbnail_url else f"{video.id}.jpg"
    local_storage().delete([LOCAL_THUMBNAIL_PREFIX + filename])


def artifacts_prefix(video) -> str:
    return object_prefix(video) + "artifacts/"


async def store_artifacts(video, result: dict) -> bool:
    """메타데이터·전사 결과 파일을 저장한다. DB가 원본 데이터이므로 실패해도 분석은 성공으로 둔다."""
    try:
        prefix = artifacts_prefix(video)
        storage = get_storage(video.storage_bucket)
        for field, name, content_type in ARTIFACT_FILES:
            if result.get(field):
                await asyncio.to_thread(storage.put, prefix + name, Path(result[field]), content_type)
    except (MediaStorageError, OSError):
        logger.warning("analysis artifacts were not stored for video %s", video.id, exc_info=True)
        return False
    return True


async def delete_artifacts(video) -> None:
    if video.user_id is None or video.id is None:
        return
    await asyncio.to_thread(get_storage(video.storage_bucket).delete_prefix, artifacts_prefix(video))


async def download_source(video, path: Path) -> None:
    if not video.source_object_key:
        return
    storage = _object_storage(video)
    validate_object_key(video, video.source_object_key)
    await asyncio.to_thread(storage.get, video.source_object_key, path)


async def thumbnail_url(video, method: str = "GET") -> str:
    if method not in {"GET", "HEAD"}:
        raise MediaStorageError("썸네일은 GET 또는 HEAD로만 조회할 수 있습니다.")
    if not video.storage_bucket or not video.thumbnail_object_key:
        raise MediaStorageError("썸네일의 S3 저장 정보가 없습니다.")
    validate_object_key(video, video.thumbnail_object_key)
    return await asyncio.to_thread(_object_storage(video).url, video.thumbnail_object_key, method, 60)


async def delete_media(video) -> None:
    keys = [key for key in (video.source_object_key, video.thumbnail_object_key) if key]
    if not keys:
        return
    storage = _object_storage(video)
    for key in keys:
        validate_object_key(video, key)
    await asyncio.to_thread(storage.delete, keys)
