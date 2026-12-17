from __future__ import annotations

import tempfile
import os
import unittest
import uuid
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs, urlparse
from unittest.mock import AsyncMock, Mock, patch

import httpx
from botocore.exceptions import NoCredentialsError
from fastapi.routing import APIRoute
from sqlalchemy import ARRAY, JSON, create_engine, event, select
from sqlalchemy.orm import Session
from backend.storage.media import MediaStorageError
from backend.storage import media as storage
from backend.storage import s3 as s3_backend

from backend.api import auth, dropbox, google_drive, main
from backend.db.database import Base, get_db
from backend.db.models import AuthSession, Clip, ClipLibrary, ClipLibraryItem, CloudToken, Folder, Segment, Summary, User, Video


class DatabaseSession:
    def __init__(self, session: Session) -> None:
        self.session = session

    async def __aenter__(self):
        return self

    async def __aexit__(self, *args):
        return None

    async def execute(self, statement):
        return self.session.execute(statement)

    async def get(self, model, identity):
        return self.session.get(model, identity)

    def add(self, instance):
        self.session.add(instance)

    async def delete(self, instance):
        self.session.delete(instance)

    async def commit(self):
        self.session.commit()

    async def rollback(self):
        self.session.rollback()

    async def flush(self):
        self.session.flush()

    async def refresh(self, instance):
        self.session.refresh(instance)


class OwnershipTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self) -> None:
        self.enterContext(patch.dict(os.environ, {"MEDIA_STORAGE": "local", "TASK_QUEUE": "background"}))
        for table in Base.metadata.tables.values():
            for column in table.columns:
                if isinstance(column.type, ARRAY):
                    self.enterContext(patch.object(column, "type", column.type.with_variant(JSON(), "sqlite")))

        self.engine = create_engine("sqlite://")
        event.listen(self.engine, "connect", lambda connection, record: connection.execute("PRAGMA foreign_keys=ON"))
        self.addCleanup(self.engine.dispose)
        Base.metadata.create_all(self.engine)
        self.session = Session(self.engine, expire_on_commit=False)
        self.addCleanup(self.session.close)
        self.db = DatabaseSession(self.session)
        self.users = []
        self.tokens = ["session-a", "session-b"]
        self.folders = []
        self.videos = []
        self.clips = []
        self.libraries = []
        for index in range(2):
            user = User(id=uuid.uuid4(), google_sub=f"google-{index}", email=f"user{index}@example.com")
            folder = Folder(id=uuid.uuid4(), user=user, name=f"folder-{index}")
            video = Video(
                id=uuid.uuid4(), user=user, folder=folder, filename=f"shared-{index}.mp4",
                filesize=10, status="completed", duration=30, full_text="shared transcript",
                thumbnail_url=f"/images/{index}.jpg",
            )
            video.segments = [Segment(index=0, start_time=0, end_time=10, text="shared segment")]
            video.summary = Summary(summary="summary", keywords=["shared-keyword"], mvk=["shared-mvk"])
            clip = Clip(id=uuid.uuid4(), user=user, video=video, folder=folder, start_time=0, end_time=10, transcript_text="shared segment")
            library = ClipLibrary(id=uuid.uuid4(), user=user, folder=folder, title=f"library-{index}")
            library.items = [ClipLibraryItem(id=uuid.uuid4(), video=video, position=0, start_time=0, end_time=10, transcript_text="shared segment")]
            self.session.add_all([user, folder, video, clip, library, AuthSession(
                user=user, token_hash=auth._token_hash(self.tokens[index]),
                expires_at=datetime.now(UTC).replace(tzinfo=None) + timedelta(days=1),
            )])
            for provider in ("dropbox", "google_drive"):
                self.session.add(CloudToken(
                    user=user, provider=provider, access_token=f"{provider}-access-{index}",
                    refresh_token=f"{provider}-refresh-{index}", account_name=f"{provider}-user-{index}",
                ))
            self.users.append(user)
            self.folders.append(folder)
            self.videos.append(video)
            self.clips.append(clip)
            self.libraries.append(library)
        self.session.add(Video(filename="shared-legacy.mp4", filesize=1, status="completed"))
        self.session.commit()

        async def database_override():
            yield self.db

        self.previous_overrides = main.app.dependency_overrides.copy()
        main.app.dependency_overrides[get_db] = database_override
        self.addCleanup(self.restore_overrides)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=main.app), base_url="http://test")
        self.addAsyncCleanup(self.client.aclose)
        self.login(0)
        self.tempdir = self.enterContext(tempfile.TemporaryDirectory())
        self.enterContext(patch.dict(os.environ, {"LOCAL_STORAGE_ROOT": self.tempdir, "WORK_DIR": str(Path(self.tempdir) / "work")}))
        (Path(self.tempdir) / "images").mkdir()
        for index in range(2):
            (Path(self.tempdir) / "images" / f"{index}.jpg").write_bytes(f"image-{index}".encode())
        self.enterContext(patch.object(dropbox, "_dropbox_settings", return_value=("key", "secret", "http://test/auth/dropbox/callback", "http://test")))
        self.enterContext(patch.object(google_drive, "_google_drive_settings", return_value=("key", "secret", "http://test/auth/google-drive/callback", "http://test")))

    def restore_overrides(self):
        main.app.dependency_overrides.clear()
        main.app.dependency_overrides.update(self.previous_overrides)

    def login(self, index):
        self.client.cookies.set(auth.SESSION_COOKIE, self.tokens[index])

    async def test_all_data_routes_require_login(self):
        """로그인하지 않은 사용자의 모든 데이터 API 접근이 401로 차단되는지 확인합니다."""
        self.client.cookies.clear()
        public = {"/health", "/auth/google/login", "/auth/google/callback", "/auth/me", "/auth/logout"}
        for route in main.app.routes:
            if not isinstance(route, APIRoute) or route.path in public:
                continue
            path = route.path
            for parameter in route.param_convertors:
                path = path.replace("{" + parameter + "}", str(uuid.uuid4()))
            for method in route.methods:
                with self.subTest(method=method, path=route.path):
                    response = await self.client.request(method, path, json={}, params={"q": "shared"})
                    self.assertEqual(response.status_code, 401, response.text)

    async def test_health_is_public_and_does_not_query_database(self):
        """컨테이너 생존 확인은 로그인과 DB 조회 없이 상태만 반환하는지 확인합니다."""
        self.client.cookies.clear()
        with patch.object(self.db, "execute", side_effect=AssertionError("health must not query the database")):
            response = await self.client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {"status": "ok"})

    async def test_invalid_and_expired_sessions_are_rejected(self):
        """존재하지 않거나 만료된 로그인 세션의 데이터 접근을 차단하는지 확인합니다."""
        for token in ("unknown", "expired"):
            if token == "expired":
                self.session.add(AuthSession(user=self.users[0], token_hash=auth._token_hash(token), expires_at=datetime.now(UTC).replace(tzinfo=None) - timedelta(seconds=1)))
                self.session.commit()
            self.client.cookies.set(auth.SESSION_COOKIE, token)
            response = await self.client.get("/videos")
            self.assertEqual(response.status_code, 401)

    async def test_lists_and_search_only_return_current_users_data(self):
        """두 사용자의 목록과 파일명·전사·키워드·MVK 검색 결과가 본인 데이터로 제한되는지 확인합니다."""
        for index in range(2):
            self.login(index)
            for path, key, expected in (
                ("/videos", "video_id", self.videos[index].id),
                ("/folders", "id", self.folders[index].id),
                ("/clips", "id", self.clips[index].id),
                ("/clip-libraries", "id", self.libraries[index].id),
                (f"/videos/{self.videos[index].id}/clips", "id", self.clips[index].id),
                ("/search?q=shared", "video_id", self.videos[index].id),
                ("/search?q=shared-keyword", "video_id", self.videos[index].id),
                ("/search?q=shared-mvk", "video_id", self.videos[index].id),
            ):
                with self.subTest(user=index, path=path):
                    response = await self.client.get(path)
                    self.assertEqual(response.status_code, 200, response.text)
                    self.assertEqual([item[key] for item in response.json()], [str(expected)])

    async def test_foreign_ids_cannot_be_read_modified_or_deleted(self):
        """다른 사용자의 영상·폴더·클립·라이브러리 ID로 조회·수정·삭제할 수 없는지 양방향으로 확인합니다."""
        for index in range(2):
            self.login(index)
            foreign = 1 - index
            video_id = self.videos[foreign].id
            folder_id = self.folders[foreign].id
            clip_id = self.clips[foreign].id
            library_id = self.libraries[foreign].id
            item_id = self.libraries[foreign].items[0].id
            attempts = [
                ("GET", f"/videos/{video_id}", {}),
                ("GET", f"/videos/{video_id}/status", {}),
                ("GET", f"/videos/{video_id}/clips", {}),
                ("DELETE", f"/videos/{video_id}", {}),
                ("PATCH", f"/videos/{video_id}/folder", {"folder_id": None}),
                ("PATCH", f"/folders/{folder_id}", {"name": "changed"}),
                ("DELETE", f"/folders/{folder_id}", {}),
                ("GET", f"/clips/{clip_id}", {}),
                ("DELETE", f"/clips/{clip_id}", {}),
                ("PATCH", f"/clips/{clip_id}/folder", {"folder_id": None}),
                ("POST", f"/clips/{clip_id}/generate", {"description": "changed"}),
                ("DELETE", f"/clip-libraries/{library_id}", {}),
                ("PATCH", f"/clip-libraries/{library_id}", {"title": "changed"}),
                ("PATCH", f"/clip-libraries/{library_id}/folder", {"folder_id": None}),
                ("DELETE", f"/clip-libraries/{library_id}/items/{item_id}", {}),
                ("PATCH", f"/clip-libraries/{library_id}/items/order", {"item_ids": [str(item_id)]}),
            ]
            for method, path, payload in attempts:
                with self.subTest(user=index, method=method, path=path):
                    response = await self.client.request(method, path, json=payload)
                    self.assertEqual(response.status_code, 404, response.text)
            self.assertEqual(self.session.get(Folder, folder_id).name, f"folder-{foreign}")
            self.assertIsNotNone(self.session.get(Video, video_id))
            self.assertIsNotNone(self.session.get(Clip, clip_id))
            self.assertEqual(self.session.get(ClipLibrary, library_id).title, f"library-{foreign}")

    async def test_foreign_videos_cannot_be_used_to_create_clips(self):
        """다른 사용자의 영상을 참조하는 클립·클립 라이브러리 생성 요청을 차단하는지 확인합니다."""
        for index in range(2):
            self.login(index)
            video_id = str(self.videos[1 - index].id)
            for path, payload in (
                ("/clips", {"video_id": video_id, "start_time": 0, "end_time": 10}),
                ("/clips/generate", {"video_id": video_id, "description": "test"}),
                ("/clip-libraries", {"title": "test", "items": [{"video_id": video_id, "start_time": 0, "end_time": 10}]}),
            ):
                with self.subTest(user=index, path=path):
                    response = await self.client.post(path, json=payload)
                    self.assertEqual(response.status_code, 404, response.text)

    async def test_foreign_folders_cannot_be_assigned(self):
        """다른 사용자의 폴더를 부모·저장 위치로 지정할 수 없고 폴더 필터로도 데이터를 볼 수 없는지 확인합니다."""
        for index in range(2):
            self.login(index)
            folder_id = str(self.folders[1 - index].id)
            attempts = [
                ("POST", "/folders", {"name": "test", "parent_id": folder_id}),
                ("PATCH", f"/folders/{self.folders[index].id}", {"parent_id": folder_id}),
                ("PATCH", f"/videos/{self.videos[index].id}/folder", {"folder_id": folder_id}),
                ("PATCH", f"/clips/{self.clips[index].id}/folder", {"folder_id": folder_id}),
                ("PATCH", f"/clip-libraries/{self.libraries[index].id}/folder", {"folder_id": folder_id}),
                ("POST", "/clips", {"video_id": str(self.videos[index].id), "start_time": 0, "end_time": 10, "folder_id": folder_id}),
                ("POST", "/clip-libraries", {"title": "test", "folder_id": folder_id, "items": [{"video_id": str(self.videos[index].id), "start_time": 0, "end_time": 10}]}),
            ]
            for method, path, payload in attempts:
                with self.subTest(user=index, path=path):
                    response = await self.client.request(method, path, json=payload)
                    self.assertEqual(response.status_code, 400, response.text)
            for path in ("/videos", "/clips", "/clip-libraries", "/search?q=shared"):
                separator = "&" if "?" in path else "?"
                response = await self.client.get(f"{path}{separator}folder_id={folder_id}")
                self.assertEqual(response.json(), [])

    async def test_foreign_library_items_cannot_be_deleted_or_reordered(self):
        """다른 라이브러리의 내부 클립을 삭제하거나 순서 변경에 포함할 수 없는지 확인합니다."""
        library = self.libraries[0]
        foreign_item = str(self.libraries[1].items[0].id)
        response = await self.client.delete(f"/clip-libraries/{library.id}/items/{foreign_item}")
        self.assertEqual(response.status_code, 404)
        response = await self.client.patch(f"/clip-libraries/{library.id}/items/order", json={"item_ids": [foreign_item]})
        self.assertEqual(response.status_code, 400)

    async def test_owner_can_create_read_update_and_delete_data(self):
        """정상 소유자의 영상 조회와 폴더·클립·라이브러리 생성·수정·삭제가 계속 가능한지 확인합니다."""
        for index in range(2):
            self.login(index)
            response = await self.client.post("/folders", json={"name": "new"})
            self.assertEqual(response.status_code, 200, response.text)
            folder_id = response.json()["id"]
            self.assertEqual(self.session.get(Folder, uuid.UUID(folder_id)).user_id, self.users[index].id)
            response = await self.client.patch(f"/folders/{folder_id}", json={"name": "renamed"})
            self.assertEqual(response.json()["name"], "renamed")
            response = await self.client.get(f"/videos/{self.videos[index].id}")
            self.assertEqual(response.status_code, 200)
            response = await self.client.get(f"/videos/{self.videos[index].id}/status")
            self.assertEqual(response.json()["status"], "completed")
            response = await self.client.post("/clips", json={"video_id": str(self.videos[index].id), "start_time": 0, "end_time": 10})
            self.assertEqual(response.status_code, 200, response.text)
            clip_id = response.json()["id"]
            self.assertEqual(self.session.get(Clip, uuid.UUID(clip_id)).user_id, self.users[index].id)
            response = await self.client.get(f"/clips/{clip_id}")
            self.assertEqual(response.status_code, 200)
            response = await self.client.post("/clip-libraries", json={"title": "new", "items": [{"video_id": str(self.videos[index].id), "start_time": 0, "end_time": 10}]})
            self.assertEqual(response.status_code, 200, response.text)
            library_id = response.json()["id"]
            self.assertEqual(self.session.get(ClipLibrary, uuid.UUID(library_id)).user_id, self.users[index].id)
            response = await self.client.patch(f"/clip-libraries/{library_id}", json={"title": "renamed"})
            self.assertEqual(response.json()["title"], "renamed")
            for path in (f"/clips/{clip_id}", f"/clip-libraries/{library_id}", f"/folders/{folder_id}"):
                response = await self.client.delete(path)
                self.assertEqual(response.status_code, 200, response.text)
            with patch.object(main, "delete_local_thumbnail") as cleanup:
                response = await self.client.delete(f"/videos/{self.videos[index].id}")
                self.assertEqual(response.status_code, 200, response.text)
                cleanup.assert_called_once()
            self.assertIsNone(self.session.get(Video, self.videos[index].id))
            if index == 0:
                self.assertIsNotNone(self.session.get(Video, self.videos[1].id))

    async def test_images_require_ownership_for_get_and_head(self):
        """썸네일 GET·HEAD는 소유자에게만 허용하고 타 사용자와 비로그인 접근을 차단하는지 확인합니다."""
        for index in range(2):
            self.login(index)
            for method in ("GET", "HEAD"):
                response = await self.client.request(method, f"/images/{index}.jpg")
                self.assertEqual(response.status_code, 200)
                response = await self.client.request(method, f"/images/{1 - index}.jpg")
                self.assertEqual(response.status_code, 404)
        self.client.cookies.clear()
        response = await self.client.get("/images/0.jpg")
        self.assertEqual(response.status_code, 401)

    async def test_cloud_status_and_disconnect_are_user_scoped(self):
        """클라우드 연결 상태와 연결 해제가 본인 토큰에만 적용되고 다른 사용자 토큰은 유지되는지 확인합니다."""
        for provider, path in (("dropbox", "dropbox"), ("google_drive", "google-drive")):
            for index in range(2):
                self.login(index)
                response = await self.client.get(f"/auth/{path}/status")
                self.assertEqual(response.json()["account_name"], f"{provider}-user-{index}")
            self.login(0)
            response = await self.client.delete(f"/auth/{path}/disconnect")
            self.assertEqual(response.status_code, 200)
            self.login(1)
            response = await self.client.get(f"/auth/{path}/status")
            self.assertTrue(response.json()["connected"])
            self.assertEqual(response.json()["account_name"], f"{provider}-user-1")

    async def test_cloud_browsing_uses_current_users_refresh_token(self):
        """Dropbox·Google Drive 파일 탐색에 현재 사용자의 refresh token을 사용하는지 확인합니다."""
        for index in range(2):
            self.login(index)
            client = Mock()
            client.files_list_folder.return_value = SimpleNamespace(entries=[], has_more=False)
            with patch.object(dropbox, "_make_dbx", return_value=client) as factory:
                response = await self.client.get("/dropbox/files")
                self.assertEqual(response.status_code, 200, response.text)
                factory.assert_called_once_with(f"dropbox-refresh-{index}")
            with (
                patch.object(google_drive, "_request_refreshed_access_token", new_callable=AsyncMock, return_value="refreshed") as refresh,
                patch.object(google_drive, "_fetch_drive_json", new_callable=AsyncMock, return_value={"files": []}),
            ):
                response = await self.client.get("/google-drive/files")
                self.assertEqual(response.status_code, 200, response.text)
                refresh.assert_awaited_once_with(f"google_drive-refresh-{index}")

    async def oauth_start(self, path):
        response = await self.client.get(f"/auth/{path}/connect")
        self.assertEqual(response.status_code, 307, response.text)
        return parse_qs(urlparse(response.headers["location"]).query)["state"][0]

    async def test_cloud_callbacks_reject_missing_invalid_and_other_users_state(self):
        """OAuth state 누락·불일치·쿠키 없음·연결 도중 로그인 사용자 변경을 차단하는지 확인합니다."""
        for path in ("dropbox", "google-drive"):
            self.login(0)
            state = await self.oauth_start(path)
            for supplied in ("", "wrong", "잘못된-state"):
                response = await self.client.get(f"/auth/{path}/callback", params={"code": "code", "state": supplied})
                self.assertIn("=error", response.headers["location"])
            self.client.cookies.delete(f"vidsearch_{path.replace('-', '_')}_oauth_state")
            response = await self.client.get(f"/auth/{path}/callback", params={"code": "code", "state": state})
            self.assertIn("=error", response.headers["location"])
            state = await self.oauth_start(path)
            self.login(1)
            response = await self.client.get(f"/auth/{path}/callback", params={"code": "code", "state": state})
            self.assertIn("=error", response.headers["location"])
        self.assertEqual(len(self.session.scalars(select(CloudToken)).all()), 4)

    async def test_first_cloud_connection_keeps_login_user_and_other_users_token(self):
        """첫 클라우드 연결이 올바른 로그인 사용자에게 저장되고 다른 사용자의 토큰은 보존되는지 확인합니다."""
        original_client = httpx.AsyncClient

        def response_for(request):
            if request.url.path.endswith("/about"):
                return httpx.Response(200, json={"user": {"permissionId": "drive-account", "emailAddress": "cloud@example.com"}})
            return httpx.Response(200, json={"access_token": "new-access", "refresh_token": "new-refresh", "account_id": "dropbox-account"})

        for provider, path in (("dropbox", "dropbox"), ("google_drive", "google-drive")):
            own_token = self.session.scalar(select(CloudToken).where(CloudToken.provider == provider, CloudToken.user_id == self.users[0].id))
            self.session.delete(own_token)
            self.session.commit()
            state = await self.oauth_start(path)
            account_client = Mock()
            account_client.users_get_current_account.return_value = SimpleNamespace(name=SimpleNamespace(display_name="Cloud User"))
            with (
                patch("httpx.AsyncClient", side_effect=lambda **kwargs: original_client(transport=httpx.MockTransport(response_for), **kwargs)),
                patch.object(dropbox.dropbox, "Dropbox", return_value=account_client),
            ):
                response = await self.client.get(f"/auth/{path}/callback", params={"code": "code", "state": state})
            self.assertIn("=connected", response.headers["location"])
            own_token = self.session.scalar(select(CloudToken).where(CloudToken.provider == provider, CloudToken.user_id == self.users[0].id))
            other_token = self.session.scalar(select(CloudToken).where(CloudToken.provider == provider, CloudToken.user_id == self.users[1].id))
            self.assertEqual(own_token.refresh_token, "new-refresh")
            self.assertEqual(other_token.refresh_token, f"{provider}-refresh-1")
            self.assertNotIn(f"vidsearch_{provider}_oauth_state", self.client.cookies)

    async def test_uploads_and_cloud_jobs_are_created_for_current_user(self):
        """로컬·Dropbox·Drive 분석 작업에 현재 사용자의 소유권·폴더·토큰이 전달되는지 확인합니다."""
        for index in range(2):
            self.login(index)
            for path, module, worker, payload in (
                ("/videos/analyze", main, "run_analyze", {}),
                ("/dropbox/analyze", dropbox, "_run_analyze_dropbox", {"dropbox_path": "/sample.mp4"}),
                ("/google-drive/analyze", google_drive, "_run_analyze_google_drive", {"file_id": "drive-file", "filename": "sample.mp4"}),
            ):
                with (
                    self.subTest(user=index, path=path),
                    patch.object(module, worker, new_callable=AsyncMock) as job,
                    patch.object(google_drive, "_request_refreshed_access_token", new_callable=AsyncMock, return_value="access"),
                    patch.object(main, "UPLOAD_DIR", Path(self.tempdir)),
                ):
                    kwargs = {"files": {"file": ("sample.mp4", b"video", "video/mp4")}} if path == "/videos/analyze" else {}
                    response = await self.client.post(path, data={**payload, "folder_id": str(self.folders[index].id)}, **kwargs)
                    self.assertEqual(response.status_code, 200, response.text)
                    video_id = uuid.UUID(response.json()["video_id"])
                    video = self.session.get(Video, video_id)
                    self.assertEqual(video.user_id, self.users[index].id)
                    self.assertEqual(video.folder_id, self.folders[index].id)
                    job.assert_awaited_once()
                    self.assertEqual(job.call_args.args[0], video_id)
                    if path != "/videos/analyze":
                        provider = "dropbox" if path == "/dropbox/analyze" else "google_drive"
                        self.assertEqual(job.call_args.args[2], f"{provider}-refresh-{index}")

    async def test_upload_and_cloud_analysis_reject_foreign_folder(self):
        """로컬 업로드와 클라우드 분석에서 다른 사용자의 폴더를 저장 위치로 지정할 수 없는지 확인합니다."""
        for index in range(2):
            self.login(index)
            for path, payload in (
                ("/videos/analyze", {}),
                ("/dropbox/analyze", {"dropbox_path": "/sample.mp4"}),
                ("/google-drive/analyze", {"file_id": "drive-file"}),
            ):
                with self.subTest(user=index, path=path), patch.object(google_drive, "_request_refreshed_access_token", new_callable=AsyncMock, return_value="access"):
                    kwargs = {"files": {"file": ("sample.mp4", b"video", "video/mp4")}} if path == "/videos/analyze" else {}
                    response = await self.client.post(path, data={**payload, "folder_id": str(self.folders[1 - index].id)}, **kwargs)
                    self.assertEqual(response.status_code, 400, response.text)

    async def test_s3_images_are_signed_only_after_ownership_validation(self):
        """S3 썸네일도 소유권 확인 후에만 GET·HEAD 서명 URL을 발급하는지 확인합니다."""
        for video in self.videos:
            video.storage_bucket = "bucket"
            video.thumbnail_object_key = f"users/{video.user_id}/videos/{video.id}/thumbnail.jpg"
        self.session.commit()
        for index in range(2):
            self.login(index)
            with patch.object(main, "thumbnail_url", new_callable=AsyncMock, return_value="https://example.test/private-image") as sign:
                for method in ("GET", "HEAD"):
                    response = await self.client.request(method, f"/images/{index}.jpg")
                    self.assertEqual(response.status_code, 307)
                    self.assertEqual(response.headers["location"], "https://example.test/private-image")
                    self.assertEqual(response.headers["cache-control"], "private, no-store")
                    sign.assert_awaited_with(self.videos[index], method)
                sign.reset_mock()
                response = await self.client.get(f"/images/{1-index}.jpg")
                self.assertEqual(response.status_code, 404)
                sign.assert_not_awaited()

    async def test_s3_upload_records_source_and_removes_local_copy_before_job(self):
        """S3 업로드 후 객체 정보를 저장하고 분석 작업 전에 로컬 원본을 정리하는지 확인합니다."""
        async def upload(video, path):
            self.assertEqual(path.read_bytes(), b"video-data")
            self.assertEqual(video.user_id, self.users[0].id)
            video.storage_bucket = "bucket"
            video.source_object_key = f"users/{video.user_id}/videos/{video.id}/source.mp4"

        with (
            patch.object(main, "store_source", side_effect=upload),
            patch.object(main, "run_analyze", new_callable=AsyncMock) as job,
            patch.object(main, "UPLOAD_DIR", Path(self.tempdir)),
        ):
            response = await self.client.post("/videos/analyze", files={"file": ("s3-test.mp4", b"video-data", "video/mp4")})
        self.assertEqual(response.status_code, 200)
        video = self.session.get(Video, uuid.UUID(response.json()["video_id"]))
        self.assertEqual(video.filesize, 10)
        self.assertIsNotNone(video.source_object_key)
        self.assertFalse(job.call_args.args[1].exists())

    async def test_failed_s3_upload_does_not_schedule_analysis(self):
        """S3 저장 실패 시 분석을 예약하지 않고 오류 상태를 저장하며 로컬 파일을 정리하는지 확인합니다."""
        with (
            patch.object(main, "store_source", new_callable=AsyncMock, side_effect=MediaStorageError("upload failed")),
            patch.object(main, "run_analyze", new_callable=AsyncMock) as job,
            patch.object(main, "UPLOAD_DIR", Path(self.tempdir)),
        ):
            response = await self.client.post("/videos/analyze", files={"file": ("s3-failure.mp4", b"data", "video/mp4")})
        self.assertEqual(response.status_code, 503)
        job.assert_not_awaited()
        video = self.session.scalar(select(Video).where(Video.filename == "s3-failure.mp4"))
        self.assertEqual(video.status, "error")
        self.assertFalse((Path(self.tempdir) / f"{video.id}.mp4").exists())

    async def test_failed_s3_deletion_preserves_database_record_for_retry(self):
        """S3 삭제가 실패하면 영상 DB 레코드를 유지하고 타 사용자 삭제는 S3 호출 전에 차단하는지 확인합니다."""
        with patch.object(main, "delete_media", new_callable=AsyncMock, side_effect=MediaStorageError("delete failed")) as delete:
            response = await self.client.delete(f"/videos/{self.videos[0].id}")
            self.assertEqual(response.status_code, 503)
            self.assertIsNotNone(self.session.get(Video, self.videos[0].id))
            delete.reset_mock()
            response = await self.client.delete(f"/videos/{self.videos[1].id}")
            self.assertEqual(response.status_code, 404)
            delete.assert_not_awaited()

    async def test_s3_worker_downloads_source_and_saves_thumbnail(self):
        """S3 원본을 다시 다운로드해 분석하고 썸네일 경로를 저장한 뒤 로컬 파일을 정리하는지 확인합니다."""
        video = self.videos[0]
        video.status = "uploading"
        video.storage_bucket = "bucket"
        video.source_object_key = f"users/{video.user_id}/videos/{video.id}/source.mp4"
        self.session.commit()
        path = Path(self.tempdir) / f"{video.id}.mp4"
        image = Path(self.tempdir) / "work" / str(video.id) / "images" / f"{video.id}.jpg"

        async def download(record, destination):
            self.assertEqual(record.id, video.id)
            destination.write_bytes(b"downloaded-video")

        async def analyze(source, **kwargs):
            self.assertEqual(source.read_bytes(), b"downloaded-video")
            self.assertEqual(Path(kwargs["work_dir"]), image.parent.parent)
            image.parent.mkdir(parents=True)
            image.write_bytes(b"image")
            return {"metadata": {"has_audio": True, "source_path": str(source), "duration_seconds": 30, "video_codec": "h264", "width": 100, "height": 100}, "thumbnail_path": str(image), "transcription": None, "analysis": None}

        async def upload_thumbnail(record, source):
            self.assertEqual(source.read_bytes(), b"image")
            record.thumbnail_object_key = f"users/{record.user_id}/videos/{record.id}/thumbnail.jpg"

        with (
            patch.object(main, "AsyncSessionLocal", return_value=self.db),
            patch.object(main, "download_source", side_effect=download),
            patch.object(main, "analyze_video", side_effect=analyze),
            patch.object(main, "store_thumbnail", side_effect=upload_thumbnail),
        ):
            await main.run_analyze(video.id, path, transcribe=False)
        self.session.refresh(video)
        self.assertEqual(video.status, "completed")
        self.assertEqual(video.source_path, f"s3://bucket/{video.source_object_key}")
        self.assertIsNotNone(video.thumbnail_object_key)
        self.assertFalse(path.exists())
        self.assertFalse(image.parent.parent.exists())

    async def test_cloud_workers_store_owned_s3_files_and_handle_storage_failures(self):
        """Dropbox·Drive Worker가 본인 S3 경로에 저장하고 저장 실패 시 오류 상태와 원본 보존을 처리하는지 확인합니다."""
        original_client = httpx.AsyncClient

        def response_for(request):
            if request.url.params.get("alt") == "media" or request.url.host == "download.test":
                return httpx.Response(200, content=b"video")
            return httpx.Response(200, json={"name": "sample.mp4", "mimeType": "video/mp4", "size": "5"})

        for index, module in enumerate((dropbox, google_drive)):
            for failure in (None, "source", "thumbnail"):
                with self.subTest(worker=module.__name__, failure=failure):
                    owner_id = self.users[index].id
                    video = Video(id=uuid.uuid4(), user_id=owner_id, filename="sample.mp4", filesize=5, status="uploading")
                    self.session.add(video)
                    self.session.commit()
                    video_id = video.id
                    image = Path(self.tempdir) / "work" / str(video_id) / "images" / f"{video_id}.jpg"
                    uploaded_keys = []

                    def upload(source, bucket, key, **kwargs):
                        self.assertEqual(bucket, "test-bucket")
                        self.assertTrue(key.startswith(f"users/{owner_id}/videos/{video_id}/"))
                        self.assertTrue(Path(source).is_file())
                        if failure and Path(key).stem == failure:
                            raise NoCredentialsError()
                        uploaded_keys.append(key)

                    async def analyze(source, **kwargs):
                        self.assertEqual(source.read_bytes(), b"video")
                        image.parent.mkdir(parents=True)
                        image.write_bytes(b"image")
                        return {"metadata": {"has_audio": True, "source_path": str(source), "duration_seconds": 30, "video_codec": "h264", "width": 100, "height": 100}, "thumbnail_path": str(image), "transcription": None, "analysis": None}

                    cloud_client = Mock()
                    cloud_client.files_get_temporary_link.return_value = SimpleNamespace(link="https://download.test/video", metadata=SimpleNamespace(size=5))
                    s3 = Mock()
                    s3.upload_file.side_effect = upload
                    with (
                        patch.dict(os.environ, {"MEDIA_STORAGE": "s3", "S3_BUCKET": "test-bucket"}),
                        patch.object(s3_backend, "s3_client", return_value=s3),
                        patch.object(module, "AsyncSessionLocal", return_value=self.db),
                        patch.object(module, "analyze_video", side_effect=analyze),
                        patch.object(module, "UPLOAD_DIR", Path(self.tempdir)),
                        patch.object(dropbox, "_make_dbx", return_value=cloud_client),
                        patch.object(google_drive, "_request_refreshed_access_token", new_callable=AsyncMock, return_value="access"),
                        patch("httpx.AsyncClient", side_effect=lambda **kwargs: original_client(transport=httpx.MockTransport(response_for), **kwargs)),
                    ):
                        worker = dropbox._run_analyze_dropbox if module is dropbox else google_drive._run_analyze_google_drive
                        await worker(video_id, "/sample.mp4" if module is dropbox else "drive-file", "refresh", False, "en", "en", "", "", "mp3")
                    self.session.refresh(video)
                    self.assertEqual(video.user_id, owner_id)
                    self.assertEqual(video.status, "error" if failure else "completed")
                    self.assertEqual(len(uploaded_keys), 0 if failure == "source" else 1 if failure == "thumbnail" else 2)
                    self.assertEqual(bool(video.source_object_key), failure != "source")
                    self.assertEqual(bool(video.thumbnail_object_key), failure is None)
                    self.assertFalse((Path(self.tempdir) / f"{video_id}.mp4").exists())
                    self.assertFalse(image.parent.parent.exists())

    async def test_workers_preserve_ownership_on_success_and_failure(self):
        """세 Worker가 성공·실패해도 영상 소유권을 유지하고 성공 결과 저장과 임시 파일 정리를 수행하는지 확인합니다."""
        original_client = httpx.AsyncClient

        def response_for(request):
            if request.url.params.get("alt") == "media" or request.url.host == "download.test":
                return httpx.Response(200, content=b"video")
            return httpx.Response(200, json={"name": "sample.mp4", "mimeType": "video/mp4", "size": "5"})

        for index in range(2):
            for module in (main, dropbox, google_drive):
                for fail in (False, True):
                    with self.subTest(user=index, worker=module.__name__, fail=fail):
                        video = Video(id=uuid.uuid4(), user_id=self.users[index].id, filename="sample.mp4", filesize=5, status="uploading")
                        self.session.add(video)
                        self.session.commit()
                        thumbnail = Path(self.tempdir) / "thumbnail.jpg"
                        thumbnail.write_bytes(b"image")
                        result = {
                            "metadata": {"has_audio": True, "source_path": "local", "duration_seconds": 30, "video_codec": "h264", "width": 100, "height": 100},
                            "thumbnail_path": str(thumbnail), "transcription": {"text": "text", "segments": [{"start": 0, "end": 10, "text": "text"}]},
                            "analysis": {"summary": "summary", "keywords": [], "mvk": []},
                        }

                        async def analyze(*args, **kwargs):
                            await kwargs["stage_callback"]("transcribing")
                            self.assertEqual(video.user_id, self.users[index].id)
                            if fail:
                                raise ValueError("analysis failed")
                            return result

                        cloud_client = Mock()
                        cloud_client.files_get_temporary_link.return_value = SimpleNamespace(link="https://download.test/video", metadata=SimpleNamespace(size=5))
                        local_path = Path(self.tempdir) / f"{video.id}.mp4"
                        local_path.write_bytes(b"video")
                        with (
                            patch.object(module, "AsyncSessionLocal", return_value=self.db),
                            patch.object(module, "analyze_video", side_effect=analyze),
                            patch.object(module, "UPLOAD_DIR", Path(self.tempdir)),
                            patch.object(dropbox, "_make_dbx", return_value=cloud_client),
                            patch.object(google_drive, "_request_refreshed_access_token", new_callable=AsyncMock, return_value="access"),
                            patch("httpx.AsyncClient", side_effect=lambda **kwargs: original_client(transport=httpx.MockTransport(response_for), **kwargs)),
                        ):
                            if module is main:
                                await main.run_analyze(video.id, local_path)
                            else:
                                worker = dropbox._run_analyze_dropbox if module is dropbox else google_drive._run_analyze_google_drive
                                await worker(video.id, "/sample.mp4" if module is dropbox else "drive-file", "refresh", True, "en", "en", "", "", "mp3")
                        self.session.refresh(video)
                        self.assertEqual(video.user_id, self.users[index].id)
                        self.assertEqual(video.status, "error" if fail else "completed")
                        if not fail:
                            self.assertEqual(len(self.session.scalars(select(Segment).where(Segment.video_id == video.id)).all()), 1)
                            self.assertIsNotNone(self.session.scalar(select(Summary).where(Summary.video_id == video.id)))
                        self.assertFalse(local_path.exists())


if __name__ == "__main__":
    unittest.main()
