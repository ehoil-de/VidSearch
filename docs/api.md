# API 명세

## 개요

- **Base URL**: `http://localhost:8000`
- **응답 포맷**: JSON
- **인증**: 없음 (MVP)
- **파일 업로드**: `multipart/form-data`
- **CORS**: `http://localhost:5173` 허용
- **클라우드 연동**: Dropbox / Google Drive OAuth 지원 (MVP, 단일 사용자 기준)

---

## 엔드포인트

### 영상 분석

#### `POST /videos/analyze`

영상 파일을 업로드하고 분석 작업을 시작한다.  
서버는 파일을 받아 썸네일 추출, 오디오 추출, Whisper 전사를 백그라운드로 실행하고, 즉시 `video_id`를 반환한다.  
로컬 업로드 파일은 `/tmp/vidsearch`에 1MB 청크 단위로 스트리밍 저장된다.  
분석이 완료되면 영상 파일은 삭제되고 전사 결과와 메타데이터만 보관된다.

**요청**

```
Content-Type: multipart/form-data
```

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `file` | File | Y | 영상 파일 (MP4, MOV, AVI, MKV, WebM) |
| `transcribe` | bool | N | 전사 수행 여부 (기본값: `true`) |
| `audio_format` | string | N | 오디오 추출 포맷 — `mp3`(기본값, 권장) 또는 `wav` (`transcribe=true` 시 유효) |
| `language` | string | N | 전사 언어 코드 (기본값: `en`, `transcribe=true` 시 유효) |
| `analysis_language` | string | N | 요약/키워드 생성 언어 코드 (기본값: `en`, `transcribe=true` 시 유효) |
| `prompt` | string | N | 전사 힌트 — 고유명사/도메인 용어 인식 보조 (`transcribe=true` 시 유효) |
| `note` | string | N | 영상 메모 — summaries 테이블에 저장 (`transcribe=false` 시 유효) |
| `folder_id` | string | N | 분석 결과를 저장할 VidSearch 내부 폴더 ID |

**응답** `200 OK`

```json
{
  "video_id": "abc123"
}
```

**응답 (지원하지 않는 파일 형식)** `400 Bad Request`

```json
{
  "detail": "지원하지 않는 파일 형식입니다: .xxx"
}
```

---

#### `GET /videos/{video_id}/status`

분석 작업의 현재 상태를 반환한다. 프론트엔드는 완료 또는 에러 상태가 될 때까지 이 엔드포인트를 폴링한다.

**상태값 흐름**

```
uploading → extracting → transcribing → completed
                                      ↘ error
```

**응답 (처리 중)** `200 OK`

```json
{
  "status": "extracting"
}
```

**응답 (완료)** `200 OK`

```json
{
  "status": "completed",
  "folder_id": "folder-id",
  "result": {
    "text": "전체 전사 텍스트",
    "segments": [
      {
        "id": 0,
        "start": 0.0,
        "end": 3.5,
        "text": "안녕하세요"
      }
    ],
    "thumbnail_url": "/images/abc123.jpg",
    "summary": "이 영상은 ...",
    "keywords": ["키워드1", "키워드2"],
    "mvk": ["핵심1", "핵심2", "핵심3"],
    "metadata": {
      "duration": 120.5,
      "codec": "h264",
      "width": 1920,
      "height": 1080,
      "has_audio": true,
      "source_path": "/absolute/path/to/original/or/temp/file.mp4",
      "source_cloud": null
    }
  }
}
```

**응답 (에러)** `200 OK`

```json
{
  "status": "error",
  "error": "오류 메시지"
}
```

**응답 (존재하지 않는 ID)** `404 Not Found`

```json
{
  "detail": "video_id를 찾을 수 없습니다."
}
```

---

#### `DELETE /videos/{video_id}`

저장된 영상 정보(전사 결과, 썸네일, 메타데이터)를 삭제한다.
현재 구현은 DB 레코드뿐 아니라 아래 산출물도 함께 정리한다.

- `backend/uploads/images/<id>.jpg`
- `backend/uploads/metadata/<id>.json`
- `backend/uploads/audio/<id>.mp3` 또는 `.wav`
- `backend/uploads/audio/<id>/` 청크 디렉터리
- `backend/uploads/transcripts/txt/<id>/`
- `backend/uploads/transcripts/segments/<id>/`

**응답** `200 OK`

```json
{
  "detail": "삭제되었습니다."
}
```

**응답 (존재하지 않는 ID)** `404 Not Found`

```json
{
  "detail": "video_id를 찾을 수 없습니다."
}
```

---

#### `GET /videos`

분석이 완료된 영상 목록을 반환한다.

**쿼리 파라미터**

| 파라미터 | 타입 | 설명 |
|---------|------|------|
| `folder_id` | string | 특정 폴더의 영상만 조회. `unfiled`를 넘기면 폴더가 없는 영상만 조회 |

**응답** `200 OK`

```json
[
  {
    "video_id": "abc123",
    "folder_id": "folder-id",
    "filename": "sample.mp4",
    "file_size": 10485760,
    "status": "completed",
    "result": {
      "text": "전체 전사 텍스트",
      "segments": [
        {
          "id": 0,
          "start": 0.0,
          "end": 3.5,
          "text": "안녕하세요"
        }
      ],
      "thumbnail_url": "/images/abc123.jpg",
      "summary": "이 영상은 ...",
      "keywords": ["키워드1", "키워드2"],
      "mvk": ["핵심1", "핵심2", "핵심3"],
      "metadata": {
        "duration": 120.5,
        "codec": "h264",
        "width": 1920,
        "height": 1080,
        "has_audio": true,
        "source_path": "/absolute/path/to/original/or/temp/file.mp4",
        "source_cloud": null
      }
    }
  }
]
```

---

### Dropbox 연동

#### `GET /auth/dropbox/connect`

Dropbox OAuth 인증 페이지로 리다이렉트한다.

#### `GET /auth/dropbox/callback`

Dropbox에서 전달한 `code`로 토큰을 교환하고 `cloud_tokens` 테이블에 저장한 뒤 프론트엔드로 리다이렉트한다.

#### `GET /auth/dropbox/status`

현재 Dropbox 연결 상태를 반환한다.

**응답** `200 OK`

```json
{
  "connected": true,
  "configured": true,
  "account_name": "Jane Doe",
  "account_id": "dbid:xxx"
}
```

#### `DELETE /auth/dropbox/disconnect`

저장된 Dropbox 토큰을 삭제한다.

#### `GET /dropbox/files`

Dropbox 폴더와 영상 파일 목록을 반환한다. 현재는 `mp4`, `mov`, `avi`, `mkv`, `webm`만 분석 대상으로 노출한다.

**쿼리 파라미터**

| 파라미터 | 타입 | 설명 |
|---------|------|------|
| `path` | string | 조회할 Dropbox 경로. 루트는 빈 문자열 |

**응답** `200 OK`

```json
{
  "entries": [
    { "type": "folder", "name": "Projects", "path": "/projects" },
    { "type": "file", "name": "sample.mp4", "path": "/projects/sample.mp4", "size": 10485760 }
  ]
}
```

#### `POST /dropbox/analyze`

Dropbox 경로를 받아 영상 분석을 시작한다. 서버는 임시 재생 링크를 발급받아 `/tmp/vidsearch`에 다운로드한 뒤 기존 worker 파이프라인으로 분석한다.

**요청**

```
Content-Type: multipart/form-data
```

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `dropbox_path` | string | Y | Dropbox 내부 영상 파일 경로 |
| `transcribe` | bool | N | 전사 수행 여부 (기본값: `true`) |
| `audio_format` | string | N | `mp3` 또는 `wav` |
| `language` | string | N | 전사 언어 코드 |
| `analysis_language` | string | N | 요약/키워드 생성 언어 코드 |
| `prompt` | string | N | 전사 힌트 |
| `note` | string | N | 전사를 끈 경우 저장할 메모 |
| `folder_id` | string | N | 분석 결과를 저장할 VidSearch 내부 폴더 ID |

**응답** `200 OK`

```json
{
  "video_id": "abc123"
}
```

---

### Google Drive 연동

#### `GET /auth/google-drive/connect`

Google OAuth 인증 페이지로 리다이렉트한다.

#### `GET /auth/google-drive/callback`

Google에서 전달한 `code`를 access/refresh token으로 교환하고 `cloud_tokens` 테이블에 저장한 뒤 프론트엔드로 리다이렉트한다.

#### `GET /auth/google-drive/status`

현재 Google Drive 연결 상태를 반환한다.

#### `DELETE /auth/google-drive/disconnect`

저장된 Google Drive 토큰을 삭제한다.

#### `GET /google-drive/files`

Google Drive 폴더와 영상 파일 목록을 반환한다. 폴더와 `video/*` MIME 타입 파일만 분석 대상으로 노출한다.

| 파라미터 | 타입 | 설명 |
|---------|------|------|
| `folder_id` | string | 조회할 Google Drive 폴더 ID. 루트는 `root` |
| `page_token` | string | 다음 페이지 조회용 토큰 |

**응답** `200 OK`

```json
{
  "entries": [
    { "type": "folder", "name": "Projects", "id": "folder-id" },
    {
      "type": "file",
      "name": "sample.mp4",
      "id": "file-id",
      "size": 10485760,
      "mime_type": "video/mp4",
      "can_download": true
    }
  ],
  "next_page_token": null
}
```

#### `POST /google-drive/analyze`

Google Drive 파일 ID를 받아 영상 분석을 시작한다. 서버는 `files.get` + `alt=media`로 `/tmp/vidsearch`에 다운로드한 뒤 기존 worker 파이프라인으로 분석한다.

| 필드 | 타입 | 필수 | 설명 |
|------|------|------|------|
| `file_id` | string | Y | Google Drive 파일 ID |
| `filename` | string | N | UI에 표시할 파일명 |
| `transcribe` | bool | N | 전사 수행 여부 (기본값: `true`) |
| `audio_format` | string | N | `mp3` 또는 `wav` |
| `language` | string | N | 전사 언어 코드 |
| `analysis_language` | string | N | 요약/키워드 생성 언어 코드 |
| `prompt` | string | N | 전사 힌트 |
| `note` | string | N | 전사를 끈 경우 저장할 메모 |
| `folder_id` | string | N | 분석 결과를 저장할 VidSearch 내부 폴더 ID |

---

### 검색

#### `GET /search`

DB에 저장된 `completed` 상태 영상만 검색한다. 현재 구현은 PostgreSQL `ILIKE` 기반 문자열 검색이며 다음 필드를 대상으로 한다.
성능 보강을 위해 `pg_trgm` 확장과 조회/검색 인덱스를 함께 사용한다.

- `videos.filename`
- `segments.text`
- `summaries.keywords`
- `summaries.mvk`

**쿼리 파라미터**

| 파라미터 | 타입 | 설명 |
|---------|------|------|
| `q` | string | 검색 키워드 또는 구문 |
| `folder_id` | string | 특정 폴더 안에서만 검색. `unfiled`를 넘기면 폴더가 없는 영상만 검색 |

**응답** `200 OK`

```json
[
  {
    "video_id": "abc123",
    "folder_id": "folder-id",
    "filename": "sample.mp4",
    "file_size": 10485760,
    "status": "completed",
    "result": {
      "text": "전체 전사 텍스트",
      "segments": [
        {
          "id": 0,
          "start": 0.0,
          "end": 3.5,
          "text": "안녕하세요"
        }
      ],
      "thumbnail_url": "/images/abc123.jpg",
      "summary": "이 영상은 ...",
      "keywords": ["키워드1", "키워드2"],
      "mvk": ["핵심1", "핵심2", "핵심3"],
      "metadata": {
        "duration": 120.5,
        "codec": "h264",
        "width": 1920,
        "height": 1080,
        "has_audio": true,
        "source_path": "/projects/sample.mp4",
        "source_cloud": "dropbox"
      }
    },
    "match_types": ["segment", "keyword"],
    "matched_keywords": ["키워드1"],
    "matched_segments": [
      {
        "id": 5,
        "start": 32.1,
        "end": 35.8,
        "text": "키워드가 포함된 문장"
      }
    ]
  }
]
```

검색 결과는 세그먼트 raw list가 아니라 **영상별로 그룹핑**된다. 프론트엔드는 `matched_segments`로 매칭된 모든 구간을 표시하고, 상세 모달에서는 `result.segments` 전체를 그대로 사용한다.

---

### 폴더

폴더는 Dropbox/Google Drive의 실제 폴더가 아니라 VidSearch 내부 라이브러리 정리용 가상 폴더다. 영상과 클립은 `folder_id`로 폴더에 배치되며, 폴더가 삭제되면 영상/클립은 삭제되지 않고 `folder_id = null` 상태가 된다.

#### `GET /folders`

저장된 폴더 목록을 반환한다.

#### `POST /folders`

폴더를 생성한다.

```json
{
  "name": "Project A",
  "parent_id": null
}
```

#### `PATCH /folders/{folder_id}`

폴더 이름, 부모 폴더, 정렬 순서를 수정한다.

```json
{
  "name": "Project B",
  "parent_id": null,
  "sort_order": 0
}
```

#### `DELETE /folders/{folder_id}`

폴더를 삭제한다. 하위 폴더는 함께 삭제되고, 해당 폴더에 있던 영상/클립은 `Unfiled`로 이동한다.

#### `PATCH /videos/{video_id}/folder`

영상을 다른 폴더로 이동한다.

```json
{
  "folder_id": "folder-id"
}
```

`folder_id`를 `null`로 보내면 `Unfiled`로 이동한다.

#### `PATCH /clips/{clip_id}/folder`

클립을 다른 폴더로 이동한다.

```json
{
  "folder_id": "folder-id"
}
```

`folder_id`를 `null`로 보내면 `Unfiled`로 이동한다.

---

### 클립

#### `POST /clips`

원하는 타임스탬프 구간을 클립으로 저장한다.

**요청**

```json
{
  "video_id": "abc123",
  "folder_id": "folder-id",
  "start_time": 10.5,
  "end_time": 18.2
}
```

**응답**

```json
{
  "id": "clip-id",
  "video_id": "abc123",
  "folder_id": "folder-id",
  "start_time": 10.5,
  "end_time": 18.2,
  "transcript_text": "해당 구간 자막",
  "title": null,
  "description": null,
  "keywords": [],
  "generation_source": null,
  "generated_at": null,
  "created_at": "2026-05-29T12:00:00"
}
```

#### `GET /videos/{video_id}/clips`

특정 영상에 저장된 클립 목록을 시작 시간 순서로 반환한다.

#### `GET /clips`

저장된 전체 클립 목록을 최신순으로 반환한다.

`folder_id` 쿼리 파라미터를 지원하며, `unfiled`를 넘기면 폴더가 없는 클립만 반환한다.

#### `GET /clips/{clip_id}`

저장된 클립을 조회한다.

#### `POST /clips/{clip_id}/generate`

저장된 클립을 라이브러리 항목으로 생성한다. `use_ai`가 `true`이면 클립 자막을 AI로 분석해 제목/설명/키워드를 채운다. `false`이면 사용자가 입력한 `description`을 저장한다.

```json
{
  "description": "직접 입력한 설명",
  "use_ai": false
}
```

#### `POST /clips/generate`

특정 영상에 저장된 클립 묶음을 기반으로 클립 라이브러리 항목을 생성한다. 현재 구현은 해당 영상의 저장된 클립들을 시간순으로 모은 뒤 첫 번째 클립에 라이브러리 메타데이터를 저장하고, 갱신된 클립 목록을 함께 반환한다.

```json
{
  "video_id": "abc123",
  "folder_id": "folder-id",
  "description": "직접 입력한 설명",
  "use_ai": false
}
```

**응답** `200 OK`

```json
{
  "library": {
    "id": "clip-id",
    "video_id": "abc123",
    "folder_id": "folder-id",
    "start_time": 10.5,
    "end_time": 18.2,
    "transcript_text": "해당 구간 자막",
    "title": "직접 입력한 설명",
    "description": "직접 입력한 설명",
    "keywords": [],
    "generation_source": "manual",
    "generated_at": "2026-05-29T12:00:00",
    "created_at": "2026-05-29T11:55:00"
  },
  "clips": []
}
```

#### `DELETE /clips/{clip_id}`

저장된 클립을 삭제한다.

---

### 정적 파일

#### `GET /images/{filename}`

분석 완료된 영상의 썸네일 이미지를 반환한다.  
`completed` 응답의 `thumbnail_url` 필드가 이 경로를 가리킨다.

---

## 에러 코드

| 상태 코드 | 설명 |
|-----------|------|
| `400` | 잘못된 요청 (지원하지 않는 파일 형식 등) |
| `401` | Dropbox/Google Drive 인증 없음 또는 만료 |
| `404` | 리소스를 찾을 수 없음 |
| `502` | Dropbox/Google Drive upstream 요청 실패 |
| `503` | Dropbox/Google Drive 앱 설정 누락 |
| `500` | 서버 내부 오류 (ffmpeg 실패, Whisper API 오류 등) |
