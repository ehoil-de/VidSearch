# Architecture

## TL;DR

- 현재 시스템은 FastAPI 기반 업로드 API와 worker 파이프라인이 연결된 구조다.
- 영상 업로드 → 썸네일/오디오 추출 → 청크 분할 → 병렬 Whisper 전사 → GPT LLM 분석 → PostgreSQL 저장까지 end-to-end로 동작한다.
- 백엔드 검색 API, 클립 저장, 클라우드 연동이 다음 단계다.

## 현재 상태

구현된 구성요소:

- `backend/api/main.py` — 업로드, 분석 상태 폴링, 썸네일 서빙 API
- `backend/worker/worker.py` — async 파이프라인 함수 및 CLI 엔트리포인트
- `backend/worker/services/media.py` — 메타데이터 추출, 오디오 추출/청크 분할, 썸네일 추출
- `backend/worker/services/transcription.py` — Whisper 전사
- `backend/worker/services/analysis.py` — GPT-4.1-mini 기반 요약/키워드/MVK 분석
- `frontend/` — 업로드, 분석 진행, 라이브러리, 검색, 상세 모달, AI 요약 팝오버

현재 아직 없는 것:

- 백엔드 기반 검색 API (현재 프론트엔드 클라이언트 사이드 필터링)
- 클립 저장 및 공유 기능 (DB 모델만 존재)
- 클라우드 저장소 연동

## 목표 아키텍처

의도하는 시스템은 다섯 부분으로 구성된다.

1. API
2. Storage
3. Worker
4. Database
5. Frontend

각 역할은 다음과 같다.

- API는 업로드나 소스 참조를 받고 빠르게 응답한다.
- Storage는 원본 미디어를 보관한다. 영상 파일을 직접 중복 저장하지 않고, 기존 클라우드 저장소의 위치 정보를 참조하는 방식을 적용한다. 지원 예정 클라우드: Dropbox (1차), Vimeo (2차), Google Drive (3차).
- Worker는 시간이 오래 걸리는 미디어 분석을 수행한다.
- Database는 구조화된 결과와 처리 상태를 저장한다.
- Frontend는 검색과 타임스탬프 이동 기능을 제공한다.

## 의도한 처리 흐름

목표 end-to-end 흐름은 다음과 같다.

1. 사용자가 영상을 업로드하거나 클라우드 저장소 참조를 등록한다.
2. API가 소스 위치를 등록하고 작업 항목을 만든다.
3. Worker가 메타데이터, 썸네일, 오디오를 추출한다.
4. Worker가 전사, 요약, 키워드를 생성한다.
5. 시스템이 구조화된 결과를 데이터베이스에 저장한다.
6. Frontend가 이를 검색과 타임스탬프 탐색, 클립 저장 및 공유에 사용한다.

## 데이터베이스 설계

PostgreSQL + SQLAlchemy (async) + Alembic을 사용한다.

### 테이블 구조

**videos**

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | UUID PK | 고유 식별자 |
| filename | TEXT | 원본 파일명 |
| file_size | BIGINT | 파일 크기 (bytes) |
| status | TEXT | uploading / extracting / transcribing / completed / error |
| error | TEXT | 에러 메시지 |
| language | TEXT | 전사 언어 (업로드 시 입력) |
| prompt | TEXT | 전사 힌트 (업로드 시 입력) |
| full_text | TEXT | 전체 전사 텍스트 |
| thumbnail_url | TEXT | 썸네일 경로 |
| source_path | TEXT | 로컬 원본 경로 (참조용) |
| source_url | TEXT | 클라우드 URL (나중에) |
| source_cloud | TEXT | 클라우드 종류 (google_drive / dropbox / s3 등, 나중에) |
| duration | FLOAT | 재생 시간 (초) |
| codec | TEXT | 비디오 코덱 |
| width | INT | 해상도 가로 |
| height | INT | 해상도 세로 |
| has_audio | BOOL | 오디오 트랙 존재 여부 |
| created_at | TIMESTAMP | 생성 시각 |
| updated_at | TIMESTAMP | 수정 시각 |

- `source_cloud IS NULL` 이면 로컬 업로드, 값이 있으면 클라우드 소스

**segments** (videos 1:N, ON DELETE CASCADE)

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | UUID PK | 고유 식별자 |
| video_id | UUID FK | videos.id 참조 |
| index | INT | 구간 순서 |
| start | FLOAT | 시작 시각 (초) |
| end | FLOAT | 종료 시각 (초) |
| text | TEXT | 구간 전사 텍스트 |

- 백엔드 검색 API의 핵심 기반
- 추후 pgvector 도입 시 `embedding vector(1536)` 컬럼 추가 예정

**summaries** (videos 1:1, ON DELETE CASCADE)

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | UUID PK | 고유 식별자 |
| video_id | UUID FK | videos.id 참조 |
| summary | TEXT | LLM 생성 요약 (최대 5문장) |
| keywords | TEXT[] | LLM 생성 키워드 목록 (최대 10개) |
| mvk | TEXT[] | 가장 중요한 키워드 3개 (Most Valuable Keywords) |
| created_at | TIMESTAMP | 생성 시각 |

**clips** (videos 1:N, ON DELETE CASCADE)

| 컬럼 | 타입 | 설명 |
|------|------|------|
| id | UUID PK | 고유 식별자 |
| video_id | UUID FK | videos.id 참조 |
| start | FLOAT | 클립 시작 시각 (초) |
| end | FLOAT | 클립 종료 시각 (초) |
| created_at | TIMESTAMP | 생성 시각 |

- 실제 파일을 저장하지 않고 원본 영상의 타임스탬프 구간만 참조

### 확장 계획

- **users 테이블**: 로그인 기능 추가 시 `videos`에 `user_id FK` 컬럼 추가
- **pgvector**: `segments`에 `embedding vector(1536)` 컬럼 추가로 의미 기반 검색 지원 (다음 학기)

## 검색 및 클립 설계 방향

검색은 `segments` 테이블을 대상으로 키워드 매칭 또는 벡터 유사도로 동작한다.
검색 결과는 해당 구간의 타임스탬프와 연결되며, 사용자는 원하는 구간을 클립으로 저장할 수 있다.
클립은 실제 파일을 저장하지 않고 원본 영상의 위치 정보와 시작/종료 타임스탬프만 참조한다.

## 설계 원칙

- 오래 걸리는 미디어 처리는 API 요청 경로 밖으로 분리한다.
- asset 식별자는 실제 저장 방식과 분리한다.

## 다음 단계

- 백엔드 기반 세그먼트 검색 API
- pgvector 의미 검색 (`segments`에 `embedding vector(1536)` 컬럼 추가)
- 클립 저장 및 공유 기능
- 클라우드 저장소 연동 — Dropbox (1차), Vimeo (2차), Google Drive (3차)
  - 영상 파일을 직접 저장하지 않고 위치 정보(`source_cloud`, `source_url`)만 참조
  - 사용자가 OAuth로 계정 연동 후 파일 선택 → 분석 시작
  - Dropbox: `files_get_temporary_link()`로 비공개 파일도 재생 URL 발급 가능
  - Vimeo: 영상 특화 플랫폼, 자체 스트리밍 URL 및 썸네일 제공
