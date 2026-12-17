import os
import tempfile
import unittest
import uuid
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import Mock, patch
from urllib.parse import urlparse

from botocore.exceptions import ClientError, EndpointConnectionError

from backend import storage as storage_layer
from backend.storage import LocalStorage, MediaObjectNotFound, MediaStorageError, S3Storage, get_storage
from backend.storage import media
from backend.storage import s3 as s3_backend

AWS_TEST_ENV = {
    "AWS_ACCESS_KEY_ID": "test", "AWS_SECRET_ACCESS_KEY": "test", "AWS_REGION": "us-east-1",
    "AWS_CONFIG_FILE": os.devnull, "AWS_SHARED_CREDENTIALS_FILE": os.devnull,
}


def not_found(operation="HeadObject"):
    return ClientError({"Error": {"Code": "404"}}, operation)


class LocalStorageTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.storage = LocalStorage(self.root / "store")
        self.source = self.root / "source.txt"
        self.source.write_text("hello")

    def test_put_get_exists_and_delete_round_trip(self):
        """파일을 저장·조회·삭제하고 중첩 경로의 상위 폴더를 자동으로 만드는지 확인합니다."""
        self.storage.put("a/b/c.txt", self.source)
        self.assertTrue(self.storage.exists("a/b/c.txt"))
        target = self.root / "download" / "c.txt"
        self.storage.get("a/b/c.txt", target)
        self.assertEqual(target.read_text(), "hello")
        self.storage.delete(["a/b/c.txt", "missing.txt"])
        self.assertFalse(self.storage.exists("a/b/c.txt"))

    def test_missing_object_raises_not_found(self):
        """없는 파일을 내려받으면 MediaObjectNotFound를 내는지 확인합니다."""
        with self.assertRaises(MediaObjectNotFound):
            self.storage.get("missing.txt", self.root / "out.txt")

    def test_delete_prefix_removes_only_that_directory(self):
        """prefix 삭제가 해당 폴더만 지우고 이웃 폴더는 남기는지 확인합니다."""
        self.storage.put("videos/1/artifacts/a.json", self.source)
        self.storage.put("videos/1/artifacts/b.json", self.source)
        self.storage.put("videos/2/artifacts/a.json", self.source)
        self.storage.delete_prefix("videos/1/artifacts/")
        self.assertFalse(self.storage.exists("videos/1/artifacts/a.json"))
        self.assertTrue(self.storage.exists("videos/2/artifacts/a.json"))
        self.storage.delete_prefix("videos/9/")

    def test_paths_cannot_escape_root(self):
        """'..'·절대 경로·루트 전체 삭제처럼 저장소 밖을 건드리는 요청을 거부하는지 확인합니다."""
        for key in ("../outside.txt", "/etc/passwd", "a/../../outside.txt", "", "a\\b"):
            with self.subTest(key=key), self.assertRaises(MediaStorageError):
                self.storage.put(key, self.source)
        with self.assertRaises(MediaStorageError):
            self.storage.delete_prefix("videos")
        with self.assertRaises(MediaStorageError):
            self.storage.delete_prefix("./")
        self.assertFalse((self.root / "outside.txt").exists())

    def test_local_files_have_no_direct_url(self):
        """로컬 저장소는 직접 URL 대신 None을 돌려 API가 파일을 응답하게 하는지 확인합니다."""
        self.storage.put("a.txt", self.source)
        self.assertIsNone(self.storage.url("a.txt"))


class S3StorageTests(unittest.TestCase):
    def setUp(self):
        self.enterContext(patch.dict(os.environ, {"S3_ENDPOINT_URL": "", "S3_PUBLIC_ENDPOINT_URL": ""}))
        self.client = Mock()
        self.factory = self.enterContext(patch.object(s3_backend, "s3_client", return_value=self.client))
        self.storage = S3Storage("bucket")

    def test_put_encrypts_on_aws_but_not_on_custom_endpoint(self):
        """AWS S3에는 서버 측 암호화를 지정하고 KMS가 없는 MinIO 엔드포인트에서는 생략하는지 확인합니다."""
        self.storage.put("a/thumb.jpg", Path("thumb.jpg"), "image/jpeg")
        self.client.upload_file.assert_called_with("thumb.jpg", "bucket", "a/thumb.jpg", ExtraArgs={"ContentType": "image/jpeg", "ServerSideEncryption": "AES256"})
        with patch.dict(os.environ, {"S3_ENDPOINT_URL": "http://minio:9000"}):
            self.storage.put("a/thumb.jpg", Path("thumb.jpg"), "image/jpeg")
        self.client.upload_file.assert_called_with("thumb.jpg", "bucket", "a/thumb.jpg", ExtraArgs={"ContentType": "image/jpeg"})

    def test_get_creates_parent_directory(self):
        """다운로드 대상 폴더가 없으면 만든 뒤 내려받는지 확인합니다."""
        with tempfile.TemporaryDirectory() as directory:
            target = Path(directory) / "nested" / "file.mp4"
            self.storage.get("a/source.mp4", target)
            self.assertTrue(target.parent.is_dir())
            self.client.download_file.assert_called_once_with("bucket", "a/source.mp4", str(target))

    def test_delete_batches_requests_and_treats_partial_failure_as_error(self):
        """1000개 단위로 나눠 삭제하고 일부 삭제 실패도 오류로 처리하는지 확인합니다."""
        self.client.delete_objects.return_value = {}
        keys = [f"k/{index}" for index in range(1001)]
        self.storage.delete(keys)
        self.assertEqual(self.client.delete_objects.call_count, 2)
        self.assertEqual(len(self.client.delete_objects.call_args_list[1].kwargs["Delete"]["Objects"]), 1)
        self.client.delete_objects.reset_mock()
        self.storage.delete([])
        self.client.delete_objects.assert_not_called()
        self.client.delete_objects.return_value = {"Errors": [{"Code": "AccessDenied"}]}
        with self.assertRaises(MediaStorageError):
            self.storage.delete(["k/1"])

    def test_delete_prefix_lists_only_that_prefix(self):
        """prefix 삭제가 해당 prefix만 페이지 단위로 조회해 나온 객체만 지우는지 확인합니다."""
        paginator = Mock()
        paginator.paginate.return_value = [{"Contents": [{"Key": "v/1/artifacts/a"}]}, {"Contents": [{"Key": "v/1/artifacts/b"}]}, {}]
        self.client.get_paginator.return_value = paginator
        self.client.delete_objects.return_value = {}
        self.storage.delete_prefix("v/1/artifacts/")
        paginator.paginate.assert_called_once_with(Bucket="bucket", Prefix="v/1/artifacts/")
        self.client.delete_objects.assert_called_once_with(Bucket="bucket", Delete={"Objects": [{"Key": "v/1/artifacts/a"}, {"Key": "v/1/artifacts/b"}], "Quiet": True})
        with self.assertRaises(MediaStorageError):
            self.storage.delete_prefix("v/1")

    def test_exists_distinguishes_missing_from_failure(self):
        """객체가 없으면 False, 권한·네트워크 오류는 숨기지 않고 오류로 올리는지 확인합니다."""
        self.assertTrue(self.storage.exists("a"))
        self.client.head_object.side_effect = not_found()
        self.assertFalse(self.storage.exists("a"))
        self.client.head_object.side_effect = EndpointConnectionError(endpoint_url="http://minio:9000")
        with self.assertRaises(MediaStorageError) as caught:
            self.storage.exists("a")
        self.assertNotIsInstance(caught.exception, MediaObjectNotFound)

    def test_url_signs_with_public_endpoint_when_configured(self):
        """컨테이너 내부 주소와 브라우저용 주소가 다르면 브라우저용 주소로 서명하는지 확인합니다."""
        public_client = Mock()
        public_client.generate_presigned_url.return_value = "http://localhost:9000/signed"
        self.factory.side_effect = lambda endpoint=None: public_client if endpoint == "http://localhost:9000" else self.client
        with patch.dict(os.environ, {"S3_ENDPOINT_URL": "http://minio:9000", "S3_PUBLIC_ENDPOINT_URL": "http://localhost:9000"}):
            self.assertEqual(self.storage.url("a/thumb.jpg", "HEAD", 60), "http://localhost:9000/signed")
        self.client.head_object.assert_called_once_with(Bucket="bucket", Key="a/thumb.jpg")
        public_client.generate_presigned_url.assert_called_once_with("head_object", Params={"Bucket": "bucket", "Key": "a/thumb.jpg"}, ExpiresIn=60, HttpMethod="HEAD")
        self.client.generate_presigned_url.assert_not_called()

    def test_url_rejects_other_methods_and_missing_objects(self):
        """GET·HEAD 외 메서드와 없는 객체에는 서명 URL을 만들지 않는지 확인합니다."""
        with self.assertRaises(MediaStorageError):
            self.storage.url("a", "PUT")
        self.client.head_object.side_effect = not_found()
        with self.assertRaises(MediaObjectNotFound):
            self.storage.url("a")
        self.client.generate_presigned_url.assert_not_called()

    def test_unsafe_keys_and_empty_bucket_are_rejected(self):
        """'..'가 든 키와 빈 버킷 설정을 S3 요청 전에 거부하는지 확인합니다."""
        with self.assertRaises(MediaStorageError):
            self.storage.put("a/../b", Path("x"))
        with self.assertRaises(MediaStorageError):
            S3Storage("")
        self.client.upload_file.assert_not_called()


class S3ClientConfigurationTests(unittest.TestCase):
    def test_custom_endpoint_uses_path_style_and_ignores_missing_profile(self):
        """MinIO 주소를 지정하면 경로 방식 주소를 쓰고, 컨테이너에 없는 AWS_PROFILE이 있어도 실패하지 않는지 확인합니다."""
        env = {**AWS_TEST_ENV, "S3_ENDPOINT_URL": "http://minio:9000", "AWS_PROFILE": "profile-only-on-host"}
        with patch.dict(os.environ, env, clear=True):
            client = s3_backend.s3_client()
            try:
                url = client.generate_presigned_url("get_object", Params={"Bucket": "vidsearch", "Key": "a.jpg"}, ExpiresIn=60)
            finally:
                client.close()
        parsed = urlparse(url)
        self.assertEqual((parsed.hostname, parsed.port), ("minio", 9000))
        self.assertTrue(parsed.path.startswith("/vidsearch/a.jpg"))

    def test_public_endpoint_falls_back_to_internal_endpoint(self):
        """브라우저용 주소를 따로 지정하지 않으면 S3_ENDPOINT_URL을 그대로 쓰는지 확인합니다."""
        with patch.dict(os.environ, {"S3_ENDPOINT_URL": "http://minio:9000", "S3_PUBLIC_ENDPOINT_URL": ""}):
            self.assertEqual(s3_backend.public_endpoint_url(), "http://minio:9000")
        with patch.dict(os.environ, {"S3_ENDPOINT_URL": "", "S3_PUBLIC_ENDPOINT_URL": ""}):
            self.assertIsNone(s3_backend.public_endpoint_url())


class BackendSelectionTests(unittest.TestCase):
    def test_media_storage_selects_backend(self):
        """MEDIA_STORAGE 기본값은 local이고, s3면 영상에 기록된 버킷을 설정값보다 우선하는지 확인합니다."""
        with tempfile.TemporaryDirectory() as directory, patch.dict(os.environ, {"LOCAL_STORAGE_ROOT": directory, "S3_BUCKET": "configured"}):
            os.environ.pop("MEDIA_STORAGE", None)
            self.assertIsInstance(get_storage(), LocalStorage)
            self.assertEqual(get_storage().root, Path(directory).resolve())
            os.environ["MEDIA_STORAGE"] = "S3"
            self.assertEqual(get_storage().bucket, "configured")
            self.assertEqual(get_storage("recorded").bucket, "recorded")
            os.environ["MEDIA_STORAGE"] = "gcs"
            with self.assertRaises(MediaStorageError):
                get_storage()

    def test_local_root_defaults_to_backend_uploads(self):
        """LOCAL_STORAGE_ROOT가 없으면 기존 경로인 backend/uploads를 쓰는지 확인합니다."""
        with patch.dict(os.environ, {"LOCAL_STORAGE_ROOT": ""}):
            self.assertEqual(storage_layer.local_root(), Path(storage_layer.__file__).resolve().parent.parent / "uploads")


class MediaArtifactTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.dict(os.environ, {"MEDIA_STORAGE": "local", "LOCAL_STORAGE_ROOT": str(self.root / "store")}))
        self.video = SimpleNamespace(id=uuid.uuid4(), user_id=uuid.uuid4(), storage_bucket=None, source_object_key=None, thumbnail_object_key=None, thumbnail_url=None)
        self.work = self.root / "work"
        self.work.mkdir()
        self.result = {}
        for field, name in (("metadata_path", "meta.json"), ("transcript_path", "merged.txt"), ("transcript_segments_path", "merged.segments.json")):
            (self.work / name).write_text(name)
            self.result[field] = str(self.work / name)
        self.result["audio_path"] = str(self.work / "audio.mp3")

    async def test_artifacts_are_stored_under_owner_prefix_without_audio(self):
        """메타데이터·전사 파일만 소유자 경로에 저장하고 오디오 파일은 보관하지 않는지 확인합니다."""
        self.assertTrue(await media.store_artifacts(self.video, self.result))
        artifacts = self.root / "store" / "users" / str(self.video.user_id) / "videos" / str(self.video.id) / "artifacts"
        self.assertEqual(sorted(path.name for path in artifacts.iterdir()), ["metadata.json", "segments.json", "transcript.txt"])
        self.assertEqual((artifacts / "transcript.txt").read_text(), "merged.txt")
        await media.delete_artifacts(self.video)
        self.assertFalse(artifacts.exists())

    async def test_artifacts_skip_missing_transcript_and_report_failures(self):
        """전사를 끈 결과는 메타데이터만 저장하고, 저장 실패는 예외 대신 False로 알려 분석을 막지 않는지 확인합니다."""
        result = {**self.result, "transcript_path": None, "transcript_segments_path": None}
        self.assertTrue(await media.store_artifacts(self.video, result))
        self.video.user_id = None
        with self.assertLogs("backend.storage.media", "WARNING"):
            self.assertFalse(await media.store_artifacts(self.video, result))
        await media.delete_artifacts(self.video)

    async def test_s3_artifacts_use_recorded_bucket(self):
        """S3 모드에서는 영상에 기록된 버킷의 artifacts/ 경로로 업로드하는지 확인합니다."""
        client = Mock()
        self.video.storage_bucket = "recorded"
        with patch.dict(os.environ, {"MEDIA_STORAGE": "s3", "S3_BUCKET": "configured", "S3_ENDPOINT_URL": ""}), patch.object(s3_backend, "s3_client", return_value=client):
            await media.store_artifacts(self.video, self.result)
        keys = [call.args[2] for call in client.upload_file.call_args_list]
        prefix = f"users/{self.video.user_id}/videos/{self.video.id}/artifacts/"
        self.assertEqual(keys, [prefix + "metadata.json", prefix + "transcript.txt", prefix + "segments.json"])
        self.assertEqual({call.args[1] for call in client.upload_file.call_args_list}, {"recorded"})

    async def test_local_thumbnail_is_kept_at_legacy_path_and_deleted(self):
        """로컬 썸네일을 기존 images/{video_id}.jpg 경로에 두고 영상 삭제 시 지우는지 확인합니다."""
        image = self.work / "thumb.jpg"
        image.write_bytes(b"jpeg")
        await media.store_thumbnail(self.video, image)
        stored = media.local_thumbnail_path(f"{self.video.id}.jpg")
        self.assertEqual(stored, (self.root / "store" / "images" / f"{self.video.id}.jpg").resolve())
        self.assertEqual(stored.read_bytes(), b"jpeg")
        self.video.thumbnail_url = f"/images/{self.video.id}.jpg"
        media.delete_local_thumbnail(self.video)
        self.assertFalse(stored.exists())
        with self.assertRaises(MediaStorageError):
            media.local_thumbnail_path("../secret.jpg")


if __name__ == "__main__":
    unittest.main()
