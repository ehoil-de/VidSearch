import unittest

from backend.api.review_metrics import aggregate, classify, compare, edit_distance, normalize


class EditDistanceTests(unittest.TestCase):
    def test_counts_insertions_deletions_and_substitutions(self):
        """편집 거리가 삽입·삭제·치환을 한 글자씩 세는지 확인합니다."""
        self.assertEqual(edit_distance("", ""), 0)
        self.assertEqual(edit_distance("abc", ""), 3)
        self.assertEqual(edit_distance("kitten", "sitting"), 3)
        self.assertEqual(edit_distance("검수 화면", "검수화면"), 1)
        self.assertEqual(edit_distance("에스쓰리", "S3"), 4)

    def test_normalize_ignores_spacing_punctuation_and_case(self):
        """정규화가 공백·문장부호·대소문자 차이를 없애는지 확인합니다."""
        self.assertEqual(normalize(" Hello, 세계! "), "hello세계")


class ClassifyTests(unittest.TestCase):
    def test_formatting_only_changes(self):
        """띄어쓰기만, 문장부호만 다른 수정을 내용 오류와 구분하는지 확인합니다."""
        self.assertEqual(classify("같은 문장", "같은 문장"), [])
        self.assertEqual(classify("검수화면 입니다", "검수 화면입니다"), ["spacing"])
        self.assertEqual(classify("검수 화면입니다", "검수 화면입니다."), ["punctuation"])

    def test_content_changes_can_have_several_categories(self):
        """숫자·영문·그 밖의 글자 오류를 함께 표시하는지 확인합니다."""
        self.assertEqual(classify("버전 2를 씁니다", "버전 3을 씁니다"), ["number", "other"])
        self.assertEqual(classify("원본을 에스쓰리에 올립니다", "원본을 S3에 올립니다"), ["number", "latin", "other"])
        self.assertEqual(classify("vid search", "VidSearch"), ["punctuation"])
        self.assertEqual(classify("sqs 큐", "SQS 큐"), ["punctuation"])
        self.assertEqual(classify("use rds", "use sqs"), ["latin"])
        self.assertEqual(classify("안녕하세요", "안녕하십니까"), ["other"])


class AggregateTests(unittest.TestCase):
    def test_rates_use_reference_characters_of_reviewed_text(self):
        """CER을 확정 텍스트 글자 수 기준으로 합산하고 유형별 개수를 세는지 확인합니다."""
        result = aggregate([compare("가나다라", "가나다라"), compare(" 가나다 ", "가나라"), compare("12", "13")])
        self.assertEqual((result["reviewed"], result["changed"]), (3, 2))
        self.assertEqual(result["segment_error_rate"], round(2 / 3, 4))
        self.assertEqual(result["cer"], round(2 / 9, 4))
        self.assertEqual(result["categories"], {"spacing": 0, "punctuation": 0, "number": 1, "latin": 0, "other": 1})

    def test_empty_input_has_no_rates(self):
        """검수한 구간이 없으면 비율 대신 None을 돌려주는지 확인합니다."""
        result = aggregate([])
        self.assertEqual((result["reviewed"], result["cer"], result["normalized_cer"], result["segment_error_rate"]), (0, None, None, None))


if __name__ == "__main__":
    unittest.main()
