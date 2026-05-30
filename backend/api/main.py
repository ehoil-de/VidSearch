import asyncio
import uuid
import shutil
from datetime import datetime
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile, File, BackgroundTasks, Depends, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import Text, cast, or_, select
from sqlalchemy.orm import selectinload

from backend.worker.worker import analyze_video
from backend.worker.services.analysis import analyze_clip_text
from backend.db.database import get_db, AsyncSessionLocal
from backend.db.models import Clip, Folder, Video, Segment, Summary
from backend.api.dropbox import router as dropbox_router
from backend.api.google_drive import router as google_drive_router

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(dropbox_router)
app.include_router(google_drive_router)

IMAGES_DIR = Path(__file__).parent.parent / "uploads" / "images"
IMAGES_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/images", StaticFiles(directory=str(IMAGES_DIR)), name="images")

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm"}
UPLOAD_DIR = Path("/tmp/vidsearch")
UPLOAD_DIR.mkdir(exist_ok=True)
METADATA_DIR = Path(__file__).parent.parent / "uploads" / "metadata"
AUDIO_DIR = Path(__file__).parent.parent / "uploads" / "audio"
TRANSCRIPTS_DIR = Path(__file__).parent.parent / "uploads" / "transcripts"
UPLOAD_CHUNK_SIZE = 1024 * 1024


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


async def _get_folder_or_400(db: AsyncSession, folder_id: str | None) -> Folder | None:
    folder_uuid = await _parse_optional_uuid(folder_id, "folder_id")
    if folder_uuid is None:
        return None
    folder = await db.get(Folder, folder_uuid)
    if not folder:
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

    (METADATA_DIR / f"{stem}.json").unlink(missing_ok=True)

    audio_path = AUDIO_DIR / f"{stem}.mp3"
    audio_path.unlink(missing_ok=True)
    wav_path = AUDIO_DIR / f"{stem}.wav"
    wav_path.unlink(missing_ok=True)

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
async def get_folders(db: AsyncSession = Depends(get_db)):
    folders = (await db.execute(
        select(Folder).order_by(Folder.parent_id.nullsfirst(), Folder.sort_order, Folder.name)
    )).scalars().all()
    return [_serialize_folder(folder) for folder in folders]


@app.post("/folders")
async def create_folder(payload: FolderCreate, db: AsyncSession = Depends(get_db)):
    name = payload.name.strip()
    if not name:
        raise HTTPException(status_code=400, detail="폴더 이름을 입력하세요.")

    parent = await _get_folder_or_400(db, payload.parent_id)
    folder = Folder(name=name, parent_id=parent.id if parent else None)
    db.add(folder)
    await db.commit()
    await db.refresh(folder)
    return _serialize_folder(folder)


@app.patch("/folders/{folder_id}")
async def update_folder(folder_id: str, payload: FolderUpdate, db: AsyncSession = Depends(get_db)):
    folder_uuid = await _parse_optional_uuid(folder_id, "folder_id")
    folder = await db.get(Folder, folder_uuid) if folder_uuid else None
    if not folder:
        raise HTTPException(status_code=404, detail="folder_id를 찾을 수 없습니다.")

    if payload.name is not None:
        name = payload.name.strip()
        if not name:
            raise HTTPException(status_code=400, detail="폴더 이름을 입력하세요.")
        folder.name = name

    if payload.parent_id is not None:
        parent_uuid = await _parse_optional_uuid(payload.parent_id, "parent_id")
        if parent_uuid is not None and not await db.get(Folder, parent_uuid):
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
async def delete_folder(folder_id: str, db: AsyncSession = Depends(get_db)):
    folder_uuid = await _parse_optional_uuid(folder_id, "folder_id")
    folder = await db.get(Folder, folder_uuid) if folder_uuid else None
    if not folder:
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
    async with AsyncSessionLocal() as db:
        try:
            video = await db.get(Video, video_id)
            video.status = "extracting"
            await db.commit()

            async def set_stage(stage: str) -> None:
                video.status = stage
                await db.commit()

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

            video.status = "completed"
            video.full_text = result["transcription"]["text"] if result["transcription"] else None
            video.thumbnail_url = f"/images/{thumbnail_filename}"
            video.source_path = meta["source_path"]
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

        except Exception as e:
            video = await db.get(Video, video_id)
            video.status = "error"
            video.error = str(e)
            await db.commit()

        finally:
            video_path.unlink(missing_ok=True)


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
):
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"지원하지 않는 파일 형식입니다: {ext}")

    folder = await _get_folder_or_400(db, folder_id)
    video = Video(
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
    video.filesize = await _save_upload_file(file, video_path)
    await db.commit()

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
async def get_video_status(video_id: str, db: AsyncSession = Depends(get_db)):
    try:
        vid_uuid = uuid.UUID(video_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    video = await db.get(Video, vid_uuid)
    if not video:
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
async def get_videos(folder_id: str = "", db: AsyncSession = Depends(get_db)):
    folder_uuid = None if folder_id == "unfiled" else await _parse_optional_uuid(folder_id, "folder_id")
    stmt = (
        select(Video)
        .where(Video.status == "completed")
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


@app.get("/search")
async def search_videos(q: str, folder_id: str = "", db: AsyncSession = Depends(get_db)):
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
        .where(Video.status == "completed")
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

    matched_video_ids = (await db.execute(match_stmt)).scalars().all()

    if not matched_video_ids:
        return []

    completed_videos = (await db.execute(
        select(Video)
        .where(Video.id.in_(matched_video_ids))
        .options(selectinload(Video.segments), selectinload(Video.summary))
        .order_by(Video.created_at.desc())
    )).scalars().all()

    matched_segments = (await db.execute(
        select(Segment)
        .where(Segment.video_id.in_(matched_video_ids), Segment.text.ilike(pattern))
        .order_by(Segment.video_id, Segment.index)
    )).scalars().all()

    matched_segments_by_video: dict[uuid.UUID, list[Segment]] = {}
    for segment in matched_segments:
        matched_segments_by_video.setdefault(segment.video_id, []).append(segment)

    output = []
    for video in completed_videos:
        summary_row = video.summary
        video_matched_segments = matched_segments_by_video.get(video.id, [])

        matched_keywords: list[str] = []
        keyword_match = False
        mvk_match = False
        if summary_row:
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

        filename_match = query_lower in video.filename.lower()
        segment_match = len(video_matched_segments) > 0

        if not (filename_match or segment_match or keyword_match or mvk_match):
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

    output.sort(
        key=lambda item: (
            -len(item["matched_segments"]),
            0 if "filename" in item["match_types"] else 1,
        )
    )
    return output


@app.get("/videos/{video_id}/clips")
async def get_video_clips(video_id: str, db: AsyncSession = Depends(get_db)):
    try:
        vid_uuid = uuid.UUID(video_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    video = await db.get(Video, vid_uuid)
    if not video:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    clips = (await db.execute(
        select(Clip)
        .where(Clip.video_id == vid_uuid)
        .order_by(Clip.start_time, Clip.created_at)
    )).scalars().all()
    return [_serialize_clip(clip) for clip in clips]


@app.get("/clips")
async def get_clips(folder_id: str = "", db: AsyncSession = Depends(get_db)):
    folder_uuid = None if folder_id == "unfiled" else await _parse_optional_uuid(folder_id, "folder_id")
    stmt = (
        select(Clip)
        .options(selectinload(Clip.video))
        .order_by(Clip.created_at.desc())
    )
    if folder_id == "unfiled":
        stmt = stmt.where(Clip.folder_id.is_(None))
    elif folder_uuid is not None:
        stmt = stmt.where(Clip.folder_id == folder_uuid)

    clips = (await db.execute(stmt)).scalars().all()
    return [_serialize_clip(clip, clip.video) for clip in clips]


@app.post("/clips")
async def create_clip(payload: ClipCreate, db: AsyncSession = Depends(get_db)):
    try:
        vid_uuid = uuid.UUID(payload.video_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    if payload.start_time < 0 or payload.end_time <= payload.start_time:
        raise HTTPException(status_code=400, detail="클립 시작/종료 시간이 올바르지 않습니다.")

    video = await db.get(Video, vid_uuid)
    if not video:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    if video.duration is not None and payload.end_time > video.duration + 0.5:
        raise HTTPException(status_code=400, detail="클립 종료 시간이 영상 길이를 초과합니다.")

    folder = await _get_folder_or_400(db, payload.folder_id)
    transcript_text = await _collect_clip_transcript(db, vid_uuid, payload.start_time, payload.end_time)
    clip = Clip(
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
async def get_clip(clip_id: str, db: AsyncSession = Depends(get_db)):
    try:
        clip_uuid = uuid.UUID(clip_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="clip_id를 찾을 수 없습니다.")

    clip = (await db.execute(
        select(Clip)
        .where(Clip.id == clip_uuid)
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
):
    try:
        clip_uuid = uuid.UUID(clip_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="clip_id를 찾을 수 없습니다.")

    clip = await db.get(Clip, clip_uuid)
    if not clip:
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
):
    try:
        vid_uuid = uuid.UUID(payload.video_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    video = await db.get(Video, vid_uuid)
    if not video:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    clips = (await db.execute(
        select(Clip)
        .where(Clip.video_id == vid_uuid)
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

    description = payload.description.strip()
    target_clip = clips[0]
    folder = await _get_folder_or_400(db, payload.folder_id)
    if folder:
        target_clip.folder_id = folder.id
    if payload.use_ai:
        try:
            loop = asyncio.get_event_loop()
            result = await loop.run_in_executor(None, lambda: analyze_clip_text(transcript_text, language="ko"))
        except RuntimeError as exc:
            raise HTTPException(status_code=503, detail=str(exc))
        except Exception as exc:
            raise HTTPException(status_code=500, detail=f"클립 AI 분석에 실패했습니다: {exc}")

        target_clip.title = (result.get("title") or "").strip() or target_clip.title
        target_clip.description = (result.get("description") or "").strip() or description
        target_clip.keywords = result.get("keywords") or []
        target_clip.generation_source = "ai"
    else:
        if not description:
            raise HTTPException(status_code=400, detail="설명을 입력하거나 AI 분석을 사용하세요.")
        target_clip.title = description[:40]
        target_clip.description = description
        target_clip.keywords = []
        target_clip.generation_source = "manual"

    target_clip.generated_at = datetime.utcnow()
    await db.commit()

    refreshed_clips = (await db.execute(
        select(Clip)
        .where(Clip.video_id == vid_uuid)
        .order_by(Clip.start_time, Clip.created_at)
    )).scalars().all()
    return {
        "library": _serialize_clip(target_clip),
        "clips": [_serialize_clip(clip) for clip in refreshed_clips],
    }


@app.delete("/clips/{clip_id}")
async def delete_clip(clip_id: str, db: AsyncSession = Depends(get_db)):
    try:
        clip_uuid = uuid.UUID(clip_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="clip_id를 찾을 수 없습니다.")

    clip = await db.get(Clip, clip_uuid)
    if not clip:
        raise HTTPException(status_code=404, detail="clip_id를 찾을 수 없습니다.")

    await db.delete(clip)
    await db.commit()
    return {"detail": "삭제되었습니다."}


@app.patch("/videos/{video_id}/folder")
async def move_video_to_folder(video_id: str, payload: FolderMove, db: AsyncSession = Depends(get_db)):
    try:
        vid_uuid = uuid.UUID(video_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    video = await db.get(Video, vid_uuid)
    if not video:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    folder = await _get_folder_or_400(db, payload.folder_id)
    video.folder_id = folder.id if folder else None
    await db.commit()
    await db.refresh(video)
    return {"video_id": str(video.id), "folder_id": str(video.folder_id) if video.folder_id else None}


@app.patch("/clips/{clip_id}/folder")
async def move_clip_to_folder(clip_id: str, payload: FolderMove, db: AsyncSession = Depends(get_db)):
    try:
        clip_uuid = uuid.UUID(clip_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="clip_id를 찾을 수 없습니다.")

    clip = await db.get(Clip, clip_uuid)
    if not clip:
        raise HTTPException(status_code=404, detail="clip_id를 찾을 수 없습니다.")

    folder = await _get_folder_or_400(db, payload.folder_id)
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
async def delete_video(video_id: str, db: AsyncSession = Depends(get_db)):
    try:
        vid_uuid = uuid.UUID(video_id)
    except ValueError:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    video = await db.get(Video, vid_uuid)
    if not video:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    await db.delete(video)
    await db.commit()
    _cleanup_generated_files(video)

    return {"detail": "삭제되었습니다."}
