"""영상 단위 저장 규칙.

객체 키는 서버가 사용자·영상 ID로 만들며(users/{user_id}/videos/{video_id}/...),
DB에 기록된 키도 같은 영상의 경로인지 검증한 뒤에만 읽기·서명·삭제한다.
"""

import asyncio
import uuid
from pathlib import Path

from backend.storage import S3Storage, backend_name, get_storage
from backend.storage.base import MediaObjectNotFound, MediaStorageError
from backend.storage.s3 import s3_client

__all__ = [
    "MediaObjectNotFound", "MediaStorageError", "attempt_prefix", "delete_media", "download_source",
    "object_prefix", "s3_client", "storage_enabled", "store_source", "store_thumbnail", "thumbnail_url", "validate_object_key",
]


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
    key = await _upload(video, path, f"{attempt_prefix(attempt_id)}thumbnail.jpg", "image/jpeg")
    if key:
        video.thumbnail_object_key = key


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
