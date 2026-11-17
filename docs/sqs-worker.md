# SQS와 독립 분석 Worker

## 범위와 실행

현재 AWS 시연은 [EC2 배포 환경](ec2-deployment.md)에서 `make aws-tunnel`로 접속한다. 아래 로컬 API·Worker 실행 방법은 DB에 직접 연결할 수 있는 개발 환경용이다. 비공개 RDS로 전환한 현재 PC 설정에서는 로컬 프로세스를 따로 실행하지 않는다.

S3 원본·썸네일과 RDS를 사용해 API와 영상 분석 실행을 분리한다. `TASK_QUEUE=sqs`인 API는 작업을 접수하고, 별도 Python 프로세스가 처리한다. API 응답의 `video_id`, `/videos/{id}/status`, `/images/{id}.jpg`와 프론트엔드 상태값은 유지한다.

```dotenv
MEDIA_STORAGE=s3
AWS_PROFILE=vidsearch
AWS_REGION=ap-southeast-2
S3_BUCKET=vidsearch-media-mediabucket-nn6fwzojibfg
TASK_QUEUE=sqs
SQS_QUEUE_URL=https://sqs.ap-southeast-2.amazonaws.com/<ACCOUNT_ID>/vidsearch-analysis
```

먼저 관리자 연결로 Alembic `f2a8c91d6b30`을 적용한다. 앱과 Worker는 기존 `vidsearch_app` 계정과 TLS CA 설정을 사용한다. 두 터미널에서 저장소 루트 기준으로 실행한다.

```bash
# 터미널 1: 분석 Worker
make queue-worker

# 터미널 2: 기존 API·프론트엔드
make dev
```

Worker는 기본적으로 한 번에 한 영상을 처리한다. `backend/.venv/bin/python -m backend.worker.consumer --once`는 대기 작업 전송 후 메시지 하나를 처리하고 종료한다. Worker가 꺼져 있으면 접수한 작업은 기다리며 다시 시작하면 이어서 처리한다. `make dev`는 Worker를 자동 시작하지 않는다. EC2에서는 systemd·Compose 재시작 정책으로 API와 Worker를 실행한다.

로컬 파일만 사용하는 개발·기존 Compose 예시는 `TASK_QUEUE=background`를 기본값으로 둔다. 독립 처리는 S3와 큐 URL이 모두 설정돼야 하며 잘못된 설정은 API 접수 전에 503으로 차단한다. SQS 모드로 생성한 작업은 이후에도 SQS Worker로 처리해야 한다. 설정 변경만으로 DB 작업이 BackgroundTasks로 옮겨지지는 않는다.

## 작업 저장과 처리

```mermaid
flowchart LR
    API[FastAPI 접수] -->|원본 저장| S3[비공개 S3]
    API -->|영상과 작업 커밋| DB[(RDS)]
    API -->|작업 ID| SQS[SQS]
    SQS --> Worker[독립 Worker]
    Worker -->|실행권과 결과 저장| DB
    Worker -->|원본 다운로드와 썸네일 저장| S3
    SQS -->|수신 한도 초과| DLQ[실패 보관 큐]
```

`analysis_jobs`는 영상마다 하나의 작업을 저장한다. 소유자, 공급자, 원본 참조, 전사 여부, 언어, 분석 언어, 힌트, 메모, 오디오 형식과 작업 상태·시도 횟수·전송 시각·실행권을 보관한다. 과거 영상은 자동 작업 생성이나 상태 재설정을 하지 않는다.

1. 로컬 업로드는 원본 S3 저장 후 작업과 원본 경로를 같은 DB 트랜잭션으로 확정한다. 클라우드 선택은 영상·작업·공급자 참조를 함께 저장한다.
2. 커밋 후 SQS에 `{"version": 1, "job_id": "UUID"}`만 전송한다. 토큰·소유자·분석 옵션·S3 경로를 메시지 입력으로 받지 않는다.
3. 전송 실패에도 작업 행은 남는다. Worker는 전송이 안 됐거나 대기 상태에서 마지막 전송 후 5분이 지난 작업을 다시 보낸다.
4. Worker가 DB 행 잠금으로 실행권을 얻고 작업과 영상의 소유자가 같은지 검사한다. 소유자가 다르면 영상을 변경하지 않고 작업을 실패 처리한다.
5. 원본은 기록된 S3에서 다운로드한다. Dropbox·Drive 최초 처리 시에는 작업 소유자의 현재 토큰을 DB에서 읽어 다운로드하고 S3에 보존한다. 이후 재시도는 보존된 원본을 사용한다.
6. 기존 FFmpeg·Whisper·GPT 분석 함수를 실행한다. 단계·원본 경로·완료 결과를 쓸 때마다 실행권과 소유권을 다시 확인한다.
7. 결과와 작업 완료를 같은 트랜잭션으로 저장한 뒤 메시지를 삭제한다. 완료 메시지가 재전달돼도 분석과 결과 저장을 반복하지 않는다.

## 중복·중단·실패

- 실행권과 메시지 숨김 시간은 180초이며 처리 중 30초마다 함께 갱신한다.
- 만료된 실행권은 다음 Worker 순회에서 회수한다. 이전 실행권으로는 상태와 결과를 저장할 수 없다.
- 갱신 실패 시 진행 중인 분석을 취소한다. 한 작업의 실행 제한은 3시간이다.
- 실제 분석 시도는 최대 3회이며 재시도 대기는 30초다. 재시도 중에는 기존 `uploading` 상태를 사용하고 최종 실패는 `error`를 표시한다.
- 잘못된 메시지와 최종 실패 메시지는 성공 확인을 하지 않는다. SQS 수신 5회 이후 DLQ로 이동하는 정책을 사용한다. SQS 수신 횟수와 실제 분석 시도 횟수는 다르다.
- 임시 파일과 신규 산출물은 실행권 토큰별 디렉터리·S3 경로로 분리한다. 중단된 옛 시도가 새 시도의 썸네일을 덮어쓰지 않게 한다.
- 영상 삭제도 작업 행부터 잠가 Worker 결과 커밋과 순서를 맞춘다. DB의 영상 삭제는 FK로 작업도 삭제하며, 남은 큐 메시지는 분석 없이 정리한다.

실행권을 잃기 전에 이미 전송한 외부 AI 요청은 취소·중복 비용 방지를 보장하지 않는다. S3와 DB도 단일 트랜잭션이 아니며, 장애 시 미등록 객체 정리는 가능한 범위에서 수행한다. 전원이 꺼진 호스트의 임시 파일과 DB가 참조하지 않는 S3 객체의 정기 청소는 별도 운영 과제다. DLQ 자동 재실행·관리 화면은 구현하지 않았다.

## AWS 구성

`deploy/sqs-template.json`으로 시드니에 작업 큐 `vidsearch-analysis`와 실패 보관 큐 `vidsearch-analysis-dlq`를 생성한다. SQS 관리 암호화를 사용하고 각 큐 정책에서 HTTPS를 요구한다. 작업 큐는 메시지 4일, DLQ는 14일 보관한다. 작업 큐는 20초 long polling과 180초 숨김 시간을 사용한다. DLQ는 해당 작업 큐만 redrive 원본으로 허용한다.

사용량은 AWS 요청량에 따라 크레딧·사용료에 반영된다. 스택 삭제 시 큐와 보관 중인 메시지도 삭제되므로 필요한 실패 내역을 먼저 확인한다. 기존 RDS·S3 스택은 별개다. 배포 시에는 프로필을 복사하지 않고 실행 역할에 필요한 권한을 준다. API는 작업 큐 `sqs:SendMessage`, Worker는 `sqs:SendMessage`, `sqs:ReceiveMessage`, `sqs:DeleteMessage`, `sqs:ChangeMessageVisibility`가 필요하다. 실제 검증에는 `sqs:GetQueueAttributes`도 사용한다.

## 검증

```bash
make test-backend-report
backend/.venv/bin/python -m deploy.sqs_smoke
```

백엔드 테스트는 외부 AWS 호출 없이 작업 접수·옵션 저장·토큰 분리·전송 실패 복구·중복 실행·재시도·실행권 갱신·만료·삭제를 검증한다. 설명과 결과는 `reports/backend/index.html`에 저장한다.

실제 검증 스크립트는 작업 테이블과 큐가 비어 있는 시점에 실행한다. 합성 사용자 2명과 1초 영상을 사용하고, 별도 `consumer --once` 프로세스를 실행해 실제 큐와 RDS·S3·FFmpeg를 확인한다. 동시 실행권 획득과 만료 실행권 복구도 검증한다. 전사를 끄므로 OpenAI를 호출하지 않는다. 임시 DB 자료와 해당 사용자의 S3 객체·테스트 메시지만 정리하고 기존 DB 전체 해시를 전후 비교한다. 공유 큐를 purge하지 않는다. 결과와 Worker 로그는 Git에서 제외한 `backups/sqs-smoke.json`, `backups/sqs-worker-smoke.log`에 저장한다.

Dropbox·Drive 공급자와 AI API 실제 호출, 3시간 장기 실행, 실제 프로세스 강제 종료·네트워크 단절은 이 합성 검증과 구분한다. 공급자 토큰·저장 흐름과 실행권 상실은 단위 테스트로 확인한다.

AWS 근거: [중복 전달과 멱등 처리](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/standard-queues-at-least-once-delivery.html), [visibility timeout과 갱신](https://docs.aws.amazon.com/AWSSimpleQueueService/latest/SQSDeveloperGuide/sqs-visibility-timeout.html).

## 실제 실행 기록

2026-11-17 완료:

- CloudFormation `vidsearch-queue`: `CREATE_COMPLETE`, 작업 큐·DLQ·각 큐의 HTTPS 정책 생성
- RDS 전체 백업: `backups/rds-before-sqs-20261117T053019Z.dump`, 113,386바이트, pg_restore 목록 검사 통과
- 관리자 계정으로 `f2a8c91d6b30` 적용, 이전 데이터 테이블의 전체 행 수·해시 일치 및 새 작업 테이블이 비어 있음을 확인
- 백엔드 70개 테스트 통과: 기존 54개와 큐·Worker 16개, 건너뛰기 없음
- 실제 SQS·S3·RDS·FFmpeg 검증 21개 항목 통과
- 실제 별도 Worker 프로세스 3회 실행: 최초 분석, 완료 메시지 중복 수신, 만료 작업 복구
- API만 실행했을 때 분석이 시작되지 않으며 응답은 기존 `video_id` 형태임을 확인
- 원본·썸네일 S3 저장, 중복 메시지의 재분석 없음, 다른 사용자 조회·삭제 404 확인
- 실제 PostgreSQL에서 동시 실행권 획득 2건 중 하나만 성공, 만료된 실행권 회수 후 두 번째 시도로 완료, 이전 Worker 상태 저장 거부 확인
- SQS 전송 실패를 주입해도 DB 작업이 보존되고 Worker가 다시 전송·처리함을 확인
- 테스트 사용자·영상·작업·메시지·S3 자료 정리 후 기존 DB 12개 테이블 전체 해시 일치
- `.env`의 큐 관련 설정 두 개만 적용, DB·S3·OAuth·OpenAI 설정 유지
- 설정 전환 후 백엔드 70개 테스트 재실행 통과. 이전 환경변수는 `backups/local-env-before-sqs-20261117T054702Z`에 보관
- 최종 확인에서 RDS TLS·앱 전용 계정 사용, 기존 사용자 2명·영상 9개 유지, 작업 테이블·SQS·DLQ의 대기 자료 없음 확인
- S3는 기존 썸네일 3개·172,114바이트만 남아 테스트 객체 정리 완료
- OpenAI 호출 없음. 실제 DLQ 이동·운영 서버 배포를 완료한 것으로 집계하지 않음

RDS 보존 검증은 `backups/sqs-schema-verification.json`, 실제 처리 결과는 `backups/sqs-smoke.json`과 `backups/sqs-worker-smoke.log`, 최종 상태는 `backups/sqs-final-verification.json`에 보관한다. 개발 서버와 상시 Worker는 자동 시작하지 않는다.
