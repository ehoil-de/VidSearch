# API 명세

## 개요

- **Base URL**: `http://localhost:8000`
- **응답 포맷**: JSON
- **인증**: Google 로그인 후 `vidsearch_session` HttpOnly 쿠키 사용. 데이터 API는 로그인 필수
- **파일 업로드**: `multipart/form-data`
- **CORS**: `http://localhost:5173` 허용
- **클라우드 연동**: Dropbox / Google Drive OAuth 지원, 로그인 사용자별 토큰 분리

영상·폴더·클립·클립 라이브러리·검색은 로그인 사용자 소유 데이터로 제한된다. 다른 사용자의 리소스 ID는 `404`, 다른 사용자의 폴더를 연결하는 요청은 `400`을 반환한다. 목록·검색에서 다른 사용자의 폴더를 필터로 지정하면 빈 목록을 반환한다.

`/auth/google/login`, `/auth/google/callback`, `/auth/me`, `/auth/logout`은 로그인 전에도 호출할 수 있다. `/auth/me`는 비로그인 상태에서 `{"user": null}`을 반환한다.

---

## 엔드포인트

### 컨테이너 생존 확인

#### `GET /health`

로그인 없이 `{"status": "ok"}`를 반환한다. API 프로세스의 생존 확인용이며 DB·외부 서비스의 연결 상태를 검증하지 않는다. 웹 프록시를 통해서는 `/api/health`로 호출한다.

### 영상 분석

#### `POST /videos/analyze`

영상 파일을 업로드하고 분석 작업을 시작한다.  
서버는 파일 저장과 작업 접수 후 `video_id`를 반환한다. 썸네일 추출, 오디오 추출, Whisper 전사는 선택한 처리 방식에 따라 비동기로 실행한다.
로컬 업로드 파일은 `/tmp/vidsearch`에 1MB 청크 단위로 스트리밍 저장된다.  
`MEDIA_STORAGE=s3`에서는 원본을 S3에 저장한 뒤 분석 작업이 다시 다운로드한다. 완료 후 썸네일도 S3에 저장하고 분석용 로컬 파일을 정리한다. `local` 모드는 기존처럼 임시 원본을 정리하고 로컬 썸네일을 유지한다. S3 업로드 실패 시 작업을 예약하지 않고 `503`을 반환한다. 응답은 기존 `video_id` 구조를 유지하며, S3 업로드가 끝난 후 반환한다.

`TASK_QUEUE=sqs`에서는 분석 옵션·소유자를 DB에 저장하고 SQS에는 작업 ID만 보낸다. 별도 Worker가 처리하며 API 프로세스에서는 분석을 실행하지 않는다. SQS 전송만 실패해도 DB에 접수한 작업은 유지하고 기존 `200` 응답을 반환한다. Worker가 대기 작업을 재전송한다. Worker가 꺼져 있으면 `uploading` 상태에서 대기한다. 내부 재시도 중에도 기존 상태값을 유지하고 최대 3회 분석 실패 시 `error`를 반환한다. `TASK_QUEUE=background`는 기존 실행 방식을 유지한다. 같은 규칙을 Dropbox·Drive 분석 접수에도 적용한다.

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
        "text": "안녕하세요",
        "review_status": "auto",
        "reviewed_at": null
      }
    ],
    "review": {"total": 1, "auto": 1, "edited": 0, "approved": 0},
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

#### `GET /videos/{video_id}`

특정 영상의 상세 정보를 반환한다. 클립 라이브러리 상세 화면에서 포함된 클립을 클릭하면 이 엔드포인트로 원본 영상 정보를 가져오고, 전사 결과에서 해당 타임스탬프 구간을 찾아 강조한다.

응답 구조는 `GET /videos/{video_id}/status`의 완료 응답 안에 들어가는 `result`와 같은 형태를 사용한다.

---

#### `DELETE /videos/{video_id}`

저장된 영상 정보와 연관 DB 레코드를 삭제한다.
소유권 확인 후 저장소의 원본·썸네일과 `artifacts/`(메타데이터·전사 결과)를 삭제한 뒤 DB 레코드를 삭제한다. 저장소 삭제가 실패하면 `503`을 반환하고 DB를 유지한다. S3 경로가 없는 로컬 데이터는 `backend/uploads/images/<id>.jpg` 썸네일도 정리한다. 세그먼트 검수 이력(`segment_revisions`)은 CASCADE로 함께 삭제된다.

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

로그인 후 Dropbox OAuth 인증 페이지로 리다이렉트한다. 로그인 사용자와 연결된 임의의 `state`를 발급하고 10분 유효한 HttpOnly 쿠키에 저장한다.

#### `GET /auth/dropbox/callback`

Dropbox에서 전달한 `code`로 토큰을 교환하고 현재 사용자의 `cloud_tokens`에 저장한 뒤 프론트엔드로 리다이렉트한다. `state`와 쿠키 및 로그인 사용자가 일치해야 하며, 성공 후 state 쿠키를 삭제한다. 검증 실패 시 토큰을 교환하지 않고 `?dropbox=error`로 리다이렉트한다.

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

로그인 후 Google OAuth 인증 페이지로 리다이렉트한다. 로그인 사용자와 연결된 임의의 `state`를 발급하고 10분 유효한 HttpOnly 쿠키에 저장한다.

#### `GET /auth/google-drive/callback`

Google에서 전달한 `code`를 access/refresh token으로 교환하고 현재 사용자의 `cloud_tokens`에 저장한 뒤 프론트엔드로 리다이렉트한다. `state`와 쿠키 및 로그인 사용자가 일치해야 하며, 성공 후 state 쿠키를 삭제한다. 검증 실패 시 토큰을 교환하지 않고 `?google_drive=error`로 리다이렉트한다.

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

### 전사 검수·내보내기

Whisper·LLM이 만든 전사 세그먼트를 **자동 라벨**로 보고, 사람이 수정하거나 확인하는 검수 흐름이다. 모든 변경은 `segment_revisions`에 이전·이후 값과 수정자로 남는다. 분석이 끝난(`completed`) 본인 영상만 대상이며, 다른 사용자의 영상은 `404`, 분석 중인 영상은 `409`를 반환한다.

| `review_status` | 의미 |
|-----------------|------|
| `auto` | 모델 결과 그대로 |
| `edited` | 사람이 텍스트를 수정함 |
| `approved` | 사람이 확인하고 승인함 |

검수 엔드포인트의 응답은 모두 같은 형태다.

```json
{
  "segment": {"id": 1, "start": 4.5, "end": 9.25, "text": "this is VidSearch", "review_status": "edited", "reviewed_at": "2026-12-17T04:00:00"},
  "review": {"total": 3, "auto": 2, "edited": 1, "approved": 0}
}
```

#### `PATCH /videos/{video_id}/segments/{index}`

세그먼트 텍스트를 수정하고 상태를 `edited`로 바꾼다. 영상의 `full_text`와 의미 검색 문서(`SEARCH_MODE=hybrid`일 때)도 같은 트랜잭션에서 갱신한다.

```json
{"text": "this is VidSearch", "base_text": "this is vid search"}
```

- `base_text`(선택): 편집을 시작할 때 본 텍스트. 현재 값과 다르면 다른 곳에서 먼저 수정된 것으로 보고 `409`를 반환해 덮어쓰지 않는다.
- 빈 텍스트, 5000자 초과는 `400`. 공백만 다른 같은 텍스트는 이력 없이 그대로 반환한다.

#### `POST /videos/{video_id}/segments/{index}/approve`

현재 텍스트를 검수 완료로 승인한다(`approved`). 이미 승인된 구간은 이력을 늘리지 않는다.

#### `POST /videos/{video_id}/segments/{index}/revert`

모델이 처음 만든 텍스트로 되돌리고 상태를 `auto`로 돌린다. 되돌린 기록도 이력에 남는다. 수정 이력이 없으면 아무것도 바꾸지 않는다.

#### `GET /videos/{video_id}/segments/{index}/revisions`

세그먼트의 검수 이력을 최신순으로 반환한다.

```json
{
  "segment": {"id": 1, "text": "this is VidSearch", "review_status": "approved"},
  "revisions": [
    {"id": "uuid", "action": "approve", "before_text": "this is VidSearch", "after_text": "this is VidSearch", "before_status": "edited", "after_status": "approved", "user_id": "uuid", "created_at": "2026-12-17T04:01:00"},
    {"id": "uuid", "action": "edit", "before_text": "this is vid search", "after_text": "this is VidSearch", "before_status": "auto", "after_status": "edited", "user_id": "uuid", "created_at": "2026-12-17T04:00:00"}
  ]
}
```

#### `GET /videos/{video_id}/export`

검수된 전사를 파일로 내려받는다. 저장된 파일이 아니라 요청 시점의 최신 검수 결과로 만든다.

| 쿼리 | 값 | 설명 |
|------|----|------|
| `format` | `srt`(기본) / `vtt` / `json` | 그 외 값은 `422` |
| `approved_only` | `false`(기본) / `true` | `true`면 승인된 구간만 내보냄 |

- 응답은 `Content-Disposition: attachment`로 내려간다. 한글 파일명은 `filename*=UTF-8''...`로 보낸다.
- SRT·VTT: 자막 형식을 깨뜨리는 빈 줄과 `-->`는 정리한다.
- JSON: 학습·평가용 데이터셋 형식(`vidsearch.transcript.v1`). 사람이 고친 구간도 `model_text`에 모델 원문을 남겨 모델 오류 분석에 쓸 수 있다.

```json
{
  "schema": "vidsearch.transcript.v1",
  "exported_at": "2026-12-17T04:05:00Z",
  "video": {"id": "uuid", "filename": "lecture.mp4", "duration": 30.0, "language": "ko", "width": 1920, "height": 1080},
  "annotations": {"summary": "요약", "keywords": ["키워드"], "mvk": ["핵심"]},
  "review": {"total": 3, "auto": 1, "edited": 0, "approved": 2, "approved_only": false},
  "segments": [
    {"index": 1, "start": 4.5, "end": 9.25, "text": "this is VidSearch", "review_status": "approved", "reviewed_at": "2026-12-17T04:01:00", "model_text": "this is vid search"}
  ]
}
```

#### `GET /videos/{video_id}/review/metrics`

검수 결과로 모델 전사 품질을 측정한다. 사람이 확인한 구간(`edited`, `approved`)만 대상으로, 모델 원문(첫 변경 이력의 `before_text`)과 확정 텍스트를 비교한다. 검수하지 않은 `auto` 구간은 정답을 알 수 없어 제외한다. 다른 사용자의 영상이나 분석이 끝나지 않은 영상은 각각 `404`, `409`다.

| 필드 | 설명 |
|------|------|
| `reviewed` / `changed` | 검수한 구간 수 / 그중 사람이 텍스트를 바꾼 구간 수 |
| `segment_error_rate` | `changed / reviewed`. 검수한 구간이 없으면 `null` |
| `cer` | 글자 오류율. 편집 거리 합 / 확정 텍스트 글자 수 합 |
| `normalized_cer` | 공백·문장부호·대소문자 차이를 무시한 CER |
| `categories` | 수정 구간의 오류 유형별 개수. 한 구간이 여러 유형에 해당할 수 있음 |
| `segments` | 수정된 구간별 모델 원문, 확정 텍스트, CER, 유형 |

오류 유형은 `spacing`(띄어쓰기만), `punctuation`(문장부호·대소문자만), `number`(숫자 토큰), `latin`(영문 토큰), `other`(그 밖의 글자)다. 예를 들어 "에스쓰리"를 "S3"로 고치면 `number`, `latin`, `other`가 함께 잡힌다.

```json
{
  "video_id": "uuid",
  "total_segments": 4,
  "reviewed": 4,
  "changed": 3,
  "segment_error_rate": 0.75,
  "cer": 0.1009,
  "normalized_cer": 0.0941,
  "reference_chars": 109,
  "categories": {"spacing": 1, "punctuation": 0, "number": 2, "latin": 1, "other": 2},
  "segments": [
    {"index": 1, "start": 8.0, "end": 16.0, "review_status": "edited", "model_text": "먼저 원본을 에스쓰리에 올리고 작업을 큐에 넣습니다.", "text": "먼저 원본을 S3에 올리고 작업을 SQS 큐에 넣습니다.", "cer": 0.2581, "categories": ["number", "latin", "other"]}
  ]
}
```

#### `GET /review/metrics`

로그인 사용자의 모든 완료 영상을 합친 지표다. 응답 최상위에는 위와 같은 집계 필드가 있고(`segments` 제외), `videos`에 검수한 구간이 있는 영상별 집계(`video_id`, `filename`, 집계 필드)가 들어 있다.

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

폴더는 Dropbox/Google Drive의 실제 폴더가 아니라 VidSearch 내부 라이브러리 정리용 가상 폴더다. 영상과 클립 라이브러리는 `folder_id`로 폴더에 배치되며, 폴더가 삭제되면 영상/클립 라이브러리는 삭제되지 않고 `folder_id = null` 상태가 된다.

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

폴더를 삭제한다. 하위 폴더는 함께 삭제되고, 해당 폴더에 있던 영상/클립 라이브러리는 `Unfiled`로 이동한다.

#### `PATCH /videos/{video_id}/folder`

영상을 다른 폴더로 이동한다.

```json
{
  "folder_id": "folder-id"
}
```

`folder_id`를 `null`로 보내면 `Unfiled`로 이동한다.

#### `PATCH /clip-libraries/{library_id}/folder`

클립 라이브러리를 다른 폴더로 이동한다.

```json
{
  "folder_id": "folder-id"
}
```

`folder_id`를 `null`로 보내면 `Unfiled`로 이동한다.

---

### 클립 라이브러리

현재 프론트엔드의 주 흐름은 개별 클립을 먼저 저장하는 방식이 아니라, 영상 상세 전사 결과나 검색 결과에서 원하는 구간을 클립 트레이에 모은 뒤 하나의 클립 라이브러리로 저장하는 방식이다. 클립 라이브러리는 실제 영상 파일을 새로 만들지 않고 원본 영상 ID와 타임스탬프 구간을 참조한다.

#### `GET /clip-libraries`

저장된 클립 라이브러리 목록을 최신순으로 반환한다.

`folder_id` 쿼리 파라미터를 지원하며, `unfiled`를 넘기면 폴더가 없는 클립 라이브러리만 반환한다.

#### `POST /clip-libraries`

선택한 여러 구간을 하나의 클립 라이브러리로 생성한다. `use_ai`가 `true`이면 선택 구간의 전사 텍스트, 주변 문맥, 원본 영상의 요약/키워드를 참고해 제목, 설명, 선정 이유, 키워드를 생성한다. 사용자가 `title`을 입력한 경우 AI 생성 시에도 해당 제목을 유지한다.

**요청**

```json
{
  "title": "발표용 핵심 장면",
  "description": "",
  "use_ai": true,
  "folder_id": "folder-id",
  "items": [
    {
      "video_id": "video-id-1",
      "start_time": 10.5,
      "end_time": 18.2,
      "transcript_text": "해당 구간 자막"
    },
    {
      "video_id": "video-id-2",
      "start_time": 42.0,
      "end_time": 51.0,
      "transcript_text": "다른 영상에서 선택한 구간 자막"
    }
  ]
}
```

**응답**

```json
{
  "id": "library-id",
  "folder_id": "folder-id",
  "title": "발표용 핵심 장면",
  "description": "선택한 구간에 대한 설명",
  "selection_reason": "이 구간들이 함께 선정된 이유",
  "keywords": ["핵심", "발표"],
  "generation_source": "ai",
  "created_at": "2026-05-31T12:00:00",
  "updated_at": "2026-05-31T12:00:00",
  "items": [
    {
      "id": "item-id",
      "video_id": "video-id-1",
      "position": 0,
      "start_time": 10.5,
      "end_time": 18.2,
      "transcript_text": "해당 구간 자막",
      "video": {
        "filename": "sample.mp4",
        "thumbnail_url": "/images/video-id-1.jpg",
        "source_cloud": null,
        "source_path": "/tmp/vidsearch/sample.mp4",
        "folder_id": null
      }
    }
  ]
}
```

#### `PATCH /clip-libraries/{library_id}`

클립 라이브러리의 제목, 설명, 선정 이유, 키워드를 수정한다.

```json
{
  "title": "수정된 제목",
  "description": "수정된 설명",
  "selection_reason": "수정된 선정 이유",
  "keywords": ["수정", "키워드"]
}
```

#### `DELETE /clip-libraries/{library_id}/items/{item_id}`

클립 라이브러리에 포함된 특정 구간을 제거한다. 라이브러리에는 최소 1개의 클립이 필요하므로 마지막 항목은 삭제할 수 없다.

#### `PATCH /clip-libraries/{library_id}/items/order`

클립 라이브러리 내부 클립 순서를 변경한다.

```json
{
  "item_ids": ["item-id-2", "item-id-1", "item-id-3"]
}
```

#### `DELETE /clip-libraries/{library_id}`

클립 라이브러리를 삭제한다. 원본 영상은 삭제되지 않는다.

#### legacy `clips` API

`POST /clips`, `GET /clips`, `GET /videos/{video_id}/clips`, `DELETE /clips/{clip_id}`, `POST /clips/generate`는 코드에 남아 있지만 현재 프론트엔드의 주 사용 흐름에서는 사용하지 않는다. 향후 호환성 필요가 없으면 제거 대상이다.

---

### 썸네일

#### `GET /images/{filename}`

분석 완료된 영상의 썸네일 이미지를 반환한다.  
`completed` 응답의 `thumbnail_url` 필드가 이 경로를 가리킨다.
로그인 쿠키가 필요하며, 현재 사용자 소유 영상에 연결된 이미지만 반환한다. 비로그인은 `401`, 다른 사용자 이미지 또는 없는 파일은 `404`를 반환한다. 동일 경로의 `HEAD` 요청도 같은 검증을 수행한다.

S3 썸네일은 소유권과 객체 존재 여부를 확인한 뒤 60초 유효 서명 URL로 `307` 응답한다. 서명은 GET·HEAD 메서드에 맞춰 생성하며 `Cache-Control: private, no-store`를 지정한다. 프론트엔드는 기존 `thumbnail_url`을 그대로 사용한다. 서명 URL 자체는 유효기간 동안 전달받은 사람도 사용할 수 있으므로 공개 링크로 저장하지 않는다. S3 장애·인증 실패는 `503`을 반환한다. S3 경로가 없는 기존 로컬 썸네일은 파일을 직접 반환한다.

---

## 에러 코드

| 상태 코드 | 설명 |
|-----------|------|
| `400` | 잘못된 요청 (지원하지 않는 파일 형식 등) |
| `401` | VidSearch 로그인 없음·만료 또는 Dropbox/Google Drive 인증 없음·만료 |
| `404` | 리소스를 찾을 수 없음 |
| `502` | Dropbox/Google Drive upstream 요청 실패 |
| `503` | Dropbox/Google Drive 앱 설정 누락, S3 저장·조회·삭제 실패 또는 SQS 처리 설정 누락 |
| `500` | 서버 내부 오류 (ffmpeg 실패, Whisper API 오류 등) |
