"""실제 API→RDS/S3→SQS→별도 Worker를 검증하고 합성 테스트 자료를 정리한다."""

import asyncio
import json
import os
import secrets
import subprocess
import sys
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from unittest.mock import AsyncMock, patch

import httpx
from sqlalchemy import func, select

from backend.api import auth, main
from backend.db.database import AsyncSessionLocal, engine
from backend.db.models import AnalysisJob, AuthSession, Summary, User, Video
from backend.worker import job_state
from backend.worker.services import queue
from backend.storage import media as storage
from deploy.s3_smoke import database_snapshot, object_bytes


def write_report(path, data):
    Path('backups').mkdir(exist_ok=True)
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as output:
        json.dump(data, output, ensure_ascii=False, indent=2)


async def run():
    if not queue.queue_enabled():
        raise RuntimeError('TASK_QUEUE=sqs 설정이 필요합니다.')
    report = {'checked_at': datetime.now(UTC).isoformat(), 'openai_called': False, 'checks': {}}
    checks = report['checks']
    users, job_ids = [], set()
    before = await database_snapshot()

    def verify(name, condition):
        checks[name] = bool(condition)
        print(f'{name}: {"PASS" if condition else "FAIL"}', flush=True)
        if not condition:
            raise AssertionError(name)

    async def worker_once():
        process = await asyncio.create_subprocess_exec(sys.executable, '-m', 'backend.worker.consumer', '--once', stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            output, _ = await asyncio.wait_for(process.communicate(), timeout=240)
        except BaseException:
            process.terminate()
            await process.wait()
            raise
        descriptor = os.open('backups/sqs-worker-smoke.log', os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
        with os.fdopen(descriptor, 'ab') as log:
            log.write(output)
        verify('separate_worker_exit_success', process.returncode == 0)

    async def record(video_id):
        async with AsyncSessionLocal() as db:
            video = await db.get(Video, video_id)
            job = (await db.execute(select(AnalysisJob).where(AnalysisJob.video_id == video_id))).scalar_one()
            count = await db.scalar(select(func.count()).select_from(Summary).where(Summary.video_id == video_id))
            return video, job, count

    try:
        attributes = (await queue.request('get_queue_attributes', AttributeNames=['All']))['Attributes']
        redrive = json.loads(attributes['RedrivePolicy'])
        verify('queue_encrypted', attributes.get('SqsManagedSseEnabled') == 'true')
        verify('visibility_180_seconds', attributes['VisibilityTimeout'] == '180')
        verify('dlq_after_five_receives', int(redrive['maxReceiveCount']) == 5 and redrive['deadLetterTargetArn'].endswith(':vidsearch-analysis-dlq'))
        verify('queue_initially_empty', all(attributes.get(key, '0') == '0' for key in ('ApproximateNumberOfMessages', 'ApproximateNumberOfMessagesNotVisible', 'ApproximateNumberOfMessagesDelayed')))
        async with AsyncSessionLocal() as db:
            verify('no_existing_jobs', await db.scalar(select(func.count()).select_from(AnalysisJob)) == 0)
            tokens = [secrets.token_urlsafe(32), secrets.token_urlsafe(32)]
            for token in tokens:
                user = User(id=uuid.uuid4(), google_sub='sqs-smoke-' + str(uuid.uuid4()), email='sqs-smoke@example.invalid')
                users.append(user.id)
                db.add_all([user, AuthSession(user_id=user.id, token_hash=auth._token_hash(token), expires_at=datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=30))])
            await db.commit()
        with tempfile.TemporaryDirectory(prefix='vidsearch-sqs-smoke-') as directory:
            path = Path(directory) / 'sample.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=green:s=320x180:r=10', '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=16000', '-t', '1', '-c:v', 'mpeg4', '-c:a', 'aac', '-shortest', str(path)], check=True, capture_output=True)
            source = path.read_bytes()
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test') as client:
                client.cookies.set(auth.SESSION_COOKIE, tokens[0])
                response = await client.post('/videos/analyze', files={'file': ('sqs-smoke.mp4', source, 'video/mp4')}, data={'transcribe': 'false', 'note': 'SQS smoke'})
                verify('upload_response_unchanged', response.status_code == 200 and set(response.json()) == {'video_id'})
                first_id = uuid.UUID(response.json()['video_id'])
                video, job, count = await record(first_id)
                job_ids.add(job.id)
                verify('api_does_not_analyze_in_background', video.status == 'uploading' and job.state == 'pending' and count == 0)
                await queue.send(job.id)
                await worker_once()
                video, job, count = await record(first_id)
                verify('standalone_worker_completed', video.status == 'completed' and job.state == 'completed' and job.attempts == 1)
                verify('original_preserved_in_s3', await object_bytes(video.storage_bucket, video.source_object_key) == source)
                verify('thumbnail_saved_in_s3', (await object_bytes(video.storage_bucket, video.thumbnail_object_key)).startswith(b'\xff\xd8'))
                await worker_once()
                video, job, count = await record(first_id)
                verify('duplicate_not_reanalyzed', job.attempts == 1 and count == 1)
                client.cookies.set(auth.SESSION_COOKIE, tokens[1])
                verify('foreign_status_404', (await client.get(f'/videos/{first_id}/status')).status_code == 404)
                verify('foreign_delete_404', (await client.delete(f'/videos/{first_id}')).status_code == 404)
                client.cookies.set(auth.SESSION_COOKIE, tokens[0])

                with patch.object(queue, 'send', new_callable=AsyncMock, side_effect=queue.QueueError('simulated send failure')):
                    response = await client.post('/videos/analyze', files={'file': ('sqs-recovery.mp4', source, 'video/mp4')}, data={'transcribe': 'false', 'note': 'SQS recovery'})
                verify('send_failure_still_accepted', response.status_code == 200)
                second_id = uuid.UUID(response.json()['video_id'])
                _, job, _ = await record(second_id)
                job_ids.add(job.id)
                verify('failed_dispatch_persisted', job.state == 'pending' and job.dispatched_at is None)
                claims = await asyncio.gather(job_state.claim_job(job.id), job_state.claim_job(job.id))
                verify('postgres_concurrent_claim_has_one_winner', sorted(outcome for outcome, _ in claims) == ['busy', 'claimed'])
                old = next(claim for outcome, claim in claims if outcome == 'claimed')
                async with AsyncSessionLocal() as db:
                    row = await db.get(AnalysisJob, job.id)
                    row.lease_expires_at = datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)
                    await db.commit()
                await worker_once()
                video, job, count = await record(second_id)
                verify('expired_job_recovered_after_restart', video.status == 'completed' and job.state == 'completed' and job.attempts == 2 and count == 1)
                try:
                    await job_state.stage(old, 'error')
                except job_state.LeaseLost:
                    verify('old_worker_cannot_write', True)
                else:
                    verify('old_worker_cannot_write', False)
                for video_id in (first_id, second_id):
                    verify('api_deletes_test_video', (await client.delete(f'/videos/{video_id}')).status_code == 200)
    except Exception as exc:
        report['error_type'] = type(exc).__name__
    finally:
        # 공유 큐를 purge하지 않고 이번 테스트 ID의 메시지만 정리한다.
        for _ in range(5 if job_ids else 0):
            messages = await queue.receive(wait_seconds=0)
            if not messages:
                break
            for message in messages:
                try:
                    owned = queue.parse_message(message['Body']) in job_ids
                except queue.QueueError:
                    owned = False
                if owned:
                    await queue.acknowledge(message['ReceiptHandle'])
                else:
                    await queue.visibility(message['ReceiptHandle'], 0)
            if not owned:
                break
        # 합성 사용자 전용 prefix만 정리해 실패 시의 미등록 산출물도 남기지 않는다.
        for user_id in users:
            def cleanup_objects():
                client = storage.s3_client()
                result = client.list_objects_v2(Bucket=os.environ['S3_BUCKET'], Prefix=f'users/{user_id}/')
                keys = [{'Key': item['Key']} for item in result.get('Contents', [])]
                if keys:
                    response = client.delete_objects(Bucket=os.environ['S3_BUCKET'], Delete={'Objects': keys})
                    if response.get('Errors'):
                        raise RuntimeError('합성 테스트 객체 정리 실패')
            await asyncio.to_thread(cleanup_objects)
        async with AsyncSessionLocal() as db:
            for user_id in users:
                user = await db.get(User, user_id)
                if user:
                    await db.delete(user)
            await db.commit()
        await engine.dispose()
        checks['existing_database_unchanged'] = before == await database_snapshot()
    report['success'] = 'error_type' not in report and bool(checks) and all(checks.values())
    write_report('backups/sqs-smoke.json', report)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report['success']


if __name__ == '__main__':
    raise SystemExit(0 if asyncio.run(run()) else 1)
