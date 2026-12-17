import os
import unittest
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import httpx
from sqlalchemy import ARRAY, JSON, create_engine, event, select
from sqlalchemy.orm import Session

from backend.api import auth, main, review, review_metrics
from backend.db.database import Base, get_db
from backend.db.models import AuthSession, Segment, SegmentRevision, Summary, User, Video
from backend.tests.test_ownership import DatabaseSession


class ReviewApiTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.dict(os.environ, {"MEDIA_STORAGE": "local", "SEARCH_MODE": "keyword"}))
        for table in Base.metadata.tables.values():
            for column in table.columns:
                if isinstance(column.type, ARRAY):
                    self.enterContext(patch.object(column, "type", column.type.with_variant(JSON(), "sqlite")))
        self.engine = create_engine("sqlite://")
        event.listen(self.engine, "connect", lambda connection, record: connection.execute("PRAGMA foreign_keys=ON"))
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine, expire_on_commit=False)
        self.addCleanup(self.session.close)
        self.db = DatabaseSession(self.session)

        self.users, self.tokens = [], ["review-a", "review-b"]
        for index in range(2):
            user = User(id=uuid.uuid4(), google_sub=f"review-{index}", email=f"review{index}@example.com")
            self.session.add_all([user, AuthSession(
                user=user, token_hash=auth._token_hash(self.tokens[index]),
                expires_at=datetime.now(UTC).replace(tzinfo=None) + timedelta(days=1),
            )])
            self.users.append(user)
        self.video = Video(id=uuid.uuid4(), user=self.users[0], filename="lecture.mp4", filesize=1, status="completed", duration=30, full_text="old")
        self.video.segments = [
            Segment(index=0, start_time=0, end_time=4.5, text="hello world"),
            Segment(index=1, start_time=4.5, end_time=9.25, text="this is vid search"),
            Segment(index=2, start_time=9.25, end_time=12, text="goodbye"),
        ]
        self.video.summary = Summary(summary="summary", keywords=["k"], mvk=["m"])
        self.pending = Video(id=uuid.uuid4(), user=self.users[0], filename="pending.mp4", filesize=1, status="transcribing")
        self.pending.segments = [Segment(index=0, start_time=0, end_time=1, text="draft")]
        self.session.add_all([self.video, self.pending])
        self.session.commit()

        async def database_override():
            yield self.db

        previous = main.app.dependency_overrides.copy()
        main.app.dependency_overrides[get_db] = database_override
        self.addCleanup(lambda: (main.app.dependency_overrides.clear(), main.app.dependency_overrides.update(previous)))
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)
        self.login(0)

    def login(self, index):
        self.client.cookies.set(auth.SESSION_COOKIE, self.tokens[index])

    def url(self, index=1, suffix="", video=None):
        return f"/videos/{(video or self.video).id}/segments/{index}{suffix}"

    def segment(self, index=1) -> Segment:
        self.session.expire_all()
        return self.session.scalar(select(Segment).where(Segment.video_id == self.video.id, Segment.index == index))

    def revisions(self, index=1) -> list[SegmentRevision]:
        return list(self.session.scalars(select(SegmentRevision).where(SegmentRevision.segment_id == self.segment(index).id).order_by(SegmentRevision.created_at)))

    async def test_edit_records_revision_and_updates_full_text(self):
        """세그먼트를 수정하면 edited 상태·이력·전체 텍스트가 함께 바뀌고 영상 조회에도 반영되는지 확인합니다."""
        response = await self.client.patch(self.url(), json={"text": "  this is VidSearch  ", "base_text": "this is vid search"})
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["segment"]["text"], "this is VidSearch")
        self.assertEqual(body["segment"]["review_status"], "edited")
        self.assertEqual(body["review"], {"total": 3, "auto": 2, "edited": 1, "approved": 0})
        [revision] = self.revisions()
        self.assertEqual((revision.action, revision.before_text, revision.after_text), ("edit", "this is vid search", "this is VidSearch"))
        self.assertEqual((revision.before_status, revision.after_status, revision.user_id), ("auto", "edited", self.users[0].id))
        self.session.refresh(self.video)
        self.assertEqual(self.video.full_text, "hello world\nthis is VidSearch\ngoodbye")
        detail = (await self.client.get(f"/videos/{self.video.id}")).json()["result"]
        self.assertEqual(detail["segments"][1]["review_status"], "edited")
        self.assertEqual(detail["review"]["edited"], 1)

    async def test_edit_rejects_invalid_text_and_stale_base(self):
        """빈 텍스트·너무 긴 텍스트·오래된 base_text는 거부하고, 같은 텍스트는 이력 없이 무시하는지 확인합니다."""
        for text, status in (("   ", 400), ("x" * (review.MAX_SEGMENT_TEXT + 1), 400)):
            response = await self.client.patch(self.url(), json={"text": text})
            self.assertEqual(response.status_code, status)
        response = await self.client.patch(self.url(), json={"text": "new", "base_text": "someone else's version"})
        self.assertEqual(response.status_code, 409)
        response = await self.client.patch(self.url(), json={"text": " this is vid search "})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["segment"]["review_status"], "auto")
        self.assertEqual(self.revisions(), [])
        self.assertEqual(self.segment().text, "this is vid search")

    async def test_approve_is_idempotent(self):
        """승인은 approved 상태로 바꾸고 이미 승인된 구간을 다시 승인해도 이력을 늘리지 않는지 확인합니다."""
        for _ in range(2):
            response = await self.client.post(self.url(0, "/approve"))
            self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["segment"]["review_status"], "approved")
        self.assertIsNotNone(response.json()["segment"]["reviewed_at"])
        self.assertEqual([revision.action for revision in self.revisions(0)], ["approve"])
        self.assertEqual(self.segment(0).text, "hello world")

    async def test_revert_restores_model_text_after_several_edits(self):
        """여러 번 수정한 뒤 되돌리면 모델이 처음 만든 텍스트와 auto 상태로 돌아가고 되돌린 기록도 남는지 확인합니다."""
        response = await self.client.post(self.url(suffix="/revert"))
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.revisions(), [])
        await self.client.patch(self.url(), json={"text": "first edit"})
        await self.client.patch(self.url(), json={"text": "second edit"})
        await self.client.post(self.url(suffix="/approve"))
        response = await self.client.post(self.url(suffix="/revert"))
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["segment"]["text"], "this is vid search")
        self.assertEqual(response.json()["segment"]["review_status"], "auto")
        self.assertIsNone(response.json()["segment"]["reviewed_at"])
        self.assertEqual([revision.action for revision in self.revisions()], ["edit", "edit", "approve", "revert"])
        self.session.refresh(self.video)
        self.assertIn("this is vid search", self.video.full_text)

    async def test_revisions_are_listed_newest_first(self):
        """이력 조회가 최신 변경부터 이전·이후 값과 수정자를 돌려주는지 확인합니다."""
        await self.client.patch(self.url(), json={"text": "first edit"})
        await self.client.post(self.url(suffix="/approve"))
        response = await self.client.get(self.url(suffix="/revisions"))
        self.assertEqual(response.status_code, 200)
        revisions = response.json()["revisions"]
        self.assertEqual([revision["action"] for revision in revisions], ["approve", "edit"])
        self.assertEqual(revisions[1]["before_text"], "this is vid search")
        self.assertEqual(revisions[1]["user_id"], str(self.users[0].id))

    async def test_review_is_owner_only_and_requires_completed_video(self):
        """다른 사용자·없는 구간은 404, 분석 중인 영상은 409로 막고 데이터를 바꾸지 않는지 확인합니다."""
        self.login(1)
        for method, suffix in (("PATCH", ""), ("POST", "/approve"), ("POST", "/revert"), ("GET", "/revisions")):
            response = await self.client.request(method, self.url(suffix=suffix), json={"text": "hijack"} if method == "PATCH" else None)
            self.assertEqual(response.status_code, 404, (method, suffix))
        self.login(0)
        response = await self.client.patch(self.url(index=9), json={"text": "x"})
        self.assertEqual(response.status_code, 404)
        response = await self.client.patch(self.url(index=0, video=self.pending), json={"text": "x"})
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.segment().text, "this is vid search")
        self.assertEqual(self.session.scalar(select(SegmentRevision.id).limit(1)), None)

    async def test_edit_refreshes_search_documents_when_hybrid_search_is_on(self):
        """의미 검색을 켠 경우 수정한 텍스트로 검색 문서를 다시 만들고 임베딩 갱신을 예약하는지 확인합니다."""
        with (
            patch.object(review.embeddings, "enabled", return_value=True),
            patch.object(review.indexing, "sync_video_documents", new_callable=AsyncMock) as sync,
            patch.object(review.indexing, "index_pending", new_callable=AsyncMock) as pending,
        ):
            response = await self.client.patch(self.url(), json={"text": "reindexed"})
            self.assertEqual(response.status_code, 200)
            sync.assert_awaited_once()
            self.assertEqual(sync.await_args.args[1].id, self.video.id)
            pending.assert_called_once_with(video_id=self.video.id)


    async def test_export_srt_and_vtt_use_reviewed_text(self):
        """SRT·VTT 내보내기가 검수된 텍스트와 형식별 시간 표기를 쓰고 첨부 파일로 내려가는지 확인합니다."""
        await self.client.patch(self.url(), json={"text": "this is VidSearch"})
        response = await self.client.get(f"/videos/{self.video.id}/export", params={"format": "srt"})
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.headers["content-type"].startswith("application/x-subrip"))
        self.assertIn('filename="lecture.srt"', response.headers["content-disposition"])
        self.assertEqual(response.headers["cache-control"], "private, no-store")
        self.assertEqual(response.text.split("\n\n")[1], "2\n00:00:04,500 --> 00:00:09,250\nthis is VidSearch")
        response = await self.client.get(f"/videos/{self.video.id}/export", params={"format": "vtt"})
        self.assertTrue(response.text.startswith("WEBVTT\n"))
        self.assertIn("00:00:09.250 --> 00:00:12.000\ngoodbye", response.text)

    async def test_export_json_dataset_keeps_model_text_and_filters_approved(self):
        """JSON 데이터셋이 검수 상태·모델 원문을 담고, approved_only면 승인된 구간만 내보내는지 확인합니다."""
        await self.client.patch(self.url(), json={"text": "this is VidSearch"})
        await self.client.post(self.url(suffix="/approve"))
        await self.client.post(self.url(0, "/approve"))
        response = await self.client.get(f"/videos/{self.video.id}/export", params={"format": "json"})
        dataset = response.json()
        self.assertEqual(dataset["schema"], review.DATASET_SCHEMA)
        self.assertEqual(dataset["video"]["filename"], "lecture.mp4")
        self.assertEqual(dataset["annotations"]["keywords"], ["k"])
        self.assertEqual(dataset["review"], {"total": 3, "auto": 1, "edited": 0, "approved": 2, "approved_only": False})
        edited = dataset["segments"][1]
        self.assertEqual((edited["text"], edited["model_text"], edited["review_status"]), ("this is VidSearch", "this is vid search", "approved"))
        self.assertEqual(dataset["segments"][2]["model_text"], "goodbye")
        response = await self.client.get(f"/videos/{self.video.id}/export", params={"format": "json", "approved_only": "true"})
        self.assertEqual([segment["index"] for segment in response.json()["segments"]], [0, 1])
        self.assertTrue(response.json()["review"]["approved_only"])

    async def test_export_is_owner_only_and_validates_format(self):
        """다른 사용자는 404, 분석 중 영상은 409, 지원하지 않는 형식은 422로 막는지 확인합니다."""
        response = await self.client.get(f"/videos/{self.video.id}/export", params={"format": "docx"})
        self.assertEqual(response.status_code, 422)
        response = await self.client.get(f"/videos/{self.pending.id}/export")
        self.assertEqual(response.status_code, 409)
        self.login(1)
        response = await self.client.get(f"/videos/{self.video.id}/export")
        self.assertEqual(response.status_code, 404)


    async def test_metrics_compare_reviewed_text_with_model_text(self):
        """검수한 구간만 모델 원문과 비교하고, 되돌린 구간과 검수 전 구간은 제외하는지 확인합니다."""
        empty = await self.client.get(f"/videos/{self.video.id}/review/metrics")
        self.assertEqual(empty.status_code, 200, empty.text)
        self.assertEqual((empty.json()["reviewed"], empty.json()["cer"], empty.json()["segments"]), (0, None, []))

        await self.client.post(self.url(0, "/approve"))
        await self.client.patch(self.url(1), json={"text": "this is VidSearch"})
        await self.client.patch(self.url(2), json={"text": "good bye"})
        await self.client.post(self.url(2, "/revert"))
        body = (await self.client.get(f"/videos/{self.video.id}/review/metrics")).json()
        self.assertEqual((body["total_segments"], body["reviewed"], body["changed"]), (3, 2, 1))
        self.assertEqual(body["segment_error_rate"], 0.5)
        # "this is vid search" -> "this is VidSearch": 대소문자 2글자 치환 + 공백 1글자 삭제
        self.assertEqual(body["cer"], round(3 / (len("hello world") + len("this is VidSearch")), 4))
        self.assertEqual(body["normalized_cer"], 0.0)
        self.assertEqual(body["categories"]["punctuation"], 1)
        self.assertEqual([(item["index"], item["model_text"], item["categories"]) for item in body["segments"]], [(1, "this is vid search", ["punctuation"])])

    async def test_user_metrics_aggregate_only_own_completed_videos(self):
        """사용자 전체 지표가 본인의 완료 영상만 합치고 영상별 요약을 주는지 확인합니다."""
        other = Video(id=uuid.uuid4(), user=self.users[1], filename="other.mp4", filesize=1, status="completed")
        other.segments = [Segment(index=0, start_time=0, end_time=1, text="other", review_status="approved")]
        self.session.add(other)
        self.session.commit()
        await self.client.patch(self.url(0), json={"text": "hello world 2"})
        body = (await self.client.get("/review/metrics")).json()
        self.assertEqual((body["reviewed"], body["changed"], body["categories"]["number"]), (1, 1, 1))
        self.assertEqual([(item["filename"], item["reviewed"]) for item in body["videos"]], [("lecture.mp4", 1)])

        self.login(1)
        self.assertEqual((await self.client.get(f"/videos/{self.video.id}/review/metrics")).status_code, 404)
        self.assertEqual((await self.client.get(f"/videos/{self.pending.id}/review/metrics")).status_code, 404)
        self.assertEqual((await self.client.get("/review/metrics")).json()["videos"], [{"video_id": str(other.id), "filename": "other.mp4", **review_metrics.aggregate([review_metrics.compare("other", "other")])}])


class ExportFormatTests(unittest.TestCase):
    def test_timestamps_and_cue_text_are_safe(self):
        """밀리초 반올림·한 시간 이상 시각·빈 줄과 '-->'가 든 텍스트를 자막 형식에 맞게 바꾸는지 확인합니다."""
        self.assertEqual(review.format_timestamp(3661.2346, ","), "01:01:01,235")
        self.assertEqual(review.format_timestamp(-1, "."), "00:00:00.000")
        self.assertEqual(review.cue_text("a\n\n b --> c "), "a\nb -> c")

    def test_content_disposition_supports_korean_filenames(self):
        """한글 파일명은 UTF-8 filename*로 보내고 ASCII 대체 이름도 함께 넣는지 확인합니다."""
        header = review.content_disposition("강의 1편.mp4", "srt")
        self.assertIn("filename*=UTF-8''%EA%B0%95%EC%9D%98%201%ED%8E%B8.srt", header)
        self.assertRegex(header, r'filename="[A-Za-z0-9_.-]+\.srt"')
        self.assertIn('filename="transcript.json"', review.content_disposition("한글.mp4", "json"))

if __name__ == "__main__":
    unittest.main()
