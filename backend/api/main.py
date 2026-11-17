import asyncio
import uuid
import shutil
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile, File, BackgroundTasks, Depends, Form, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, RedirectResponse, JSONResponse
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import Text, cast, or_, select
from sqlalchemy.orm import selectinload

from backend.worker.worker import analyze_video
from backend.worker.services.analysis import analyze_clip_library, analyze_clip_text
from backend.worker.services.storage import MediaObjectNotFound, MediaStorageError, delete_media, download_source, store_source, store_thumbnail, thumbnail_url
from backend.worker.services.queue import QueueError, queue_enabled
from backend.worker.job_state import create_job, dispatch
from backend.db.database import get_db, AsyncSessionLocal
from backend.db.models import AnalysisJob, Clip, ClipLibrary, ClipLibraryItem, Folder, User, Video, Segment, Summary
from backend.api.auth import require_user, router as auth_router
from backend.api.dropbox import router as dropbox_router
from backend.api.google_drive import router as google_drive_router
from backend.search import embeddings, indexing, retrieval

app = FastAPI()


@app.exception_handler(QueueError)
async def queue_error_handler(request: Request, exc: QueueError):
    return JSONResponse(status_code=503, content={"detail": str(exc)})

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
    allow_credentials=True,
)

app.include_router(dropbox_router)
app.include_router(google_drive_router)
app.include_router(auth_router)

IMAGES_DIR = Path(__file__).parent.parent / "uploads" / "images"
IMAGES_DIR.mkdir(parents=True, exist_ok=True)

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm"}
UPLOAD_DIR = Path("/tmp/vidsearch")
UPLOAD_DIR.mkdir(exist_ok=True)
METADATA_DIR = Path(__file__).parent.parent / "uploads" / "metadata"
AUDIO_DIR = Path(__file__).parent.parent / "uploads" / "audio"
TRANSCRIPTS_DIR = Path(__file__).parent.parent / "uploads" / "transcripts"
UPLOAD_CHUNK_SIZE = 1024 * 1024


@app.get("/health")
async def get_health():
    return {"status": "ok"}


@app.api_route("/images/{filename}", methods=["GET", "HEAD"])
async def get_image(filename: str, request: Request, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    video = (await db.execute(
        select(Video).where(Video.thumbnail_url == f"/images/{filename}", Video.user_id == user.id)
    )).scalar_one_or_none()
    if video is None:
        raise HTTPException(status_code=404, detail="이미지를 찾을 수 없습니다.")
    if video.thumbnail_object_key:
        try:
            url = await thumbnail_url(video, request.method)
        except MediaObjectNotFound as exc:
            raise HTTPException(status_code=404, detail=str(exc)) from exc
        except MediaStorageError as exc:
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        return RedirectResponse(url, headers={"Cache-Control": "private, no-store"})
    image_path = IMAGES_DIR / filename
    if not image_path.is_file():
        raise HTTPException(status_code=404, detail="이미지를 찾을 수 없습니다.")
    return FileResponse(image_path)


class ClipCreate(BaseModel):
    video_id: str
    start_time: float
    end_time: float
    folder_id: str | None = None


class ClipGenerate(BaseModel):
    description: str = ""
    use_ai: bool = False


class ClipCollectionGenerate(BaseModel):
    video_id: str
    description: str = ""
    use_ai: bool = False
    folder_id: str | None = None


class ClipLibraryDraftItem(BaseModel):
    video_id: str
    start_time: float
    end_time: float
    transcript_text: str | None = None


class ClipLibraryCreate(BaseModel):
    title: str = ""
    description: str = ""
    use_ai: bool = False
    folder_id: str | None = None
    items: list[ClipLibraryDraftItem]


class ClipLibraryUpdate(BaseModel):
    title: str | None = None
    description: str | None = None
    selection_reason: str | None = None
    keywords: list[str] | None = None


class ClipLibraryItemOrder(BaseModel):
    item_ids: list[str]


class FolderCreate(BaseModel):
    name: str
    parent_id: str | None = None


class FolderUpdate(BaseModel):
    name: str | None = None
    parent_id: str | None = None
    sort_order: int | None = None


class FolderMove(BaseModel):
    folder_id: str | None = None


def _serialize_video_result(video: Video, summary_row: Summary | None, segments: list[Segment]) -> dict:
    return {
        "text": video.full_text,
        "segments": [
            {"id": seg.index, "start": seg.start_time, "end": seg.end_time, "text": seg.text}
            for seg in segments
        ],
        "thumbnail_url": video.thumbnail_url,
        "summary": summary_row.summary if summary_row else None,
        "keywords": summary_row.keywords if summary_row else [],
        "mvk": summary_row.mvk if summary_row else [],
        "metadata": {
            "duration": video.duration,
            "codec": video.codec,
            "width": video.width,
            "height": video.height,
            "has_audio": video.has_audio,
            "source_path": video.source_path,
            "source_cloud": video.source_cloud,
        },
    }


def _serialize_clip(clip: Clip, video: Video | None = None) -> dict:
    payload = {
        "id": str(clip.id),
        "video_id": str(clip.video_id),
        "folder_id": str(clip.folder_id) if clip.folder_id else None,
        "start_time": clip.start_time,
        "end_time": clip.end_time,
        "transcript_text": clip.transcript_text,
        "title": clip.title,
        "description": clip.description,
        "keywords": clip.keywords or [],
        "generation_source": clip.generation_source,
        "generated_at": clip.generated_at.isoformat() if clip.generated_at else None,
        "created_at": clip.created_at.isoformat() if clip.created_at else None,
    }
    if video:
        payload["video"] = {
            "filename": video.filename,
            "thumbnail_url": video.thumbnail_url,
            "source_cloud": video.source_cloud,
            "source_path": video.source_path,
            "folder_id": str(video.folder_id) if video.folder_id else None,
        }
    return payload


def _serialize_clip_library(library: ClipLibrary) -> dict:
    items = sorted(library.items, key=lambda item: item.position)
    return {
        "id": str(library.id),
        "folder_id": str(library.folder_id) if library.folder_id else None,
        "title": library.title,
        "description": library.description,
        "selection_reason": library.selection_reason,
        "keywords": library.keywords or [],
        "generation_source": library.generation_source,
        "created_at": library.created_at.isoformat() if library.created_at else None,
        "updated_at": library.updated_at.isoformat() if library.updated_at else None,
        "items": [
            {
                "id": str(item.id),
                "library_id": str(item.library_id),
                "video_id": str(item.video_id),
                "position": item.position,
                "start_time": item.start_time,
                "end_time": item.end_time,
                "transcript_text": item.transcript_text,
                "video": {
                    "filename": item.video.filename,
                    "thumbnail_url": item.video.thumbnail_url,
                    "source_cloud": item.video.source_cloud,
                    "source_path": item.video.source_path,
                    "folder_id": str(item.video.folder_id) if item.video.folder_id else None,
                } if item.video else None,
            }
            for item in items
        ],
    }


def _serialize_folder(folder: Folder) -> dict:
    return {
        "id": str(folder.id),
        "name": folder.name,
        "parent_id": str(folder.parent_id) if folder.parent_id else None,
        "sort_order": folder.sort_order,
        "created_at": folder.created_at.isoformat() if folder.created_at else None,
        "updated_at": folder.updated_at.isoformat() if folder.updated_at else None,
    }


def _serialize_video_list_item(video: Video, summary_row: Summary | None, segments: list[Segment]) -> dict:
    return {
        "video_id": str(video.id),
        "folder_id": str(video.folder_id) if video.folder_id else None,
        "filename": video.filename,
        "file_size": video.filesize,
        "status": video.status,
        "result": _serialize_video_result(video, summary_row, segments),
    }


async def _parse_optional_uuid(value: str | None, field_name: str) -> uuid.UUID | None:
    if value is None or not value.strip():
        return None
    try:
        return uuid.UUID(value)
    except ValueError:
        raise HTTPException(status_code=400, detail=f"{field_name} 형식이 올바르지 않습니다.")


async def _get_folder_or_400(db: AsyncSession, folder_id: str | None, user: User) -> Folder | None:
    folder_uuid = await _parse_optional_uuid(folder_id, "folder_id")
    if folder_uuid is None:
        return None
    folder = await db.get(Folder, folder_uuid)
    if not folder or folder.user_id != user.id:
        raise HTTPException(status_code=400, detail="folder_id를 찾을 수 없습니다.")
    return folder


async def _collect_clip_transcript(
    db: AsyncSession,
    video_id: uuid.UUID,
    start_time: float,
    end_time: float,
) -> str:
    segments = (await db.execute(
        select(Segment)
        .where(
            Segment.video_id == video_id,
            Segment.start_time < end_time,
            Segment.end_time > start_time,
        )
        .order_by(Segment.index)
    )).scalars().all()
    return " ".join(segment.text.strip() for segment in segments if segment.text and segment.text.strip())


async def _collect_clip_context(
    db: AsyncSession,
    video_id: uuid.UUID,
    start_time: float,
    end_time: float,
    *,
    window_segments: int = 2,
) -> dict:
    segments = (await db.execute(
        select(Segment)
        .where(Segment.video_id == video_id)
        .order_by(Segment.index)
    )).scalars().all()

    matched_indexes = [
        index
        for index, segment in enumerate(segments)
        if segment.start_time < end_time and segment.end_time > start_time
    ]
    if not matched_indexes:
        return {"before": [], "selected": [], "after": []}

    first = min(matched_indexes)
    last = max(matched_indexes)
    before = segments[max(0, first - window_segments):first]
    selected = segments[first:last + 1]
    after = segments[last + 1:last + 1 + window_segments]

    def serialize(segment: Segment) -> dict:
        return {
            "start": segment.start_time,
            "end": segment.end_time,
            "text": segment.text,
        }

    return {
        "before": [serialize(segment) for segment in before],
        "selected": [serialize(segment) for segment in selected],
        "after": [serialize(segment) for segment in after],
    }


async def _save_upload_file(upload: UploadFile, destination: Path) -> int:
    size = 0
    with destination.open("wb") as output:
        while chunk := await upload.read(UPLOAD_CHUNK_SIZE):
            output.write(chunk)
            size += len(chunk)
    await upload.close()
    return size


def _cleanup_generated_files(video: Video) -> None:
    stem = str(video.id)

    thumbnail_name = Path(video.thumbnail_url).name if video.thumbnail_url else f"{stem}.jpg"
    image_path = IMAGES_DIR / thumbnail_name
    image_path.unlink(missing_ok=True)

    _cleanup_analysis_artifacts(stem)


def _cleanup_analysis_artifacts(stem: str) -> None:
    (METADATA_DIR / f"{stem}.json").unlink(missing_ok=True)

    for audio_path in AUDIO_DIR.glob(f"{stem}.*"):
        if audio_path.is_file():
            audio_path.unlink(missing_ok=True)

    shutil.rmtree(AUDIO_DIR / stem, ignore_errors=True)
    shutil.rmtree(TRANSCRIPTS_DIR / "txt" / stem, ignore_errors=True)
    shutil.rmtree(TRANSCRIPTS_DIR / "segments" / stem, ignore_errors=True)


async def _would_create_folder_cycle(db: AsyncSession, folder_id: uuid.UUID, parent_id: uuid.UUID | None) -> bool:
    current_id = parent_id
    while current_id is not None:
        if current_id == folder_id:
            return True
        parent = await db.get(Folder, current_id)
        current_id = parent.parent_id if parent else None
    return False


@app.get("/folders")
async def get_folders(db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    folders = (await db.execute(
        select(Folder)
        .where(Folder.user_id == user.id)
        .order_by(Folder.parent_id.nullsfirst(), Folder.sort_order, Folder.name)
    )).scalars().all()
    return [_serialize_folder(folder) for folder in folders]


@app.post("/folders")
async def create_folder(payload: FolderCreate, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="폴더 이름을 입력하세요.")

    parent = await _get_folder_or_400(db, payload.parent_id, user)
    folder = Folder(user_id=user.id, name=name, parent_id=parent.id if parent else None)
    db.add(folder)
    await db.commit()
    await db.refresh(folder)
    return _serialize_folder(folder)


@app.patch("/folders/{folder_id}")
async def update_folder(folder_id: str, payload: FolderUpdate, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    folder_uuid = await _parse_optional_uuid(folder_id, "folder_id")
    folder = await db.get(Folder, folder_uuid) if folder_uuid else None
    if not folder or folder.user_id != user.id:
        raise HTTPException(status_code=404, detail="folder_id를 찾을 수 없습니다.")

    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="폴더 이름을 입력하세요.")
        folder.name = name

    if payload.parent_id is not None:
        parent_uuid = await _parse_optional_uuid(payload.parent_id, "parent_id")
        if parent_uuid is not None:
            parent = await db.get(Folder, parent_uuid)
            if not parent or parent.user_id != user.id:
                raise HTTPException(status_code=400, detail="parent_id를 찾을 수 없습니다.")
        if await _would_create_folder_cycle(db, folder.id, parent_uuid):
            raise HTTPException(status_code=400, detail="폴더를 자기 자신 또는 하위 폴더로 이동할 수 없습니다.")
        folder.parent_id = parent_uuid

    if payload.sort_order is not None:
        folder.sort_order = payload.sort_order

    await db.commit()
    await db.refresh(folder)
    return _serialize_folder(folder)


@app.delete("/folders/{folder_id}")
async def delete_folder(folder_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    folder_uuid = await _parse_optional_uuid(folder_id, "folder_id")
    folder = await db.get(Folder, folder_uuid) if folder_uuid else None
    if not folder or folder.user_id != user.id:
        raise HTTPException(status_code=404, detail="folder_id를 찾을 수 없습니다.")

    await db.delete(folder)
    await db.commit()
    return {"detail": "삭제되었습니다."}


# ==========================================
# 함수명: run_analyze
# 인자:
# - video_id: 작업을 식별하는 고유 ID (UUID)
# - video_path: 업로드된 영상 파일 경로
# 반환값: 없음
# 작동 방식:
# - worker의 analyze_video()를 호출해 메타데이터 추출 및 전사를 수행한다.
# - 오디오가 없는 영상이면 즉시 에러 처리한다.
# - 전사 결과가 없으면 즉시 에러 처리한다.
# - 진행 상태와 결과를 DB에 업데이트한다.
# - 완료 후 업로드된 영상 파일을 삭제한다.
# - 오류 발생 시 에러 메시지를 DB에 저장한다.
# 작성자: 정태인
# 작성일: 2026-04-27
# ==========================================
async def run_analyze(video_id: uuid.UUID, video_path: Path, transcribe: bool = True, language: str = "en", analysis_language: str = "en", prompt: str = "", note: str = "", audio_format: str = "mp3"):
    completed = False
    async with AsyncSessionLocal() as db:
        try:
            video = await db.get(Video, video_id)
            video.status = "extracting"
            await db.commit()

            async def set_stage(stage: str) -> None:
                video.status = stage
                await db.commit()

            await download_source(video, video_path)
            result = await analyze_video(
                video_path,
                transcribe=transcribe,
                language=language,
                analysis_language=analysis_language,
                prompt=prompt,
                audio_format=audio_format,
                stage_callback=set_stage,
            )

            if not result["metadata"]["has_audio"]:
                raise ValueError("오디오 트랙이 없는 영상입니다.")

            if transcribe and result["transcription"] is None:
                raise ValueError("전사 결과가 없습니다.")

            thumbnail_filename = Path(result["thumbnail_path"]).name
            meta = result["metadata"]

            await store_thumbnail(video, Path(result["thumbnail_path"]))
            video.status = "completed"
            video.full_text = result["transcription"]["text"] if result["transcription"] else None
            video.thumbnail_url = f"/images/{thumbnail_filename}"
            video.source_path = f"s3://{video.storage_bucket}/{video.source_object_key}" if video.source_object_key else meta["source_path"]
            video.duration = meta["duration_seconds"]
            video.codec = meta["video_codec"]
            video.width = meta["width"]
            video.height = meta["height"]
            video.has_audio = meta["has_audio"]

            if result["transcription"]:
                for i, seg in enumerate(result["transcription"]["segments"]):
                    db.add(Segment(
                        video_id=video_id,
                        index=i,
                        start_time=seg["start"],
                        end_time=seg["end"],
                        text=seg["text"],
                    ))

            if result.get("analysis"):
                analysis = result["analysis"]
                db.add(Summary(video_id=video_id, summary=analysis["summary"], keywords=analysis["keywords"], mvk=analysis["mvk"]))
            elif not transcribe and note:
                db.add(Summary(video_id=video_id, summary=note, keywords=[]))

            await db.commit()
            if video.thumbnail_object_key:
                Path(result["thumbnail_path"]).unlink(missing_ok=True)
            completed = True

        except Exception as e:
            await db.rollback()
            video = await db.get(Video, video_id)
            if video:
                video.status = "error"
                video.error = str(e)
                await db.commit()

        finally:
            _cleanup_analysis_artifacts(str(video_id))
            video_path.unlink(missing_ok=True)

    if completed and embeddings.enabled():
        try:
            async with AsyncSessionLocal() as index_db:
                record = await index_db.get(Video, video_id)
                if record and record.status == "completed":
                    await indexing.sync_video_documents(index_db, record)
                    await index_db.commit()
            asyncio.create_task(indexing.index_pending(video_id=video_id))
        except Exception:
            pass


# ==========================================
# 함수명: post_analyze_video
# 인자:
# - background_tasks: FastAPI 백그라운드 작업 관리자
# - file: 업로드된 영상 파일 (MP4, MOV, AVI, MKV, WebM)
# - db: DB 세션
# 반환값: {"video_id": str}
# 작동 방식:
# - 파일 확장자를 검증하고 지원하지 않는 형식이면 400을 반환한다.
# - Video 레코드를 DB에 생성하고 파일을 임시 저장한다.
# - run_analyze()를 백그라운드로 등록하고 즉시 video_id를 반환한다.
# 작성자: 정태인
# 작성일: 2026-04-27
# ==========================================
@app.post("/videos/analyze")
async def post_analyze_video(
    background_tasks: BackgroundTasks,
    file: UploadFile = File(...),
    transcribe: bool = Form(True),
    audio_format: str = Form("mp3"),
    language: str = Form("en"),
    analysis_language: str = Form("en"),
    prompt: str = Form(""),
    note: str = Form(""),
    folder_id: str = Form(""),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_user),
):
    queued = queue_enabled()
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"지원하지 않는 파일 형식입니다: {ext}")

    folder = await _get_folder_or_400(db, folder_id, user)
    video = Video(
        user_id=user.id,
        filename=file.filename,
        folder_id=folder.id if folder else None,
        filesize=0,
        status="uploading",
        language=language if transcribe else None,
        prompt=prompt if transcribe else None,
    )
    db.add(video)
    await db.commit()
    await db.refresh(video)

    video_path = UPLOAD_DIR / f"{video.id}{ext}"
    video_id = video.id
    try:
        video.filesize = await _save_upload_file(file, video_path)
        await store_source(video, video_path)
        if queued:
            job = await create_job(db, video, "upload", transcribe=transcribe, language=language, analysis_language=analysis_language, prompt=prompt, note=note, audio_format=audio_format)
        await db.commit()
    except Exception as exc:
        video_path.unlink(missing_ok=True)
        await db.rollback()
        video = await db.get(Video, video_id)
        video.status = "error"
        video.error = str(exc)
        await db.commit()
        if isinstance(exc, MediaStorageError):
            raise HTTPException(status_code=503, detail=str(exc)) from exc
        raise
    if video.source_object_key:
        video_path.unlink(missing_ok=True)

    if queued:
        await dispatch(db, job.id)
    else:
        background_tasks.add_task(run_analyze, video.id, video_path, transcribe, language, analysis_language, prompt, note, audio_format)

    return {"video_id": str(video.id)}


# ==========================================
# 함수명: get_video_status
# 인자:
# - video_id: 조회할 영상의 고유 ID (UUID)
# - db: DB 세션
# 반환값: 현재 처리 상태 및 결과 (완료 시 result 포함, 에러 시 error 포함)
# 작동 방식:
# - DB에서 video_id를 조회하고 없으면 404를 반환한다.
# - 상태에 따라 다른 응답을 반환한다.
#   completed: 전사 결과와 메타데이터 포함
#   error: 에러 메시지 포함
#   그 외: 상태값만 반환 (uploading / extracting / transcribing)
# 작성자: 정태인
# 작성일: 2026-04-27
# ==========================================
@app.get("/videos/{video_id}/status")
async def get_video_status(video_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    try:
        vid_uuid = uuid.UUID(video_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    video = await db.get(Video, vid_uuid)
    if not video or video.user_id != user.id:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    if video.status == "completed":
        segments = (await db.execute(
            select(Segment).where(Segment.video_id == vid_uuid).order_by(Segment.index)
        )).scalars().all()

        summary_row = (await db.execute(
            select(Summary).where(Summary.video_id == vid_uuid)
        )).scalar_one_or_none()

        return {
            "status": "completed",
            "folder_id": str(video.folder_id) if video.folder_id else None,
            "result": _serialize_video_result(video, summary_row, segments),
        }

    if video.status == "error":
        return {"status": "error", "error": video.error}

    return {"status": video.status}


# ==========================================
# 함수명: get_videos
# 인자:
# - db: DB 세션
# 반환값: 분석 완료된 영상 목록
# 작동 방식:
# - DB에서 status가 completed인 영상을 created_at 역순으로 반환한다.
# 작성자: 정태인
# 작성일: 2026-04-27
# ==========================================
@app.get("/videos")
async def get_videos(folder_id: str = "", db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    folder_uuid = None if folder_id == "unfiled" else await _parse_optional_uuid(folder_id, "folder_id")
    stmt = (
        select(Video)
        .where(Video.status == "completed", Video.user_id == user.id)
        .options(selectinload(Video.segments), selectinload(Video.summary))
        .order_by(Video.created_at.desc())
    )
    if folder_id == "unfiled":
        stmt = stmt.where(Video.folder_id.is_(None))
    elif folder_uuid is not None:
        stmt = stmt.where(Video.folder_id == folder_uuid)

    result = await db.execute(stmt)
    videos = result.scalars().all()

    output = []
    for video in videos:
        output.append(
            _serialize_video_list_item(
                video,
                video.summary,
                sorted(video.segments, key=lambda seg: seg.index),
            )
        )

    return output


@app.get("/videos/{video_id}")
async def get_video(video_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    try:
        vid_uuid = uuid.UUID(video_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    video = (await db.execute(
        select(Video)
        .where(Video.id == vid_uuid, Video.user_id == user.id)
        .options(selectinload(Video.segments), selectinload(Video.summary))
    )).scalar_one_or_none()
    if not video:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    return _serialize_video_list_item(
        video,
        video.summary,
        sorted(video.segments, key=lambda seg: seg.index),
    )


@app.get("/search")
async def search_videos(q: str, folder_id: str = "", db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    query = q.strip()
    if not query:
        return []

    pattern = f"%{query}%"
    query_lower = query.lower()
    folder_uuid = None if folder_id == "unfiled" else await _parse_optional_uuid(folder_id, "folder_id")

    match_stmt = (
        select(Video.id)
        .select_from(Video)
        .outerjoin(Segment, Segment.video_id == Video.id)
        .outerjoin(Summary, Summary.video_id == Video.id)
        .where(Video.status == "completed", Video.user_id == user.id)
        .where(or_(
            Video.filename.ilike(pattern),
            Segment.text.ilike(pattern),
            cast(Summary.keywords, Text).ilike(pattern),
            cast(Summary.mvk, Text).ilike(pattern),
        ))
        .distinct()
    )
    if folder_id == "unfiled":
        match_stmt = match_stmt.where(Video.folder_id.is_(None))
    elif folder_uuid is not None:
        match_stmt = match_stmt.where(Video.folder_id == folder_uuid)

    keyword_video_ids: list[uuid.UUID] = list((await db.execute(match_stmt)).scalars().all())

    # hybrid 모드: 의미 검색을 추가 실행하고 EmbeddingError 발생 시 키워드 결과만 사용한다.
    semantic_hit_map: dict[uuid.UUID, retrieval.SemanticHit] = {}
    if embeddings.enabled():
        try:
            for hit in await retrieval.semantic_hits(db, user.id, query, folder_id, folder_uuid):
                vid = hit.video_id if isinstance(hit.video_id, uuid.UUID) else uuid.UUID(str(hit.video_id))
                if vid not in semantic_hit_map or hit.similarity > semantic_hit_map[vid].similarity:
                    semantic_hit_map[vid] = hit
        except embeddings.EmbeddingError:
            pass

    keyword_id_set = set(keyword_video_ids)
    semantic_only_ids = [vid for vid in semantic_hit_map if vid not in keyword_id_set]
    all_video_ids = keyword_video_ids + semantic_only_ids

    if not all_video_ids:
        return []

    semantic_ranked = list(semantic_hit_map.keys())
    rrf_scores = retrieval.fuse_ranks(keyword_video_ids, semantic_ranked) if semantic_ranked else {}

    completed_videos = (await db.execute(
        select(Video)
        .where(Video.id.in_(all_video_ids), Video.user_id == user.id)
        .options(selectinload(Video.segments), selectinload(Video.summary))
        .order_by(Video.created_at.desc())
    )).scalars().all()

    matched_segments = (await db.execute(
        select(Segment)
        .where(Segment.video_id.in_(keyword_video_ids), Segment.text.ilike(pattern))
        .order_by(Segment.video_id, Segment.index)
    )).scalars().all() if keyword_video_ids else []

    matched_segments_by_video: dict[uuid.UUID, list[Segment]] = {}
    for segment in matched_segments:
        matched_segments_by_video.setdefault(segment.video_id, []).append(segment)

    output = []
    for video in completed_videos:
        summary_row = video.summary
        is_keyword = video.id in keyword_id_set
        is_semantic = video.id in semantic_hit_map
        video_matched_segments = matched_segments_by_video.get(video.id, [])

        matched_keywords: list[str] = []
        keyword_match = False
        mvk_match = False
        if is_keyword and summary_row:
            for keyword in (summary_row.keywords or []):
                if query_lower in keyword.lower():
                    keyword_match = True
                    if keyword not in matched_keywords:
                        matched_keywords.append(keyword)
            for keyword in (summary_row.mvk or []):
                if query_lower in keyword.lower():
                    mvk_match = True
                    if keyword not in matched_keywords:
                        matched_keywords.append(keyword)

        filename_match = is_keyword and query_lower in video.filename.lower()
        segment_match = len(video_matched_segments) > 0

        # 키워드 매칭 대상인데 어느 기준에도 맞지 않으면 건너뛴다. 의미 전용 결과는 항상 포함한다.
        if is_keyword and not (filename_match or segment_match or keyword_match or mvk_match):
            continue

        match_types: list[str] = []
        if filename_match:
            match_types.append("filename")
        if segment_match:
            match_types.append("segment")
        if keyword_match:
            match_types.append("keyword")
        if mvk_match:
            match_types.append("mvk")
        if is_semantic:
            match_types.append("semantic")

        item = _serialize_video_list_item(
            video,
            summary_row,
            sorted(video.segments, key=lambda seg: seg.index),
        )
        item.update({
            "match_types": match_types,
            "matched_keywords": matched_keywords,
            "matched_segments": [
                {"id": seg.index, "start": seg.start_time, "end": seg.end_time, "text": seg.text}
                for seg in video_matched_segments
            ],
        })
        output.append(item)

    if rrf_scores:
        output.sort(key=lambda item: -rrf_scores.get(uuid.UUID(item["video_id"]), 0.0))
    else:
        output.sort(
            key=lambda item: (
                -len(item["matched_segments"]),
                0 if "filename" in item["match_types"] else 1,
            )
        )
    return output


@app.get("/videos/{video_id}/clips")
async def get_video_clips(video_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    try:
        vid_uuid = uuid.UUID(video_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    video = await db.get(Video, vid_uuid)
    if not video or video.user_id != user.id:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    clips = (await db.execute(
        select(Clip)
        .where(Clip.video_id == vid_uuid, Clip.user_id == user.id)
        .order_by(Clip.start_time, Clip.created_at)
    )).scalars().all()
    return [_serialize_clip(clip) for clip in clips]


@app.get("/clips")
async def get_clips(folder_id: str = "", db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    folder_uuid = None if folder_id == "unfiled" else await _parse_optional_uuid(folder_id, "folder_id")
    stmt = (
        select(Clip)
        .where(Clip.user_id == user.id)
        .options(selectinload(Clip.video))
        .order_by(Clip.created_at.desc())
    )
    if folder_id == "unfiled":
        stmt = stmt.where(Clip.folder_id.is_(None))
    elif folder_uuid is not None:
        stmt = stmt.where(Clip.folder_id == folder_uuid)

    clips = (await db.execute(stmt)).scalars().all()
    return [_serialize_clip(clip, clip.video) for clip in clips]


@app.get("/clip-libraries")
async def get_clip_libraries(folder_id: str = "", db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    folder_uuid = None if folder_id == "unfiled" else await _parse_optional_uuid(folder_id, "folder_id")
    stmt = (
        select(ClipLibrary)
        .where(ClipLibrary.user_id == user.id)
        .options(selectinload(ClipLibrary.items).selectinload(ClipLibraryItem.video))
        .order_by(ClipLibrary.created_at.desc())
    )
    if folder_id == "unfiled":
        stmt = stmt.where(ClipLibrary.folder_id.is_(None))
    elif folder_uuid is not None:
        stmt = stmt.where(ClipLibrary.folder_id == folder_uuid)

    libraries = (await db.execute(stmt)).scalars().all()
    return [_serialize_clip_library(library) for library in libraries]


@app.post("/clip-libraries")
async def create_clip_library(payload: ClipLibraryCreate, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    if not payload.items:
        raise HTTPException(status_code=400, detail="클립 라이브러리에 담을 구간을 선택하세요.")

    folder = await _get_folder_or_400(db, payload.folder_id, user)
    draft_items: list[tuple[Video, Summary | None, ClipLibraryDraftItem, str, dict]] = []
    for draft in payload.items:
        try:
            vid_uuid = uuid.UUID(draft.video_id)
        except ValueError:
            raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

        if draft.start_time < 0 or draft.end_time <= draft.start_time:
            raise HTTPException(status_code=400, detail="클립 시작/종료 시간이 올바르지 않습니다.")

        video = (await db.execute(
            select(Video)
            .where(Video.id == vid_uuid, Video.user_id == user.id)
            .options(selectinload(Video.summary))
        )).scalar_one_or_none()
        if not video:
            raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")
        if video.duration is not None and draft.end_time > video.duration + 0.5:
            raise HTTPException(status_code=400, detail="클립 종료 시간이 영상 길이를 초과합니다.")

        transcript_text = (draft.transcript_text or "").strip()
        if not transcript_text:
            transcript_text = await _collect_clip_transcript(db, vid_uuid, draft.start_time, draft.end_time)
        context = await _collect_clip_context(db, vid_uuid, draft.start_time, draft.end_time)
        draft_items.append((video, video.summary, draft, transcript_text, context))

    transcript_text = "\n".join(
        f"[{draft.start_time:.1f}-{draft.end_time:.1f}] {text}"
        for _, _, draft, text, _ in draft_items
        if text
    )
    if not transcript_text:
        raise HTTPException(status_code=400, detail="생성에 사용할 클립 자막이 없습니다.")

    title = payload.title.strip()
    description = payload.description.strip()
    selection_reason = ""
    keywords: list[str] = []
    generation_source = "manual"

    if payload.use_ai:
        ai_clips = [
            {
                "source_video": {
                    "filename": video.filename,
                    "summary": summary.summary if summary else "",
                    "keywords": summary.keywords if summary else [],
                    "mvk": summary.mvk if summary else [],
                },
                "clip": {
                    "start_time": draft.start_time,
                    "end_time": draft.end_time,
                    "transcript": text,
                },
                "surrounding_context": context,
            }
            for video, summary, draft, text, context in draft_items
        ]
        try:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(
                None,
                lambda: analyze_clip_library(ai_clips, language="ko", user_title=title, user_description=description),
            )
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"클립 AI 분석에 실패했습니다: {exc}")

        title = title or (result.get("title") or "").strip()
        description = (result.get("description") or "").strip() or description
        selection_reason = (result.get("selection_reason") or "").strip()
        keywords = result.get("keywords") or []
        generation_source = "ai"
    elif not title and not description:
        raise HTTPException(status_code=400, detail="제목이나 설명을 입력하거나 AI 분석을 사용하세요.")

    if not title:
        title = description[:40] if description else "클립 라이브러리"

    library = ClipLibrary(
        user_id=user.id,
        folder_id=folder.id if folder else None,
        title=title,
        description=description,
        selection_reason=selection_reason,
        keywords=keywords,
        generation_source=generation_source,
    )
    db.add(library)
    await db.flush()

    for index, (video, _, draft, text, _) in enumerate(draft_items):
        db.add(ClipLibraryItem(
            library_id=library.id,
            video_id=video.id,
            position=index,
            start_time=draft.start_time,
            end_time=draft.end_time,
            transcript_text=text,
        ))

    await db.commit()
    library = (await db.execute(
        select(ClipLibrary)
        .where(ClipLibrary.id == library.id)
        .options(selectinload(ClipLibrary.items).selectinload(ClipLibraryItem.video))
    )).scalar_one()
    return _serialize_clip_library(library)


@app.delete("/clip-libraries/{library_id}")
async def delete_clip_library(library_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    library_uuid = await _parse_optional_uuid(library_id, "library_id")
    library = await db.get(ClipLibrary, library_uuid) if library_uuid else None
    if not library or library.user_id != user.id:
        raise HTTPException(status_code=404, detail="library_id를 찾을 수 없습니다.")

    await db.delete(library)
    await db.commit()
    return {"detail": "삭제되었습니다."}


@app.patch("/clip-libraries/{library_id}")
async def update_clip_library(library_id: str, payload: ClipLibraryUpdate, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    library_uuid = await _parse_optional_uuid(library_id, "library_id")
    library = (await db.execute(
        select(ClipLibrary)
        .where(ClipLibrary.id == library_uuid, ClipLibrary.user_id == user.id)
        .options(selectinload(ClipLibrary.items).selectinload(ClipLibraryItem.video))
    )).scalar_one_or_none() if library_uuid else None
    if not library:
        raise HTTPException(status_code=404, detail="library_id를 찾을 수 없습니다.")

    if payload.title is not None:
        title = payload.title.strip()
        if not title:
            raise HTTPException(status_code=400, detail="클립 라이브러리 제목을 입력하세요.")
        library.title = title
    if payload.description is not None:
        library.description = payload.description.strip()
    if payload.selection_reason is not None:
        library.selection_reason = payload.selection_reason.strip()
    if payload.keywords is not None:
        library.keywords = [keyword.strip() for keyword in payload.keywords if keyword.strip()]
    library.updated_at = datetime.utcnow()

    await db.commit()
    await db.refresh(library)
    return _serialize_clip_library(library)


@app.delete("/clip-libraries/{library_id}/items/{item_id}")
async def delete_clip_library_item(library_id: str, item_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    library_uuid = await _parse_optional_uuid(library_id, "library_id")
    item_uuid = await _parse_optional_uuid(item_id, "item_id")
    library = (await db.execute(
        select(ClipLibrary)
        .where(ClipLibrary.id == library_uuid, ClipLibrary.user_id == user.id)
        .options(selectinload(ClipLibrary.items).selectinload(ClipLibraryItem.video))
    )).scalar_one_or_none() if library_uuid else None
    if not library:
        raise HTTPException(status_code=404, detail="library_id를 찾을 수 없습니다.")

    item = next((library_item for library_item in library.items if library_item.id == item_uuid), None)
    if not item:
        raise HTTPException(status_code=404, detail="item_id를 찾을 수 없습니다.")
    if len(library.items) <= 1:
        raise HTTPException(status_code=400, detail="클립 라이브러리에는 최소 1개의 클립이 필요합니다.")

    await db.delete(item)
    await db.flush()
    remaining_items = [library_item for library_item in sorted(library.items, key=lambda value: value.position) if library_item.id != item_uuid]
    for index, library_item in enumerate(remaining_items):
        library_item.position = index
    library.updated_at = datetime.utcnow()

    await db.commit()
    library = (await db.execute(
        select(ClipLibrary)
        .where(ClipLibrary.id == library_uuid)
        .options(selectinload(ClipLibrary.items).selectinload(ClipLibraryItem.video))
    )).scalar_one()
    return _serialize_clip_library(library)


@app.patch("/clip-libraries/{library_id}/items/order")
async def reorder_clip_library_items(library_id: str, payload: ClipLibraryItemOrder, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    library_uuid = await _parse_optional_uuid(library_id, "library_id")
    library = (await db.execute(
        select(ClipLibrary)
        .where(ClipLibrary.id == library_uuid, ClipLibrary.user_id == user.id)
        .options(selectinload(ClipLibrary.items).selectinload(ClipLibraryItem.video))
    )).scalar_one_or_none() if library_uuid else None
    if not library:
        raise HTTPException(status_code=404, detail="library_id를 찾을 수 없습니다.")

    try:
        item_ids = [uuid.UUID(item_id) for item_id in payload.item_ids]
    except ValueError:
        raise HTTPException(status_code=400, detail="item_ids 형식이 올바르지 않습니다.")

    current_ids = {item.id for item in library.items}
    if set(item_ids) != current_ids:
        raise HTTPException(status_code=400, detail="item_ids가 현재 클립 목록과 일치하지 않습니다.")

    items_by_id = {item.id: item for item in library.items}
    for index, item_id in enumerate(item_ids):
        items_by_id[item_id].position = index
    library.updated_at = datetime.utcnow()

    await db.commit()
    await db.refresh(library)
    return _serialize_clip_library(library)


@app.patch("/clip-libraries/{library_id}/folder")
async def move_clip_library_to_folder(library_id: str, payload: FolderMove, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    library_uuid = await _parse_optional_uuid(library_id, "library_id")
    library = await db.get(ClipLibrary, library_uuid) if library_uuid else None
    if not library or library.user_id != user.id:
        raise HTTPException(status_code=404, detail="library_id를 찾을 수 없습니다.")

    folder = await _get_folder_or_400(db, payload.folder_id, user)
    library.folder_id = folder.id if folder else None
    await db.commit()
    await db.refresh(library)
    return {"library_id": str(library.id), "folder_id": str(library.folder_id) if library.folder_id else None}


@app.post("/clips")
async def create_clip(payload: ClipCreate, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    try:
        vid_uuid = uuid.UUID(payload.video_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    if payload.start_time < 0 or payload.end_time <= payload.start_time:
        raise HTTPException(status_code=400, detail="클립 시작/종료 시간이 올바르지 않습니다.")

    video = await db.get(Video, vid_uuid)
    if not video or video.user_id != user.id:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    if video.duration is not None and payload.end_time > video.duration + 0.5:
        raise HTTPException(status_code=400, detail="클립 종료 시간이 영상 길이를 초과합니다.")

    folder = await _get_folder_or_400(db, payload.folder_id, user)
    transcript_text = await _collect_clip_transcript(db, vid_uuid, payload.start_time, payload.end_time)
    clip = Clip(
        user_id=user.id,
        video_id=vid_uuid,
        folder_id=folder.id if folder else video.folder_id,
        start_time=payload.start_time,
        end_time=payload.end_time,
        transcript_text=transcript_text,
    )
    db.add(clip)
    await db.commit()
    await db.refresh(clip)
    return _serialize_clip(clip)


@app.get("/clips/{clip_id}")
async def get_clip(clip_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    try:
        clip_uuid = uuid.UUID(clip_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="clip_id를 찾을 수 없습니다.")

    clip = (await db.execute(
        select(Clip)
        .where(Clip.id == clip_uuid, Clip.user_id == user.id)
        .options(selectinload(Clip.video))
    )).scalar_one_or_none()
    if not clip:
        raise HTTPException(status_code=404, detail="clip_id를 찾을 수 없습니다.")
    return _serialize_clip(clip, clip.video)


@app.post("/clips/{clip_id}/generate")
async def generate_clip_library_item(
    clip_id: str,
    payload: ClipGenerate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_user),
):
    try:
        clip_uuid = uuid.UUID(clip_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="clip_id를 찾을 수 없습니다.")

    clip = await db.get(Clip, clip_uuid)
    if not clip or clip.user_id != user.id:
        raise HTTPException(status_code=404, detail="clip_id를 찾을 수 없습니다.")

    transcript_text = clip.transcript_text or await _collect_clip_transcript(
        db, clip.video_id, clip.start_time, clip.end_time
    )
    clip.transcript_text = transcript_text

    description = payload.description.strip()
    if payload.use_ai:
        try:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(None, lambda: analyze_clip_text(transcript_text, language="ko"))
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"클립 AI 분석에 실패했습니다: {exc}")

        clip.title = (result.get("title") or "").strip() or clip.title
        clip.description = (result.get("description") or "").strip() or description
        clip.keywords = result.get("keywords") or []
        clip.generation_source = "ai"
    else:
        if not description:
            raise HTTPException(status_code=400, detail="설명을 입력하거나 AI 분석을 사용하세요.")
        clip.title = description[:40]
        clip.description = description
        clip.keywords = []
        clip.generation_source = "manual"

    clip.generated_at = datetime.utcnow()
    await db.commit()
    await db.refresh(clip)
    return _serialize_clip(clip)


@app.post("/clips/generate")
async def generate_clip_collection_library_item(
    payload: ClipCollectionGenerate,
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_user),
):
    try:
        vid_uuid = uuid.UUID(payload.video_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    video = await db.get(Video, vid_uuid)
    if not video or video.user_id != user.id:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    clips = (await db.execute(
        select(Clip)
        .where(Clip.video_id == vid_uuid, Clip.user_id == user.id)
        .order_by(Clip.start_time, Clip.created_at)
    )).scalars().all()
    if not clips:
        raise HTTPException(status_code=400, detail="저장된 클립이 없습니다.")

    for clip in clips:
        if not clip.transcript_text:
            clip.transcript_text = await _collect_clip_transcript(db, clip.video_id, clip.start_time, clip.end_time)

    transcript_text = "\n".join(
        f"[{clip.start_time:.1f}-{clip.end_time:.1f}] {(clip.transcript_text or '').strip()}"
        for clip in clips
        if (clip.transcript_text or "").strip()
    )
    if not transcript_text:
        raise HTTPException(status_code=400, detail="생성에 사용할 클립 자막이 없습니다.")

    folder = await _get_folder_or_400(db, payload.folder_id, user)
    description = payload.description.strip()
    title = ""
    keywords: list[str] = []
    generation_source = "manual"

    if payload.use_ai:
        try:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(None, lambda: analyze_clip_text(transcript_text, language="ko"))
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"클립 AI 분석에 실패했습니다: {exc}")

        title = (result.get("title") or "").strip()
        description = (result.get("description") or "").strip() or description
        keywords = result.get("keywords") or []
        generation_source = "ai"
    else:
        if not description:
            raise HTTPException(status_code=400, detail="설명을 입력하거나 AI 분석을 사용하세요.")
        title = description[:40]

    library_clip = Clip(
        user_id=user.id,
        video_id=vid_uuid,
        folder_id=folder.id if folder else (clips[0].folder_id or video.folder_id),
        start_time=min(clip.start_time for clip in clips),
        end_time=max(clip.end_time for clip in clips),
        transcript_text=transcript_text,
        title=title or description[:40],
        description=description,
        keywords=keywords,
        generation_source=generation_source,
        generated_at=datetime.utcnow(),
    )

    for clip in clips:
        await db.delete(clip)

    db.add(library_clip)
    await db.commit()
    await db.refresh(library_clip)

    refreshed_clips = (await db.execute(
        select(Clip)
        .where(Clip.video_id == vid_uuid)
        .order_by(Clip.start_time, Clip.created_at)
    )).scalars().all()
    return {
        "library": _serialize_clip(library_clip),
        "clips": [_serialize_clip(clip) for clip in refreshed_clips],
    }


@app.delete("/clips/{clip_id}")
async def delete_clip(clip_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    try:
        clip_uuid = uuid.UUID(clip_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="clip_id를 찾을 수 없습니다.")

    clip = await db.get(Clip, clip_uuid)
    if not clip or clip.user_id != user.id:
        raise HTTPException(status_code=404, detail="clip_id를 찾을 수 없습니다.")

    await db.delete(clip)
    await db.commit()
    return {"detail": "삭제되었습니다."}


@app.patch("/videos/{video_id}/folder")
async def move_video_to_folder(video_id: str, payload: FolderMove, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    try:
        vid_uuid = uuid.UUID(video_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    video = await db.get(Video, vid_uuid)
    if not video or video.user_id != user.id:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    folder = await _get_folder_or_400(db, payload.folder_id, user)
    video.folder_id = folder.id if folder else None
    await db.commit()
    await db.refresh(video)
    return {"video_id": str(video.id), "folder_id": str(video.folder_id) if video.folder_id else None}


@app.patch("/clips/{clip_id}/folder")
async def move_clip_to_folder(clip_id: str, payload: FolderMove, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    try:
        clip_uuid = uuid.UUID(clip_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="clip_id를 찾을 수 없습니다.")

    clip = await db.get(Clip, clip_uuid)
    if not clip or clip.user_id != user.id:
        raise HTTPException(status_code=404, detail="clip_id를 찾을 수 없습니다.")

    folder = await _get_folder_or_400(db, payload.folder_id, user)
    clip.folder_id = folder.id if folder else None
    await db.commit()
    await db.refresh(clip)
    return _serialize_clip(clip)


# ==========================================
# 함수명: delete_video
# 인자:
# - video_id: 삭제할 영상의 고유 ID (UUID)
# - db: DB 세션
# 반환값: {"detail": str}
# 작동 방식:
# - DB에서 video_id를 조회하고 없으면 404를 반환한다.
# - 연관된 segments, summary, clips는 CASCADE로 자동 삭제된다.
# 작성자: 정태인
# 작성일: 2026-04-26
# ==========================================
@app.delete("/videos/{video_id}")
async def delete_video(video_id: str, db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    try:
        vid_uuid = uuid.UUID(video_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    video = await db.get(Video, vid_uuid)
    if not video or video.user_id != user.id:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    # Worker와 같은 순서(job → video)로 잠가 결과 저장과 삭제가 충돌하지 않게 한다.
    await db.execute(select(AnalysisJob).where(AnalysisJob.video_id == video.id).with_for_update())
    try:
        await delete_media(video)
    except MediaStorageError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    await db.delete(video)
    await db.commit()
    _cleanup_generated_files(video)

    return {"detail": "삭제되었습니다."}
