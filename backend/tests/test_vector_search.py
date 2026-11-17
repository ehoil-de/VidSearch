from __future__ import annotations

import os
import unittest
import uuid
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import httpx
from sqlalchemy import ARRAY, JSON, create_engine, event, select
from sqlalchemy.orm import Session

from backend.api import auth, main
from backend.db.database import Base, get_db
from backend.db.models import AuthSession, SearchDocument, Segment, Summary, User, Video
from backend.search import embeddings, indexing, retrieval


class DatabaseSession:
    def __init__(self, session: Session) -> None:
        self.session = session

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def execute(self, statement):
        return self.session.execute(statement)

    async def get(self, model, identity):
        return self.session.get(model, identity)

    def add(self, instance):
        self.session.add(instance)

    async def delete(self, instance):
        self.session.delete(instance)

    async def commit(self):
        self.session.commit()

    async def rollback(self):
        self.session.rollback()

    async def flush(self):
        self.session.flush()

    async def refresh(self, instance):
        self.session.refresh(instance)


# ── 순수 함수 테스트 ──────────────────────────────────────────────


class EmbeddingsTests(unittest.TestCase):
    def test_split_text_keeps_short_text_unchanged(self):
        """짧은 텍스트가 그대로 반환되는지 확인합니다."""
        result = embeddings.split_text("hello world")
        self.assertEqual(result, ["hello world"])

    def test_split_text_breaks_long_text_at_byte_boundary(self):
        """4000바이트를 초과하는 텍스트를 적절히 분할하는지 확인합니다."""
        long_text = "a" * 10000
        chunks = embeddings.split_text(long_text)
        self.assertGreater(len(chunks), 1)
        for chunk in chunks:
            self.assertLessEqual(len(chunk.encode("utf-8")), embeddings.MAX_TEXT_BYTES)
        self.assertEqual("".join(chunks), long_text)

    def test_split_text_handles_empty_string(self):
        """빈 텍스트 입력에 빈 목록을 반환하는지 확인합니다."""
        result = embeddings.split_text("")
        self.assertEqual(result, [])

    def test_split_text_handles_multibyte_characters(self):
        """멀티바이트 문자를 포함한 텍스트를 바이트 경계에서 올바르게 분할하는지 확인합니다."""
        korean_text = "안녕하세요 " * 1000
        chunks = embeddings.split_text(korean_text)
        for chunk in chunks:
            self.assertLessEqual(len(chunk.encode("utf-8")), embeddings.MAX_TEXT_BYTES)
            self.assertTrue(chunk)


class RetrievalTests(unittest.TestCase):
    def test_fuse_ranks_boosts_videos_in_both_results(self):
        """키워드와 의미 검색 모두에 나타난 영상이 한쪽에만 나타난 영상보다 높은 점수를 받는지 확인합니다."""
        a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        scores = retrieval.fuse_ranks([a, b], [b, c])
        self.assertGreater(scores[b], scores[a])
        self.assertGreater(scores[b], scores[c])

    def test_fuse_ranks_handles_empty_lists(self):
        """빈 목록 입력에도 오류 없이 빈 점수 딕셔너리를 반환하는지 확인합니다."""
        self.assertEqual(retrieval.fuse_ranks([], []), {})

    def test_fuse_ranks_ranks_earlier_hits_higher(self):
        """같은 목록에서 순위가 앞선 항목이 더 높은 점수를 받는지 확인합니다."""
        a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        scores = retrieval.fuse_ranks([a, b, c], [])
        self.assertGreater(scores[a], scores[b])
        self.assertGreater(scores[b], scores[c])

    def test_fuse_ranks_includes_all_ids_from_both_lists(self):
        """두 목록의 모든 항목이 결과 딕셔너리에 포함되는지 확인합니다."""
        a, b, c = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        scores = retrieval.fuse_ranks([a], [b, c])
        self.assertIn(a, scores)
        self.assertIn(b, scores)
        self.assertIn(c, scores)

    def test_fuse_ranks_deduplicates_repeated_ids(self):
        """같은 항목이 중복으로 나타나도 한 번만 집계하는지 확인합니다."""
        a = uuid.uuid4()
        scores_once = retrieval.fuse_ranks([a], [a])
        scores_twice = retrieval.fuse_ranks([a, a], [])
        self.assertEqual(len(scores_once), 1)
        self.assertEqual(len(scores_twice), 1)


# ── 색인 생성 테스트 ───────────────────────────────────────────────


class IndexingTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.enterContext(patch.dict(os.environ, {"MEDIA_STORAGE": "local", "TASK_QUEUE": "background"}))
        for table in Base.metadata.tables.values():
            for column in table.columns:
                if isinstance(column.type, ARRAY):
                    self.enterContext(patch.object(column, "type", column.type.with_variant(JSON(), "sqlite")))

        self.engine = create_engine("sqlite://")
        event.listen(self.engine, "connect", lambda conn, rec: conn.execute("PRAGMA foreign_keys=ON"))
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine, expire_on_commit=False)
        self.addCleanup(self.session.close)
        self.db = DatabaseSession(self.session)

        self.user = User(id=uuid.uuid4(), google_sub="google-vec", email="vec@example.com")
        self.video = Video(
            id=uuid.uuid4(), user=self.user, filename="test.mp4",
            filesize=100, status="completed", full_text="hello world",
        )
        self.segment = Segment(video=self.video, index=0, start_time=0.0, end_time=5.0, text="hello world")
        self.summary = Summary(
            video=self.video, summary="summary text",
            keywords=["hello"], mvk=["world"],
        )
        self.session.add_all([self.user, self.video, self.segment, self.summary])
        self.session.commit()

    async def test_sync_creates_documents_for_segments_and_summary(self):
        """전사 구간과 요약의 검색 문서가 올바르게 생성되는지 확인합니다."""
        changed = await indexing.sync_video_documents(self.db, self.video)
        self.session.commit()

        self.assertGreater(changed, 0)
        docs = self.session.scalars(select(SearchDocument).where(SearchDocument.video_id == self.video.id)).all()
        self.assertTrue(any(d.kind == "segment" for d in docs))
        self.assertTrue(any(d.kind in ("summary", "filename") for d in docs))
        for doc in docs:
            self.assertEqual(doc.user_id, self.user.id)
            self.assertEqual(doc.state, "pending")
            self.assertIsNone(doc.embedding)

    async def test_sync_skips_unchanged_documents(self):
        """내용이 변경되지 않은 문서는 다시 생성하지 않는지 확인합니다."""
        await indexing.sync_video_documents(self.db, self.video)
        self.session.commit()

        changed = await indexing.sync_video_documents(self.db, self.video)
        self.session.commit()

        self.assertEqual(changed, 0)

    async def test_sync_updates_changed_segment_text(self):
        """세그먼트 텍스트가 변경되면 기존 문서를 갱신하는지 확인합니다."""
        await indexing.sync_video_documents(self.db, self.video)
        self.session.commit()

        self.segment.text = "completely different content"
        self.session.commit()

        changed = await indexing.sync_video_documents(self.db, self.video)
        self.session.commit()

        self.assertGreater(changed, 0)
        doc = self.session.scalar(
            select(SearchDocument).where(SearchDocument.segment_id == self.segment.id)
        )
        self.assertIsNotNone(doc)
        self.assertIn("completely different content", doc.content)

    async def test_sync_removes_obsolete_documents(self):
        """세그먼트가 삭제되면 연결된 검색 문서도 제거하는지 확인합니다."""
        await indexing.sync_video_documents(self.db, self.video)
        self.session.commit()

        self.session.delete(self.segment)
        self.session.commit()

        # 세그먼트 삭제 후 재동기화
        fresh_video = self.session.get(Video, self.video.id)
        await indexing.sync_video_documents(self.db, fresh_video)
        self.session.commit()

        segment_docs = self.session.scalars(
            select(SearchDocument).where(SearchDocument.segment_id == self.segment.id)
        ).all()
        self.assertEqual(len(segment_docs), 0)

    async def test_sync_skips_non_completed_videos(self):
        """완료되지 않은 영상의 검색 문서를 생성하지 않는지 확인합니다."""
        self.video.status = "uploading"
        self.session.commit()

        changed = await indexing.sync_video_documents(self.db, self.video)

        self.assertEqual(changed, 0)
        docs = self.session.scalars(select(SearchDocument).where(SearchDocument.video_id == self.video.id)).all()
        self.assertEqual(len(docs), 0)

    async def test_sync_skips_anonymous_videos(self):
        """소유자가 없는 영상의 검색 문서를 생성하지 않는지 확인합니다."""
        anon_video = Video(id=uuid.uuid4(), filename="anon.mp4", filesize=100, status="completed")
        self.session.add(anon_video)
        self.session.commit()

        changed = await indexing.sync_video_documents(self.db, anon_video)

        self.assertEqual(changed, 0)


# ── Hybrid 검색 API 테스트 ─────────────────────────────────────────


class HybridSearchAPITests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.enterContext(patch.dict(os.environ, {"MEDIA_STORAGE": "local", "TASK_QUEUE": "background"}))
        for table in Base.metadata.tables.values():
            for column in table.columns:
                if isinstance(column.type, ARRAY):
                    self.enterContext(patch.object(column, "type", column.type.with_variant(JSON(), "sqlite")))

        self.engine = create_engine("sqlite://")
        event.listen(self.engine, "connect", lambda conn, rec: conn.execute("PRAGMA foreign_keys=ON"))
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine, expire_on_commit=False)
        self.addCleanup(self.session.close)
        self.db = DatabaseSession(self.session)
        self.token = "hybrid-session-token"

        self.user = User(id=uuid.uuid4(), google_sub="google-hybrid", email="hybrid@example.com")
        # video_a: "hello" 키워드가 있어 키워드 검색에 걸린다.
        self.video_a = Video(
            id=uuid.uuid4(), user=self.user, filename="video_a.mp4",
            filesize=10, status="completed", duration=30.0,
        )
        self.video_a.segments = [Segment(index=0, start_time=0, end_time=10, text="hello keyword match")]
        self.video_a.summary = Summary(summary="summary a", keywords=["hello"], mvk=[])
        # video_b: 키워드 검색에 걸리지 않고 의미 검색으로만 발견된다.
        self.video_b = Video(
            id=uuid.uuid4(), user=self.user, filename="video_b.mp4",
            filesize=10, status="completed", duration=30.0,
        )
        self.video_b.segments = [Segment(index=0, start_time=0, end_time=10, text="semantic only content")]
        self.video_b.summary = Summary(summary="summary b", keywords=["semantic"], mvk=[])

        self.session.add(AuthSession(
            user=self.user,
            token_hash=auth._token_hash(self.token),
            expires_at=datetime.now(UTC).replace(tzinfo=None) + timedelta(days=1),
        ))
        self.session.add_all([self.user, self.video_a, self.video_b])
        self.session.commit()

        async def database_override():
            yield self.db

        self.previous_overrides = main.app.dependency_overrides.copy()
        main.app.dependency_overrides[get_db] = database_override
        self.addCleanup(self._restore_overrides)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)
        self.client.cookies.set(auth.SESSION_COOKIE, self.token)

    def _restore_overrides(self):
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(self.previous_overrides)

    async def test_keyword_only_mode_excludes_semantic_match_type(self):
        """SEARCH_MODE=keyword에서 의미 검색을 호출하지 않고 semantic 매치 타입이 없는지 확인합니다."""
        with (
            patch.dict(os.environ, {"SEARCH_MODE": "keyword"}),
            patch.object(retrieval, "semantic_hits", new_callable=AsyncMock) as mock_sem,
        ):
            response = await self.client.get("/search?q=hello")

        self.assertEqual(response.status_code, 200)
        mock_sem.assert_not_awaited()
        result = response.json()
        self.assertTrue(any(item["video_id"] == str(self.video_a.id) for item in result))
        for item in result:
            self.assertNotIn("semantic", item.get("match_types", []))

    async def test_hybrid_mode_adds_semantic_only_result(self):
        """SEARCH_MODE=hybrid에서 키워드에 없는 영상이 의미 검색을 통해 결과에 포함되는지 확인합니다."""
        semantic_hit = retrieval.SemanticHit(
            video_id=self.video_b.id, segment_id=None, kind="summary", similarity=0.75,
        )
        with (
            patch.dict(os.environ, {"SEARCH_MODE": "hybrid"}),
            patch.object(embeddings, "enabled", return_value=True),
            patch.object(retrieval, "semantic_hits", new_callable=AsyncMock, return_value=[semantic_hit]),
        ):
            response = await self.client.get("/search?q=hello")

        self.assertEqual(response.status_code, 200)
        result = response.json()
        result_ids = {item["video_id"] for item in result}
        self.assertIn(str(self.video_a.id), result_ids)
        self.assertIn(str(self.video_b.id), result_ids)

        b_item = next(item for item in result if item["video_id"] == str(self.video_b.id))
        self.assertIn("semantic", b_item["match_types"])

    async def test_hybrid_boost_places_dual_match_first(self):
        """키워드와 의미 검색 모두에 나타난 영상이 RRF 점수로 최상위에 위치하는지 확인합니다."""
        # video_a는 키워드 + 의미 모두, video_b는 의미만 매칭
        hit_a = retrieval.SemanticHit(video_id=self.video_a.id, segment_id=None, kind="segment", similarity=0.9)
        hit_b = retrieval.SemanticHit(video_id=self.video_b.id, segment_id=None, kind="summary", similarity=0.7)
        with (
            patch.dict(os.environ, {"SEARCH_MODE": "hybrid"}),
            patch.object(embeddings, "enabled", return_value=True),
            patch.object(retrieval, "semantic_hits", new_callable=AsyncMock, return_value=[hit_a, hit_b]),
        ):
            response = await self.client.get("/search?q=hello")

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result[0]["video_id"], str(self.video_a.id))

    async def test_hybrid_falls_back_to_keyword_on_embedding_error(self):
        """임베딩 API 오류 시 키워드 검색 결과를 그대로 반환하는지 확인합니다."""
        with (
            patch.dict(os.environ, {"SEARCH_MODE": "hybrid"}),
            patch.object(embeddings, "enabled", return_value=True),
            patch.object(retrieval, "semantic_hits", new_callable=AsyncMock, side_effect=embeddings.EmbeddingError("API unavailable")),
        ):
            response = await self.client.get("/search?q=hello")

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(len(result), 1)
        self.assertEqual(result[0]["video_id"], str(self.video_a.id))
        self.assertNotIn("semantic", result[0]["match_types"])

    async def test_semantic_hits_called_with_current_user_id(self):
        """의미 검색이 현재 로그인 사용자 ID로만 호출되는지 확인합니다."""
        with (
            patch.dict(os.environ, {"SEARCH_MODE": "hybrid"}),
            patch.object(embeddings, "enabled", return_value=True),
            patch.object(retrieval, "semantic_hits", new_callable=AsyncMock, return_value=[]) as mock_sem,
        ):
            await self.client.get("/search?q=hello")

        mock_sem.assert_awaited_once()
        called_user_id = mock_sem.call_args.args[1]
        self.assertEqual(called_user_id, self.user.id)

    async def test_semantic_hit_for_other_user_video_not_returned(self):
        """의미 검색이 다른 사용자 영상 ID를 반환해도 최종 결과에 포함되지 않는지 확인합니다."""
        other_user = User(id=uuid.uuid4(), google_sub="google-other", email="other@example.com")
        other_video = Video(
            id=uuid.uuid4(), user=other_user, filename="other.mp4",
            filesize=10, status="completed", duration=30.0,
        )
        self.session.add_all([other_user, other_video])
        self.session.commit()

        # 다른 사용자 영상 ID를 의미 검색 결과로 반환 (실제로는 scope 필터로 차단되지만 API 레벨 검증)
        fake_hit = retrieval.SemanticHit(video_id=other_video.id, segment_id=None, kind="summary", similarity=0.9)
        with (
            patch.dict(os.environ, {"SEARCH_MODE": "hybrid"}),
            patch.object(embeddings, "enabled", return_value=True),
            patch.object(retrieval, "semantic_hits", new_callable=AsyncMock, return_value=[fake_hit]),
        ):
            response = await self.client.get("/search?q=hello")

        self.assertEqual(response.status_code, 200)
        result = response.json()
        result_ids = {item["video_id"] for item in result}
        self.assertNotIn(str(other_video.id), result_ids)


if __name__ == "__main__":
    unittest.main()
