"""저장 계층: MEDIA_STORAGE 환경변수로 LocalStorage와 S3Storage(AWS S3·MinIO) 중 하나를 고른다.

- base.Storage: put / get / delete / delete_prefix / exists / url 공통 인터페이스
- local.LocalStorage: backend/uploads 아래 파일 저장 (기본값)
- s3.S3Storage: boto3 기반, S3_ENDPOINT_URL을 지정하면 MinIO 등 S3 호환 저장소 사용
- media: 영상 소유권 경로 규칙을 적용한 업무용 함수 (원본·썸네일·분석 결과)
"""

import os
from pathlib import Path

from backend.storage.base import MediaObjectNotFound, MediaStorageError, Storage
from backend.storage.local import LocalStorage
from backend.storage.s3 import S3Storage

BACKENDS = {"local", "s3"}


def backend_name() -> str:
    mode = os.getenv("MEDIA_STORAGE", "local").strip().lower()
    if mode not in BACKENDS:
        raise MediaStorageError("MEDIA_STORAGE는 local 또는 s3여야 합니다.")
    return mode


def local_root() -> Path:
    return Path(os.getenv("LOCAL_STORAGE_ROOT", "").strip() or Path(__file__).resolve().parent.parent / "uploads")


def local_storage() -> LocalStorage:
    return LocalStorage(local_root())


def get_storage(bucket: str | None = None) -> Storage:
    """설정된 저장소를 돌려준다. S3는 영상에 기록된 버킷을 우선 사용한다."""
    if backend_name() == "s3":
        return S3Storage(bucket or os.getenv("S3_BUCKET", "").strip())
    return local_storage()


__all__ = ["MediaObjectNotFound", "MediaStorageError", "Storage", "LocalStorage", "S3Storage", "backend_name", "get_storage", "local_root", "local_storage"]
