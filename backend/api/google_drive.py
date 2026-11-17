import os
import shutil
import uuid
from datetime import datetime
from pathlib import Path

import httpx
from fastapi import APIRouter, BackgroundTasks, Depends, Form, HTTPException, Query, Request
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
FOLDER_MIME_TYPE = "application/vnd.google-apps.folder"
DRIVE_SCOPE = "https://www.googleapis.com/auth/drive.readonly"
AUTH_BASE = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"
DRIVE_BASE = "https://www.googleapis.com/drive/v3"

router = APIRouter()


def _google_drive_settings() -> tuple[str, str, str, str]:
    return (
        os.getenv("GOOGLE_DRIVE_CLIENT_ID", ""),
        os.getenv("GOOGLE_DRIVE_CLIENT_SECRET", ""),
        os.getenv("GOOGLE_REDIRECT_URI", "http://localhost:5173/api/auth/google-drive/callback"),
        os.getenv("FRONTEND_URL", "http://localhost:5173"),
    )


def _ensure_google_drive_configured() -> None:
    client_id, client_secret, _, _ = _google_drive_settings()
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=503,
            detail="Google Drive 연동 설정이 비어 있습니다. GOOGLE_DRIVE_CLIENT_ID와 GOOGLE_DRIVE_CLIENT_SECRET을 확인하세요.",
        )


async def _get_token(db: AsyncSession, user: User) -> CloudToken | None:
    return (await db.execute(
        select(CloudToken).where(CloudToken.provider == "google_drive", CloudToken.user_id == user.id)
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


async def _request_refreshed_access_token(refresh_token: str | None) -> str:
    if not refresh_token:
        raise HTTPException(status_code=401, detail="Google Drive refresh token이 없습니다. 다시 연결하세요.")

    client_id, client_secret, _, _ = _google_drive_settings()
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.post(
            TOKEN_URL,
            data={
                "client_id": client_id,
                "client_secret": client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        response.raise_for_status()

    payload = response.json()
    access_token = payload.get("access_token")
    if not access_token:
        raise HTTPException(status_code=401, detail="Google Drive access token 갱신에 실패했습니다.")
    return access_token


async def _refresh_access_token(db: AsyncSession, token: CloudToken) -> str:
    access_token = await _request_refreshed_access_token(token.refresh_token)

    token.access_token = access_token
    token.updated_at = datetime.utcnow()
    await db.commit()
    return access_token


def _auth_headers(access_token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {access_token}"}


async def _fetch_drive_json(access_token: str, path: str, *, params: dict | None = None) -> dict:
    async with httpx.AsyncClient(timeout=60.0) as client:
        response = await client.get(f"{DRIVE_BASE}{path}", headers=_auth_headers(access_token), params=params)
        response.raise_for_status()
        return response.json()


async def _get_access_token_or_401(db: AsyncSession, user: User) -> tuple[CloudToken, str]:
    token = await _get_token(db, user)
    if not token or not token.refresh_token:
        raise HTTPException(status_code=401, detail="Google Drive가 연결되지 않았습니다.")
    try:
        return token, await _refresh_access_token(db, token)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code in {400, 401}:
            raise HTTPException(status_code=401, detail="Google Drive 인증이 만료되었습니다. 다시 연결하세요.")
        raise HTTPException(status_code=502, detail="Google Drive access token 갱신에 실패했습니다.")
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=502, detail=f"Google Drive 인증 중 오류가 발생했습니다: {exc}")


def _escape_drive_query_value(value: str) -> str:
    return value.replace("\\", "\\\\").replace("'", "\\'")


def _safe_drive_filename(name: str, fallback: str) -> str:
    value = Path(name).name.strip()
    return value or fallback


@router.get("/auth/google-drive/connect")
async def google_drive_connect(user: User = Depends(require_user)):
    _ensure_google_drive_configured()
    client_id, _, redirect_uri, _ = _google_drive_settings()
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": DRIVE_SCOPE,
        "access_type": "offline",
        "prompt": "consent",
    }
    return cloud_oauth_redirect(AUTH_BASE, params, "google_drive", user)


@router.get("/auth/google-drive/callback")
async def google_drive_callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_user),
):
    _ensure_google_drive_configured()
    client_id, client_secret, redirect_uri, frontend_url = _google_drive_settings()
    if error or not code or not valid_cloud_oauth_state(request, "google_drive", user, state):
        return RedirectResponse(f"{frontend_url}?google_drive=error")

    async with httpx.AsyncClient(timeout=60.0) as client:
        try:
            response = await client.post(
                TOKEN_URL,
                data={
                    "code": code,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            response.raise_for_status()
        except httpx.HTTPError:
            return RedirectResponse(f"{frontend_url}?google_drive=error")

    payload = response.json()
    access_token = payload.get("access_token", "")
    refresh_token = payload.get("refresh_token")
    existing = await _get_token(db, user)
    if not refresh_token and not (existing and existing.refresh_token):
        return RedirectResponse(f"{frontend_url}?google_drive=error")

    account_id = None
    account_name = None
    if access_token:
        try:
            about = await _fetch_drive_json(access_token, "/about", params={"fields": "user"})
            drive_user = about.get("user") or {}
            account_id = drive_user.get("permissionId")
            account_name = drive_user.get("emailAddress") or drive_user.get("displayName")
        except Exception:
            pass

    if existing:
        existing.access_token = access_token
        existing.refresh_token = refresh_token or existing.refresh_token
        existing.account_id = account_id
        existing.account_name = account_name
        existing.updated_at = datetime.utcnow()
    else:
        db.add(CloudToken(
            provider="google_drive",
            user_id=user.id,
            access_token=access_token,
            refresh_token=refresh_token,
            account_id=account_id,
            account_name=account_name,
        ))

    await db.commit()
    redirect = RedirectResponse(f"{frontend_url}?google_drive=connected")
    redirect.delete_cookie("vidsearch_google_drive_oauth_state", path="/")
    return redirect


@router.get("/auth/google-drive/status")
async def google_drive_status(db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    client_id, client_secret, _, _ = _google_drive_settings()
    token = await _get_token(db, user)
    if not token:
        return {"connected": False, "configured": bool(client_id and client_secret)}
    return {
        "connected": True,
        "configured": bool(client_id and client_secret),
        "account_name": token.account_name,
        "account_id": token.account_id,
    }


@router.delete("/auth/google-drive/disconnect")
async def google_drive_disconnect(db: AsyncSession = Depends(get_db), user: User = Depends(require_user)):
    token = await _get_token(db, user)
    if token:
        await db.delete(token)
        await db.commit()
    return {"detail": "연결이 해제되었습니다."}


@router.get("/google-drive/files")
async def list_google_drive_files(
    folder_id: str = Query("root"),
    page_token: str = Query(""),
    db: AsyncSession = Depends(get_db),
    user: User = Depends(require_user),
):
    _ensure_google_drive_configured()
    _, access_token = await _get_access_token_or_401(db, user)

    parent = _escape_drive_query_value(folder_id or "root")
    query = f"'{parent}' in parents and trashed = false"
    params = {
        "q": query,
        "fields": "nextPageToken,files(id,name,mimeType,size,capabilities/canDownload)",
        "orderBy": "folder,name_natural",
        "pageSize": 1000,
        "supportsAllDrives": "true",
        "includeItemsFromAllDrives": "true",
    }
    if page_token:
        params["pageToken"] = page_token

    try:
        payload = await _fetch_drive_json(access_token, "/files", params=params)
    except httpx.HTTPStatusError as exc:
        if exc.response.status_code == 401:
            raise HTTPException(status_code=401, detail="Google Drive 인증이 만료되었습니다. 다시 연결하세요.")
        raise HTTPException(status_code=502, detail="Google Drive 파일 목록 조회에 실패했습니다.")
    except httpx.HTTPError as exc:
        raise HTTPException(status_code=500, detail=f"Google Drive 파일 목록 조회 중 오류가 발생했습니다: {exc}")

    entries = []
    for item in payload.get("files") or []:
        mime_type = item.get("mimeType") or ""
        if mime_type == FOLDER_MIME_TYPE:
            entries.append({"type": "folder", "name": item.get("name"), "id": item.get("id")})
        elif mime_type.startswith("video/"):
            entries.append({
                "type": "file",
                "name": item.get("name"),
                "id": item.get("id"),
                "size": int(item["size"]) if item.get("size") else None,
                "mime_type": mime_type,
                "can_download": (item.get("capabilities") or {}).get("canDownload", True),
            })

    return {"entries": entries, "next_page_token": payload.get("nextPageToken")}


async def _run_analyze_google_drive(
    video_id: uuid.UUID,
    file_id: str,
    refresh_token: str,
    transcribe: bool,
    language: str,
    analysis_language: str,
    prompt: str,
    note: str,
    audio_format: str,
):
    video_path: Path | None = None
    async with AsyncSessionLocal() as db:
        try:
            _ensure_google_drive_configured()
            video = await db.get(Video, video_id)
            video.status = "extracting"
            await db.commit()

            async def set_stage(stage: str) -> None:
                video.status = stage
                await db.commit()

            access_token = await _request_refreshed_access_token(refresh_token)
            details = await _fetch_drive_json(
                access_token,
                f"/files/{file_id}",
                params={
                    "fields": "id,name,mimeType,size,capabilities/canDownload",
                    "supportsAllDrives": "true",
                },
            )

            if not (details.get("mimeType") or "").startswith("video/"):
                raise ValueError("Google Drive에서 선택한 파일이 영상 파일이 아닙니다.")
            if (details.get("capabilities") or {}).get("canDownload") is False:
                raise ValueError("Google Drive 파일의 다운로드 권한이 없습니다.")

            filename = _safe_drive_filename(details.get("name") or "", f"{file_id}.mp4")
            ext = Path(filename).suffix.lower() or ".mp4"
            video_path = UPLOAD_DIR / f"{video_id}{ext}"
            video.filename = filename
            video.filesize = int(details["size"]) if details.get("size") else 0
            await db.commit()

            async with httpx.AsyncClient(timeout=600.0, follow_redirects=True) as client:
                async with client.stream(
                    "GET",
                    f"{DRIVE_BASE}/files/{file_id}",
                    headers=_auth_headers(access_token),
                    params={"alt": "media", "supportsAllDrives": "true", "acknowledgeAbuse": "true"},
                ) as response:
                    response.raise_for_status()
                    with video_path.open("wb") as output:
                        async for chunk in response.aiter_bytes(chunk_size=1024 * 1024):
                            output.write(chunk)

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
            video.source_path = file_id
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

        except httpx.HTTPStatusError as exc:
            await db.rollback()
            error_message = "Google Drive 요청에 실패했습니다."
            if exc.response.status_code == 401:
                error_message = "Google Drive 인증이 만료되었습니다. 다시 연결하세요."
            elif exc.response.status_code == 403:
                error_message = "Google Drive 파일 다운로드 권한이 없습니다."
            async with AsyncSessionLocal() as err_db:
                video = await err_db.get(Video, video_id)
                if video:
                    video.status = "error"
                    video.error = error_message
                    await err_db.commit()
        except httpx.HTTPError as exc:
            await db.rollback()
            async with AsyncSessionLocal() as err_db:
                video = await err_db.get(Video, video_id)
                if video:
                    video.status = "error"
                    video.error = f"Google Drive 파일 다운로드에 실패했습니다: {exc}"
                    await err_db.commit()
        except Exception as exc:
            await db.rollback()
            async with AsyncSessionLocal() as err_db:
                video = await err_db.get(Video, video_id)
                if video:
                    video.status = "error"
                    video.error = str(exc)
                    await err_db.commit()
        finally:
            _cleanup_analysis_artifacts(str(video_id))
            if video_path:
                video_path.unlink(missing_ok=True)


@router.post("/google-drive/analyze")
async def post_analyze_google_drive(
    background_tasks: BackgroundTasks,
    file_id: str = Form(...),
    filename: str = Form(""),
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
    _ensure_google_drive_configured()
    token, _ = await _get_access_token_or_401(db, user)
    folder = await _get_folder_or_400(db, folder_id, user)

    video = Video(
        user_id=user.id,
        filename=_safe_drive_filename(filename, f"google-drive-{file_id}.mp4"),
        folder_id=folder.id if folder else None,
        filesize=0,
        status="uploading",
        language=language if transcribe else None,
        prompt=prompt if transcribe else None,
        source_url=file_id,
        source_cloud="google_drive",
    )
    db.add(video)
    if queued:
        job = await create_job(db, video, "google_drive", file_id, transcribe=transcribe, language=language, analysis_language=analysis_language, prompt=prompt, note=note, audio_format=audio_format)
    await db.commit()
    await db.refresh(video)

    if queued:
        await dispatch(db, job.id)
    else:
        background_tasks.add_task(
            _run_analyze_google_drive,
            video.id,
            file_id,
            token.refresh_token,
            transcribe,
            language,
            analysis_language,
            prompt,
            note,
            audio_format,
        )

    return {"video_id": str(video.id)}
