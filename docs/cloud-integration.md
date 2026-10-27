# 클라우드 연동 설계 및 현황

## 개요

VidSearch는 영상 파일을 직접 서버에 저장하지 않고, 사용자의 기존 클라우드 저장소에 있는 영상을 참조하는 방식을 사용한다.
이를 통해 서버 저장 비용 없이 여러 클라우드 저장소를 하나의 라이브러리로 관리할 수 있다.

분석 결과(메타데이터, 전사, 요약, 세그먼트, 클립)는 VidSearch의 PostgreSQL에 저장된다. 클라우드 원본 위치는 DB에 `source_cloud`와 `source_url`로 등록하고, API 응답에서는 현재 UI가 사용하는 `source_path`에 Dropbox 경로 또는 Google Drive 파일 ID를 함께 노출한다.

---

## 지원 서비스

| 순서 | 플랫폼 | 특징 | 상태 |
|------|--------|------|------|
| 1차 | **Dropbox** | 범용 파일 저장소, 비공개 파일 임시 링크 발급 가능 | MVP 구현 완료 |
| 2차 | **Google Drive** | 사용자 기반 최대, OAuth 기반 원본 파일 다운로드 가능 | MVP 구현 완료 |
| 보류 | **Vimeo** | 영상 특화 플랫폼, Video File Access 권한 필요 | 보류 |

### Vimeo를 보류한 이유

Vimeo API로 원본/다운로드 가능한 영상 파일 링크를 받으려면 `video_files` scope 외에도 계정의 Video File Access 권한이 필요하다.
이 권한은 일반 무료 계정에서는 사용할 수 없어, 현재는 Google Drive를 우선 지원한다.

---

## 연동 방식

클라우드 연결은 VidSearch Google 로그인 후 시작한다. Dropbox와 Google Drive는 제공자별 state 쿠키와 현재 사용자를 검증한 뒤 토큰을 교환하고, `cloud_tokens`를 `provider`와 `user_id`로 분리해 조회·갱신·삭제한다. 로그인용 Google 자격 증명은 `GOOGLE_AUTH_CLIENT_ID`/`GOOGLE_AUTH_CLIENT_SECRET`, Drive용은 `GOOGLE_DRIVE_CLIENT_ID`/`GOOGLE_DRIVE_CLIENT_SECRET`으로 설정한다. 콜백 URL은 `.env.example`을 따른다.

### Dropbox

**인증 흐름**

1. 사용자가 "Dropbox 연동" 버튼 클릭
2. Dropbox OAuth2 인증 페이지로 리다이렉트
3. 사용자가 권한 허용
4. VidSearch가 액세스 토큰 / refresh token 수신 및 저장 (`cloud_tokens` 테이블)
5. 이후 Dropbox 파일 목록 조회 및 영상 선택 가능

**주요 API**

| 기능 | API |
|------|-----|
| 파일 목록 조회 | `files_list_folder(path)` + `files_list_folder_continue(cursor)` |
| 파일 다운로드용 임시 링크 발급 | `files_get_temporary_link(path)` |
| 재생 임시 URL 발급 | `files_get_temporary_link(path)` |

현재 구현은 `files_get_temporary_link()`로 임시 다운로드 링크를 받아 `/tmp/vidsearch`에 스트리밍 저장한 뒤 worker 파이프라인으로 분석한다.
분석이 끝나면 임시 파일은 삭제한다.

**현재 구현된 엔드포인트**

- `GET /auth/dropbox/connect`
- `GET /auth/dropbox/callback`
- `GET /auth/dropbox/status`
- `DELETE /auth/dropbox/disconnect`
- `GET /dropbox/files`
- `POST /dropbox/analyze`

---

### Google Drive

**인증 흐름**

1. 사용자가 "Drive 연동" 버튼 클릭
2. Google OAuth2 인증 페이지로 리다이렉트
3. 사용자가 Drive 읽기 권한 허용
4. VidSearch가 access token / refresh token 수신 및 저장 (`cloud_tokens` 테이블)
5. 이후 Google Drive 파일 목록 조회 및 영상 선택 가능

**주요 API**

| 기능 | API |
|------|-----|
| 파일 목록 조회 | `GET /drive/v3/files` |
| 파일 메타데이터 조회 | `GET /drive/v3/files/{fileId}` |
| 파일 다운로드 | `GET /drive/v3/files/{fileId}?alt=media` |

현재 구현은 `files.get` + `alt=media`로 파일을 `/tmp/vidsearch`에 스트리밍 저장한 뒤 worker 파이프라인으로 분석한다.
분석이 끝나면 임시 파일은 삭제한다.

**현재 구현된 엔드포인트**

- `GET /auth/google-drive/connect`
- `GET /auth/google-drive/callback`
- `GET /auth/google-drive/status`
- `DELETE /auth/google-drive/disconnect`
- `GET /google-drive/files`
- `POST /google-drive/analyze`

---

### Vimeo

**인증 흐름**

1. 사용자가 "Vimeo 연동" 버튼 클릭
2. Vimeo OAuth2 인증 페이지로 리다이렉트
3. 사용자가 권한 허용
4. VidSearch가 액세스 토큰 수신 및 저장 (향후 `cloud_tokens` 또는 사용자별 토큰 테이블)
5. 이후 Vimeo 영상 목록 조회 및 선택 가능

**주요 API**

| 기능 | API |
|------|-----|
| 영상 목록 조회 | `GET /me/videos` |
| 스트리밍 URL 조회 | `GET /videos/{video_id}` → `files` 필드 |
| 썸네일 조회 | `GET /videos/{video_id}/pictures` |

Vimeo는 자체 트랜스코딩과 썸네일 생성을 제공하므로 ffmpeg 썸네일 추출 단계를 생략할 수 있다.
무료 플랜은 주당 업로드 500MB 제한이 있지만, VidSearch는 업로드 없이 기존 영상을 참조하므로 해당 없다.
현재는 Video File Access 권한 제약으로 구현을 보류한다.

---

## 영상 참조 구조

영상 원본은 클라우드에 그대로 두고, VidSearch DB에는 위치 정보만 저장한다.

```
source_cloud = "dropbox"              # 클라우드 종류
source_url   = "/Videos/sample.mp4"   # Dropbox 내 경로
source_path  = "/Videos/sample.mp4"   # API 응답용 현재 참조 경로

source_cloud = "google_drive"
source_url   = "1AbCdEfGhIjKlMn"
source_path  = "1AbCdEfGhIjKlMn"
```

`source_cloud IS NULL`이면 로컬 업로드.

---

## 데이터 흐름

```
사용자가 클라우드 계정 연동 (OAuth)
→ 파일 목록 조회 → 영상 선택
→ API가 source_cloud + source_url 등록, Video 레코드 생성
→ Worker가 클라우드 임시 링크로 영상 다운로드 (분석용, 임시 저장)
→ ffprobe 메타데이터 추출 → ffmpeg 썸네일/오디오 추출
→ Whisper 전사 → LLM 요약/키워드 생성
→ 결과 PostgreSQL 저장, 임시 파일 삭제
```

현재는 클라우드 원본 영상 재생 UI는 구현하지 않았고, 분석과 메타데이터/전사 탐색에 초점을 둔다.

---

## 고려사항

| 항목 | 내용 |
|------|------|
| **액세스 토큰 만료** | Dropbox/Google Drive 모두 refresh token 기반 갱신 흐름 사용 |
| **임시 링크 만료** | Dropbox 임시 링크는 만료되므로 분석 시작 시마다 새로 발급 |
| **대용량 파일 다운로드** | 분석용 임시 다운로드 시 디스크 용량 관리 필요 |
| **API 요청 제한** | 각 클라우드 API rate limit 고려 |
| **사용자별 토큰 분리** | 로그인 사용자와 provider 기준으로 연결·탐색·분석·해제 처리. 소유자 없는 기존 토큰은 자동 재할당하지 않음 |
