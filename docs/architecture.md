# Architecture

## TL;DR

- 현재 시스템은 FastAPI 기반 업로드 API와 worker 파이프라인이 연결된 구조다.
- 로컬 업로드, Dropbox 경로 선택, Google Drive 파일 선택이 모두 같은 분석 파이프라인으로 연결된다.
- 영상 업로드/Dropbox 선택/Google Drive 선택 → 썸네일/오디오 추출 → 청크 분할 → 병렬 Whisper 전사 → GPT LLM 분석 → PostgreSQL 저장까지 end-to-end로 동작한다.
- 백엔드 검색 API, Dropbox/Google Drive 연동, VidSearch 내부 폴더, 클립 선택 트레이, 클립 라이브러리 생성/편집까지 구현됐다.

## 현재 상태

구현된 구성요소:

- `backend/api/main.py` — 업로드, 분석 상태 폴링, 썸네일 서빙 API
- `backend/api/auth.py` — Google 로그인, 세션·로그아웃, 공통 사용자 인증 및 클라우드 OAuth state 검증
- `backend/api/dropbox.py` — Dropbox OAuth, 파일 목록, Dropbox 분석 시작 API
- `backend/api/google_drive.py` — Google Drive OAuth, 파일 목록, Google Drive 분석 시작 API
- `backend/worker/worker.py` — async 파이프라인 함수 및 CLI 엔트리포인트
- `backend/worker/services/media.py` — 메타데이터 추출, 오디오 추출/청크 분할, 썸네일 추출
- `backend/worker/services/transcription.py` — Whisper 전사
- `backend/worker/services/analysis.py` — GPT-4.1-mini 기반 요약/키워드/MVK 분석
- `backend/storage/` — 저장 계층. 공통 인터페이스와 Local·S3(MinIO) 구현, 영상 단위 저장 규칙
- `frontend/` — 업로드, Dropbox/Google Drive 브라우저, 분석 진행, 라이브러리, 검색, 상세 모달, AI 요약 팝오버

현재 아직 없는 것:

- Vimeo 연동
- 클립 공유 링크 및 실제 영상 구간 내보내기 (전사 텍스트의 SRT·VTT·JSON 내보내기는 구현됨)

## 목표 아키텍처

의도하는 시스템은 다섯 부분으로 구성된다.

1. API
2. Storage
3. Worker
4. Database
5. Frontend

각 역할은 다음과 같다.

- API는 업로드나 소스 참조를 받고 빠르게 응답한다.
- Storage는 원본과 파생 데이터(썸네일·메타데이터·전사 결과)를 보관한다. 구현은 아래 "저장 계층"을 따른다.
- Worker는 시간이 오래 걸리는 미디어 분석을 수행한다.
- Database는 구조화된 결과와 처리 상태를 저장한다.
- Frontend는 검색과 타임스탬프 이동 기능을 제공한다.

## 저장 계층

API와 Worker는 파일 경로를 직접 다루지 않고 `backend/storage/`의 인터페이스만 호출한다.

```text
 api/main.py · api/dropbox.py · api/google_drive.py · worker/jobs.py
                         │
                         ▼
        storage/media.py  (영상 단위 규칙: 경로 생성·소유권 검증)
                         │  get_storage()  ← MEDIA_STORAGE
             ┌───────────┴────────────┐
             ▼                        ▼
   LocalStorage (local.py)     S3Storage (s3.py, boto3)
   backend/uploads/            AWS S3  또는  MinIO (S3_ENDPOINT_URL)
```

### 인터페이스 (`storage/base.py`)

| 메서드 | 설명 |
|--------|------|
| `put(key, path, content_type)` | 로컬 파일을 key 위치에 저장 |
| `get(key, path)` | key 객체를 로컬 path로 내려받기. 없으면 `MediaObjectNotFound` |
| `delete(keys)` | 지정한 객체만 삭제. S3는 1000개 단위로 나눠 요청 |
| `delete_prefix(prefix)` | prefix(`/`로 끝남) 아래 객체 모두 삭제 |
| `exists(key)` | 객체 존재 여부. 권한·네트워크 오류는 숨기지 않고 예외로 올림 |
| `url(key, method)` | 브라우저용 서명 URL. 로컬은 `None`을 돌려 API가 파일을 직접 응답 |

모든 키는 상대 경로만 허용한다(`..`·절대 경로 거부). 메서드는 blocking I/O라서 `media.py`가 `asyncio.to_thread`로 호출한다.

### 백엔드 선택

| 환경변수 | 값 | 동작 |
|----------|----|------|
| `MEDIA_STORAGE` | `local` (기본) | `LocalStorage`, 루트는 `LOCAL_STORAGE_ROOT` 또는 `backend/uploads/` |
| `MEDIA_STORAGE` | `s3` | `S3Storage`, 버킷은 영상에 기록된 값 우선, 없으면 `S3_BUCKET` |
| `S3_ENDPOINT_URL` | 예: `http://minio:9000` | S3 호환 저장소 사용. 경로 방식 주소, `AWS_PROFILE` 무시, SSE 생략 |
| `S3_PUBLIC_ENDPOINT_URL` | 예: `http://localhost:9000` | 썸네일 서명 URL의 주소. 컨테이너 내부 주소와 브라우저 주소가 다를 때 사용 |
| `WORK_DIR` | 기본 `/tmp/vidsearch/work` | 분석 중간 파일용 임시 작업 폴더 루트 |

### 무엇을 저장하는가

| 데이터 | local | s3 | 이유 |
|--------|-------|----|------|
| 원본 영상 | 저장 안 함 (분석 후 삭제) | `source.<ext>` | SQS Worker는 API와 디스크를 공유하지 않아 S3로만 원본을 받는다 |
| 썸네일 | `images/{video_id}.jpg` | `thumbnail.jpg` | 라이브러리 화면 표시 |
| 메타데이터·전사 | `users/.../artifacts/` | `artifacts/` | 재처리·내보내기용 파생 데이터 |
| 오디오 청크 | 저장 안 함 | 저장 안 함 | 전사가 끝나면 쓸모없는 중간 파일 |

- 전사 텍스트와 요약은 DB(`segments`, `summaries`)가 원본이다. `artifacts/` 저장이 실패해도 분석은 성공으로 두고 경고 로그만 남긴다.
- 원본·썸네일 키는 DB(`source_object_key`, `thumbnail_object_key`)에 기록하고, `artifacts/`는 `users/{user_id}/videos/{video_id}/artifacts/` 규칙으로 찾는다.
- 영상 삭제 시 원본·썸네일·`artifacts/`를 먼저 지우고, 성공한 뒤에 DB 레코드를 지운다.

### 로컬 실행 구성 (`docker-compose.yml`)

`db`(pgvector/pgvector:pg18) → `migrate`(alembic) / `minio` → `minio-init`(버킷 생성) → `api` → `web`(nginx, `/api` 프록시) 순서로 healthcheck와 `depends_on`을 걸어 `docker compose up` 한 번으로 실행된다. API 컨테이너는 `MEDIA_STORAGE=s3`와 MinIO를 사용한다.

## 의도한 처리 흐름

목표 end-to-end 흐름은 다음과 같다.

1. 사용자가 영상을 업로드하거나 클라우드 저장소 참조를 등록한다.
2. API가 소스 위치를 등록하고 작업 항목을 만든다.
3. Worker가 메타데이터, 썸네일, 오디오를 추출한다.
4. Worker가 전사, 요약, 키워드를 생성한다.
5. 시스템이 구조화된 결과를 데이터베이스에 저장한다.
6. Frontend가 이를 검색, 타임스탬프 탐색, 클립 선택, 클립 라이브러리 생성/편집에 사용한다.

## 데이터베이스 설계

PostgreSQL + SQLAlchemy (async) + Alembic을 사용한다.

### 테이블 구조

**videos**

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | UUID PK | 고유 식별자 |
| folder_id | UUID FK nullable | VidSearch 내부 폴더 참조 |
| filename | TEXT | 원본 파일명 |
| filesize | BIGINT | 파일 크기 (bytes) |
| status | TEXT | uploading / extracting / transcribing / completed / error |
| error | TEXT | 에러 메시지 |
| language | TEXT | 전사 언어 (업로드 시 입력) |
| prompt | TEXT | 전사 힌트 (업로드 시 입력) |
| full_text | TEXT | 전체 전사 텍스트 |
| thumbnail_url | TEXT | 썸네일 경로 |
| source_path | TEXT | 로컬 원본 경로 (참조용) |
| source_url | TEXT | 클라우드 원본 경로/URL |
| source_cloud | TEXT | 클라우드 종류 (`dropbox`, `google_drive`, 향후 `vimeo` 등) |
| duration | FLOAT | 재생 시간 (초) |
| codec | TEXT | 비디오 코덱 |
| width | INT | 해상도 가로 |
| height | INT | 해상도 세로 |
| has_audio | BOOL | 오디오 트랙 존재 여부 |
| created_at | TIMESTAMP | 생성 시각 |
| updated_at | TIMESTAMP | 수정 시각 |

- `source_cloud IS NULL` 이면 로컬 업로드, 값이 있으면 클라우드 소스

**folders** (self-referencing tree)

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | UUID PK | 고유 식별자 |
| name | TEXT | 폴더 이름 |
| parent_id | UUID FK nullable | 상위 폴더 참조 |
| sort_order | INT | 정렬 순서 |
| created_at | TIMESTAMP | 생성 시각 |
| updated_at | TIMESTAMP | 수정 시각 |

- Dropbox/Google Drive의 실제 폴더가 아니라 VidSearch 내부 가상 폴더다.
- 폴더 삭제 시 영상/클립 라이브러리는 삭제하지 않고 `folder_id = NULL`로 이동한다.

**segments** (videos 1:N, ON DELETE CASCADE)

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | UUID PK | 고유 식별자 |
| video_id | UUID FK | videos.id 참조 |
| index | INT | 구간 순서 |
| start_time | FLOAT | 시작 시각 (초) |
| end_time | FLOAT | 종료 시각 (초) |
| text | TEXT | 구간 전사 텍스트 |
| keyword | TEXT[] nullable | 세그먼트 단위 키워드 확장용 컬럼, 현재는 미사용 |
| review_status | TEXT | 검수 상태: `auto`(모델 결과) / `edited`(사람이 수정) / `approved`(사람이 승인) |
| reviewed_at | TIMESTAMP nullable | 마지막 검수 시각 |

- 백엔드 검색 API의 핵심 기반
- 추후 pgvector 도입 시 `embedding vector(1536)` 컬럼 추가 예정

**segment_revisions** (segments 1:N, ON DELETE CASCADE)

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | UUID PK | 고유 식별자 |
| segment_id | UUID FK | segments.id 참조 |
| video_id | UUID FK | videos.id 참조 (영상 단위 이력 조회·내보내기용) |
| user_id | UUID FK nullable | 수정한 사용자, 사용자 삭제 시 NULL |
| action | TEXT | `edit` / `approve` / `revert` |
| before_text, after_text | TEXT | 변경 전·후 텍스트 |
| before_status, after_status | TEXT | 변경 전·후 검수 상태 |
| created_at | TIMESTAMP | 변경 시각 |

- 세그먼트의 첫 이력의 `before_text`가 모델이 처음 만든 원문이다. 되돌리기와 JSON 내보내기의 `model_text`에 사용한다.
- 라벨링 도구의 검수 이력처럼, 누가 언제 무엇을 바꿨는지 추적하고 모델 원문과 사람의 수정을 비교할 수 있다.

**summaries** (videos 1:1, ON DELETE CASCADE)

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | UUID PK | 고유 식별자 |
| video_id | UUID FK | videos.id 참조 |
| summary | TEXT | LLM 생성 요약 (최대 5문장) |
| keywords | TEXT[] | LLM 생성 키워드 목록 (최대 10개) |
| mvk | TEXT[] | 가장 중요한 키워드 3개 (Most Valuable Keywords) |
| created_at | TIMESTAMP | 생성 시각 |

**clip_libraries** (folders 1:N, ON DELETE SET NULL)

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | UUID PK | 고유 식별자 |
| folder_id | UUID FK nullable | VidSearch 내부 폴더 참조 |
| title | TEXT | 클립 라이브러리 제목 |
| description | TEXT nullable | 사용자 입력 또는 AI 생성 설명 |
| selection_reason | TEXT nullable | AI가 생성한 클립 선정 이유 |
| keywords | TEXT[] | 클립 라이브러리 키워드 |
| generation_source | TEXT | `manual` 또는 `ai` |
| created_at | TIMESTAMP | 생성 시각 |
| updated_at | TIMESTAMP | 수정 시각 |

- 클립 라이브러리는 여러 영상 구간을 하나의 묶음으로 관리하는 상위 엔터티다.
- 제목, 설명, 선정 이유, 키워드는 상세 화면에서 수정할 수 있다.
- 폴더 이동은 `PATCH /clip-libraries/{library_id}/folder`로 처리한다.

**clip_library_items** (clip_libraries 1:N, videos 1:N)

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | UUID PK | 고유 식별자 |
| library_id | UUID FK | clip_libraries.id 참조 |
| video_id | UUID FK | 원본 videos.id 참조 |
| position | INT | 라이브러리 내부 순서 |
| start_time | FLOAT | 원본 영상 기준 클립 시작 시각 |
| end_time | FLOAT | 원본 영상 기준 클립 종료 시각 |
| transcript_text | TEXT nullable | 선택 구간의 전사 텍스트 |
| created_at | TIMESTAMP | 생성 시각 |

- 실제 파일을 저장하지 않고 원본 영상의 타임스탬프 구간만 참조
- 검색 결과와 영상 상세 전사 결과에서 선택한 구간을 모아 `POST /clip-libraries`로 생성한다.
- 클립 라이브러리 항목은 삭제와 순서 변경을 지원한다.

**clips** (legacy)

- 기존 저장 클립 실험용 테이블과 API는 아직 코드에 남아 있지만, 현재 프론트엔드의 주 사용 흐름은 `clip_libraries`와 `clip_library_items`다.
- 향후 호환성 필요가 없으면 legacy clips API와 테이블을 정리할 수 있다.

**cloud_tokens**

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | UUID PK | 고유 식별자 |
| provider | TEXT | 클라우드 제공자 (`dropbox`, `google_drive`) |
| user_id | UUID FK nullable | 연결한 VidSearch 사용자, provider와 함께 토큰 조회 범위 제한 |
| access_token | TEXT | 현재 access token |
| refresh_token | TEXT | refresh token |
| account_id | TEXT | 클라우드 계정 식별자 |
| account_name | TEXT | 클라우드 표시 이름 |
| created_at | TIMESTAMP | 생성 시각 |
| updated_at | TIMESTAMP | 수정 시각 |

### 확장 계획

- **users / auth_sessions**: Google 사용자와 해시된 세션 토큰을 저장한다. videos, folders, clips, clip_libraries, cloud_tokens는 사용자 FK로 구분하며 API에서 로그인 사용자 소유권을 확인한다. segments, summaries, clip_library_items는 소유권을 검증한 부모 리소스를 통해 접근한다.
- **썸네일**: 공개 정적 마운트 대신 동일 경로의 GET/HEAD API에서 연결 영상의 소유권을 확인한다.
- **pgvector**: `segments`에 `embedding vector(1536)` 컬럼 추가로 의미 기반 검색 지원 (다음 학기)

## 검색 및 클립 설계 방향

현재 검색은 `videos.filename`, `segments.text`, `summaries.keywords`, `summaries.mvk`를 대상으로 PostgreSQL `ILIKE` 매칭으로 동작한다.
추가로 `pg_trgm` 확장과 조회/검색 인덱스를 적용해 기본 문자열 검색의 성능을 보완한다.
검색 결과는 세그먼트 raw list가 아니라 영상별로 그룹핑되며, 각 영상 아래에 매칭된 모든 세그먼트와 키워드를 함께 표시한다.
검색과 목록 조회는 `folder_id` 필터를 지원하며, `folder_id IS NULL` 항목은 `Unfiled`로 다룬다.
검색 결과는 해당 구간의 타임스탬프와 연결되며, 사용자는 원하는 구간을 클립 트레이에 추가할 수 있다.
클립 트레이에 모인 구간은 하나의 클립 라이브러리로 저장된다.
클립 라이브러리는 실제 파일을 저장하지 않고 원본 영상의 위치 정보와 시작/종료 타임스탬프를 참조하며, 구간 전사 텍스트와 AI 생성 메타데이터를 함께 저장한다.

## 설계 원칙

- 오래 걸리는 미디어 처리는 API 요청 경로 밖으로 분리한다.
- asset 식별자는 실제 저장 방식과 분리한다.

## 다음 단계

- pgvector 의미 검색 (`segments`에 `embedding vector(1536)` 컬럼 추가)
- 클립 공유 링크 및 구간 내보내기
- API 레벨 테스트 확장
- 클라우드 저장소 연동 안정화
  - 현재 Dropbox와 Google Drive는 OAuth + 파일 선택 + 분석 시작까지 구현
  - 분석 시에는 임시 다운로드 후 worker에 전달
  - 사용자가 OAuth로 계정 연동 후 파일 선택 → 분석 시작
  - Vimeo는 Video File Access 권한 제약으로 보류
