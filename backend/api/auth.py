import hashlib
import os
import secrets
from datetime import datetime, timedelta
from urllib.parse import urlencode

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from backend.db.database import get_db
from backend.db.models import AuthSession, User

router = APIRouter()

SESSION_COOKIE = "vidsearch_session"
OAUTH_STATE_COOKIE = "vidsearch_oauth_state"
SESSION_DAYS = 14
GOOGLE_AUTH_BASE = "https://accounts.google.com/o/oauth2/v2/auth"
GOOGLE_TOKEN_URL = "https://oauth2.googleapis.com/token"
GOOGLE_USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"


def _settings() -> tuple[str, str, str, str]:
    return (
        os.getenv("GOOGLE_AUTH_CLIENT_ID", ""),
        os.getenv("GOOGLE_AUTH_CLIENT_SECRET", ""),
        os.getenv("GOOGLE_AUTH_REDIRECT_URI", "http://localhost:5173/api/auth/google/callback"),
        os.getenv("FRONTEND_URL", "http://localhost:5173"),
    )


def _ensure_configured() -> None:
    client_id, client_secret, _, _ = _settings()
    if not client_id or not client_secret:
        raise HTTPException(
            status_code=503,
            detail="Google 로그인 설정이 비어 있습니다. GOOGLE_AUTH_CLIENT_ID와 GOOGLE_AUTH_CLIENT_SECRET을 확인하세요.",
        )


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _serialize_user(user: User) -> dict:
    return {
        "id": str(user.id),
        "email": user.email,
        "name": user.name,
        "picture_url": user.picture_url,
    }


def _set_session_cookie(response: Response, token: str, expires_at: datetime) -> None:
    max_age = int((expires_at - datetime.utcnow()).total_seconds())
    response.set_cookie(
        SESSION_COOKIE,
        token,
        max_age=max_age,
        httponly=True,
        secure=False,
        samesite="lax",
        path="/",
    )


def _clear_session_cookie(response: Response) -> None:
    response.delete_cookie(SESSION_COOKIE, path="/")


def cloud_oauth_redirect(url: str, params: dict, provider: str, user: User) -> RedirectResponse:
    state = secrets.token_urlsafe(32)
    response = RedirectResponse(f"{url}?{urlencode({**params, 'state': state})}")
    response.set_cookie(
        f"vidsearch_{provider}_oauth_state",
        f"{user.id}:{state}",
        max_age=600,
        httponly=True,
        secure=False,
        samesite="lax",
        path="/",
    )
    return response


def valid_cloud_oauth_state(request: Request, provider: str, user: User, state: str) -> bool:
    expected = request.cookies.get(f"vidsearch_{provider}_oauth_state")
    return bool(state and expected and secrets.compare_digest(expected.encode("utf-8"), f"{user.id}:{state}".encode("utf-8")))


async def get_current_user(request: Request, db: AsyncSession = Depends(get_db)) -> User | None:
    token = request.cookies.get(SESSION_COOKIE)
    if not token:
        return None

    session = (await db.execute(
        select(AuthSession)
        .where(AuthSession.token_hash == _token_hash(token))
        .options(selectinload(AuthSession.user))
    )).scalar_one_or_none()
    if not session:
        return None
    if session.expires_at <= datetime.utcnow():
        await db.delete(session)
        await db.commit()
        return None
    return session.user


async def require_user(user: User | None = Depends(get_current_user)) -> User:
    if user is None:
        raise HTTPException(status_code=401, detail="로그인이 필요합니다.")
    return user


@router.get("/auth/google/login")
async def google_login():
    _ensure_configured()
    client_id, _, redirect_uri, _ = _settings()
    state = secrets.token_urlsafe(32)
    params = {
        "client_id": client_id,
        "redirect_uri": redirect_uri,
        "response_type": "code",
        "scope": "openid email profile",
        "access_type": "offline",
        "prompt": "select_account",
        "state": state,
    }
    response = RedirectResponse(f"{GOOGLE_AUTH_BASE}?{urlencode(params)}")
    response.set_cookie(
        OAUTH_STATE_COOKIE,
        state,
        max_age=600,
        httponly=True,
        secure=False,
        samesite="lax",
        path="/",
    )
    return response


@router.get("/auth/google/callback")
async def google_callback(
    request: Request,
    code: str = "",
    state: str = "",
    error: str = "",
    db: AsyncSession = Depends(get_db),
):
    _ensure_configured()
    client_id, client_secret, redirect_uri, frontend_url = _settings()
    expected_state = request.cookies.get(OAUTH_STATE_COOKIE)
    if error or not code or not state or not expected_state or not secrets.compare_digest(state, expected_state):
        return RedirectResponse(f"{frontend_url}?auth=error")

    async with httpx.AsyncClient(timeout=60.0) as client:
        try:
            token_response = await client.post(
                GOOGLE_TOKEN_URL,
                data={
                    "code": code,
                    "client_id": client_id,
                    "client_secret": client_secret,
                    "redirect_uri": redirect_uri,
                    "grant_type": "authorization_code",
                },
            )
            token_response.raise_for_status()
            access_token = token_response.json().get("access_token")
            if not access_token:
                return RedirectResponse(f"{frontend_url}?auth=error")

            user_response = await client.get(
                GOOGLE_USERINFO_URL,
                headers={"Authorization": f"Bearer {access_token}"},
            )
            user_response.raise_for_status()
        except httpx.HTTPError:
            return RedirectResponse(f"{frontend_url}?auth=error")

    profile = user_response.json()
    google_sub = profile.get("sub")
    email = profile.get("email")
    if not google_sub or not email:
        return RedirectResponse(f"{frontend_url}?auth=error")

    user = (await db.execute(
        select(User).where(User.google_sub == google_sub)
    )).scalar_one_or_none()
    if user:
        user.email = email
        user.name = profile.get("name")
        user.picture_url = profile.get("picture")
        user.updated_at = datetime.utcnow()
    else:
        user = User(
            google_sub=google_sub,
            email=email,
            name=profile.get("name"),
            picture_url=profile.get("picture"),
        )
        db.add(user)
        await db.flush()

    raw_session_token = secrets.token_urlsafe(48)
    expires_at = datetime.utcnow() + timedelta(days=SESSION_DAYS)
    db.add(AuthSession(
        user_id=user.id,
        token_hash=_token_hash(raw_session_token),
        expires_at=expires_at,
    ))
    await db.commit()

    response = RedirectResponse(f"{frontend_url}?auth=connected")
    _set_session_cookie(response, raw_session_token, expires_at)
    response.delete_cookie(OAUTH_STATE_COOKIE, path="/")
    return response


@router.get("/auth/me")
async def auth_me(user: User | None = Depends(get_current_user)):
    return {"user": _serialize_user(user) if user else None}


@router.post("/auth/logout")
async def logout(
    request: Request,
    response: Response,
    db: AsyncSession = Depends(get_db),
):
    token = request.cookies.get(SESSION_COOKIE)
    if token:
        session = (await db.execute(
            select(AuthSession).where(AuthSession.token_hash == _token_hash(token))
        )).scalar_one_or_none()
        if session:
            await db.delete(session)
            await db.commit()
    _clear_session_cookie(response)
    return {"detail": "로그아웃되었습니다."}
