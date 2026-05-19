# 클라우드 연동 설계 및 현황

## 개요

VidSearch는 영상 파일을 직접 서버에 저장하지 않고, 사용자의 기존 클라우드 저장소에 있는 영상을 참조하는 방식을 사용한다.
이를 통해 서버 저장 비용 없이 여러 클라우드 저장소를 하나의 라이브러리로 관리할 수 있다.

분석 결과(메타데이터, 전사, 요약, 세그먼트)는 VidSearch의 PostgreSQL에 저장되고, 원본 영상 위치는 `source_cloud` + `source_url`로만 참조한다.

---

## 지원 예정 서비스

| 순서 | 플랫폼 | 특징 | 상태 |
|------|--------|------|------|
| 1차 | **Dropbox** | 범용 파일 저장소, 비공개 파일 임시 링크 발급 가능 | MVP 구현 완료 |
| 2차 | **Vimeo** | 영상 특화 플랫폼, 자체 스트리밍 URL 및 썸네일 제공 | 예정 |
| 3차 | **Google Drive** | 사용자 기반 최대, 비공개 파일 재생 URL 이슈 해결 후 추가 | 추후 |

### Google Drive를 3차로 미룬 이유

Google Drive는 비공개 파일에 대한 직접 재생 URL을 발급할 수 없다.
"링크가 있는 모든 사용자" 공유 설정이 된 파일만 임베드 재생이 가능하고, 비공개 파일은 OAuth 토큰으로 다운로드 후 서버가 직접 스트리밍해야 한다.
이 방식은 서버 트래픽 비용이 발생하고 구조가 복잡해져, 해결책을 찾은 후 추가하기로 결정했다.

---

## 연동 방식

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

---

## 영상 참조 구조

영상 원본은 클라우드에 그대로 두고, VidSearch DB에는 위치 정보만 저장한다.

```
source_cloud = "dropbox"              # 클라우드 종류
source_url   = "/Videos/sample.mp4"   # Dropbox 내 경로

source_cloud = "vimeo"
source_url   = "https://vimeo.com/123456789"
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
| **액세스 토큰 만료** | Dropbox/Vimeo 토큰 갱신 로직 필요 (refresh token) |
| **임시 링크 만료** | Dropbox 임시 링크는 만료되므로 분석 시작 시마다 새로 발급 |
| **대용량 파일 다운로드** | 분석용 임시 다운로드 시 디스크 용량 관리 필요 |
| **API 요청 제한** | 각 클라우드 API rate limit 고려 |
| **멀티유저 미지원** | 현재 `cloud_tokens`는 단일 사용자 MVP 기준으로 사용 중 |
