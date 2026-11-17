import io
import json
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest.mock import patch

from backend.test_report import ReportResult, build_report, main, render_html


class TestReportTests(unittest.TestCase):
    def run_cases(self, case_type):
        suite = unittest.defaultTestLoader.loadTestsFromTestCase(case_type)
        result = unittest.TextTestRunner(stream=io.StringIO(), resultclass=ReportResult).run(suite)
        return build_report(result, "2026-10-27T00:00:00+00:00", 1.25)

    def test_subtest_failures_are_not_reported_as_passes(self):
        """하위 시나리오의 실패·오류를 통과로 오인하지 않고 상위 테스트 결과에 반영하는지 확인합니다."""
        class Cases(unittest.TestCase):
            def test_failure(self):
                with self.subTest(user="other"):
                    self.fail("access was allowed")

            def test_error(self):
                with self.subTest(user="other"):
                    raise RuntimeError("database error")

            def test_success(self):
                self.assertTrue(True)

        report = self.run_cases(Cases)
        self.assertFalse(report["successful"])
        self.assertEqual(report["tests_run"], 3)
        self.assertEqual(report["counts"]["passed"], 1)
        self.assertEqual(report["counts"]["failed"], 1)
        self.assertEqual(report["counts"]["error"], 1)
        self.assertIn("user='other'", report["tests"][0]["details"][0])

    def test_skipped_and_expected_failures_are_distinct_from_passes(self):
        """건너뛴 테스트와 예상된 실패를 일반 통과와 구분하여 집계하는지 확인합니다."""
        class Cases(unittest.TestCase):
            @unittest.skip("service unavailable")
            def test_skip(self):
                pass

            @unittest.expectedFailure
            def test_expected_failure(self):
                self.fail("known issue")

        report = self.run_cases(Cases)
        self.assertTrue(report["successful"])
        self.assertEqual(report["counts"]["passed"], 0)
        self.assertEqual(report["counts"]["skipped"], 1)
        self.assertEqual(report["counts"]["expected_failure"], 1)

    def test_unexpected_success_marks_report_unsuccessful(self):
        """실패가 예상된 테스트가 성공하면 보고서 전체를 미통과로 처리하는지 확인합니다."""
        class Cases(unittest.TestCase):
            @unittest.expectedFailure
            def test_unexpected_success(self):
                pass

        report = self.run_cases(Cases)
        self.assertFalse(report["successful"])
        self.assertEqual(report["counts"]["unexpected_success"], 1)

    def test_html_escapes_error_details(self):
        """테스트 설명과 오류 메시지의 HTML을 escape하여 보고서에서 코드로 실행되지 않도록 하는지 확인합니다."""
        class Cases(unittest.TestCase):
            def test_failure(self):
                """<b>오류 설명</b>"""
                self.fail("<script>alert('unsafe')</script>")

        rendered = render_html(self.run_cases(Cases))
        self.assertIn("&lt;script&gt;", rendered)
        self.assertNotIn("<script>alert('unsafe')</script>", rendered)
        self.assertIn("&lt;b&gt;오류 설명&lt;/b&gt;", rendered)
        self.assertNotIn("<b>오류 설명</b>", rendered)
        self.assertIn("검증 미통과", rendered)

    def test_empty_suite_is_not_reported_as_success(self):
        """실행할 테스트가 없으면 성공이나 100% 통과로 표시하지 않는지 확인합니다."""
        class Cases(unittest.TestCase):
            pass

        report = self.run_cases(Cases)
        self.assertFalse(report["successful"])
        self.assertEqual(report["tests_run"], 0)
        self.assertIn("0.0%", render_html(report))

    def test_command_writes_artifacts_and_returns_failure_exit_code(self):
        """성공·실패 시 HTML·JSON·로그와 테스트 설명을 저장하고 올바른 종료 코드를 반환하는지 확인합니다."""
        for fail in (False, True):
            class Cases(unittest.TestCase):
                def test_example(self):
                    """테스트 설명이 모든 결과물에 포함되는지 확인합니다."""
                    if fail:
                        self.fail("sample failure")

            suite = unittest.defaultTestLoader.loadTestsFromTestCase(Cases)
            with (
                self.subTest(fail=fail),
                tempfile.TemporaryDirectory() as directory,
                patch("sys.argv", ["test_report", "--output-dir", directory]),
                patch.object(unittest.defaultTestLoader, "discover", return_value=suite),
                redirect_stdout(io.StringIO()),
                redirect_stderr(io.StringIO()),
            ):
                self.assertEqual(main(), 1 if fail else 0)
                output = Path(directory)
                report = json.loads((output / "results.json").read_text(encoding="utf-8"))
                self.assertEqual(report["successful"], not fail)
                self.assertEqual(report["counts"]["failed"], int(fail))
                description = "테스트 설명이 모든 결과물에 포함되는지 확인합니다."
                self.assertEqual(report["tests"][0]["description"], description)
                self.assertIn(description, (output / "index.html").read_text(encoding="utf-8"))
                self.assertIn(description, (output / "test-output.log").read_text(encoding="utf-8"))
                self.assertIn("검증 미통과" if fail else "검증 성공", (output / "index.html").read_text(encoding="utf-8"))
                self.assertIn("FAILED" if fail else "OK", (output / "test-output.log").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
