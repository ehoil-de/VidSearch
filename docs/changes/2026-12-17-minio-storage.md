# MinIO 저장소와 Docker Compose 전체 실행

- 날짜: 2026-12-17
- 브랜치: `feat/minio-storage`

## 개요

로컬에서도 S3 호환 저장소(MinIO)로 실제 운영(AWS S3)과 같은 저장 흐름을 실행할 수 있게 했다.

- 저장 로직이 두 곳에 흩어져 있었다. S3 전용 함수는 `backend/worker/services/storage.py`에 있었고, 로컬 파일은 `main.py`·`dropbox.py`·`google_drive.py`가 경로와 `shutil.rmtree`로 직접 다뤘다.
- 이를 공통 인터페이스로 묶은 저장 계층 `backend/storage/`로 정리했다.
- `docker compose up` 한 번으로 DB·MinIO·API·웹 전체가 실행된다.

## 변경 사항

| 커밋 | 내용 |
|------|------|
| `e835f70` chore | `docker-compose.yml`을 전체 실행 구성으로 바꿈. pgvector 이미지, 일반 named volume, MinIO와 버킷 자동 생성, migrate·api·web 추가. `.env.example`에 MinIO 변수, Makefile에 `up`/`down`/`logs` 추가 |
| `92c9a89` refactor | `backend/storage/` 신설: `base.py`(인터페이스), `local.py`, `s3.py`, `media.py`(영상 단위 규칙). 기존 `worker/services/storage.py`를 옮기고 모든 import 교체 |
| `444c45b` refactor | `main.py`·`dropbox.py`·`google_drive.py`·`jobs.py`의 경로 하드코딩과 `rmtree`를 저장 계층 호출로 교체. 분석 중간 파일은 임시 작업 폴더(`WORK_DIR`)에서 처리. 메타데이터·전사 결과를 `artifacts/`에 보관하고 영상 삭제 시 함께 삭제 |
| `b3ee441` fix | MinIO 엔드포인트 사용 시 `AWS_PROFILE` 무시 (컨테이너에 없는 로컬 프로필 때문에 업로드가 실패하던 문제) |
| `80fede6` test | 저장 계층 단위 테스트 21개 추가 (Local은 임시 폴더, S3는 mock) |
| `3805f2f` docs | README와 `docs/architecture.md`에 저장 계층 구조와 실행법 추가 |

## 설계 결정

### 1. 영상 원본 저장 유지

요청서에는 "원본은 저장하지 않는다"고 되어 있었지만, 현재 코드는 S3 모드에서 원본을 이미 저장하고 있었다.

| 선택지 | 장점 | 단점 |
|--------|------|------|
| **원본 저장 유지 (채택)** | SQS Worker·재시도가 그대로 동작, EC2 구성 변경 없음 | 저장 용량 증가 |
| 원본 저장 중단 | 저장 비용 감소 | `compose.aws.yml`에서 api와 worker가 디스크를 공유하지 않아 Worker가 원본을 받을 통로가 없어지고, EC2 파이프라인이 멈춤 |

근거: `queue.py`는 SQS 사용 시 `MEDIA_STORAGE=s3`를 강제하고, Worker는 `download_source`로 원본을 받는다. "원본 미저장"은 SQS 도입 전 설계로 판단했다.

### 2. 기존 모듈 이전·확장, `MEDIA_STORAGE` 이름 유지

| 선택지 | 장점 | 단점 |
|--------|------|------|
| **기존 모듈 이전 + `MEDIA_STORAGE` 유지 (채택)** | EC2 `runtime.env`, `deploy/aws_runtime.py` 검증, 기존 테스트를 그대로 사용 | 요청서의 변수 이름 `STORAGE_BACKEND`와 다름 |
| 새로 작성 + `STORAGE_BACKEND` | 요청서와 이름 일치 | 9곳 수정과 EC2 재배포가 필요한데 얻는 건 이름뿐 |

### 3. 보관할 파생 데이터 범위

썸네일, `metadata.json`, `transcript.txt`, `segments.json`만 보관하고 오디오 청크는 보관하지 않는다. 전사 결과는 DB가 원본이므로 `artifacts/` 저장이 실패해도 분석은 성공으로 두고 경고 로그만 남긴다.

### 4. MinIO 이미지: `pgsty/minio`

공식 `minio/minio`·`quay.io/minio/minio` 이미지 배포가 중단되어 pull이 실패했다.

| 선택지 | 장점 | 단점 |
|--------|------|------|
| **pgsty/minio (채택)** | MinIO 소스 그대로 빌드, 웹 콘솔과 `mc` 포함 | 공식 배포가 아님 |
| SeaweedFS | 활발히 유지되는 오픈소스 | 설정이 더 필요, MinIO가 아님 |
| Garage | 가벼움 | 키·버킷 초기화 절차가 별도로 필요 |

코드는 S3 API만 쓰므로 나중에 교체해도 `docker-compose.yml`만 바꾸면 된다.

### 5. DB 이미지: `pgvector/pgvector:pg18`

공식 postgres 이미지에 pgvector만 더한 이미지다. 로컬에서도 `SEARCH_MODE=hybrid`를 쓸 수 있다. 기존 `vidsearch_pgdata` 볼륨은 Alpine 이미지로 만든 데이터다. Debian 이미지에 그대로 붙이면 정렬 규칙 차이로 인덱스가 깨질 수 있어서 재사용하지 않고 새 볼륨(`db_data`)을 쓴다.

### 6. 브라우저용 서명 URL 주소 분리

API 컨테이너는 `http://minio:9000`으로 접근하지만 브라우저는 그 주소를 모른다. 그래서 `S3_PUBLIC_ENDPOINT_URL`(기본 `http://localhost:9000`)로 서명하도록 분리했다.

## 검증

- `make test`: backend 115개 통과(기존 94 + 신규 21), frontend lint·build 통과
- MinIO 실측(`docker compose up` 환경):
  - 업로드 → 분석 완료
  - MinIO에 `source.mp4`, `thumbnail.jpg`, `artifacts/metadata.json` 저장 확인
  - `/images/{id}.jpg`가 `localhost:9000` 서명 URL로 307 리디렉션되고 JPEG 수신 확인
  - 영상 삭제 후 MinIO 객체 0개, 임시 작업 폴더 정리 확인

## 영향 범위

- **새 환경변수**: `S3_ENDPOINT_URL`, `S3_PUBLIC_ENDPOINT_URL`, `LOCAL_STORAGE_ROOT`, `WORK_DIR`, `MINIO_ROOT_USER`, `MINIO_ROOT_PASSWORD`, `MINIO_BUCKET`
- **로컬 모드**: 썸네일 경로·URL은 그대로다. 다만 메타데이터·전사 파일을 지우지 않고 `backend/uploads/users/.../artifacts/`에 보관하도록 바뀌었다.
- **EC2**: 설정 변경이 필요 없다. 영상 삭제 시 `artifacts/` 목록 조회에 `s3:ListBucket`이 필요한데, EC2 역할에 이미 있다. 실제 EC2 배포 검증은 하지 않았다.
- **Worker CLI**: 결과 파일 위치가 `backend/uploads/...`에서 `--work-dir`(기본 `/tmp/vidsearch/work/<영상 이름>/`)로 바뀌었다.

## 남은 작업 / 알려진 한계

- 원본 자동 삭제(수명 정책) 미적용: EC2 IAM에 `s3:PutObjectTagging`을 추가하고 `deploy/s3-template.json` 수정이 필요해서 별도 작업으로 분리했다.
- 기존 로컬 DB 데이터가 필요하면 `vidsearch_pgdata` 볼륨에서 `pg_dump`로 옮겨야 한다.
- EC2 실제 배포 후 `make aws-smoke`로 재검증이 필요하다.
