import asyncio
import json
import os
import tempfile
import unittest
import uuid
from datetime import datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch

import httpx
from botocore.exceptions import NoCredentialsError
from sqlalchemy import ARRAY, JSON, create_engine, event, select
from sqlalchemy.orm import Session

from backend.api import auth, dropbox, google_drive, main
from backend.db.database import Base, get_db
from backend.db.models import AnalysisJob, AuthSession, CloudToken, Segment, Summary, User, Video
from backend.tests import test_ownership as fixtures
from backend.worker import consumer, job_state, jobs
from backend.worker.services import cloud_download, queue
from backend.storage import media as storage
from backend.storage import s3 as s3_backend


class QueueJobsTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.enterContext(patch.dict(os.environ, {"TASK_QUEUE": "sqs", "MEDIA_STORAGE": "s3", "S3_BUCKET": "bucket", "SQS_QUEUE_URL": "https://sqs.ap-southeast-2.amazonaws.com/123/test"}))
        for table in Base.metadata.tables.values():
            for column in table.columns:
                if isinstance(column.type, ARRAY):
                    self.enterContext(patch.object(column, "type", column.type.with_variant(JSON(), "sqlite")))
        self.engine = create_engine("sqlite://")
        event.listen(self.engine, "connect", lambda connection, _: connection.execute("PRAGMA foreign_keys=ON"))
        Base.metadata.create_all(self.engine)
        self.addCleanup(self.engine.dispose)
        self.session = Session(self.engine, expire_on_commit=False)
        self.addCleanup(self.session.close)
        self.db = fixtures.DatabaseSession(self.session)
        for module in (job_state, jobs, cloud_download):
            self.enterContext(patch.object(module, "AsyncSessionLocal", return_value=self.db))
        self.users = [User(id=uuid.uuid4(), google_sub=f"q-{i}", email=f"q{i}@example.com") for i in range(2)]
        self.tokens = ["queue-user-a", "queue-user-b"]
        for user, token in zip(self.users, self.tokens):
            self.session.add_all([user, AuthSession(user=user, token_hash=auth._token_hash(token), expires_at=datetime.utcnow() + timedelta(hours=1))])
            for provider in ("dropbox", "google_drive"):
                self.session.add(CloudToken(user=user, provider=provider, refresh_token=f"{user.id}-{provider}", access_token="access"))
        self.session.commit()
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.enterContext(patch.object(main, "UPLOAD_DIR", self.directory))
        self.previous_overrides = main.app.dependency_overrides.copy()

        async def database_override():
            yield self.db
        main.app.dependency_overrides[get_db] = database_override
        self.addCleanup(self.restore_overrides)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)
        self.client.cookies.set(auth.SESSION_COOKIE, self.tokens[0])
        self.sqs = Mock()
        self.enterContext(patch.object(queue, "sqs_client", return_value=self.sqs))
        self.objects = {}
        self.s3 = Mock()
        self.s3.upload_file.side_effect = lambda path, bucket, key, **_: self.objects.__setitem__((bucket, key), Path(path).read_bytes())
        self.s3.download_file.side_effect = lambda bucket, key, path: Path(path).write_bytes(self.objects[(bucket, key)])
        self.enterContext(patch.object(s3_backend, "s3_client", return_value=self.s3))

        async def analyze(path, **options):
            self.assertEqual(path.read_bytes(), b"video")
            await options["stage_callback"]("transcribing")
            image = Path(options["thumbnail_output_dir"]) / f"{path.stem}.jpg"
            image.parent.mkdir(parents=True, exist_ok=True)
            image.write_bytes(b"jpeg")
            return {"metadata": {"has_audio": True, "duration_seconds": 1, "video_codec": "h264", "width": 100, "height": 100}, "thumbnail_path": str(image), "transcription": {"text": "text", "segments": [{"start": 0, "end": 1, "text": "text"}]}, "analysis": {"summary": "summary", "keywords": [], "mvk": []}}
        self.analyze = self.enterContext(patch.object(jobs, "analyze_video", side_effect=analyze))

    def restore_overrides(self):
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(self.previous_overrides)

    async def upload(self, **options):
        response = await self.client.post("/videos/analyze", files={"file": ("sample.mp4", b"video", "video/mp4")}, data=options)
        self.assertEqual(response.status_code, 200, response.text)
        video = self.session.get(Video, uuid.UUID(response.json()["video_id"]))
        job = self.session.scalar(select(AnalysisJob).where(AnalysisJob.video_id == video.id))
        return video, job

    def message(self, job):
        return {"Body": queue.message_body(job.id), "ReceiptHandle": "receipt"}

    async def test_api_persists_options_and_sends_only_job_identifier(self):
        """업로드 API가 옵션·소유권을 DB에 저장하고 SQS에는 작업 ID만 전송하며 분석은 실행하지 않는지 확인합니다."""
        with patch.object(main, "run_analyze", new_callable=AsyncMock) as background:
            video, job = await self.upload(transcribe="false", language="ko", analysis_language="ko", prompt="hint", note="memo", audio_format="wav")
        self.assertEqual(job.user_id, self.users[0].id)
        self.assertEqual(job.video_id, video.id)
        self.assertEqual(job.options, {"transcribe": False, "language": "ko", "analysis_language": "ko", "prompt": "hint", "note": "memo", "audio_format": "wav"})
        self.assertEqual(json.loads(self.sqs.send_message.call_args.kwargs["MessageBody"]), {"version": 1, "job_id": str(job.id)})
        self.assertIsNotNone(job.dispatched_at)
        background.assert_not_awaited()
        self.analyze.assert_not_awaited()

    async def test_failed_send_remains_pending_and_is_republished(self):
        """SQS 전송 실패에도 접수한 작업을 DB에 남기고 다음 Worker 순회에서 재전송하는지 확인합니다."""
        self.sqs.send_message.side_effect = NoCredentialsError()
        video, job = await self.upload()
        self.assertEqual(video.status, "uploading")
        self.assertIsNone(job.dispatched_at)
        self.sqs.send_message.side_effect = None
        await job_state.publish_pending()
        self.session.refresh(job)
        self.assertIsNotNone(job.dispatched_at)

    async def test_cloud_api_queues_current_owner_without_serializing_tokens(self):
        """두 사용자의 Dropbox·Drive 작업을 각 소유자로 저장하고 OAuth 토큰을 큐 메시지에 넣지 않는지 확인합니다."""
        with patch.object(google_drive, "_request_refreshed_access_token", new_callable=AsyncMock, return_value="access"):
            for index in range(2):
                self.client.cookies.set(auth.SESSION_COOKIE, self.tokens[index])
                for endpoint, provider, payload in (("dropbox", "dropbox", {"dropbox_path": "/sample.mp4"}), ("google-drive", "google_drive", {"file_id": "drive-file", "filename": "sample.mp4"})):
                    response = await self.client.post(f"/{endpoint}/analyze", data=payload)
                    self.assertEqual(response.status_code, 200, response.text)
                    job = self.session.scalar(select(AnalysisJob).where(AnalysisJob.video_id == uuid.UUID(response.json()["video_id"])))
                    self.assertEqual((job.user_id, job.provider), (self.users[index].id, provider))
                    self.assertNotIn("refresh", self.sqs.send_message.call_args.kwargs["MessageBody"])

    async def test_live_lease_blocks_duplicate_and_completed_message_does_not_rerun(self):
        """유효한 실행권 중복 수신은 분석하지 않고 완료 메시지를 다시 받아도 결과를 중복 생성하지 않는지 확인합니다."""
        video, job = await self.upload()
        outcome, claim = await job_state.claim_job(job.id)
        self.assertEqual(outcome, "claimed")
        self.assertEqual((await job_state.claim_job(job.id))[0], "busy")
        await jobs.process(claim)
        result = await consumer.handle(self.message(job))
        self.assertEqual(result, "completed")
        self.assertEqual(self.analyze.await_count, 1)
        self.assertEqual(len(self.session.scalars(select(Summary).where(Summary.video_id == video.id)).all()), 1)
        self.assertEqual(len(self.session.scalars(select(Segment).where(Segment.video_id == video.id)).all()), 1)
        self.session.refresh(video)
        self.assertIn(f"attempts/{claim.token}/", video.thumbnail_object_key)

    async def test_expired_lease_is_recovered_and_previous_worker_is_fenced(self):
        """중단된 Worker의 만료 실행권을 회수하고 이전 실행권의 결과·상태 저장을 차단하는지 확인합니다."""
        _, job = await self.upload()
        _, old = await job_state.claim_job(job.id)
        job.lease_expires_at = datetime.utcnow() - timedelta(seconds=1)
        self.session.commit()
        await job_state.publish_pending()
        _, current = await job_state.claim_job(job.id)
        self.assertNotEqual(old.token, current.token)
        with self.assertRaises(job_state.LeaseLost):
            await job_state.stage(old, "completed")
        with self.assertRaises(job_state.LeaseLost):
            await jobs.process(old)
        await job_state.heartbeat(current)
        self.assertEqual(job.attempts, 2)
        self.analyze.assert_not_awaited()

    async def test_wrong_owner_job_cannot_process_or_modify_video(self):
        """작업 소유자와 영상 소유자가 다르면 분석·S3 접근·타 사용자 상태 변경을 차단하는지 확인합니다."""
        video, job = await self.upload()
        job.user_id = self.users[1].id
        self.session.commit()
        self.s3.reset_mock()
        self.assertEqual(await consumer.handle(self.message(job)), "failed")
        self.assertEqual(video.status, "uploading")
        self.analyze.assert_not_awaited()
        self.s3.download_file.assert_not_called()
        self.sqs.delete_message.assert_not_called()

    async def test_cloud_workers_load_current_owners_tokens_and_save_s3_sources(self):
        """큐 Worker가 두 사용자의 현재 클라우드 토큰을 각각 조회하고 원본·썸네일을 본인 S3 경로에 저장하는지 확인합니다."""
        original_client = httpx.AsyncClient
        for user in self.users:
            for provider in ("dropbox", "google_drive"):
                video = Video(id=uuid.uuid4(), user_id=user.id, filename="sample.mp4", filesize=0, status="uploading", source_cloud=provider)
                self.session.add(video)
                job = await job_state.create_job(self.db, video, provider, "/sample.mp4" if provider == "dropbox" else "drive-file")
                self.session.commit()
                _, claim = await job_state.claim_job(job.id)
                client = Mock()
                client.files_get_temporary_link.return_value = SimpleNamespace(link="https://download.test/video")
                with (
                    patch.object(dropbox, "_make_dbx", return_value=client) as make_dropbox,
                    patch.object(google_drive, "_request_refreshed_access_token", new_callable=AsyncMock, return_value="access") as refresh_drive,
                    patch.object(google_drive, "_fetch_drive_json", new_callable=AsyncMock, return_value={"name": "sample.mp4", "mimeType": "video/mp4"}),
                    patch("httpx.AsyncClient", side_effect=lambda **kwargs: original_client(transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b"video")), **kwargs)),
                ):
                    await jobs.process(claim)
                if provider == "dropbox":
                    make_dropbox.assert_called_once_with(f"{user.id}-{provider}")
                else:
                    refresh_drive.assert_awaited_once_with(f"{user.id}-{provider}")
                self.session.refresh(video)
                self.assertEqual(video.status, "completed")
                self.assertTrue(video.source_object_key.startswith(f"users/{user.id}/videos/{video.id}/attempts/{claim.token}/"))

    async def test_lease_lost_during_analysis_prevents_result_commit(self):
        """분석 도중 실행권이 다른 Worker로 넘어가면 이전 Worker가 썸네일·분석 결과를 저장하지 못하는지 확인합니다."""
        video, job = await self.upload()
        _, old = await job_state.claim_job(job.id)
        original_analyze = self.analyze.side_effect

        async def lose_lease(path, **options):
            result = await original_analyze(path, **options)
            job.lease_expires_at = datetime.utcnow() - timedelta(seconds=1)
            self.session.commit()
            await job_state.claim_job(job.id)
            return result

        self.analyze.side_effect = lose_lease
        with self.assertRaises(job_state.LeaseLost):
            await jobs.process(old)
        self.assertIsNone(video.thumbnail_object_key)
        self.assertEqual(len(self.session.scalars(select(Summary)).all()), 0)
        self.assertNotEqual(job.lease_token, old.token)

    async def test_visibility_and_database_lease_are_renewed_together(self):
        """장시간 분석 중 DB 실행권과 SQS 숨김 시간을 함께 갱신하는지 확인합니다."""
        _, job = await self.upload()
        _, claim = await job_state.claim_job(job.id)
        with patch("asyncio.sleep", new_callable=AsyncMock, side_effect=[None, asyncio.CancelledError()]), patch.object(job_state, "heartbeat", new_callable=AsyncMock) as heartbeat:
            with self.assertRaises(asyncio.CancelledError):
                await consumer.renew(claim, "receipt")
        heartbeat.assert_awaited_once_with(claim)
        self.sqs.change_message_visibility.assert_called_once_with(QueueUrl=os.environ["SQS_QUEUE_URL"], ReceiptHandle="receipt", VisibilityTimeout=180)

    async def test_failures_retry_three_times_then_preserve_message_for_dlq(self):
        """분석 실패는 최대 3번 재시도하고 최종 실패는 사용자에게 표시하며 메시지는 DLQ 이동을 위해 남기는지 확인합니다."""
        video, job = await self.upload()
        self.analyze.side_effect = ValueError("invalid video")
        for attempt in range(1, 4):
            state = await consumer.handle(self.message(job))
            self.assertEqual(state, "failed" if attempt == 3 else "retry")
            self.assertEqual(job.attempts, attempt)
            job.available_at = datetime.utcnow()
            self.session.commit()
        self.assertEqual(video.status, "error")
        self.assertEqual(video.error, "invalid video")
        self.sqs.delete_message.assert_not_called()
        self.assertEqual(await consumer.handle(self.message(job)), "failed")
        self.assertEqual(self.analyze.await_count, 3)

    async def test_ack_failure_redelivery_does_not_repeat_analysis(self):
        """DB 완료 후 메시지 삭제만 실패해도 재수신 시 분석을 반복하지 않는지 확인합니다."""
        _, job = await self.upload()
        self.sqs.delete_message.side_effect = NoCredentialsError()
        with self.assertRaises(queue.QueueError):
            await consumer.handle(self.message(job))
        self.assertEqual(job.state, "completed")
        self.sqs.delete_message.side_effect = None
        self.assertEqual(await consumer.handle(self.message(job)), "completed")
        self.assertEqual(self.analyze.await_count, 1)

    async def test_heartbeat_failure_cancels_active_processing(self):
        """실행권 갱신 실패 시 진행 중인 분석을 취소해 오래된 Worker가 결과를 저장하지 못하게 하는지 확인합니다."""
        _, job = await self.upload()
        cancelled = asyncio.Event()

        async def active_processing(_):
            try:
                await asyncio.Event().wait()
            finally:
                cancelled.set()

        with patch.object(consumer, "renew", new_callable=AsyncMock, side_effect=job_state.LeaseLost()), patch.object(jobs, "process", new=active_processing):
            self.assertEqual(await consumer.handle(self.message(job)), "retry")
        self.assertEqual(job.state, "retry")
        self.assertTrue(cancelled.is_set())

    async def test_deleted_video_message_is_acknowledged_without_processing(self):
        """삭제된 영상의 작업은 FK로 함께 지워지고 남은 큐 메시지는 분석 없이 정리하는지 확인합니다."""
        video, job = await self.upload()
        message = self.message(job)
        self.session.delete(video)
        self.session.commit()
        self.assertEqual(await consumer.handle(message), "missing")
        self.analyze.assert_not_awaited()
        self.sqs.delete_message.assert_called_once()

    async def test_invalid_message_is_left_for_dead_letter_policy(self):
        """토큰·소유자 등 추가 필드가 끼어든 메시지는 처리하거나 삭제하지 않고 DLQ 정책에 맡기는지 확인합니다."""
        message = {"Body": json.dumps({"version": 1, "job_id": str(uuid.uuid4()), "user_id": str(self.users[0].id)}), "ReceiptHandle": "receipt"}
        self.assertEqual(await consumer.handle(message), "invalid")
        self.sqs.delete_message.assert_not_called()

    async def test_sqs_mode_requires_s3_and_queue_configuration(self):
        """독립 처리가 불가능한 로컬 저장소·큐 누락 설정에서는 영상을 접수하지 않고 503을 반환하는지 확인합니다."""
        for configuration in ({"MEDIA_STORAGE": "local"}, {"S3_BUCKET": ""}, {"SQS_QUEUE_URL": ""}, {"MEDIA_STORAGE": "invalid"}, {"TASK_QUEUE": "invalid"}):
            with self.subTest(configuration=configuration), patch.dict(os.environ, configuration):
                response = await self.client.post("/videos/analyze", files={"file": ("test.mp4", b"video", "video/mp4")})
                self.assertEqual(response.status_code, 503)
        self.assertEqual(len(self.session.scalars(select(Video)).all()), 0)


class QueueMessageTests(unittest.TestCase):
    def test_malformed_versions_and_payloads_are_rejected(self):
        """JSON 파손·알 수 없는 버전·잘못된 작업 ID를 큐 입력 단계에서 거부하는지 확인합니다."""
        for body in ("bad-json", "[]", json.dumps({"version": True, "job_id": str(uuid.uuid4())}), json.dumps({"version": 2, "job_id": str(uuid.uuid4())}), json.dumps({"version": 1, "job_id": "wrong-id"})):
            with self.subTest(body=body), self.assertRaises(queue.QueueError):
                queue.parse_message(body)
