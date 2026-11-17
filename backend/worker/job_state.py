import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import or_, select, update

from backend.db.database import AsyncSessionLocal
from backend.db.models import AnalysisJob, Video
from backend.worker.services import queue

MAX_ATTEMPTS = 3
LEASE_SECONDS = 180
RETRY_SECONDS = 30


class LeaseLost(RuntimeError):
    pass


@dataclass(frozen=True)
class Claim:
    job_id: uuid.UUID
    video_id: uuid.UUID
    user_id: uuid.UUID
    token: uuid.UUID
    provider: str
    source_ref: str | None
    options: dict


def now():
    return datetime.now(UTC).replace(tzinfo=None)


async def create_job(db, video, provider, source_ref=None, *, transcribe=True, language="en", analysis_language="en", prompt="", note="", audio_format="mp3"):
    if video.user_id is None or provider not in {"upload", "dropbox", "google_drive"}:
        raise ValueError("분석 작업의 소유자·공급자가 올바르지 않습니다.")
    await db.flush()
    job = AnalysisJob(id=uuid.uuid4(), video_id=video.id, user_id=video.user_id, provider=provider, source_ref=source_ref,
                      options={"transcribe": transcribe, "language": language, "analysis_language": analysis_language, "prompt": prompt, "note": note, "audio_format": audio_format})
    db.add(job)
    return job


async def dispatch(db, job_id):
    # DB 커밋 후 전송한다. 실패해도 pending 행이 남아 Worker가 다시 전송한다.
    try:
        await queue.send(job_id)
    except queue.QueueError:
        return False
    await db.execute(update(AnalysisJob).where(AnalysisJob.id == job_id, AnalysisJob.state.in_(["pending", "retry"])).values(dispatched_at=now()))
    await db.commit()
    return True


async def claim_job(job_id):
    async with AsyncSessionLocal() as db:
        job = (await db.execute(select(AnalysisJob).where(AnalysisJob.id == job_id).with_for_update())).scalar_one_or_none()
        if job is None:
            return "missing", None
        video = await db.get(Video, job.video_id)
        if video is None:
            return "missing", None
        if video.user_id != job.user_id:
            job.state, job.last_error = "failed", "영상 소유권이 일치하지 않습니다."
            await db.commit()
            return "failed", None
        if job.state == "completed":
            return "completed", None
        if job.state == "failed":
            return "failed", None
        if job.available_at > now() or (job.state == "running" and job.lease_expires_at and job.lease_expires_at > now()):
            return "busy", None
        if job.attempts >= MAX_ATTEMPTS:
            job.state, job.last_error = "failed", "분석 재시도 횟수를 초과했습니다."
            video.status, video.error = "error", job.last_error
            await db.commit()
            return "failed", None
        job.state, job.lease_token = "running", uuid.uuid4()
        job.attempts += 1
        job.lease_expires_at = now() + timedelta(seconds=LEASE_SECONDS)
        video.status, video.error = "extracting", None
        claim = Claim(job.id, video.id, job.user_id, job.lease_token, job.provider, job.source_ref, dict(job.options))
        await db.commit()
        return "claimed", claim


async def locked_job(db, claim):
    job = (await db.execute(select(AnalysisJob).where(AnalysisJob.id == claim.job_id).with_for_update())).scalar_one_or_none()
    if not job or job.state != "running" or job.lease_token != claim.token or not job.lease_expires_at or job.lease_expires_at <= now():
        raise LeaseLost("분석 작업 실행권이 만료됐습니다.")
    video = await db.get(Video, job.video_id)
    if video is None or video.id != claim.video_id or video.user_id != claim.user_id or job.user_id != claim.user_id:
        raise LeaseLost("분석 대상 또는 소유권이 변경됐습니다.")
    return job, video


async def heartbeat(claim):
    async with AsyncSessionLocal() as db:
        job, _ = await locked_job(db, claim)
        job.lease_expires_at = now() + timedelta(seconds=LEASE_SECONDS)
        await db.commit()


async def stage(claim, status):
    async with AsyncSessionLocal() as db:
        _, video = await locked_job(db, claim)
        video.status = status
        await db.commit()


async def fail(claim, message):
    async with AsyncSessionLocal() as db:
        job, video = await locked_job(db, claim)
        job.last_error = message
        job.state = "failed" if job.attempts >= MAX_ATTEMPTS else "retry"
        job.lease_token, job.lease_expires_at, job.dispatched_at = None, None, None
        job.available_at = now() + timedelta(seconds=RETRY_SECONDS)
        video.status = "error" if job.state == "failed" else "uploading"
        video.error = message if job.state == "failed" else None
        await db.commit()
        return job.state


async def publish_pending():
    async with AsyncSessionLocal() as db:
        # 종료된 Worker의 실행권을 회수한다. 유효한 실행권에는 손대지 않는다.
        expired = (await db.execute(select(AnalysisJob).where(AnalysisJob.state == "running", AnalysisJob.lease_expires_at <= now()).with_for_update(skip_locked=True))).scalars().all()
        for job in expired:
            job.state = "failed" if job.attempts >= MAX_ATTEMPTS else "retry"
            job.lease_token, job.lease_expires_at, job.dispatched_at = None, None, None
            job.available_at = now()
            if job.state == "failed":
                job.last_error = "Worker 중단 후 재시도 횟수를 초과했습니다."
                video = await db.get(Video, job.video_id)
                if video and video.user_id == job.user_id:
                    video.status, video.error = "error", job.last_error
        await db.commit()
        ids = list((await db.execute(select(AnalysisJob.id).where(
            AnalysisJob.state.in_(["pending", "retry"]), AnalysisJob.available_at <= now(),
            or_(AnalysisJob.dispatched_at.is_(None), AnalysisJob.dispatched_at <= now() - timedelta(minutes=5)),
        ).limit(20))).scalars())
        await db.commit()
        for job_id in ids:
            if not await dispatch(db, job_id):
                break
        return len(ids)
