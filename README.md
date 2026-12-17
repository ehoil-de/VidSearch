# VidSearch

## 프로젝트 개요

영상 콘텐츠의 생산과 소비가 급격히 증가하면서, 영상 데이터를 효율적으로 관리하고 활용하는 것이 중요한 문제로 대두되고 있다.
특히 영상 편집자나 콘텐츠 제작자는 편집 작업 자체보다 푸티지 관리와 필요한 장면을 다시 찾는 과정에서 많은 시간을 소모한다.
기존 도구들(Adobe Premiere, Frame.io, Dropbox 등)은 강력한 편집이나 협업 기능을 제공하지만, 영상 내부 내용을 기반으로 특정 장면을 빠르게 탐색하는 기능은 충분하지 않다.

VidSearch는 이 문제를 해결하기 위해, 영상의 음성을 텍스트와 타임스탬프로 변환하고 이를 기반으로 검색과 클립 관리가 가능한 영상 라이브러리 시스템을 구현하는 것을 목표로 한다.

이 프로젝트는 로컬 비디오 처리와 음성 전사를 중심으로 만든 미디어 데이터 파이프라인이다.
원본 비디오 파일에서 메타데이터와 썸네일을 추출하고, 오디오를 추출한 뒤 Whisper로 전사해 검색 지향 처리에 활용할 수 있는 구조화된 결과를 만드는 흐름에 초점을 둔다.

현재 버전의 프로젝트는 다음에 집중한다.

- Python 기반 로컬 비디오 처리
- AWS S3 원본·썸네일 저장 및 RDS PostgreSQL 연결
- SQS 작업 접수와 별도 분석 Worker, DB 실행권·중복 처리 방지·재시도
- EC2에서 웹·API·Worker 실행, SSM 터널을 통한 도메인 없는 포트폴리오 시연
- Google OAuth 로그인과 세션 쿠키 기반 사용자별 라이브러리 접근 제어
- Dropbox OAuth 기반 클라우드 소스 연결 및 파일 브라우징
- Google Drive OAuth 기반 클라우드 소스 연결 및 파일 브라우징
- `ffprobe` 기반 메타데이터 추출
- `ffmpeg` 기반 오디오 추출(MP3/WAV 선택) 및 썸네일 추출 (5초 시점)
- 긴 영상 대응을 위한 청크 분할 + 병렬 Whisper 전사 (30초 overlap 이음새 처리)
- OpenAI Whisper API 기반 음성 전사 및 구간별 타임스탬프 저장
- GPT-4.1-mini 기반 LLM 분석 — 요약, 키워드, MVK(핵심 키워드 3개) 생성
- 비동기 처리를 지원하는 worker 파이프라인 및 CLI 엔트리포인트
- 영상 업로드 및 분석 상태 폴링을 지원하는 FastAPI 앱
- PostgreSQL 기반 검색 API (`filename`, `segments`, `keywords`, `mvk`)
- VidSearch 내부 가상 폴더 기반 영상/클립 라이브러리 정리 및 이동
- 전사 구간/검색 결과 기반 클립 선택 트레이와 클립 라이브러리 생성/편집 API
- 업로드, 분석 진행, 라이브러리, 검색, 상세 모달을 갖춘 React + Vite 프론트엔드

**이 프로젝트는 현재 진행 중이다.**

---

## 기술 스택 선택 근거

초기 제안 단계에서는 백엔드를 Node.js + TypeScript로 계획했으나, AI 파이프라인 연동 과정에서 Python 기반으로 전환했다.
Python은 OpenAI SDK, Whisper, ffmpeg 연동 등 AI 처리 중심 백엔드에 더 적합한 생태계를 제공하며, FastAPI를 통해 비동기 API 서버도 충분히 구성할 수 있다.
프론트엔드는 React + Vite + TypeScript로 구성하여 백엔드와 언어를 분리하되, UI 레이어는 간결하게 유지한다.

---

## 구현 목록

- 로컬 비디오 파일을 읽는 worker 중심 파이프라인 구현
- `ffprobe`를 사용한 구조화된 비디오 메타데이터 추출
- `ffmpeg`를 사용한 `16 kHz` 모노 오디오 추출 (MP3 32kbps / WAV PCM 선택)
- `ffmpeg`를 사용한 썸네일 이미지 추출 (5초 시점 jpg)
- MP3 80분 / WAV 9분 단위 청크 분할 + 30초 overlap 이음새 처리
- 최대 4개 병렬 Whisper 전사, overlap 구간 문장 경계 기반 병합
- OpenAI Whisper API를 사용한 음성 전사 및 구간별 타임스탬프 DB 저장
- GPT-4.1-mini 기반 LLM 분석 — 요약(최대 5문장), 키워드(최대 10개), MVK(핵심 키워드 3개) 생성
- async 함수 기반 worker 파이프라인 리팩터링 (CLI 래퍼 유지)
- PostgreSQL + SQLAlchemy (async) + Alembic 기반 영속 데이터베이스 구축
- `POST /videos/analyze` — 파일 업로드 및 백그라운드 분석 시작 (오디오 형식, 언어, 분석 언어, 힌트, 메모 포함)
- `GET /videos/{video_id}/status` — 분석 상태 폴링
- `GET /videos` — 분석 완료 영상 목록 조회
- `GET /search` — 파일명, 세그먼트, 키워드, MVK 기반 DB 검색
- `GET /folders` / `POST /folders` / `PATCH /folders/{folder_id}` / `DELETE /folders/{folder_id}` — VidSearch 내부 폴더 관리
- `PATCH /videos/{video_id}/folder` / `PATCH /clip-libraries/{library_id}/folder` — 영상/클립 라이브러리 폴더 이동
- `DELETE /videos/{video_id}` — 영상 및 연관 데이터 삭제
- `GET /images/{filename}` — 로그인 사용자 소유 영상의 썸네일 서빙 (HEAD 지원)
- `GET /auth/dropbox/connect` / `callback` / `status` / `disconnect` — Dropbox OAuth 연결 관리
- `GET /dropbox/files` — Dropbox 폴더 및 영상 파일 목록 조회
- `POST /dropbox/analyze` — Dropbox 영상 선택 후 백그라운드 분석 시작
- `GET /auth/google-drive/connect` / `callback` / `status` / `disconnect` — Google Drive OAuth 연결 관리
- `GET /google-drive/files` — Google Drive 폴더 및 영상 파일 목록 조회
- `POST /google-drive/analyze` — Google Drive 영상 선택 후 백그라운드 분석 시작
- `GET /clip-libraries` / `POST /clip-libraries` / `PATCH /clip-libraries/{library_id}` / `DELETE /clip-libraries/{library_id}` — 클립 라이브러리 조회, 생성, 수정, 삭제
- `DELETE /clip-libraries/{library_id}/items/{item_id}` / `PATCH /clip-libraries/{library_id}/items/order` — 클립 라이브러리 내부 클립 제거 및 순서 변경
- CORS 설정 (`http://localhost:5173`)
- 업로드 전 오디오 형식/전사 언어/분석 언어/힌트/메모 입력 모달 구현
- 영상 업로드 및 분석 진행률 표시 프론트엔드 구현
- Dropbox 파일 브라우저 및 영상 선택 모달 구현
- 분석 완료 영상 라이브러리 및 DB 기반 검색 구현
- 폴더 생성, 폴더별 필터링, 업로드/클라우드 분석/클립 라이브러리 생성 시 폴더 선택 구현
- 검색 결과를 영상별로 그룹핑하고, 매칭된 모든 세그먼트와 키워드 표시
- 영상 카드에 MVK 키워드 표시 및 AI 요약 팝오버 구현
- 영상 상세 모달 (AI 요약, 키워드, MVK, 세그먼트 타임스탬프, 메타데이터, 전체 텍스트, 썸네일) 구현
- 영상 상세 모달과 검색 결과에서 세그먼트 기반 클립 선택, 클립 트레이, 클립 라이브러리 생성 구현
- 클립 라이브러리 상세 화면, 제목/설명/선정 이유/키워드 수정, 내부 클립 제거 및 순서 변경 구현
- 영상 삭제 확인 다이얼로그 구현
- 로컬 업로드 스트리밍 저장 (1MB 청크)
- 삭제 시 DB 레코드 + 썸네일 정리, 분석 완료 후 임시 오디오/메타데이터/전사 파일 정리
- `pg_trgm` + 조회/검색 인덱스 추가
- backend `unittest` 기반 테스트 추가
- `make dev` / `make install` / `make test` 포함 Makefile 정비

---

## 파이프라인 흐름

> 로컬 비디오 파일 업로드, Dropbox 경로 선택 또는 Google Drive 파일 선택
> -> `ffprobe` 메타데이터 추출
> -> `ffmpeg` 썸네일 추출 (5초 시점)
> -> `ffmpeg` 오디오 추출 (MP3 32kbps mono or WAV PCM)
> -> 긴 영상: MP3 80분 / WAV 9분 단위 청크 분할 (30초 overlap)
> -> 최대 4개 병렬 Whisper 전사 + overlap 구간 문장 경계 기반 병합
> -> GPT-4.1-mini LLM 분석 (요약, 키워드, MVK)
> -> PostgreSQL DB 저장 (videos, segments, summaries, cloud_tokens)
> -> 검색 API (`filename`, `segments`, `keywords`, `mvk`)
> -> 전사 구간/검색 결과에서 클립 선택
> -> 클립 라이브러리 생성 및 편집 (clip_libraries, clip_library_items)
> -> API 응답 (thumbnail_url, segments, metadata, summary, keywords, mvk)

---

## 현재 시스템 설계

**Worker 파이프라인**

- `analyze_video()` async 함수가 메타데이터 추출 → 썸네일 추출 → 오디오 추출 → 청크 분할 → 병렬 전사 → LLM 분석을 순서대로 수행한다.
- blocking I/O는 `run_in_executor`로 감싸 이벤트 루프를 블로킹하지 않는다.
- 오디오 청크는 최대 4개씩 동시에 Whisper에 전송하고, overlap 구간에서 문장 경계를 찾아 자연스럽게 병합한다.
- CLI 실행 시 `main()`이 `asyncio.run()`으로 해당 함수를 호출하는 래퍼 역할을 한다.

**API 서버**

- `POST /videos/analyze`는 파일 저장 후 `video_id`를 반환한다. `TASK_QUEUE=sqs`에서는 DB에 옵션·작업을 저장하고 SQS에 ID를 전송해 별도 Worker가 분석한다. 기본 예시의 `background` 모드는 기존 `BackgroundTasks`를 유지한다.
- 로컬 업로드는 메모리 전체 적재 대신 1MB 청크 단위로 `/tmp/vidsearch`에 스트리밍 저장한다.
- `POST /dropbox/analyze`는 Dropbox 경로를 받아 임시 다운로드 후 동일한 worker 파이프라인으로 분석한다.
- `POST /google-drive/analyze`는 Google Drive 파일 ID를 받아 임시 다운로드 후 동일한 worker 파이프라인으로 분석한다.
- Dropbox OAuth 토큰은 `cloud_tokens` 테이블에 저장하고, `GET /dropbox/files`로 영상 파일 목록을 조회한다.
- Google Drive OAuth 토큰은 `cloud_tokens` 테이블에 저장하고, `GET /google-drive/files`로 영상 파일 목록을 조회한다.
- 분석 상태와 결과는 PostgreSQL에 저장된다. 서버 재시작 후에도 유지된다.
- `DELETE /videos/{video_id}`는 소유권 확인 후 기록된 S3 원본·썸네일과 DB 레코드를 정리한다. S3 삭제 실패 시 DB를 유지해 재시도할 수 있다.
- `/images/{filename}`은 소유권을 확인한 뒤 S3 썸네일로 60초 서명 URL을 발급해 이동시킨다. S3 경로가 없는 로컬 썸네일은 `backend/uploads/images/`에서 제공한다.

**저장 계층 (`backend/storage/`)**

- API·Worker는 파일 경로를 직접 다루지 않고 공통 인터페이스 `Storage`(`put` / `get` / `delete` / `delete_prefix` / `exists` / `url`)만 호출한다.
- `MEDIA_STORAGE=local`(기본)은 `LocalStorage`로 `backend/uploads/` 아래에, `MEDIA_STORAGE=s3`는 `S3Storage`(boto3)로 AWS S3에 저장한다. `S3_ENDPOINT_URL`을 지정하면 같은 코드로 MinIO 등 S3 호환 저장소를 사용한다.
- 분석 중 생기는 오디오 청크 등 중간 파일은 영상별 임시 작업 폴더(`WORK_DIR`, 기본 `/tmp/vidsearch/work/<id>`)에서 만들고, 끝나면 폴더째 지운다.
- 보관 대상은 다시 쓸 가치가 있는 파생 데이터다: 썸네일, 메타데이터(`metadata.json`), 전사 결과(`transcript.txt`, `segments.json`). 오디오 청크는 보관하지 않는다.
- `MEDIA_STORAGE=s3`에서는 원본 영상도 보관한다. API와 SQS Worker가 서로 다른 컨테이너에서 실행되므로 Worker가 원본을 내려받는 통로가 S3뿐이기 때문이다.
- 객체 키는 서버가 `users/{user_id}/videos/{video_id}/...`로 만들고, DB에 기록된 키도 같은 영상의 경로인지 확인한 뒤에만 읽기·서명·삭제한다.
- 영상을 삭제하면 원본·썸네일과 `artifacts/` 아래 파일을 함께 지운다. 저장소 삭제가 실패하면 DB 레코드를 남겨 다시 시도할 수 있다.

```text
users/{user_id}/videos/{video_id}/
├── source.mp4              # 원본 (s3 모드)
├── thumbnail.jpg           # 썸네일 (s3 모드, 로컬은 images/{video_id}.jpg)
└── artifacts/
    ├── metadata.json       # ffprobe 메타데이터
    ├── transcript.txt      # 병합된 전사 텍스트
    └── segments.json       # 타임스탬프별 전사 구간
```

**프론트엔드**

- 업로드 후 2초 간격으로 `/videos/{video_id}/status`를 폴링한다.
- 완료 시 영상 라이브러리에 썸네일과 함께 카드가 추가된다.
- 로컬 업로드와 Dropbox/Google Drive 선택을 동일한 업로드 플로우로 묶는다.
- 검색어가 비어 있으면 `/videos`, 검색어가 있으면 `/search`를 호출한다.
- 검색 결과는 영상별로 그룹핑되며, 매칭된 모든 세그먼트와 키워드를 함께 표시한다.
- 상세 모달과 검색 결과에서 선택한 구간은 클립 트레이에 모이고, 사용자는 이를 하나의 클립 라이브러리로 저장할 수 있다.
- 상세 모달의 전사 결과에서 구간별로 수정·승인·되돌리기를 하고, 검수 진행률을 확인하며, SRT·VTT·JSON으로 내보낼 수 있다.

**전사 검수·내보내기 (`backend/api/review.py`)**

- Whisper·LLM이 만든 세그먼트를 자동 라벨(`auto`)로 보고, 사람이 수정(`edited`)하거나 승인(`approved`)하는 검수 흐름이다.
- 수정·승인·되돌리기는 `segment_revisions`에 이전·이후 값, 수정자, 시각으로 남는다. 되돌리기는 이 이력의 첫 값(모델 원문)을 사용한다.
- 편집을 시작할 때 본 텍스트(`base_text`)를 함께 보내, 그 사이 다른 곳에서 바뀌었으면 덮어쓰지 않고 `409`를 반환한다.
- 텍스트를 고치면 `full_text`와 의미 검색 문서를 같은 트랜잭션에서 갱신해, 검색 결과에도 바로 반영된다.
- 내보내기는 자막(SRT·VTT)과 학습용 JSON 데이터셋(`vidsearch.transcript.v1`)을 지원한다. JSON에는 검수 상태와 모델 원문(`model_text`)을 함께 담고, `approved_only=true`로 승인된 구간만 뽑을 수 있다.

![전사 검수 화면](docs/images/transcript-review.png)
- 클립 라이브러리 상세 화면에서는 포함된 클립, 원본 영상, 저장 위치, 타임스탬프, 구간 전사 텍스트를 확인하고 원본 영상의 해당 전사 위치로 이동할 수 있다.

---

## 프로젝트 구조

- `backend/worker/worker.py`: async 파이프라인 함수 및 CLI 엔트리포인트
- `backend/worker/services/media.py`: 메타데이터 추출, 오디오 추출/청크 분할, 썸네일 추출 로직
- `backend/worker/services/transcription.py`: OpenAI Whisper 전사 로직
- `backend/worker/services/analysis.py`: GPT-4.1-mini 기반 요약/키워드/MVK 분석 로직
- `backend/storage/base.py`: 저장소 공통 인터페이스(`Storage`)와 경로 검증
- `backend/storage/local.py`, `backend/storage/s3.py`: 로컬 파일 저장소와 S3·MinIO 저장소 구현
- `backend/storage/media.py`: 영상 단위 저장 규칙 (원본·썸네일·분석 결과 저장, 서명 URL, 삭제)
- `backend/worker/services/queue.py`: SQS 메시지 전송·수신·삭제·숨김 시간 갱신
- `backend/worker/job_state.py`: 작업 저장·재전송·실행권 획득·중단 복구
- `backend/worker/jobs.py`, `backend/worker/consumer.py`: 독립 영상 분석과 SQS Worker 엔트리포인트
- `backend/api/main.py`: FastAPI 앱 (업로드, 상태 폴링, 목록 조회, 검색, 클립 라이브러리, 삭제, 썸네일 서빙)
- `backend/api/auth.py`: Google 로그인, 세션 조회·로그아웃, 공통 인증 및 클라우드 OAuth state 검증
- `backend/api/dropbox.py`: Dropbox OAuth, 파일 브라우징, Dropbox 분석 시작 API
- `backend/api/google_drive.py`: Google Drive OAuth, 파일 브라우징, Google Drive 분석 시작 API
- `backend/api/review.py`: 전사 세그먼트 검수(수정·승인·되돌리기·이력)와 SRT·VTT·JSON 내보내기 API
- `backend/db/models.py`: SQLAlchemy ORM 모델 (User, AuthSession, Video, Segment, SegmentRevision, Summary, Folder, ClipLibrary, ClipLibraryItem, CloudToken)
- `backend/db/database.py`: 비동기 DB 엔진 및 세션 설정
- `backend/alembic/`: Alembic 마이그레이션 파일
- `backend/tests/`: backend `unittest` 테스트
- `backend/test_report.py`: 실제 테스트 결과 기반 HTML·JSON·로그 보고서 생성
- `alembic.ini`: Alembic 설정
- `docker-compose.yml`: 로컬 전체 실행 구성 (PostgreSQL+pgvector, MinIO, 마이그레이션, API, 웹)
- `.env.example`: 환경변수 예시
- `backend/uploads/videos/`: Worker CLI용 입력 비디오 파일 위치
- `backend/uploads/`: `MEDIA_STORAGE=local`의 저장소 루트. `images/`에 썸네일, `users/.../artifacts/`에 메타데이터·전사 결과를 둔다.
- `backend/requirements.txt`: backend Python 의존성
- `frontend/`: React + Vite 프론트엔드
- `frontend/src/app/components/DropboxBrowser.tsx`: Dropbox 파일 탐색 다이얼로그
- `frontend/src/app/components/GoogleDriveBrowser.tsx`: Google Drive 파일 탐색 다이얼로그
- `docs/api.md`: API 명세
- `docs/s3-storage.md`: S3 설정, 이관 및 실제 검증 절차
- `docs/sqs-worker.md`: SQS 설정, Worker 실행, 재시도 및 실제 검증 절차
- `docs/ec2-deployment.md`: EC2 시연 접속, 비공개 RDS, 배포·중지·비용 기록
- `docs/pipeline.md`: 현재 파이프라인 개요 (한국어)
- `docs/architecture.md`: 현재 상태와 목표 아키텍처 개요 (한국어)
- `docs/en/`: 영문 문서

---

## 한계

- 현재 클라우드 연동은 Dropbox와 Google Drive가 구현되어 있고, Vimeo는 Video File Access 제약 때문에 보류 상태다.
- Dropbox/Google Drive 분석은 클라우드 파일을 직접 스트리밍 처리하지 않고 `/tmp/vidsearch`로 임시 다운로드한 뒤 worker에 전달한다.
- 검색은 PostgreSQL `ILIKE` 기반 문자열 검색이며, 의미 기반 검색(pgvector)이나 랭킹 고도화는 아직 없다.
- 영상·폴더·클립·클립 라이브러리·클라우드 토큰은 사용자별로 분리된다. 기존 `user_id IS NULL` 데이터는 자동 재할당하지 않아 로그인 사용자에게 표시되지 않는다.
- 쿠키는 로컬 개발용 설정이며, 운영 HTTPS 배포 시 Secure 설정과 OAuth 콜백 URL을 조정해야 한다.
- 클립 라이브러리는 원본 영상의 타임스탬프 구간을 참조하는 메타데이터 중심 기능이며, 공유 링크와 실제 영상 구간 내보내기는 아직 없다. 전사 텍스트 내보내기(SRT·VTT·JSON)는 지원한다.
- legacy `clips` API와 테이블은 호환성/정리 전 단계로 남아 있지만, 현재 프론트엔드의 주 흐름은 `clip_libraries` 기반이다.

---

## 향후 개선 방향

- 검색 랭킹 개선 및 pgvector 기반 의미 검색 추가
- 클라우드 기반 미디어 소스 안정화 및 권한 범위 축소
- 클립 공유 링크 및 영상 구간 내보내기 기능 구현

---

## 실행 방법

### 빠른 시작: Docker Compose

Docker만 있으면 DB(PostgreSQL + pgvector), MinIO, API, 웹을 한 번에 실행할 수 있다. ffmpeg은 API 이미지에 포함되어 있다.

```bash
cp .env.example .env   # OPENAI_API_KEY, Google 로그인 값을 채운다
make up                # = docker compose up -d --build
```

| 주소 | 용도 |
|------|------|
| http://localhost:5173 | 웹 (`/api`는 API로 전달) |
| http://localhost:8000 | API |
| http://localhost:9001 | MinIO 콘솔 (`MINIO_ROOT_USER` / `MINIO_ROOT_PASSWORD`) |

- Compose 안의 API는 항상 `MEDIA_STORAGE=s3` + MinIO(`S3_ENDPOINT_URL=http://minio:9000`)를 쓴다. 버킷은 `minio-init`이 자동으로 만든다.
- 썸네일 서명 URL은 브라우저가 접근할 수 있도록 `S3_PUBLIC_ENDPOINT_URL`(기본 `http://localhost:9000`)로 만든다.
- DB 마이그레이션은 `migrate` 서비스가 API 시작 전에 실행한다.
- 공식 `minio/minio` 이미지 배포가 중단되어 같은 소스로 빌드한 `pgsty/minio` 이미지를 사용한다.
- 중지는 `make down`, 로그는 `make logs`. 데이터는 `db_data`, `minio_data` 볼륨에 남는다.
- `make dev`와 웹 컨테이너는 둘 다 5173 포트를 쓰므로 동시에 실행하지 않는다.

아래는 호스트에서 직접 개발 서버를 띄우는 방법이다.

### 1. 의존성 설치

```bash
make install
```

backend Python 패키지와 frontend Node 패키지를 한 번에 설치한다.

### 2. 시스템 도구 설치 확인

worker는 아래 도구에 의존한다.

- `ffprobe`
- `ffmpeg`

두 바이너리 모두 `PATH`에서 실행 가능해야 한다.

### 3. 환경변수 설정

`.env.example`을 참고해 `.env` 파일을 생성한다.

```
OPENAI_API_KEY=sk-...
POSTGRES_USER=your_db_user
POSTGRES_PASSWORD=your_db_password
POSTGRES_DB=vidsearch_db
DATABASE_URL=postgresql+asyncpg://your_db_user:your_db_password@localhost/vidsearch_db
Dropbox_App_Key=...
Dropbox_App_Secret=...
DROPBOX_REDIRECT_URI=http://localhost:5173/api/auth/dropbox/callback
GOOGLE_AUTH_CLIENT_ID=...
GOOGLE_AUTH_CLIENT_SECRET=...
GOOGLE_AUTH_REDIRECT_URI=http://localhost:5173/api/auth/google/callback
GOOGLE_DRIVE_CLIENT_ID=...
GOOGLE_DRIVE_CLIENT_SECRET=...
GOOGLE_REDIRECT_URI=http://localhost:5173/api/auth/google-drive/callback
FRONTEND_URL=http://localhost:5173
```

Google 로그인에는 `http://localhost:5173/api/auth/google/callback`, Google Drive에는 `http://localhost:5173/api/auth/google-drive/callback`, Dropbox에는 `http://localhost:5173/api/auth/dropbox/callback`을 redirect URI로 등록한다. 개발 환경에서는 Vite가 `/api` 요청을 백엔드로 전달하므로 로그인과 클라우드 연결을 `localhost:5173`에서 시작한다. 로그인과 Drive 자격 증명은 각각 별도 환경변수로 설정한다.

Google Drive OAuth 앱에는 Drive API를 활성화해야 한다. 현재 구현은 `https://www.googleapis.com/auth/drive.readonly` scope를 사용하며, Drive에 저장된 영상 blob 파일을 `files.get` + `alt=media` 방식으로 임시 다운로드한다. 클라우드 연결은 VidSearch 로그인 후 시작하며, 콜백에서 사용자와 OAuth state를 확인한다.

PostgreSQL만 Docker로 띄우고 API·프론트는 호스트에서 실행할 수 있다.

```bash
docker compose up -d db
```

호스트 실행에서도 MinIO를 쓰려면 `docker compose up -d minio minio-init` 후 `.env`에 `MEDIA_STORAGE=s3`, `S3_BUCKET=vidsearch`, `S3_ENDPOINT_URL=http://localhost:9000`, `AWS_ACCESS_KEY_ID`/`AWS_SECRET_ACCESS_KEY`(MinIO 계정)를 지정한다.

스키마가 최신이어야 하므로 Alembic 마이그레이션도 적용해야 한다.

```bash
backend/.venv/bin/alembic upgrade head
```

### 4. 개발 서버 실행

```bash
make dev
```

백엔드(`localhost:8000`)와 프론트엔드(`localhost:5173`)를 동시에 실행한다.

### 5. 테스트 및 검증

```bash
make test
```

세부 실행:

```bash
make test-backend   # backend unittest
make test-frontend  # frontend lint + build
```

테스트 결과를 자료로 저장하려면 아래 명령을 실행한다.

```bash
make test-backend-report
```

실제 테스트 실행 후 `reports/backend/index.html`(시각화 보고서), `results.json`(테스트별 결과), `test-output.log`(실행 로그)가 생성된다. HTML 파일은 브라우저에서 열어 상태별 필터·검색을 사용할 수 있으며, 인쇄 버튼으로 PDF 저장도 가능하다. 실패 시에도 보고서를 생성하고 명령은 실패 코드로 종료한다. 실행할 때마다 같은 경로의 결과를 갱신하며, 생성 파일은 Git에서 제외한다. 보고서의 통과율은 코드 커버리지가 아니다.

각 테스트 함수의 첫 줄 docstring에 적힌 한국어 설명이 HTML 결과 행, JSON의 `description`, 터미널과 실행 로그에 함께 표시된다. HTML 검색은 테스트 이름과 설명을 모두 대상으로 한다.

### 데모 컨테이너 및 AWS 이전 준비

기존 DB는 시드니 RDS PostgreSQL로 이전·검증했고 로컬 `.env`의 앱 연결도 전환했다. 구성·백업·복원·데이터 검증·롤백 방법은 [RDS 이전 가이드](docs/rds-migration.md)를 따른다. `DATABASE_SSL_CA`를 지정하면 앱과 Alembic이 서버 인증서·호스트 이름을 검증하며 연결한다. `make dev`는 현재 `.env`를, 아래 데모 컨테이너는 별도 `.env.demo`를 사용한다.

별도 데모 DB와 API·운영 프론트엔드를 컨테이너로 검증하려면 [AWS 포트폴리오 데모 가이드](docs/aws-demo.md)를 따른다. 이 Compose 구성은 기존 DB와 분리된다. 실제 개발 환경의 [RDS 이전](docs/rds-migration.md), [S3 연동](docs/s3-storage.md), [SQS·독립 Worker](docs/sqs-worker.md)는 별도 설정을 사용한다. 현재 [EC2 시연 환경](docs/ec2-deployment.md)은 `make aws-tunnel`을 실행한 뒤 `http://localhost:5173`으로 접속한다. RDS를 비공개로 전환했으므로 이 시연에는 로컬 `make dev`와 `make queue-worker`를 실행하지 않는다.

### 6. Worker CLI 실행 (선택)

```bash
make run-sample_vid.mp4                    # 메타데이터 + 오디오 + 썸네일 추출
make transcribe-sample_vid.mp4             # + 전사 (기본 영어)
make transcribe-sample_vid.mp4 LANGUAGE=ko # + 전사 (한국어)
```

영상 파일은 `backend/uploads/videos/` 아래에 두면 된다.

### 직접 실행

```bash
python -m backend.worker.worker backend/uploads/videos/video.mp4
python -m backend.worker.worker backend/uploads/videos/video.mp4 --transcribe
python -m backend.worker.worker backend/uploads/videos/video.mp4 --transcribe --language ko
```

Worker CLI는 결과 파일을 작업 폴더(`--work-dir`, 기본 `/tmp/vidsearch/work/<영상 이름>/`)에 남긴다. API 분석 흐름에서는 보관할 결과만 저장 계층으로 옮기고 작업 폴더를 지운다.

- 전사 텍스트: `<work-dir>/transcripts/txt/<영상 이름>/merged.txt`
- 구간별 타임스탬프: `<work-dir>/transcripts/segments/<영상 이름>/merged.segments.json`

---
