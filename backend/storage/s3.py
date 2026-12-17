import os
from pathlib import Path

import boto3
import botocore.session
from boto3.exceptions import S3UploadFailedError
from botocore.config import Config
from botocore.exceptions import BotoCoreError, ClientError

from backend.storage.base import MediaObjectNotFound, MediaStorageError, Storage, validate_key

S3_FAILURE = "S3 파일 처리에 실패했습니다. AWS 인증·버킷 권한·네트워크를 확인하세요."
NOT_FOUND_CODES = {"404", "NoSuchKey", "NotFound"}
DELETE_BATCH = 1000


def endpoint_url() -> str | None:
    """S3 호환 저장소(MinIO 등) 주소. 비어 있으면 AWS S3를 사용한다."""
    return os.getenv("S3_ENDPOINT_URL", "").strip() or None


def public_endpoint_url() -> str | None:
    """브라우저에 줄 서명 URL의 주소. 컨테이너 내부 주소와 외부 주소가 다를 때 사용한다."""
    return os.getenv("S3_PUBLIC_ENDPOINT_URL", "").strip() or endpoint_url()


def _session(endpoint: str | None):
    if endpoint:
        # MinIO 등은 AWS_ACCESS_KEY_ID/SECRET 고정 키만 쓴다. 로컬 .env의 AWS_PROFILE이 컨테이너에 없어도 실패하지 않게 프로필 조회를 끈다.
        core = botocore.session.Session(session_vars={"profile": (None, None, None, None)})
        return boto3.Session(botocore_session=core)
    return boto3.Session(profile_name=os.getenv("AWS_PROFILE") or None)


def s3_client(endpoint: str | None = None):
    endpoint = endpoint or endpoint_url()
    session = _session(endpoint)
    return session.client(
        "s3",
        region_name=os.getenv("AWS_REGION", "ap-southeast-2"),
        endpoint_url=endpoint,
        # MinIO 같은 S3 호환 저장소는 버킷을 하위 도메인이 아닌 경로로 지정해야 한다.
        config=Config(signature_version="s3v4", s3={"addressing_style": "path" if endpoint else "virtual"}, connect_timeout=10, read_timeout=60, retries={"mode": "standard", "max_attempts": 3}),
    )


def _raise_storage_error(exc: Exception):
    if isinstance(exc, ClientError) and exc.response.get("Error", {}).get("Code") in NOT_FOUND_CODES:
        raise MediaObjectNotFound("S3 파일을 찾을 수 없습니다.") from exc
    raise MediaStorageError(S3_FAILURE) from exc


class S3Storage(Storage):
    def __init__(self, bucket: str):
        if not bucket:
            raise MediaStorageError("S3_BUCKET 설정이 비어 있습니다.")
        self.bucket = bucket

    def _call(self, action):
        try:
            return action(s3_client())
        except (ClientError, BotoCoreError, S3UploadFailedError, OSError) as exc:
            _raise_storage_error(exc)

    def put(self, key: str, path: Path, content_type: str = "application/octet-stream") -> None:
        extra = {"ContentType": content_type}
        # AWS S3는 서버 측 암호화를 강제하고, KMS가 없는 로컬 MinIO에서는 생략한다.
        if not endpoint_url():
            extra["ServerSideEncryption"] = "AES256"
        self._call(lambda client: client.upload_file(str(path), self.bucket, validate_key(key), ExtraArgs=extra))

    def get(self, key: str, path: Path) -> None:
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        self._call(lambda client: client.download_file(self.bucket, validate_key(key), str(path)))

    def delete(self, keys: list[str]) -> None:
        keys = [validate_key(key) for key in keys]

        def delete(client):
            for start in range(0, len(keys), DELETE_BATCH):
                objects = [{"Key": key} for key in keys[start:start + DELETE_BATCH]]
                result = client.delete_objects(Bucket=self.bucket, Delete={"Objects": objects, "Quiet": True})
                if result.get("Errors"):
                    raise MediaStorageError("S3 파일 일부를 삭제하지 못했습니다. 다시 시도하세요.")

        if keys:
            self._call(delete)

    def delete_prefix(self, prefix: str) -> None:
        if not prefix.endswith("/"):
            raise MediaStorageError("삭제할 경로는 '/'로 끝나야 합니다.")
        validate_key(prefix)

        def list_keys(client):
            keys = []
            for page in client.get_paginator("list_objects_v2").paginate(Bucket=self.bucket, Prefix=prefix):
                keys.extend(item["Key"] for item in page.get("Contents", []))
            return keys

        self.delete(self._call(list_keys))

    def exists(self, key: str) -> bool:
        try:
            self._call(lambda client: client.head_object(Bucket=self.bucket, Key=validate_key(key)))
        except MediaObjectNotFound:
            return False
        return True

    def url(self, key: str, method: str = "GET", expires: int = 60) -> str | None:
        if method not in {"GET", "HEAD"}:
            raise MediaStorageError("GET 또는 HEAD로만 조회할 수 있습니다.")
        key = validate_key(key)
        self._call(lambda client: client.head_object(Bucket=self.bucket, Key=key))
        operation = "head_object" if method == "HEAD" else "get_object"
        public = public_endpoint_url()

        def presign(client):
            return client.generate_presigned_url(operation, Params={"Bucket": self.bucket, "Key": key}, ExpiresIn=expires, HttpMethod=method)

        if public and public != endpoint_url():
            # 서명은 네트워크 요청 없이 만들어지므로 브라우저가 접근할 주소로 서명한다.
            try:
                return presign(s3_client(public))
            except (ClientError, BotoCoreError) as exc:
                _raise_storage_error(exc)
        return self._call(presign)
