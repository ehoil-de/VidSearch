"""EC2의 실제 Nginx·API·상시 Worker·RDS·S3·SQS를 합성 자료로 검증한다."""

import asyncio
import hashlib
import json
import os
import secrets
import subprocess
import tempfile
import time
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

import boto3
import httpx
from botocore.exceptions import ClientError
from sqlalchemy import func, select, text

from backend.api import auth
from backend.db.database import AsyncSessionLocal, engine
from backend.db.models import AnalysisJob, AuthSession, Summary, User, Video
from backend.storage import media as storage


async def snapshot():
    result = {}
    async with engine.connect() as connection:
        async with connection.begin():
            await connection.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY'))
            tables = (await connection.execute(text("SELECT tablename FROM pg_tables WHERE schemaname='public' ORDER BY tablename"))).scalars().all()
            for name in tables:
                identifier = '"' + name.replace('"', '""') + '"'
                rows = (await connection.execute(text(f'SELECT to_jsonb(t)::text FROM public.{identifier} t ORDER BY to_jsonb(t)::text COLLATE "C"'))).scalars().all()
                result[name] = {'rows': len(rows), 'sha256': hashlib.sha256(''.join(row + '\n' for row in rows).encode()).hexdigest()}
    return result


async def object_bytes(bucket, key):
    def read():
        result = storage.s3_client().get_object(Bucket=bucket, Key=key)
        try:
            return result['Body'].read()
        finally:
            result['Body'].close()
    return await asyncio.to_thread(read)


async def missing(bucket, key):
    def check():
        try:
            storage.s3_client().head_object(Bucket=bucket, Key=key)
            return False
        except ClientError as exc:
            if exc.response['Error']['Code'] in {'404', 'NoSuchKey', 'NotFound'}:
                return True
            raise
    return await asyncio.to_thread(check)


async def run():
    report = {'checked_at': datetime.now(UTC).isoformat(), 'openai_called': False, 'checks': {}}
    checks, users = report['checks'], []
    before = await snapshot()

    def verify(name, condition):
        checks[name] = bool(condition)
        if not condition:
            raise AssertionError(name)

    try:
        verify('instance_role_without_local_aws_credentials', not any(os.getenv(key) for key in ('AWS_PROFILE', 'AWS_ACCESS_KEY_ID', 'AWS_SECRET_ACCESS_KEY', 'AWS_SESSION_TOKEN')) and await asyncio.to_thread(lambda: boto3.Session().get_credentials().method) == 'iam-role')
        async with AsyncSessionLocal() as db:
            verify('rds_tls', bool(await db.scalar(text('SELECT ssl FROM pg_stat_ssl WHERE pid=pg_backend_pid()'))))
            verify('application_database_role', await db.scalar(text('SELECT current_user')) == 'vidsearch_app')
            verify('no_active_jobs', await db.scalar(select(func.count()).select_from(AnalysisJob).where(AnalysisJob.state.in_(['pending', 'retry', 'running']))) == 0)
            tokens = [secrets.token_urlsafe(32), secrets.token_urlsafe(32)]
            for token in tokens:
                user = User(id=uuid.uuid4(), google_sub='ec2-smoke-' + str(uuid.uuid4()), email='ec2-smoke@example.invalid')
                users.append(user.id)
                db.add_all([user, AuthSession(user=user, token_hash=auth._token_hash(token), expires_at=datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=20))])
            await db.commit()
        with tempfile.TemporaryDirectory(prefix='vidsearch-ec2-smoke-') as directory:
            path = Path(directory) / 'sample.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=blue:s=320x180:r=10', '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=16000', '-t', '1', '-c:v', 'mpeg4', '-c:a', 'aac', '-shortest', str(path)], check=True, capture_output=True)
            source = path.read_bytes()
            async with httpx.AsyncClient(base_url='http://web', timeout=60, follow_redirects=False) as client:
                response = await client.get('/')
                verify('frontend_html', response.status_code == 200 and 'id="root"' in response.text)
                response = await client.get('/api/health')
                verify('nginx_api_proxy', response.status_code == 200 and response.json() == {'status': 'ok'})
                verify('anonymous_api_401', (await client.get('/api/videos')).status_code == 401)
                client.cookies.set(auth.SESSION_COOKIE, tokens[0])
                response = await client.post('/api/videos/analyze', files={'file': ('ec2-smoke.mp4', source, 'video/mp4')}, data={'transcribe': 'false', 'note': 'EC2 deployed Worker smoke'})
                verify('upload_response_unchanged', response.status_code == 200 and set(response.json()) == {'video_id'})
                video_id = uuid.UUID(response.json()['video_id'])
                deadline = time.monotonic() + 180
                while time.monotonic() < deadline:
                    response = await client.get(f'/api/videos/{video_id}/status')
                    status = response.json().get('status')
                    if status in {'completed', 'error'}:
                        break
                    await asyncio.sleep(2)
                verify('permanent_worker_completed', response.status_code == 200 and response.json().get('status') == 'completed')
                image_url = response.json()['result']['thumbnail_url']
                async with AsyncSessionLocal() as db:
                    video = await db.get(Video, video_id)
                    job = (await db.execute(select(AnalysisJob).where(AnalysisJob.video_id == video_id))).scalar_one()
                    verify('job_owner_and_single_attempt', video.user_id == users[0] and job.user_id == users[0] and job.state == 'completed' and job.attempts == 1)
                    verify('note_saved_once_without_transcription', await db.scalar(select(func.count()).select_from(Summary).where(Summary.video_id == video_id)) == 1 and video.full_text is None)
                    bucket, source_key, thumbnail_key = video.storage_bucket, video.source_object_key, video.thumbnail_object_key
                verify('s3_original_checksum', await object_bytes(bucket, source_key) == source)
                thumbnail = await object_bytes(bucket, thumbnail_key)
                verify('s3_thumbnail_jpeg', thumbnail.startswith(b'\xff\xd8'))
                async with httpx.AsyncClient(timeout=30) as network:
                    for method in ('GET', 'HEAD'):
                        response = await client.request(method, image_url)
                        verify(f'owned_image_{method.lower()}_redirect', response.status_code == 307)
                        signed = await network.request(method, response.headers['location'])
                        verify(f'signed_image_{method.lower()}_works', signed.status_code == 200 and (method == 'HEAD' or signed.content == thumbnail))
                    unsigned = f'https://{bucket}.s3.{os.environ["AWS_REGION"]}.amazonaws.com/{quote(thumbnail_key)}'
                    verify('unsigned_image_403', (await network.get(unsigned)).status_code == 403)
                client.cookies.set(auth.SESSION_COOKIE, tokens[1])
                verify('foreign_image_404', (await client.get(image_url)).status_code == 404)
                verify('foreign_status_404', (await client.get(f'/api/videos/{video_id}/status')).status_code == 404)
                verify('foreign_delete_404', (await client.delete(f'/api/videos/{video_id}')).status_code == 404)
                client.cookies.set(auth.SESSION_COOKIE, tokens[0])
                verify('owned_delete', (await client.delete(f'/api/videos/{video_id}')).status_code == 200)
                verify('s3_source_deleted', await missing(bucket, source_key))
                verify('s3_thumbnail_deleted', await missing(bucket, thumbnail_key))
    except Exception as exc:
        report['error_type'] = type(exc).__name__
    finally:
        async with AsyncSessionLocal() as db:
            remaining = (await db.execute(select(Video).where(Video.user_id.in_(users)))).scalars().all() if users else []
            for video in remaining:
                await storage.delete_media(video)
                await db.delete(video)
            for user_id in users:
                user = await db.get(User, user_id)
                if user:
                    await db.delete(user)
            await db.commit()
        checks['existing_database_unchanged'] = before == await snapshot()
        await engine.dispose()
    report['success'] = 'error_type' not in report and all(checks.values())
    print(json.dumps(report, ensure_ascii=False))
    return report['success']


if __name__ == '__main__':
    raise SystemExit(0 if asyncio.run(run()) else 1)
