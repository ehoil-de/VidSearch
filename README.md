# VidSearch

**영상을 수집해 자동으로 라벨링하고, 사람이 검수한 결과를 검색과 데이터셋으로 활용하는 미디어 데이터 파이프라인**

영상 속 특정 장면을 다시 찾으려면 보통 처음부터 돌려 봐야 한다. VidSearch는 영상의 음성을 타임스탬프가 있는 텍스트로 바꿔 검색할 수 있게 한다. 모델이 틀린 부분은 사람이 고치고, 검수한 결과는 자막이나 JSON 데이터셋으로 내보낸다.

![검색, 검수, 내보내기 시연](docs/images/demo.gif)

<sub>로컬 Docker Compose 환경에서 촬영했다. 화면의 전사 문장은 시연용 샘플 데이터다.</sub>

`Python` `FastAPI` `PostgreSQL` `pgvector` `SQLAlchemy` `S3 / MinIO` `SQS` `Docker` `AWS EC2 / RDS` `React` `TypeScript` `Whisper` `GPT-4.1-mini`

## 파이프라인

```mermaid
flowchart LR
    A["수집<br/>업로드 · Dropbox · Google Drive"] --> B["정제<br/>메타데이터 · 썸네일 · 오디오 분할"]
    B --> C["자동 라벨링<br/>Whisper 전사 · LLM 요약과 키워드"]
    C --> D["적재<br/>PostgreSQL · S3 / MinIO"]
    D --> E["검수<br/>수정 · 승인 · 되돌리기"]
    E --> F["활용<br/>검색 · 클립 · SRT / VTT / JSON"]
```

| 단계 | 구현 | 코드 |
|------|------|------|
| 수집 | 1MB 단위 스트리밍 업로드, Dropbox·Google Drive OAuth 연동 | [`backend/api/`](backend/api) |
| 정제 | `ffprobe`·`ffmpeg` 처리, 긴 오디오를 30초씩 겹치게 분할 | [`media.py`](backend/worker/services/media.py) |
| 자동 라벨링 | 최대 4개 병렬 전사 후 문장 경계에서 병합, 요약·키워드 생성 | [`worker.py`](backend/worker/worker.py) |
| 작업 처리 | SQS와 독립 Worker, 실행권·재시도·중복 처리 방지 | [`job_state.py`](backend/worker/job_state.py) |
| 적재 | 로컬 파일, AWS S3, MinIO를 같은 인터페이스로 사용 | [`backend/storage/`](backend/storage) |
| 검수·내보내기 | 변경 이력, 동시 수정 충돌 방지, 자막과 데이터셋 생성, 모델 오류율 측정 | [`review.py`](backend/api/review.py) · [`review_metrics.py`](backend/api/review_metrics.py) |
| 검색 | 키워드 검색(기본), pgvector와 RRF를 쓰는 하이브리드 검색(선택) | [`backend/search/`](backend/search) |

## 시스템 구성

```mermaid
flowchart LR
    U["브라우저"] --> W["Nginx + React"]
    W --> API["FastAPI"]
    API --> DB[("PostgreSQL<br/>+ pgvector")]
    API -->|"원본 저장"| S3[("S3")]
    API -->|"작업 ID"| Q["SQS"]
    Q --> WK["분석 Worker"]
    S3 -->|"원본 다운로드"| WK
    WK --> AI["OpenAI API"]
    WK --> DB
    WK -->|"썸네일 · 분석 결과"| S3
```

위 그림은 AWS 구성이다. 로컬 Docker Compose에서는 S3 대신 MinIO를 쓰고, SQS 없이 API 프로세스가 분석까지 처리한다.

## 문제와 해결

### 1. 큐 메시지가 중복되거나 Worker가 중간에 죽는 경우

SQS는 같은 메시지를 두 번 전달할 수 있고, Worker는 긴 분석 도중 멈출 수 있다.

- 작업 상태를 DB에 저장하고, Worker는 180초짜리 실행권을 얻은 뒤 30초마다 갱신하며 처리한다.
- 결과를 저장하기 직전에 실행권을 다시 확인한다. 실행권을 잃은 Worker는 결과를 저장할 수 없다.
- 이미 끝난 작업의 메시지가 다시 오면 분석을 반복하지 않는다. 실패한 작업은 최대 3번까지만 시도한다.

### 2. 긴 영상은 한 번에 전사할 수 없음

- 오디오를 MP3는 80분, WAV는 9분 이하로 나누고, 각 조각 끝에 다음 조각과 겹치는 30초를 붙인다.
- 최대 4개를 동시에 전사한 뒤, 겹친 구간의 문장 경계에서 이어 붙여 잘림과 중복을 줄인다.

### 3. 저장 코드가 여러 곳에 흩어져 있음

S3 전용 함수와 로컬 경로 처리가 API와 Worker에 섞여 있었다.

- `put`, `get`, `delete`, `delete_prefix`, `exists`, `url`만 가진 인터페이스로 모았다.
- `S3_ENDPOINT_URL`만 지정하면 같은 코드가 AWS S3 대신 MinIO를 사용한다.
- 선택지와 근거: [저장 계층 변경 기록](docs/changes/2026-12-17-minio-storage.md)

### 4. 모델의 라벨을 그대로 믿을 수 없음

- 구간마다 `auto`, `edited`, `approved` 상태를 두고, 변경할 때마다 이전 값과 새 값, 수정자, 시각을 남긴다.
- 편집을 시작할 때 본 값이 현재 값과 다르면 `409`로 거절해 다른 수정을 덮어쓰지 않는다.
- JSON에는 검수한 `text`와 모델 원문 `model_text`를 함께 담아 모델의 오류를 비교할 수 있다.
- 검수한 구간만으로 모델의 글자 오류율(CER)을 계산하고, 오류를 띄어쓰기, 문장부호, 숫자, 영문, 그 외 글자로 나눠 집계한다. 검수 화면에도 바로 표시된다.
- 선택지와 근거: [검수·내보내기 변경 기록](docs/changes/2026-12-17-transcript-review.md)

```json
{
  "index": 1,
  "start": 8.0,
  "end": 16.0,
  "text": "먼저 원본을 S3에 올리고 작업을 SQS 큐에 넣습니다.",
  "model_text": "먼저 원본을 에스쓰리에 올리고 작업을 큐에 넣습니다.",
  "review_status": "approved"
}
```

## AI 코딩 에이전트 활용

저장 계층과 검수 기능은 Claude Code와 함께 개발했다. 에이전트가 따를 규칙과 작업 결과를 레포에 남겨 과정을 추적할 수 있게 했다.

- **규칙**: [`CLAUDE.md`](CLAUDE.md)에 선택지의 장단점 제시, 단계별 테스트와 커밋, 푸시 전 확인을 정해 두었다.
- **기록**: 작업 단위마다 고려한 선택지, 검증 결과, 남은 한계를 [`docs/changes/`](docs/changes)에 정리한다.
- **사례**: 저장 계층 요청서에는 "영상 원본은 저장하지 않는다"고 적혀 있었다. 코드를 확인해 보니 분리된 Worker가 원본을 받는 통로는 S3뿐이었고, 요청을 그대로 따르면 파이프라인이 멈추는 상황이었다. 근거와 선택지를 검토해 원본 저장을 유지했다.

## 빠른 시작

Docker가 필요하다. ffmpeg은 API 이미지에 들어 있다.

```bash
cp .env.example .env
make up
```

`.env`에서 DB 계정과 MinIO 비밀번호를 정하고, 로그인에 쓸 Google OAuth 값과 전사에 쓸 `OPENAI_API_KEY`를 채운다.

| 주소 | 용도 |
|------|------|
| http://localhost:5173 | 웹 |
| http://localhost:8000/docs | API 문서 |
| http://localhost:9001 | MinIO 콘솔 |

DB 마이그레이션과 버킷 생성은 자동으로 실행된다. 중지는 `make down`이며 데이터는 볼륨에 남는다. 호스트 개발 환경과 OAuth 설정은 [개발·실행 가이드](docs/development.md)에 있다.

## 테스트

```bash
make test   # 백엔드 unittest 135개 + 프론트 lint·build
```

소유권 분리, 큐 중복 처리, 저장 계층, 검수 충돌, 검색 랭킹 등을 검증한다. 백엔드 테스트는 SQLite와 mock을 사용하므로 외부 API 비용이 들지 않는다.

## 현재 상태와 한계

- 검수·내보내기와 MinIO 저장 계층은 로컬 Docker Compose에서 확인했고, **EC2에는 아직 배포하지 않았다.** 이전 버전은 EC2에서 SSM 터널로 시연했다.
- 공개 데모 URL은 없다.
- 하이브리드 검색은 구현했지만 기본값은 키워드 검색이며, 검색 품질을 수치로 평가하지 않았다.
- 모델 오류율 측정 기능은 샘플 데이터로만 확인했다. 실제 영상으로 낸 수치는 아직 없다.
- 검수는 텍스트만 가능하다. 구간의 시각 수정, 분할·병합, 작업자와 검수자 역할 구분은 없다.
- 이미지 위에 박스나 다각형을 그리는 라벨링은 지원하지 않는다.

## 문서

| 문서 | 내용 |
|------|------|
| [구현 상세](docs/implementation.md) | 전체 기능 목록, 설계 설명, 프로젝트 구조 |
| [아키텍처](docs/architecture.md) | 저장 계층, DB 테이블, 설계 원칙 |
| [API 명세](docs/api.md) | 엔드포인트와 응답 형식 |
| [개발·실행 가이드](docs/development.md) | 환경변수, 호스트 개발, CLI |
| [SQS Worker](docs/sqs-worker.md) · [S3](docs/s3-storage.md) · [RDS](docs/rds-migration.md) · [EC2](docs/ec2-deployment.md) | AWS 구성과 검증 절차 |
| [변경 기록](docs/changes) · [개발 일지](docs/devlog) | 작업별 결정과 주차별 기록 |
| [English](docs/en/README_en.md) | 영문 README (이전 버전 기준) |
