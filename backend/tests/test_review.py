import os
import unittest
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import httpx
from sqlalchemy import ARRAY, JSON, create_engine, event, select
from sqlalchemy.orm import Session

from backend.api import auth, main, review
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


if __name__ == "__main__":
    unittest.main()
