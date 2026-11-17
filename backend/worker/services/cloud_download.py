"""큐에는 토큰을 싣지 않고 작업 소유자의 현재 연결로 원본을 내려받는다."""

import asyncio

import httpx
from sqlalchemy import select

from backend.db.database import AsyncSessionLocal
from backend.db.models import CloudToken


async def download(claim, destination):
    async with AsyncSessionLocal() as db:
        token = (await db.execute(select(CloudToken).where(CloudToken.user_id == claim.user_id, CloudToken.provider == claim.provider))).scalar_one_or_none()
        if not token or not token.refresh_token:
            raise ValueError("영상 소유자의 클라우드 연결이 없습니다. 다시 연결하세요.")
        refresh_token = token.refresh_token

    if claim.provider == "dropbox":
        from backend.api.dropbox import _make_dbx

        def temporary_link():
            return _make_dbx(refresh_token).files_get_temporary_link(claim.source_ref)
        result = await asyncio.to_thread(temporary_link)
        url, headers, params, filename = result.link, {}, {}, None
    elif claim.provider == "google_drive":
        from backend.api.google_drive import DRIVE_BASE, _auth_headers, _fetch_drive_json, _request_refreshed_access_token, _safe_drive_filename

        access_token = await _request_refreshed_access_token(refresh_token)
        details = await _fetch_drive_json(access_token, f"/files/{claim.source_ref}", params={"fields": "id,name,mimeType,size,capabilities/canDownload", "supportsAllDrives": "true"})
        if not (details.get("mimeType") or "").startswith("video/") or (details.get("capabilities") or {}).get("canDownload") is False:
            raise ValueError("Google Drive 영상의 다운로드 권한을 확인하세요.")
        filename = _safe_drive_filename(details.get("name") or "", f"{claim.source_ref}.mp4")
        url = f"{DRIVE_BASE}/files/{claim.source_ref}"
        headers = _auth_headers(access_token)
        params = {"alt": "media", "supportsAllDrives": "true", "acknowledgeAbuse": "true"}
    else:
        raise ValueError("지원하지 않는 클라우드 공급자입니다.")
    async with httpx.AsyncClient(timeout=600, follow_redirects=True) as client:
        async with client.stream("GET", url, headers=headers, params=params) as response:
            response.raise_for_status()
            with destination.open("wb") as output:
                async for chunk in response.aiter_bytes(chunk_size=1024 * 1024):
                    output.write(chunk)
    return filename
