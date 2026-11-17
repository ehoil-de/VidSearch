from __future__ import annotations

import argparse
import html
import json
import platform
import sys
import time
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import UTC, datetime
from pathlib import Path


class ReportResult(unittest.TextTestResult):
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.records = {}
        self.started = {}

    def record(self, test, status, detail=""):
        record = self.records.setdefault(test.id(), {
            "id": test.id(), "description": test.shortDescription() or "", "status": status,
            "duration_seconds": 0, "details": [],
        })
        priority = {"passed": 0, "expected_failure": 0, "skipped": 1, "unexpected_success": 2, "failed": 3, "error": 4}
        if priority[status] >= priority[record["status"]]:
            record["status"] = status
        if detail:
            record["details"].append(detail)

    def startTest(self, test):
        super().startTest(test)
        self.started[test.id()] = time.perf_counter()

    def stopTest(self, test):
        if test.id() in self.records:
            self.records[test.id()]["duration_seconds"] = round(time.perf_counter() - self.started[test.id()], 6)
        super().stopTest(test)

    def addSuccess(self, test):
        super().addSuccess(test)
        self.record(test, "passed")

    def addFailure(self, test, err):
        super().addFailure(test, err)
        self.record(test, "failed", self._exc_info_to_string(err, test))

    def addError(self, test, err):
        super().addError(test, err)
        self.record(test, "error", self._exc_info_to_string(err, test))

    def addSkip(self, test, reason):
        super().addSkip(test, reason)
        self.record(test, "skipped", reason)

    def addExpectedFailure(self, test, err):
        super().addExpectedFailure(test, err)
        self.record(test, "expected_failure", self._exc_info_to_string(err, test))

    def addUnexpectedSuccess(self, test):
        super().addUnexpectedSuccess(test)
        self.record(test, "unexpected_success")

    def addSubTest(self, test, subtest, err):
        super().addSubTest(test, subtest, err)
        if err is not None:
            status = "failed" if issubclass(err[0], test.failureException) else "error"
            self.record(test, status, f"{subtest.id()}\n{self._exc_info_to_string(err, test)}")


class Tee:
    def __init__(self, terminal, logfile):
        self.terminal = terminal
        self.logfile = logfile

    def write(self, value):
        self.terminal.write(value)
        self.logfile.write(value)
        return len(value)

    def flush(self):
        self.terminal.flush()
        self.logfile.flush()


def build_report(result: ReportResult, started_at: str, duration: float) -> dict:
    records = list(result.records.values())
    counts = {status: sum(record["status"] == status for record in records) for status in (
        "passed", "failed", "error", "skipped", "expected_failure", "unexpected_success",
    )}
    return {
        "started_at": started_at,
        "python_version": platform.python_version(),
        "duration_seconds": round(duration, 6),
        "tests_run": result.testsRun,
        "successful": result.wasSuccessful() and result.testsRun > 0,
        "counts": counts,
        "tests": records,
    }


def render_html(report: dict) -> str:
    counts = report["counts"]
    success = report["successful"]
    total = report["tests_run"]
    rate = 100 * counts["passed"] / total if total else 0
    labels = {
        "passed": "PASS", "failed": "FAIL", "error": "ERROR", "skipped": "SKIP",
        "expected_failure": "EXPECTED FAILURE", "unexpected_success": "UNEXPECTED SUCCESS",
    }
    rows = []
    for record in report["tests"]:
        test_id = html.escape(record["id"])
        description = html.escape(record.get("description") or "설명이 등록되지 않은 테스트입니다.")
        status = record["status"]
        details = "\n\n".join(record["details"])
        evidence = f'<details><summary>상세 결과</summary><pre>{html.escape(details)}</pre></details>' if details else ""
        rows.append(
            f'<tr data-status="{status}"><td><span class="badge {status}">{labels[status]}</span></td>'
            f'<td><div class="test-description">{description}</div><code class="muted">{test_id}</code>{evidence}</td><td>{record["duration_seconds"]:.3f}s</td></tr>'
        )
    failures = counts["failed"] + counts["error"] + counts["unexpected_success"]
    skipped = counts["skipped"] + counts["expected_failure"]
    stamp = html.escape(report["started_at"])
    return f'''<!doctype html>
<html lang="ko"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>VidSearch · Backend Test Report</title>
<style>
:root {{ color-scheme: light; font-family: system-ui, -apple-system, sans-serif; color: #16263b; background: #f2f5fa; }}
* {{ box-sizing: border-box; }}
body {{ margin: 0; }}
main {{ max-width: 1160px; margin: auto; padding: 48px 28px; }}
header {{ border-top: 5px solid #2563eb; padding: 26px 0; }}
.eyebrow {{ color: #2563eb; font-size: 12px; font-weight: 800; letter-spacing: .15em; }}
h1 {{ margin: 12px 0; font-size: clamp(28px, 5vw, 42px); letter-spacing: -.04em; }}
h2 {{ margin: 0 0 16px; font-size: 19px; }}
p {{ line-height: 1.7; }}
.muted, small {{ color: #63738a; }}
.metrics {{ display: grid; grid-template-columns: repeat(4, 1fr); gap: 14px; margin: 14px 0 24px; }}
.card, section {{ background: white; border: 1px solid #dce4ef; border-radius: 14px; padding: 24px; }}
.metric {{ font-size: 36px; font-weight: 750; margin-top: 12px; }}
.success {{ color: #087f5b; }} .danger {{ color: #ba2535; }}
.summary {{ display: flex; align-items: center; justify-content: space-between; gap: 24px; }}
.track {{ background: #e8eef6; height: 12px; border-radius: 20px; overflow: hidden; margin-top: 20px; }}
.fill {{ width: {min(rate, 100):.2f}%; height: 100%; background: #16a779; }}
section {{ margin-top: 20px; }}
.toolbar {{ display: flex; justify-content: space-between; flex-wrap: wrap; gap: 12px; align-items: center; }}
button, select, input {{ font: inherit; border: 1px solid #cbd6e5; background: white; padding: 9px 12px; border-radius: 7px; }}
button {{ cursor: pointer; }} input {{ width: min(100%, 340px); }}
.filters {{ display: flex; gap: 10px; flex-wrap: wrap; margin-bottom: 18px; }}
.table-wrap {{ overflow-x: auto; }}
table {{ width: 100%; border-collapse: collapse; font-size: 13px; }}
th {{ text-align: left; color: #63738a; font-size: 11px; letter-spacing: .06em; }}
td, th {{ padding: 15px 10px; border-bottom: 1px solid #e8eef6; vertical-align: top; }}
td:last-child {{ white-space: nowrap; text-align: right; }}
code {{ overflow-wrap: anywhere; }}
.test-description {{ font-size: 14px; font-weight: 600; line-height: 1.6; margin-bottom: 6px; }}
.badge {{ display: inline-block; padding: 5px 8px; border-radius: 5px; font-size: 10px; font-weight: 800; white-space: nowrap; }}
.passed {{ background: #e3f8ef; color: #087f5b; }}
.failed, .error, .unexpected_success {{ background: #ffe6e9; color: #ba2535; }}
.skipped, .expected_failure {{ background: #fff3d4; color: #8c6500; }}
pre {{ white-space: pre-wrap; overflow-wrap: anywhere; padding: 14px; background: #f5f7fb; font-size: 12px; }}
details {{ margin-top: 12px; }} summary {{ cursor: pointer; color: #2563eb; }}
.scope {{ display: grid; grid-template-columns: 1fr 1fr; gap: 24px; font-size: 14px; }}
li {{ margin: 8px 0; line-height: 1.6; }} a {{ color: #2563eb; }}
footer {{ font-size: 12px; color: #63738a; margin-top: 20px; line-height: 1.8; }}
@media (max-width: 650px) {{ main {{ padding: 24px 14px; }} .metrics {{ grid-template-columns: 1fr 1fr; }} .scope {{ grid-template-columns: 1fr; }} }}
@media print {{ :root {{ background: white; }} main {{ padding: 0; max-width: none; }} .no-print {{ display: none; }} section, .card {{ border-radius: 0; }} tr {{ break-inside: avoid; }} tr[hidden] {{ display: table-row; }} details pre {{ display: block; }} }}
</style></head><body><main>
<header><div class="eyebrow">VIDSEARCH / QUALITY EVIDENCE</div>
<div class="toolbar"><h1>백엔드 테스트 실행 보고서</h1><button class="no-print" onclick="window.print()">인쇄 / PDF 저장</button></div>
<p class="muted">unittest 실제 실행 결과 · {stamp} · Python {html.escape(report["python_version"])}</p></header>
<div class="metrics">
<div class="card"><small>실행 테스트</small><div class="metric">{total}</div></div>
<div class="card"><small>통과</small><div class="metric success">{counts["passed"]}</div></div>
<div class="card"><small>실패 / 오류 / 예상 밖 성공</small><div class="metric danger">{failures}</div></div>
<div class="card"><small>건너뜀 / 예상된 실패</small><div class="metric">{skipped}</div></div>
</div>
<section><div class="summary"><div><h2 class="{'success' if success else 'danger'}">{'검증 성공' if success else '검증 미통과'}</h2>
<small>실행 시간 {report["duration_seconds"]:.3f}s · 하위 시나리오는 상위 테스트에 포함하여 집계</small></div>
<div class="metric">{rate:.1f}% <small style="font-size:13px">통과율</small></div></div><div class="track"><div class="fill"></div></div></section>
<section><div class="toolbar"><h2>테스트별 결과</h2><span class="no-print"><a href="results.json">JSON</a> · <a href="test-output.log">실행 로그</a></span></div>
<div class="filters no-print"><input id="query" aria-label="테스트 검색" placeholder="테스트 이름 또는 설명으로 검색">
<select id="status" aria-label="결과 필터"><option value="all">전체 결과</option>{''.join(f'<option value="{key}">{value}</option>' for key, value in labels.items())}</select></div>
<div class="table-wrap"><table><thead><tr><th>RESULT</th><th>TEST CASE</th><th>DURATION</th></tr></thead><tbody>{''.join(rows)}</tbody></table></div></section>
<section><h2>검증 범위와 해석</h2><div class="scope"><div><strong>현재 백엔드 테스트 구성</strong><ul>
<li>로그인·사용자별 데이터 접근·검색·썸네일 검증</li><li>클라우드 토큰 분리·OAuth state 검증</li>
<li>업로드·Worker 소유권 및 기존 파일·오디오 처리 회귀 검증</li></ul></div><div><strong>이 보고서가 보장하지 않는 범위</strong><ul>
<li>소유권 테스트는 ASGI 요청과 SQLite를 사용하며 외부 호출을 대체합니다.</li>
<li>실제 PostgreSQL·외부 OAuth·AI·AWS 통합 및 브라우저 화면은 별도 검증 대상입니다.</li>
<li>통과율은 테스트 결과 비율이며 코드 커버리지나 보안 인증을 의미하지 않습니다.</li></ul></div></div></section>
<footer>실제 실행 데이터로 자동 생성됨. 경고와 출력은 실행 로그에서 확인할 수 있습니다.<br>
재실행: <code>make test-backend-report</code> · 이 파일은 해당 실행 시점의 결과입니다.</footer>
</main><script>
const query = document.getElementById('query');
const status = document.getElementById('status');
function filterRows() {{
  document.querySelectorAll('tbody tr').forEach(row => {{
    row.hidden = !(row.textContent.toLowerCase().includes(query.value.toLowerCase()) &&
      (status.value === 'all' || row.dataset.status === status.value));
  }});
}}
query.addEventListener('input', filterRows);
status.addEventListener('change', filterRows);
</script></body></html>'''


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Run backend unittest and generate HTML, JSON, and log reports.")
    parser.add_argument("--output-dir", type=Path, default=root / "reports" / "backend")
    args = parser.parse_args()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    started_at = datetime.now(UTC).isoformat(timespec="seconds")
    started = time.perf_counter()
    with (args.output_dir / "test-output.log").open("w", encoding="utf-8") as logfile:
        with redirect_stdout(Tee(sys.stdout, logfile)), redirect_stderr(Tee(sys.stderr, logfile)):
            print(f"VidSearch backend tests | {started_at}")
            suite = unittest.defaultTestLoader.discover(str(root / "backend" / "tests"))
            result = unittest.TextTestRunner(verbosity=2, resultclass=ReportResult).run(suite)
    report = build_report(result, started_at, time.perf_counter() - started)
    (args.output_dir / "results.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (args.output_dir / "index.html").write_text(render_html(report), encoding="utf-8")
    print(f"\nHTML report: {args.output_dir / 'index.html'}")
    print(f"JSON and execution log: {args.output_dir}")
    return 0 if report["successful"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
