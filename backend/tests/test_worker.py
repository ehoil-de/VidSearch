from __future__ import annotations

import unittest

from backend.worker.worker import _find_sentence_cutoff


class FindSentenceCutoffTests(unittest.TestCase):
    def test_returns_last_sentence_end_in_overlap(self) -> None:
        """전사 청크가 겹치는 구간에서 마지막 완전한 문장 끝을 병합 경계로 선택하는지 확인합니다."""
        segments = [
            {"start": 0.0, "end": 8.0, "text": "intro"},
            {"start": 8.0, "end": 12.0, "text": "First full sentence."},
            {"start": 12.0, "end": 16.0, "text": "second clause"},
            {"start": 16.0, "end": 20.0, "text": "Final sentence!"},
        ]

        cutoff = _find_sentence_cutoff(segments, overlap_start=10.0)

        self.assertEqual(cutoff, 20.0)

    def test_falls_back_to_overlap_start_when_no_sentence_end(self) -> None:
        """겹치는 구간에 문장 끝이 없으면 해당 구간 시작점을 병합 경계로 사용하는지 확인합니다."""
        segments = [
            {"start": 0.0, "end": 5.0, "text": "intro"},
            {"start": 5.0, "end": 10.0, "text": "mid phrase"},
            {"start": 10.0, "end": 15.0, "text": "tail fragment"},
        ]

        cutoff = _find_sentence_cutoff(segments, overlap_start=9.0)

        self.assertEqual(cutoff, 9.0)


if __name__ == "__main__":
    unittest.main()
