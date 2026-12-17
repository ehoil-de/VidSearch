# 개발·실행 가이드

[README](../README.md)의 빠른 시작 외에 호스트 개발, 환경변수, 테스트, CLI 실행 방법을 다룬다.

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

기존 DB는 시드니 RDS PostgreSQL로 이전·검증했고 로컬 `.env`의 앱 연결도 전환했다. 구성·백업·복원·데이터 검증·롤백 방법은 [RDS 이전 가이드](rds-migration.md)를 따른다. `DATABASE_SSL_CA`를 지정하면 앱과 Alembic이 서버 인증서·호스트 이름을 검증하며 연결한다. `make dev`는 현재 `.env`를, 아래 데모 컨테이너는 별도 `.env.demo`를 사용한다.

별도 데모 DB와 API·운영 프론트엔드를 컨테이너로 검증하려면 [AWS 포트폴리오 데모 가이드](aws-demo.md)를 따른다. 이 Compose 구성은 기존 DB와 분리된다. 실제 개발 환경의 [RDS 이전](rds-migration.md), [S3 연동](s3-storage.md), [SQS·독립 Worker](sqs-worker.md)는 별도 설정을 사용한다. 현재 [EC2 시연 환경](ec2-deployment.md)은 `make aws-tunnel`을 실행한 뒤 `http://localhost:5173`으로 접속한다. RDS를 비공개로 전환했으므로 이 시연에는 로컬 `make dev`와 `make queue-worker`를 실행하지 않는다.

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
