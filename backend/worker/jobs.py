import asyncio
import shutil
from pathlib import Path
from types import SimpleNamespace

from backend.db.database import AsyncSessionLocal
from backend.db.models import Segment, Summary, Video
from backend.search import embeddings, indexing
from backend.worker import job_state
from backend.worker.services import cloud_download
from backend.storage import media as storage
from backend.worker.worker import analyze_video


async def process(claim):
    directory = Path("/tmp/vidsearch/jobs") / str(claim.job_id) / str(claim.token)
    directory.mkdir(parents=True, exist_ok=True)
    uncommitted = None
    try:
        async with AsyncSessionLocal() as db:
            _, video = await job_state.locked_job(db, claim)
            media = SimpleNamespace(id=video.id, user_id=video.user_id, storage_bucket=video.storage_bucket, source_object_key=video.source_object_key, thumbnail_object_key=None)
            filename, source_path = video.filename, video.source_path
            await db.commit()
        extension = Path(filename).suffix.lower()
        if extension not in {".mp4", ".mov", ".avi", ".mkv", ".webm"}:
            extension = ".mp4"
        path = directory / f"{claim.video_id}{extension}"
        if media.source_object_key:
            await storage.download_source(media, path)
        elif claim.provider in {"dropbox", "google_drive"}:
            downloaded_name = await cloud_download.download(claim, path)
            filename = downloaded_name or filename
            await job_state.heartbeat(claim)
            await storage.store_source(media, path, attempt_id=claim.token)
            uncommitted = SimpleNamespace(**vars(media))
            async with AsyncSessionLocal() as db:
                _, video = await job_state.locked_job(db, claim)
                video.storage_bucket, video.source_object_key = media.storage_bucket, media.source_object_key
                video.filesize, video.filename = path.stat().st_size, filename
                await db.commit()
            uncommitted = None
        else:
            raise ValueError("분석할 S3 원본이 없습니다.")

        async def set_stage(status):
            await job_state.stage(claim, status)

        options = {key: claim.options[key] for key in ("transcribe", "language", "analysis_language", "prompt", "audio_format")}
        result = await analyze_video(path, **options, audio_output_dir=directory / "audio", metadata_output_dir=directory / "metadata", transcript_output_dir=directory / "transcripts", thumbnail_output_dir=directory / "images", stage_callback=set_stage)
        if not result["metadata"]["has_audio"]:
            raise ValueError("오디오 트랙이 없는 영상입니다.")
        if options["transcribe"] and result["transcription"] is None:
            raise ValueError("전사 결과가 없습니다.")
        await job_state.heartbeat(claim)
        await storage.store_thumbnail(media, Path(result["thumbnail_path"]), attempt_id=claim.token)
        # 이미 보존된 원본은 실패 시에도 남긴다. 이번 시도의 임시 썸네일만 회수한다.
        uncommitted = SimpleNamespace(**{**vars(media), "source_object_key": None})
        async with AsyncSessionLocal() as db:
            job, video = await job_state.locked_job(db, claim)
            metadata = result["metadata"]
            video.status, video.error = "completed", None
            video.storage_bucket, video.thumbnail_object_key = media.storage_bucket, media.thumbnail_object_key
            video.thumbnail_url = f"/images/{video.id}.jpg"
            video.source_path = (claim.source_ref or source_path) if claim.provider != "upload" else f"s3://{media.storage_bucket}/{media.source_object_key}"
            video.full_text = result["transcription"]["text"] if result["transcription"] else None
            video.duration, video.codec = metadata["duration_seconds"], metadata["video_codec"]
            video.width, video.height, video.has_audio = metadata["width"], metadata["height"], metadata["has_audio"]
            if result["transcription"]:
                for index, segment in enumerate(result["transcription"]["segments"]):
                    db.add(Segment(video_id=video.id, index=index, start_time=segment["start"], end_time=segment["end"], text=segment["text"]))
            if result.get("analysis"):
                analysis = result["analysis"]
                db.add(Summary(video_id=video.id, summary=analysis["summary"], keywords=analysis["keywords"], mvk=analysis["mvk"]))
            elif not options["transcribe"] and claim.options.get("note"):
                db.add(Summary(video_id=video.id, summary=claim.options["note"], keywords=[]))
            job.state, job.last_error = "completed", None
            job.lease_token, job.lease_expires_at = None, None
            await db.commit()
        uncommitted = None
        if embeddings.enabled():
            try:
                async with AsyncSessionLocal() as index_db:
                    video_obj = await index_db.get(Video, claim.video_id)
                    if video_obj and video_obj.user_id == claim.user_id:
                        await indexing.sync_video_documents(index_db, video_obj)
                        await index_db.commit()
                asyncio.create_task(indexing.index_pending(video_id=claim.video_id))
            except Exception:
                pass
    finally:
        if uncommitted:
            try:
                # 커밋 응답만 유실된 경우에도 DB가 참조하는 파일은 삭제하지 않는다.
                async with AsyncSessionLocal() as db:
                    recorded = await db.get(Video, claim.video_id)
                    if recorded:
                        if recorded.source_object_key == uncommitted.source_object_key:
                            uncommitted.source_object_key = None
                        if recorded.thumbnail_object_key == uncommitted.thumbnail_object_key:
                            uncommitted.thumbnail_object_key = None
                await storage.delete_media(uncommitted)
            except Exception:
                pass
        shutil.rmtree(directory, ignore_errors=True)
