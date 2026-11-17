import asyncio
import os
import shutil
import uuid
from pathlib import Path

import dropbox
import dropbox.files
import httpx
from dropbox.exceptions import ApiError, AuthError
from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from backend.db.database import AsyncSessionLocal, get_db
from backend.db.models import CloudToken, Folder, Segment, Summary, User, Video
from backend.api.auth import cloud_oauth_redirect, require_user, valid_cloud_oauth_state
from backend.worker.worker import analyze_video
from backend.worker.services.storage import store_source, store_thumbnail
from backend.worker.services.queue import queue_enabled
from backend.worker.job_state import create_job, dispatch

UPLOAD_DIR = Path("/tmp/vidsearch")
UPLOAD_DIR.mkdir(exist_ok=True)
METADATA_DIR = Path(__file__).parent.parent / "uploads" / "metadata"
AUDIO_DIR = Path(__file__).parent.parent / "uploads" / "audio"
TRANSCRIPTS_DIR = Path(__file__).parent.parent / "uploads" / "transcripts"
VIDEO_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm"}

router = APIRouter()


def _dropbox_settings() -> tuple[str, str, str, str]:
    return (
        os.getenv("Dropbox_App_Key", ""),
        os.getenv("Dropbox_App_Secret", ""),
        os.getenv("DROPBOX_REDIRECT_URI", "http://localhost:5173/api/auth/dropbox/callback"),
        os.getenv("FRONTEND_URL", "http://localhost:5173"),
    )


# Dropbox 앱 설정이 빠졌을 때는 API 진입 초기에 명시적으로 막는다.
def _ensure_dropbox_configured() -> None:
    app_key, app_secret, _, _ = _dropbox_settings()
    if not app_key or not app_secret:
        raise HTTPException(
            status_code=503,
            detail="Dropbox 연동 설정이 비어 있습니다. Dropbox_App_Key와 Dropbox_App_Secret을 확인하세요.",
        )


# refresh token 기반 Dropbox 클라이언트를 생성한다.
def _make_dbx(refresh_token: str) -> dropbox.Dropbox:
    app_key, app_secret, _, _ = _dropbox_settings()
    return dropbox.Dropbox(
        oauth2_refresh_token=refresh_token,
        app_key=app_key,
        app_secret=app_secret,
    )


# 현재 MVP는 provider 기준으로 토큰 1개만 관리한다.
async def _get_token(db: AsyncSession, user: User) -> CloudToken | None:
    return (await db.execute(
        select(CloudToken).where(CloudToken.provider == "dropbox", CloudToken.user_id == user.id)
    )).scalar_one_or_none()


async def _get_folder_or_400(db: AsyncSession, folder_id: str, user: User) -> Folder | None:
    if not folder_id.strip():
        return None
    try:
        folder_uuid = uuid.UUID(folder_id)
    except ValueError:
        raise HTTPException(status_code=400, detail="folder_id 형식이 올바르지 않습니다.")
    folder = await db.get(Folder, folder_uuid)
    if not folder or folder.user_id != user.id:
        raise HTTPException(status_code=400, detail="folder_id를 찾을 수 없습니다.")
    return folder


def _cleanup_analysis_artifacts(stem: str) -> None:
    (METADATA_DIR / f"{stem}.json").unlink(missing_ok=True)
    for audio_path in AUDIO_DIR.glob(f"{stem}.*"):
        if audio_path.is_file():
            audio_path.unlink(missing_ok=True)
    shutil.rmtree(AUDIO_DIR / stem, ignore_errors=True)
    shutil.rmtree(TRANSCRIPTS_DIR / "txt" / stem, ignore_errors=True)
    shutil.rmtree(TRANSCRIPTS_DIR / "segments" / stem, ignore_errors=True)


@router.get("/auth/dropbox/connect")
async def dropbox_connect(user: User = Depends(require_user)):
    # 사용자를 Dropbox OAuth 승인 페이지로 보낸다.
    _ensure_dropbox_configured()
    app_key, _, redirect_uri, _ = _dropbox_settings()
    return cloud_oauth_redirect(
        "https://www.dropbox.com/oauth2/authorize",
        {
            "client_id": app_key,
            "response_type": "code",
            "redirect_uri": redirect_uri,
            "token_access_type": "offline",
        },
        "dropbox",
        user,
    )


@router.get("/auth/dropbox/callback")
async def dropbox_callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_user),
):
    # Dropbox가 돌려준 code를 access/refresh token으로 교환한다.
    _ensure_dropbox_configured()
    app_key, app_secret, redirect_uri, frontend_url = _dropbox_settings()
    if error or not code or not valid_cloud_oauth_state(request, "dropbox", user, state):
        return RedirectResponse(f"{frontend_url}?dropbox=error")

    async with httpx.AsyncClient() as client:
        try:
            response = await client.post(
                "https://api.dropboxapi.com/oauth2/token",
                data={
                    "code": code,
                    "grant_type": "authorization_code",
                    "client_id": app_key,
                    "client_secret": app_secret,
                    "redirect_uri": redirect_uri,
                },
            )
            response.raise_for_status()
        except httpx.HTTPError:
            return RedirectResponse(f"{frontend_url}?dropbox=error")

    if response.status_code != 200:
        return RedirectResponse(f"{frontend_url}?dropbox=error")

    data = response.json()
    access_token = data.get("access_token", "")
    refresh_token = data.get("refresh_token")
    account_id = data.get("account_id")

    account_name = None
    try:
        # 연결 완료 후 UI에 표시할 계정명을 한 번 조회해 둔다.
        loop = asyncio.get_event_loop()
        dbx = dropbox.Dropbox(oauth2_access_token=access_token)
        account = await loop.run_in_executor(None, dbx.users_get_current_account)
        account_name = account.name.display_name
    except Exception:
        pass

    from datetime import datetime

    existing = await _get_token(db, user)
    if existing:
        # 재연결 시 기존 토큰 레코드를 갱신한다.
        existing.access_token = access_token
        existing.refresh_token = refresh_token
        existing.account_id = account_id
        existing.account_name = account_name
        existing.updated_at = datetime.utcnow()
    else:
        db.add(CloudToken(
            provider="dropbox",
            user_id=user.id,
            access_token=access_token,
            refresh_token=refresh_token,
            account_id=account_id,
            account_name=account_name,
        ))

    await db.commit()
    redirect = RedirectResponse(f"{frontend_url}?dropbox=connected")
    redirect.delete_cookie("vidsearch_dropbox_oauth_state", path="/")
    return redirect


@router.get("/auth/dropbox/status")
async def dropbox_status(db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    # 프론트가 버튼 상태를 결정할 수 있게 연결 여부를 반환한다.
    app_key, app_secret, _, _ = _dropbox_settings()
    token = await _get_token(db, user)
    if not token:
        return {"connected": False, "configured": bool(app_key and app_secret)}
    return {
        "connected": True,
        "configured": bool(app_key and app_secret),
        "account_name": token.account_name,
        "account_id": token.account_id,
    }


@router.delete("/auth/dropbox/disconnect")
async def dropbox_disconnect(db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    # 저장된 OAuth 토큰을 삭제해 연결을 해제한다.
    token = await _get_token(db, user)
    if token:
        await db.delete(token)
        await db.commit()
    return {"detail": "연결이 해제되었습니다."}


@router.get("/dropbox/files")
async def list_dropbox_files(path: str = "", db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    # Dropbox 폴더를 탐색하면서 분석 가능한 영상 확장자만 노출한다.
    _ensure_dropbox_configured()
    token = await _get_token(db, user)
    if not token or not token.refresh_token:
        raise HTTPException(status_code=401, detail="Dropbox가 연결되지 않았습니다.")

    try:
        loop = asyncio.get_event_loop()
        dbx = _make_dbx(token.refresh_token)
        result = await loop.run_in_executor(None, dbx.files_list_folder, path or "")

        # Dropbox API는 큰 폴더를 cursor 기반 pagination으로 나눠서 반환한다.
        all_entries = list(result.entries)
        while result.has_more:
            result = await loop.run_in_executor(None, dbx.files_list_folder_continue, result.cursor)
            all_entries.extend(result.entries)

        entries = []
        for entry in all_entries:
            if isinstance(entry, dropbox.files.FolderMetadata):
                entries.append({"type": "folder", "name": entry.name, "path": entry.path_lower})
            elif isinstance(entry, dropbox.files.FileMetadata):
                ext = Path(entry.name).suffix.lower()
                if ext in VIDEO_EXTENSIONS:
                    entries.append({"type": "file", "name": entry.name, "path": entry.path_lower, "size": entry.size})

        entries.sort(key=lambda e: (0 if e["type"] == "folder" else 1, e["name"].lower()))
        return {"entries": entries}

    except AuthError:
        raise HTTPException(status_code=401, detail="Dropbox 인증이 만료되었습니다. 다시 연결하세요.")
    except ApiError as e:
        raise HTTPException(status_code=502, detail=f"Dropbox 파일 목록 조회에 실패했습니다: {e}")
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Dropbox 파일 목록 조회 중 오류가 발생했습니다: {e}")


async def _run_analyze_dropbox(
    video_id: uuid.UUID,
    dropbox_path: str,
    refresh_token: str,
    transcribe: bool,
    language: str,
    analysis_language: str,
    prompt: str,
    note: str,
    audio_format: str,
):
    # Dropbox 경로를 임시 다운로드한 뒤 기존 analyze_video() 파이프라인에 태운다.
    video_path: Path | None = None
    async with AsyncSessionLocal() as db:
        try:
            _ensure_dropbox_configured()
            video = await db.get(Video, video_id)
            video.status = "extracting"
            await db.commit()

            async def set_stage(stage: str) -> None:
                video.status = stage
                await db.commit()

            loop = asyncio.get_event_loop()
            dbx = _make_dbx(refresh_token)
            link_result = await loop.run_in_executor(None, dbx.files_get_temporary_link, dropbox_path)
            video.filesize = link_result.metadata.size
            await db.commit()

            ext = Path(dropbox_path).suffix.lower()
            video_path = UPLOAD_DIR / f"{video_id}{ext}"

            # 대용량 파일도 버틸 수 있도록 스트리밍으로 임시 저장한다.
            async with httpx.AsyncClient(timeout=600.0, follow_redirects=True) as client:
                async with client.stream("GET", link_result.link) as response:
                    response.raise_for_status()
                    with open(video_path, "wb") as f:
                        async for chunk in response.aiter_bytes(chunk_size=1024 * 1024):
                            f.write(chunk)

            await store_source(video, video_path)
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

            await store_thumbnail(video, Path(result["thumbnail_path"]))
            video.status = "completed"
            video.full_text = result["transcription"]["text"] if result["transcription"] else None
            video.thumbnail_url = f"/images/{thumbnail_filename}"
            # 클라우드 소스는 원본 경로를 source_path에 보관해 현재 UI와 응답 형식을 맞춘다.
            video.source_path = dropbox_path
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
                db.add(Summary(
                    video_id=video_id,
                    summary=analysis["summary"],
                    keywords=analysis["keywords"],
                    mvk=analysis["mvk"],
                ))
            elif not transcribe and note:
                db.add(Summary(video_id=video_id, summary=note, keywords=[]))

            await db.commit()
            if video.thumbnail_object_key:
                Path(result["thumbnail_path"]).unlink(missing_ok=True)

        except AuthError:
            await db.rollback()
            error_message = "Dropbox 인증이 만료되었습니다. 다시 연결하세요."
            async with AsyncSessionLocal() as err_db:
                video = await err_db.get(Video, video_id)
                if video:
                    video.status = "error"
                    video.error = error_message
                    await err_db.commit()
        except (ApiError, httpx.HTTPError) as e:
            await db.rollback()
            error_message = f"Dropbox 파일 다운로드에 실패했습니다: {e}"
            async with AsyncSessionLocal() as err_db:
                video = await err_db.get(Video, video_id)
                if video:
                    video.status = "error"
                    video.error = error_message
                    await err_db.commit()
        except Exception as e:
            await db.rollback()
            async with AsyncSessionLocal() as err_db:
                video = await err_db.get(Video, video_id)
                if video:
                    video.status = "error"
                    video.error = str(e)
                    await err_db.commit()

        finally:
            # 분석이 끝나면 임시 다운로드 파일은 항상 정리한다.
            _cleanup_analysis_artifacts(str(video_id))
            if video_path:
                video_path.unlink(missing_ok=True)


@router.post("/dropbox/analyze")
async def post_analyze_dropbox(
    background_tasks: BackgroundTasks,
    dropbox_path: str = Form(...),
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
    # Dropbox 경로를 Video 레코드로 등록하고 백그라운드 분석 작업을 시작한다.
    _ensure_dropbox_configured()
    token = await _get_token(db, user)
    if not token or not token.refresh_token:
        raise HTTPException(status_code=401, detail="Dropbox가 연결되지 않았습니다.")

    ext = Path(dropbox_path).suffix.lower()
    if ext not in VIDEO_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"지원하지 않는 파일 형식입니다: {ext}")

    folder = await _get_folder_or_400(db, folder_id, user)
    filename = Path(dropbox_path).name
    video = Video(
        user_id=user.id,
        filename=filename,
        folder_id=folder.id if folder else None,
        filesize=0,
        status="uploading",
        language=language if transcribe else None,
        prompt=prompt if transcribe else None,
        source_url=dropbox_path,
        source_cloud="dropbox",
    )
    db.add(video)
    if queued:
        job = await create_job(db, video, "dropbox", dropbox_path, transcribe=transcribe, language=language, analysis_language=analysis_language, prompt=prompt, note=note, audio_format=audio_format)
    await db.commit()
    await db.refresh(video)

    if queued:
        await dispatch(db, job.id)
    else:
        background_tasks.add_task(
            _run_analyze_dropbox,
            video.id, dropbox_path, token.refresh_token,
            transcribe, language, analysis_language, prompt, note, audio_format,
        )

    return {"video_id": str(video.id)}
