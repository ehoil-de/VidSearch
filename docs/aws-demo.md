# AWS 포트폴리오 데모 준비

## 목표와 현재 단계

AWS 프로필 `vidsearch`, 도메인 없이 본인이 시연하는 구성을 목표로 한다. 계정·MFA·비용 알림·작업용 사용자·CLI 인증은 사용자 확인 기준으로 준비됐다. 당초 서울 리전을 계획했으나 실제 계정의 조직 정책으로 차단되어, 사용자가 시드니(`ap-southeast-2`) 진행을 선택했다. AWS 명령에는 시드니 리전을 명시한다.

시드니 RDS로 기존 데이터를 이전하고 비공개 S3·SQS·DLQ와 독립 Worker를 연결했다. API·웹·Worker는 EC2 한 대에 배포했고, RDS를 비공개로 전환해 앱 보안 그룹에서만 연결하도록 설정했다. 상세 결과는 [RDS 이전 기록](rds-migration.md), [S3 연동 기록](s3-storage.md), [SQS·독립 Worker](sqs-worker.md), [EC2 배포 기록](ec2-deployment.md)을 따른다. 현재 시연 접속은 `make aws-tunnel` 후 `http://localhost:5173`이다.

## 파일 구성

| 파일 | 역할 |
|------|------|
| `backend/Dockerfile` | Python 3.12, ffmpeg·ffprobe, 비루트 사용자, 단일 API 프로세스 |
| `frontend/Dockerfile` | Node 22에서 운영 빌드 후 Nginx로 정적 파일 제공 |
| `deploy/nginx.conf` | `/api/` 프록시, 소유권 검사 API를 통한 `/images/` 제공, 업로드 스트리밍 |
| `compose.demo.yml` | 독립 PostgreSQL 18, 일회성 마이그레이션, API·웹 컨테이너 |
| `.env.demo.example` | 데모 전용 환경변수 예시 |
| `.dockerignore` | 비밀정보·AWS 자격 증명·개발 의존성·업로드 파일의 이미지 포함 방지 |
| `deploy/s3-template.json` | 비공개·암호화·HTTPS 필수 S3 버킷 |
| `deploy/s3_migrate_thumbnails.py` | 기존 소유자 있는 썸네일 복사 및 해시 검증 |
| `deploy/s3_smoke.py` | 실제 RDS·S3·FFmpeg 업로드부터 삭제까지 검증 |
| `deploy/sqs-template.json` | 작업 큐·DLQ·큐별 HTTPS 정책 |
| `deploy/sqs_smoke.py` | 실제 큐와 별도 Worker의 처리·중복 방지·복구 검증 |
| `compose.aws.yml` | 기존 RDS·S3·SQS를 사용하는 API·웹·Worker 실행 |
| `deploy/ec2-template.json` | EC2·실행 역할·SSM·DB 접근 규칙 |
| `deploy/ec2_deploy.py` | 이미지 패키지, 비공개 배포, SSM 접속·중지·시작 |

`GET /health`는 프로세스 생존 확인용이며 DB·외부 서비스 연결을 검증하지 않는다. DB 시작 확인은 PostgreSQL healthcheck가 담당하며, 마이그레이션이 성공해야 API가 시작된다.

## 로컬 컨테이너 검증

기존 `.env`, 개발 DB 컨테이너와 `vidsearch_pgdata` 볼륨은 사용하지 않는다. `vidsearch-demo` Compose 프로젝트의 새 DB와 볼륨을 사용하므로 기존 데이터가 자동으로 표시되지 않는다.

```bash
cp .env.demo.example .env.demo
```

`.env.demo`에 실제 로그인·클라우드 자격 증명과 OpenAI 키를 입력한다. DB 비밀번호를 바꾸면 `POSTGRES_PASSWORD`와 `DATABASE_URL`의 비밀번호를 함께 맞춘다. 이 단계에서는 URL에 별도 인코딩이 필요하지 않은 영문·숫자 비밀번호를 사용한다. Docker 내부 DB 주소는 `localhost`가 아니라 `db:5432`다.

```bash
make demo-config
make demo-up
```

DB 정상 시작 → Alembic 마이그레이션 완료 → API 정상 시작 → Nginx 시작 순서다. 개발 Vite 서버가 5173 포트를 사용 중이면 해당 서버를 먼저 중지한다.

브라우저에서 `http://localhost:5173`을 연다. 다음 요청으로 프록시와 API 생존 상태를 확인할 수 있다.

```bash
curl http://localhost:5173/api/health
make demo-logs
```

개발용 Google·Drive·Dropbox 콜백 URL을 그대로 사용한다. Google Drive API 활성화와 시연 계정 권한은 별도로 확인한다. Nginx의 업로드 제한은 요청 전체 기준 1GiB이며 실제 시연 영상 크기에 따라 조정한다.

```bash
make demo-down
```

컨테이너를 내려도 데모 DB와 미디어 볼륨은 유지한다. 기존 볼륨을 삭제하는 명령은 자동 실행하지 않는다. 초기 DB 생성 후 환경변수의 DB 비밀번호만 변경하면 기존 DB 사용자 비밀번호가 자동으로 바뀌지는 않는다.

예시 환경변수만 사용해 비밀정보 없이 Compose 구문을 검증할 수도 있다. 이 명령은 컨테이너를 생성하지 않는다.

```bash
make demo-config DEMO_ENV_FILE=.env.demo.example
```

## 도메인 없는 AWS 시연 방식

EC2의 웹 포트를 `127.0.0.1:5173`에만 연결하고 개인 PC에서 `make aws-tunnel`로 SSM 포트 포워딩을 실행한다. 로컬 브라우저 주소는 계속 `http://localhost:5173`이므로 해당 주소를 등록한 OAuth 콜백과 일치한다. EC2의 외부 인바운드 포트는 열지 않는다.

이 방식은 시연자의 PC에 터널이 열려 있는 동안만 사용할 수 있다. 외부 평가자가 직접 들어오는 공개 링크는 제공하지 않는다. 현재 쿠키는 localhost HTTP 데모용이다. 외부 공개 시에는 HTTPS 호스트와 Secure 쿠키 설정을 별도로 준비해야 한다.

## 후속 AWS 작업

1. 시연 계정으로 실제 OAuth 승인·공급자 연결·AI 전사와 검색을 확인하고 시연 자료를 남긴다.
2. pgvector 임베딩 저장·하이브리드 검색을 추가한다. 현재 검색은 기존 문자열 검색이다.

이 Compose 파일은 로컬 PostgreSQL을 포함한 검증용이다. RDS로 이전할 때는 별도 배포 구성에서 로컬 DB 서비스를 제거하고 RDS 접속·TLS·보안 그룹을 적용한다. 기존 AWS 자격 증명 파일을 컨테이너에 복사하지 않고 실행 환경에 맞는 역할을 사용한다.

## 검증 기록

2026-11-17 기준 다음을 실제 실행해 확인했다.

- 예시 환경변수로 Compose 설정 검증 통과
- API·프론트엔드 Docker 이미지 빌드 및 컨테이너 내부 TypeScript/Vite 빌드 통과
- 기존 테스트와 공개 liveness API 검증을 포함한 백엔드 30개 전체 통과, HTML 보고서 갱신
- 별도 임시 PostgreSQL 18에서 Alembic 최신 revision `d0f7a2c8b4e1` 적용 성공
- Nginx 설정 검사, 프론트 페이지 제공, `/api/health`·`/api/auth/me` 프록시 확인
- 비로그인 영상·썸네일 GET/HEAD 요청의 401 차단 확인
- 백엔드 비루트 실행 및 이미지 안에 `.env`·`.aws`가 없는지 확인
- 임시 합성 영상을 사용한 실제 ffprobe 메타데이터·ffmpeg 오디오·썸네일 추출 성공, 외부 AI 호출 없음
- 검증용 컨테이너·네트워크·신규 볼륨 종료 및 삭제 완료, 기존 개발 DB는 사용하지 않음

이후 RDS 이전 시 37개, S3 연동 시 54개, SQS·Worker 연결 시 70개, EC2 런타임 설정 검증을 포함해 74개 백엔드 테스트를 통과했다. 각 단계의 실제 검증 결과와 현재 Alembic revision은 연동 문서를 따른다. 위 초기 Docker 검증과 실제 EC2 배포 기록은 구분한다.

기존 프론트엔드 lockfile의 `npm ci` 감사 결과에는 취약점 경고 18건(낮음 1, 보통 9, 높음 8)이 표시됐다. 이번 컨테이너 준비에서 의존성 버전은 변경하지 않았으며, 외부 공개 전 별도 업데이트와 회귀 검증이 필요하다. 이 기록은 실제 AWS 배포·OAuth 로그인·AI 분석 성공을 의미하지 않는다.
