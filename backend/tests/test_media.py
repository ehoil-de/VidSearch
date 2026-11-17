from __future__ import annotations

import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from backend.worker.services.media import split_audio


class SplitAudioTests(unittest.TestCase):
    def test_returns_original_file_when_single_chunk_is_enough(self) -> None:
        """짧은 오디오는 불필요하게 분할하지 않고 원본 파일을 사용하는지 확인합니다."""
        with tempfile.TemporaryDirectory() as tmpdir:
            audio_path = Path(tmpdir) / "sample.mp3"
            audio_path.write_bytes(b"audio")

            chunks = split_audio(audio_path, Path(tmpdir) / "chunks", duration_sec=60.0, audio_format="mp3")

            self.assertEqual(chunks, [(audio_path.resolve(), 0.0)])

    @patch("backend.worker.services.media.subprocess.run")
    def test_splits_long_audio_into_expected_chunks(self, mock_run) -> None:
        """긴 오디오의 청크 수·시작 시간·ffmpeg 분할 호출 횟수를 확인합니다."""
        with tempfile.TemporaryDirectory() as tmpdir:
            audio_path = Path(tmpdir) / "sample.wav"
            audio_path.write_bytes(b"audio")

            chunks = split_audio(audio_path, Path(tmpdir) / "chunks", duration_sec=1200.0, audio_format="wav")

            self.assertEqual(len(chunks), 3)
            self.assertEqual(chunks[0][1], 0.0)
            self.assertEqual(chunks[1][1], 400.0)
            self.assertEqual(chunks[2][1], 800.0)
            self.assertEqual(mock_run.call_count, 3)


if __name__ == "__main__":
    unittest.main()
