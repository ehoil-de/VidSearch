import os
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlparse

from botocore.exceptions import ClientError, NoCredentialsError
from boto3.exceptions import S3UploadFailedError
from backend.storage import media as storage
from backend.storage import s3 as s3_backend


class PresignConfigurationTests(unittest.TestCase):
    def test_presigned_urls_use_the_bucket_region_endpoint(self):
        """시드니 버킷의 서명 URL이 전역 주소 대신 같은 리전의 주소·서명 범위를 사용하는지 확인합니다."""
        with patch.dict(os.environ, {"AWS_REGION": "ap-southeast-2", "AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test", "AWS_SESSION_TOKEN": "test", "AWS_CONFIG_FILE": os.devnull, "AWS_SHARED_CREDENTIALS_FILE": os.devnull}, clear=True):
            client = storage.s3_client()
            try:
                url = client.generate_presigned_url("get_object", Params={"Bucket": "test-bucket", "Key": "thumbnail.jpg"}, ExpiresIn=60)
            finally:
                client.close()
        parsed = urlparse(url)
        self.assertEqual(parsed.hostname, "test-bucket.s3.ap-southeast-2.amazonaws.com")
        self.assertEqual(parse_qs(parsed.query)["X-Amz-Credential"][0].split("/")[2], "ap-southeast-2")


class StorageTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"MEDIA_STORAGE": "s3", "S3_BUCKET": "test-bucket"}))
        self.video = SimpleNamespace(id=uuid.uuid4(), user_id=uuid.uuid4(), storage_bucket=None, source_object_key=None, thumbnail_object_key=None)
        self.client = Mock()
        self.enterContext(patch.object(s3_backend, "s3_client", return_value=self.client))

    async def test_upload_uses_server_generated_owner_path_and_encryption(self):
        """S3 원본·썸네일 경로를 사용자와 영상 ID로 만들고 암호화를 지정하는지 확인합니다."""
        await storage.store_source(self.video, Path("source.MP4"))
        await storage.store_thumbnail(self.video, Path("image.jpg"))
        prefix = f"users/{self.video.user_id}/videos/{self.video.id}/"
        self.assertEqual(self.video.storage_bucket, "test-bucket")
        self.assertEqual(self.video.source_object_key, prefix + "source.mp4")
        self.assertEqual(self.video.thumbnail_object_key, prefix + "thumbnail.jpg")
        self.assertEqual(self.client.upload_file.call_args.kwargs["ExtraArgs"], {"ContentType": "image/jpeg", "ServerSideEncryption": "AES256"})

    async def test_local_storage_does_not_call_s3(self):
        """로컬 모드에서는 기존 파일 흐름을 유지하고 S3 업로드를 호출하지 않는지 확인합니다."""
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"MEDIA_STORAGE": "local", "LOCAL_STORAGE_ROOT": directory}):
            image = Path(directory) / "work" / "image.jpg"
            image.parent.mkdir()
            image.write_bytes(b"jpeg")
            await storage.store_source(self.video, Path("source.mp4"))
            await storage.store_thumbnail(self.video, image)
            self.assertEqual((Path(directory) / "images" / f"{self.video.id}.jpg").read_bytes(), b"jpeg")
        self.client.upload_file.assert_not_called()
        self.assertIsNone(self.video.storage_bucket)
        self.assertIsNone(self.video.thumbnail_object_key)

    async def test_ownerless_video_and_missing_bucket_are_rejected(self):
        """소유자가 없거나 버킷 설정이 빠졌을 때 파일을 업로드하지 않는지 확인합니다."""
        self.video.user_id = None
        with self.assertRaises(storage.MediaStorageError):
            await storage.store_source(self.video, Path("source.mp4"))
        self.video.user_id = uuid.uuid4()
        with patch.dict(os.environ, {"S3_BUCKET": ""}):
            with self.assertRaises(storage.MediaStorageError):
                await storage.store_source(self.video, Path("source.mp4"))
        self.client.upload_file.assert_not_called()

    async def test_failed_upload_does_not_save_object_location(self):
        """S3 업로드가 실패하면 DB에 사용할 버킷·객체 경로를 성공한 것으로 설정하지 않는지 확인합니다."""
        for error in (NoCredentialsError(), S3UploadFailedError("private-detail")):
            self.client.upload_file.side_effect = error
            with self.assertRaises(storage.MediaStorageError) as caught:
                await storage.store_source(self.video, Path("source.mp4"))
            self.assertNotIn("private-detail", str(caught.exception))
        self.assertIsNone(self.video.storage_bucket)
        self.assertIsNone(self.video.source_object_key)

    async def test_download_uses_persisted_bucket_even_if_configuration_changes(self):
        """설정 버킷이 바뀌어도 영상에 기록된 버킷과 경로에서 원본을 다운로드하는지 확인합니다."""
        self.video.storage_bucket = "original-bucket"
        self.video.source_object_key = storage.object_prefix(self.video) + "source.mp4"
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "nested" / "source.mp4"
            await storage.download_source(self.video, path)
            self.client.download_file.assert_called_once_with("original-bucket", self.video.source_object_key, str(path))

    async def test_foreign_object_paths_cannot_be_read_signed_or_deleted(self):
        """다른 소유자의 S3 경로를 다운로드·서명·삭제 대상으로 사용하지 못하는지 확인합니다."""
        self.video.storage_bucket = "bucket"
        self.video.source_object_key = "users/other/videos/other/source.mp4"
        self.video.thumbnail_object_key = "users/other/videos/other/thumbnail.jpg"
        with self.assertRaises(storage.MediaStorageError):
            await storage.download_source(self.video, Path("source.mp4"))
        with self.assertRaises(storage.MediaStorageError):
            await storage.thumbnail_url(self.video)
        with self.assertRaises(storage.MediaStorageError):
            await storage.delete_media(self.video)
        self.client.download_file.assert_not_called()
        self.client.generate_presigned_url.assert_not_called()
        self.client.delete_objects.assert_not_called()

    async def test_image_signatures_use_short_expiry_and_matching_http_method(self):
        """S3 썸네일 서명 URL이 60초 유효기간과 GET·HEAD에 맞는 HTTP 메서드를 사용하는지 확인합니다."""
        self.video.storage_bucket = "bucket"
        self.video.thumbnail_object_key = storage.object_prefix(self.video) + "thumbnail.jpg"
        for method, operation in (("GET", "get_object"), ("HEAD", "head_object")):
            await storage.thumbnail_url(self.video, method)
            self.client.generate_presigned_url.assert_called_with(operation, Params={"Bucket": "bucket", "Key": self.video.thumbnail_object_key}, ExpiresIn=60, HttpMethod=method)

    async def test_missing_image_and_unsupported_method_do_not_issue_signatures(self):
        """존재하지 않는 썸네일과 GET·HEAD 외 메서드에는 서명 URL을 발급하지 않는지 확인합니다."""
        self.video.storage_bucket = "bucket"
        self.video.thumbnail_object_key = storage.object_prefix(self.video) + "thumbnail.jpg"
        with self.assertRaises(storage.MediaStorageError):
            await storage.thumbnail_url(self.video, "DELETE")
        self.client.head_object.side_effect = ClientError({"Error": {"Code": "404"}}, "HeadObject")
        with self.assertRaises(storage.MediaObjectNotFound):
            await storage.thumbnail_url(self.video)
        self.client.generate_presigned_url.assert_not_called()

    async def test_s3_errors_are_sanitized_and_partial_delete_is_a_failure(self):
        """S3 오류의 민감한 상세 내용은 노출하지 않고 일부 객체 삭제 실패도 실패로 처리하는지 확인합니다."""
        self.video.storage_bucket = "bucket"
        self.video.thumbnail_object_key = storage.object_prefix(self.video) + "thumbnail.jpg"
        self.client.head_object.side_effect = ClientError({"Error": {"Code": "AccessDenied", "Message": "private-detail"}}, "HeadObject")
        with self.assertRaises(storage.MediaStorageError) as caught:
            await storage.thumbnail_url(self.video)
        self.assertNotIn("private-detail", str(caught.exception))
        self.client.delete_objects.return_value = {"Errors": [{"Code": "AccessDenied"}]}
        with self.assertRaises(storage.MediaStorageError):
            await storage.delete_media(self.video)

    async def test_delete_removes_both_recorded_objects_without_listing_bucket(self):
        """영상 삭제는 기록된 원본·썸네일만 삭제하고 다른 사용자 객체를 조회하지 않는지 확인합니다."""
        self.video.storage_bucket = "bucket"
        self.video.source_object_key = storage.object_prefix(self.video) + "source.mp4"
        self.video.thumbnail_object_key = storage.object_prefix(self.video) + "thumbnail.jpg"
        self.client.delete_objects.return_value = {}
        await storage.delete_media(self.video)
        self.client.delete_objects.assert_called_once_with(Bucket="bucket", Delete={"Objects": [{"Key": self.video.source_object_key}, {"Key": self.video.thumbnail_object_key}], "Quiet": True})
        self.client.list_objects_v2.assert_not_called()
