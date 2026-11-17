import asyncio
import os
import uuid
from pathlib import Path

import boto3
from boto3.exceptions import S3UploadFailedError
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError


class MediaStorageError(RuntimeError):
    pass


class MediaObjectNotFound(MediaStorageError):
    pass


def storage_enabled() -> bool:
    mode = os.getenv("MEDIA_STORAGE", "local").strip().lower()
    if mode not in {"local", "s3"}:
        raise MediaStorageError("MEDIA_STORAGE는 local 또는 s3여야 합니다.")
    return mode == "s3"


def s3_client():
    session = boto3.Session(profile_name=os.getenv("AWS_PROFILE") or None)
    return session.client(
        "s3",
        region_name=os.getenv("AWS_REGION", "ap-southeast-2"),
        config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}, connect_timeout=10, read_timeout=60, retries={"mode": "standard", "max_attempts": 3}),
    )


def object_prefix(video) -> str:
    if video.user_id is None or video.id is None:
        raise MediaStorageError("소유자가 없는 영상은 S3에 저장할 수 없습니다.")
    return f"users/{video.user_id}/videos/{video.id}/"


def validate_object_key(video, key: str) -> None:
    if not key.startswith(object_prefix(video)) or ".." in key.split("/"):
        raise MediaStorageError("영상 소유권과 S3 객체 경로가 일치하지 않습니다.")


async def _request(action, *args):
    try:
        return await asyncio.to_thread(action, *args)
    except ClientError as exc:
        if exc.response.get("Error", {}).get("Code") in {"404", "NoSuchKey", "NotFound"}:
            raise MediaObjectNotFound("S3 파일을 찾을 수 없습니다.") from exc
        raise MediaStorageError("S3 파일 처리에 실패했습니다. AWS 인증·버킷 권한·네트워크를 확인하세요.") from exc
    except (BotoCoreError, S3UploadFailedError, OSError) as exc:
        raise MediaStorageError("S3 파일 처리에 실패했습니다. AWS 인증·버킷 권한·네트워크를 확인하세요.") from exc


async def _upload(video, path: Path, name: str, content_type: str) -> str | None:
    if not storage_enabled():
        return None
    bucket = video.storage_bucket or os.getenv("S3_BUCKET", "").strip()
    if not bucket:
        raise MediaStorageError("S3_BUCKET 설정이 비어 있습니다.")
    key = object_prefix(video) + name

    def upload():
        s3_client().upload_file(str(path), bucket, key, ExtraArgs={"ContentType": content_type, "ServerSideEncryption": "AES256"})

    await _request(upload)
    video.storage_bucket = bucket
    return key


def attempt_prefix(attempt_id) -> str:
    return f"attempts/{uuid.UUID(str(attempt_id))}/" if attempt_id else ""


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
    if not video.storage_bucket:
        raise MediaStorageError("영상의 S3 버킷 정보가 없습니다.")
    validate_object_key(video, video.source_object_key)
    path.parent.mkdir(parents=True, exist_ok=True)

    def download():
        s3_client().download_file(video.storage_bucket, video.source_object_key, str(path))

    await _request(download)


async def thumbnail_url(video, method: str = "GET") -> str:
    if method not in {"GET", "HEAD"}:
        raise MediaStorageError("썸네일은 GET 또는 HEAD로만 조회할 수 있습니다.")
    if not video.storage_bucket or not video.thumbnail_object_key:
        raise MediaStorageError("썸네일의 S3 저장 정보가 없습니다.")
    validate_object_key(video, video.thumbnail_object_key)

    def presign():
        client = s3_client()
        client.head_object(Bucket=video.storage_bucket, Key=video.thumbnail_object_key)
        operation = "head_object" if method == "HEAD" else "get_object"
        return client.generate_presigned_url(operation, Params={"Bucket": video.storage_bucket, "Key": video.thumbnail_object_key}, ExpiresIn=60, HttpMethod=method)

    return await _request(presign)


async def delete_media(video) -> None:
    keys = [key for key in (video.source_object_key, video.thumbnail_object_key) if key]
    if not keys:
        return
    if not video.storage_bucket:
        raise MediaStorageError("영상의 S3 버킷 정보가 없습니다.")
    for key in keys:
        validate_object_key(video, key)

    def delete():
        result = s3_client().delete_objects(Bucket=video.storage_bucket, Delete={"Objects": [{"Key": key} for key in keys], "Quiet": True})
        if result.get("Errors"):
            raise MediaStorageError("S3 파일 일부를 삭제하지 못했습니다. 다시 시도하세요.")

    await _request(delete)
