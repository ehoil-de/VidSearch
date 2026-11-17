from __future__ import annotations

import tempfile
import unittest
import uuid
from pathlib import Path
from unittest.mock import patch

from backend.api.main import _cleanup_generated_files, _save_upload_file, _serialize_video_result
from backend.db.models import Segment, Summary, Video


class FakeUploadFile:
    def __init__(self, payload: bytes) -> None:
        self._payload = payload
        self._offset = 0
        self.closed = False

    async def read(self, size: int) -> bytes:
        if self._offset >= len(self._payload):
            return b""
        chunk = self._payload[self._offset:self._offset + size]
        self._offset += len(chunk)
        return chunk

    async def close(self) -> None:
        self.closed = True


class SaveUploadFileTests(unittest.IsolatedAsyncioTestCase):
    async def test_streams_upload_to_destination_and_returns_size(self) -> None:
        """업로드 파일을 나누어 저장하고 파일 크기와 업로드 종료 처리를 확인합니다."""
        with tempfile.TemporaryDirectory() as tmpdir:
            destination = Path(tmpdir) / "upload.bin"
            upload = FakeUploadFile(b"hello world")

            size = await _save_upload_file(upload, destination)

            self.assertEqual(size, 11)
            self.assertEqual(destination.read_bytes(), b"hello world")
            self.assertTrue(upload.closed)


class CleanupGeneratedFilesTests(unittest.TestCase):
    def test_removes_all_generated_artifacts_for_video(self) -> None:
        """영상 삭제 시 썸네일·메타데이터·오디오·전사 산출물이 모두 정리되는지 확인합니다."""
        video_id = uuid.uuid4()
        video = Video(filename="sample.mp4", filesize=1, thumbnail_url=f"/images/{video_id}.jpg")
        video.id = video_id

        with tempfile.TemporaryDirectory() as tmpdir:
            base = Path(tmpdir)
            images = base / "images"
            metadata = base / "metadata"
            audio = base / "audio"
            transcripts = base / "transcripts"

            (images / "").mkdir(parents=True, exist_ok=True)
            metadata.mkdir(parents=True, exist_ok=True)
            audio.mkdir(parents=True, exist_ok=True)
            (transcripts / "txt").mkdir(parents=True, exist_ok=True)
            (transcripts / "segments").mkdir(parents=True, exist_ok=True)

            (images / f"{video_id}.jpg").write_bytes(b"img")
            (metadata / f"{video_id}.json").write_text("{}")
            (audio / f"{video_id}.mp3").write_bytes(b"mp3")
            (audio / f"{video_id}.wav").write_bytes(b"wav")
            (audio / str(video_id)).mkdir(parents=True, exist_ok=True)
            ((transcripts / "txt" / str(video_id))).mkdir(parents=True, exist_ok=True)
            ((transcripts / "segments" / str(video_id))).mkdir(parents=True, exist_ok=True)

            with (
                patch("backend.api.main.IMAGES_DIR", images),
                patch("backend.api.main.METADATA_DIR", metadata),
                patch("backend.api.main.AUDIO_DIR", audio),
                patch("backend.api.main.TRANSCRIPTS_DIR", transcripts),
            ):
                _cleanup_generated_files(video)

            self.assertFalse((images / f"{video_id}.jpg").exists())
            self.assertFalse((metadata / f"{video_id}.json").exists())
            self.assertFalse((audio / f"{video_id}.mp3").exists())
            self.assertFalse((audio / f"{video_id}.wav").exists())
            self.assertFalse((audio / str(video_id)).exists())
            self.assertFalse((transcripts / "txt" / str(video_id)).exists())
            self.assertFalse((transcripts / "segments" / str(video_id)).exists())


class SerializeVideoResultTests(unittest.TestCase):
    def test_serializes_video_summary_and_segments(self) -> None:
        """영상·요약·키워드·전사 구간·메타데이터가 API 응답으로 올바르게 변환되는지 확인합니다."""
        video_id = uuid.uuid4()
        video = Video(
            id=video_id,
            filename="sample.mp4",
            filesize=123,
            full_text="hello world",
            thumbnail_url="/images/sample.jpg",
            duration=42.5,
            codec="h264",
            width=1920,
            height=1080,
            has_audio=True,
            source_path="/tmp/sample.mp4",
            source_cloud="dropbox",
        )
        summary = Summary(video_id=video_id, summary="summary text", keywords=["a", "b"], mvk=["a", "b", "c"])
        segments = [
            Segment(video_id=video_id, index=0, start_time=0.0, end_time=1.5, text="first"),
            Segment(video_id=video_id, index=1, start_time=1.5, end_time=3.0, text="second"),
        ]

        result = _serialize_video_result(video, summary, segments)

        self.assertEqual(result["text"], "hello world")
        self.assertEqual(result["summary"], "summary text")
        self.assertEqual(result["keywords"], ["a", "b"])
        self.assertEqual(result["mvk"], ["a", "b", "c"])
        self.assertEqual(result["segments"][1]["text"], "second")
        self.assertEqual(result["metadata"]["source_cloud"], "dropbox")


if __name__ == "__main__":
    unittest.main()
