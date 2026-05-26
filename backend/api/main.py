import uuid
import shutil
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile, File, BackgroundTasks, Depends, Form
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy import Text, cast, or_, select
from sqlalchemy.orm import selectinload

from backend.worker.worker import analyze_video
from backend.db.database import get_db, AsyncSessionLocal
from backend.db.models import Video, Segment, Summary
from backend.api.dropbox import router as dropbox_router

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(dropbox_router)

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
    db: AsyncSession = Depends(get_db),
):
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"지원하지 않는 파일 형식입니다: {ext}")

    video = Video(
        filename=file.filename,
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
async def get_videos(db: AsyncSession = Depends(get_db)):
    result = await db.execute(
        select(Video)
        .where(Video.status == "completed")
        .options(selectinload(Video.segments), selectinload(Video.summary))
        .order_by(Video.created_at.desc())
    )
    videos = result.scalars().all()

    output = []
    for video in videos:
        output.append({
            "video_id": str(video.id),
            "filename": video.filename,
            "file_size": video.filesize,
            "status": video.status,
            "result": _serialize_video_result(
                video,
                video.summary,
                sorted(video.segments, key=lambda seg: seg.index),
            ),
        })

    return output


@app.get("/search")
async def search_videos(q: str, db: AsyncSession = Depends(get_db)):
    query = q.strip()
    if not query:
        return []

    pattern = f"%{query}%"
    query_lower = query.lower()

    matched_video_ids = (await db.execute(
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
    )).scalars().all()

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

        output.append({
            "video_id": str(video.id),
            "filename": video.filename,
            "file_size": video.filesize,
            "status": video.status,
            "result": _serialize_video_result(
                video,
                summary_row,
                sorted(video.segments, key=lambda seg: seg.index),
            ),
            "match_types": match_types,
            "matched_keywords": matched_keywords,
            "matched_segments": [
                {"id": seg.index, "start": seg.start_time, "end": seg.end_time, "text": seg.text}
                for seg in video_matched_segments
            ],
        })

    output.sort(
        key=lambda item: (
            -len(item["matched_segments"]),
            0 if "filename" in item["match_types"] else 1,
        )
    )
    return output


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
