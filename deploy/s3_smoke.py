"""실제 S3·RDS·FFmpeg를 검증하고 테스트 DB 변경과 객체를 정리한다."""

import asyncio
import hashlib
import json
import os
import secrets
import subprocess
import tempfile
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch
from urllib.parse import quote

import httpx
from botocore.exceptions import ClientError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from backend.api import auth, main
from backend.db.database import engine, get_db
from backend.db.models import AuthSession, User, Video
from backend.storage import media as storage
from backend.worker.worker import work_dir_for
from deploy.rds_migrate import connect, read_target, snapshot


async def database_snapshot():
    url, ca = read_target(Path('.env'))
    connection = await connect(url, ca)
    try:
        return await snapshot(connection)
    finally:
        await connection.close()


async def object_bytes(bucket, key):
    def read():
        response = storage.s3_client().get_object(Bucket=bucket, Key=key)
        try:
            return response['Body'].read()
        finally:
            response['Body'].close()
    return await asyncio.to_thread(read)


async def object_missing(bucket, key):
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
    # 이 스크립트는 큐와 별개로 기존 S3 저장 흐름만 검증한다.
    os.environ['TASK_QUEUE'] = 'background'
    if not storage.storage_enabled() or not os.getenv('S3_BUCKET'):
        raise RuntimeError('MEDIA_STORAGE=s3 및 S3_BUCKET 설정이 필요합니다.')
    report = {'checked_at': datetime.now(UTC).isoformat(), 'openai_called': False, 'checks': {}}
    checks = report['checks']

    def verify(name, condition):
        checks[name] = bool(condition)
        print(f'{name}: {"PASS" if condition else "FAIL"}', flush=True)
        if not condition:
            raise AssertionError(name)

    before = await database_snapshot()
    original_overrides = main.app.dependency_overrides.copy()
    temporary_video = None
    bucket = os.environ['S3_BUCKET']
    try:
        def bucket_settings():
            client = storage.s3_client()
            public = client.get_public_access_block(Bucket=bucket)['PublicAccessBlockConfiguration']
            encryption = client.get_bucket_encryption(Bucket=bucket)['ServerSideEncryptionConfiguration']['Rules']
            ownership = client.get_bucket_ownership_controls(Bucket=bucket)['OwnershipControls']['Rules']
            return all(public.values()), any(rule.get('ApplyServerSideEncryptionByDefault', {}).get('SSEAlgorithm') == 'AES256' for rule in encryption), any(rule.get('ObjectOwnership') == 'BucketOwnerEnforced' for rule in ownership)

        private, encrypted, no_acl = await asyncio.to_thread(bucket_settings)
        verify('bucket_public_access_blocked', private)
        verify('bucket_encrypted', encrypted)
        verify('bucket_acl_disabled', no_acl)
        with tempfile.TemporaryDirectory(prefix='vidsearch-s3-smoke-') as directory:
            source = Path(directory) / 'sample.mp4'
            subprocess.run(['ffmpeg', '-v', 'error', '-y', '-f', 'lavfi', '-i', 'color=c=blue:s=320x180:r=10', '-f', 'lavfi', '-i', 'sine=frequency=440:sample_rate=16000', '-t', '1', '-c:v', 'mpeg4', '-c:a', 'aac', '-shortest', str(source)], check=True, capture_output=True)
            original_bytes = source.read_bytes()
            async with engine.connect() as connection:
                transaction = await connection.begin()
                sessions = async_sessionmaker(connection, expire_on_commit=False, join_transaction_mode='create_savepoint')
                try:
                    tokens = [secrets.token_urlsafe(32), secrets.token_urlsafe(32)]
                    async with sessions() as db:
                        user_ids = list((await db.execute(select(User.id).order_by(User.id).limit(2))).scalars())
                        verify('two_existing_users_available', len(user_ids) == 2)
                        for user_id, token in zip(user_ids, tokens):
                            db.add(AuthSession(user_id=user_id, token_hash=auth._token_hash(token), expires_at=datetime.now(UTC).replace(tzinfo=None) + timedelta(minutes=10)))
                        await db.commit()

                    async def database_override():
                        async with sessions() as db:
                            yield db

                    main.app.dependency_overrides[get_db] = database_override
                    # DB 저장만 외부 트랜잭션에 묶고 S3·FFmpeg·인증 처리는 그대로 실행한다.
                    with patch.object(main, 'AsyncSessionLocal', sessions):
                        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url='http://test', follow_redirects=False) as client:
                            response = await client.get('/videos')
                            verify('anonymous_api_401', response.status_code == 401)
                            client.cookies.set(auth.SESSION_COOKIE, tokens[0])
                            response = await client.post('/videos/analyze', files={'file': ('s3-smoke.mp4', original_bytes, 'video/mp4')}, data={'transcribe': 'false', 'note': 'S3 integration smoke test'})
                            verify('upload_response_unchanged', response.status_code == 200 and set(response.json()) == {'video_id'})
                            video_id = uuid.UUID(response.json()['video_id'])
                            prefix = f'users/{user_ids[0]}/videos/{video_id}/'
                            temporary_video = SimpleNamespace(id=video_id, user_id=user_ids[0], storage_bucket=bucket, source_object_key=prefix + 'source.mp4', thumbnail_object_key=prefix + 'thumbnail.jpg', thumbnail_url=f'/images/{video_id}.jpg')
                            response = await client.get(f'/videos/{video_id}/status')
                            verify('worker_completed_without_openai', response.status_code == 200 and response.json().get('status') == 'completed')
                            image_path = response.json()['result']['thumbnail_url']
                            async with sessions() as db:
                                video = await db.get(Video, video_id)
                                verify('worker_preserved_owner_and_keys', video.user_id == user_ids[0] and video.storage_bucket == bucket and video.source_object_key == temporary_video.source_object_key and video.thumbnail_object_key == temporary_video.thumbnail_object_key)
                            stored_bytes = await object_bytes(bucket, temporary_video.source_object_key)
                            verify('original_checksum_matches', hashlib.sha256(stored_bytes).digest() == hashlib.sha256(original_bytes).digest())
                            thumbnail = await object_bytes(bucket, temporary_video.thumbnail_object_key)
                            verify('thumbnail_is_jpeg', thumbnail.startswith(b'\xff\xd8'))
                            verify('temporary_local_files_removed', not (main.UPLOAD_DIR / f'{video_id}.mp4').exists() and not work_dir_for(str(video_id)).exists())
                            async with httpx.AsyncClient(timeout=30) as network:
                                for method in ('GET', 'HEAD'):
                                    response = await client.request(method, image_path)
                                    verify(f'owned_thumbnail_{method.lower()}_redirect', response.status_code == 307 and response.headers.get('cache-control') == 'private, no-store')
                                    signed = await network.request(method, response.headers['location'])
                                    verify(f'signed_thumbnail_{method.lower()}_works', signed.status_code == 200 and (method == 'HEAD' or signed.content == thumbnail))
                                unsigned = f'https://{bucket}.s3.{os.environ["AWS_REGION"]}.amazonaws.com/{quote(temporary_video.thumbnail_object_key)}'
                                response = await network.get(unsigned)
                                verify('unsigned_thumbnail_403', response.status_code == 403)
                            client.cookies.set(auth.SESSION_COOKIE, tokens[1])
                            for name, method, path in [('foreign_thumbnail_404', 'GET', image_path), ('foreign_status_404', 'GET', f'/videos/{video_id}/status'), ('foreign_delete_404', 'DELETE', f'/videos/{video_id}')]:
                                response = await client.request(method, path)
                                verify(name, response.status_code == 404)
                            client.cookies.set(auth.SESSION_COOKIE, tokens[0])
                            response = await client.delete(f'/videos/{video_id}')
                            verify('owned_video_deleted', response.status_code == 200)
                            verify('source_deleted_from_s3', await object_missing(bucket, temporary_video.source_object_key))
                            verify('thumbnail_deleted_from_s3', await object_missing(bucket, temporary_video.thumbnail_object_key))
                finally:
                    await transaction.rollback()
    except Exception as exc:
        report['error_type'] = type(exc).__name__
    finally:
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(original_overrides)
        if temporary_video:
            await storage.delete_media(temporary_video)
            await storage.delete_artifacts(temporary_video)
            storage.delete_local_thumbnail(temporary_video)
        await engine.dispose()
        checks['existing_database_unchanged'] = before == await database_snapshot()
    report['success'] = 'error_type' not in report and bool(checks) and all(checks.values())
    Path('backups').mkdir(exist_ok=True)
    with os.fdopen(os.open('backups/s3-smoke.json', os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as output:
        json.dump(report, output, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return report['success']


if __name__ == '__main__':
    raise SystemExit(0 if asyncio.run(run()) else 1)
