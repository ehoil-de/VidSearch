# S3 미디어 저장

## 범위

RDS 이전 다음 단계로 영상 원본과 썸네일을 S3에 저장한다. FastAPI 응답 구조와 `/images/{filename}` 경로, 사용자 소유권 검증을 유지한다. 이 문서는 S3 저장 단계를 기록한다. 이후 실행 방식은 [SQS·독립 Worker](sqs-worker.md), 현재 AWS 시연은 [EC2 배포](ec2-deployment.md)를 따른다. `TASK_QUEUE=background`는 기존 실행 방식을 유지하며 로컬 파일용 Worker CLI도 유지한다.

## 구성

| 항목 | 값 |
|------|------|
| 리전 | 시드니 `ap-southeast-2` |
| CloudFormation 스택 | `vidsearch-media` |
| 버킷 | `vidsearch-media-mediabucket-nn6fwzojibfg` |
| 공개 접근 | 네 가지 Public Access Block 모두 활성화 |
| 암호화 | SSE-S3 AES256 |
| 객체 소유권 | BucketOwnerEnforced, ACL 비활성화 |
| 전송 | 버킷 정책으로 HTTPS 필수 |
| 객체 경로 | `users/{user_id}/videos/{video_id}/source.{ext}`, `thumbnail.jpg` |
| 썸네일 접근 | 로그인·소유권 확인 후 60초 서명 URL로 307 이동 |

S3는 저장량·요청·전송 등에 따라 사용료 또는 크레딧을 소모한다. 원본 자동 만료 규칙은 없으며 영상 삭제까지 보관한다. 미완료 멀티파트 업로드는 1일 뒤 중단한다. 템플릿의 `DeletionPolicy: Retain` 때문에 스택을 삭제해도 버킷과 파일은 남는다. 사용 종료 시 별도로 객체와 버킷을 정리해야 한다.

SDK는 `addressing_style=virtual`로 버킷 리전의 주소를 사용한다. 전역 주소에 시드니 서명을 붙이면 실제 HTTP 조회가 `AuthorizationQueryParametersError`로 실패하므로 리전 주소와 서명 범위를 함께 회귀 테스트한다.

## 처리 흐름

1. 업로드 API가 소유자를 지정해 Video를 생성하고 임시 파일을 스트리밍 저장한다.
2. S3 원본 업로드 성공 후 `storage_bucket`, `source_object_key`를 DB에 저장한다.
3. 로컬 원본을 지우고 분석 작업을 등록한다. 작업은 기록된 S3 경로에서 다시 다운로드한다.
4. 기존 FFmpeg·Whisper·GPT 분석을 실행하고 썸네일을 S3에 저장한다.
5. DB에 결과와 `thumbnail_object_key`를 저장하고 로컬 분석 파일을 정리한다.
6. 영상 삭제는 소유권을 먼저 확인하고 기록된 S3 원본·썸네일을 삭제한 뒤 DB를 삭제한다. S3 삭제 실패 시 DB를 유지해 재시도한다.

Dropbox·Google Drive도 다운로드 직후 원본을 S3에 저장하고 분석 완료 시 썸네일을 저장한다. 기존 `source_cloud`와 공급자 원본 경로는 유지한다. 로컬 업로드의 `source_path`는 S3 URI를 반환한다. 객체 경로는 클라이언트 입력 대신 DB 소유자·영상 ID에서 생성하며, 읽기·서명·삭제 시 같은 경로 범위인지 다시 검사한다.

버킷을 공개하거나 브라우저가 직접 업로드하지 않으므로 이번 방식에는 S3 CORS 설정이 필요 없다. 서명 URL은 유효기간 동안 소지자가 사용할 수 있는 임시 접근 권한이며 공개 링크로 저장하지 않는다.

## 설정과 마이그레이션

의존성 설치와 Alembic 업그레이드 후 아래 환경변수를 설정한다. RDS의 앱 전용 계정은 DDL 권한이 없으므로 마이그레이션은 관리자 접속 정보를 별도로 사용한다. 관리자 비밀번호를 앱 환경변수로 바꾸지 않는다.

```dotenv
MEDIA_STORAGE=s3
AWS_PROFILE=vidsearch
AWS_REGION=ap-southeast-2
S3_BUCKET=vidsearch-media-mediabucket-nn6fwzojibfg
```

`MEDIA_STORAGE=local`은 기존 저장 방식을 유지한다. 기존 S3 레코드의 조회·삭제는 저장 모드를 바꿔도 기록된 버킷을 사용한다. 로컬 개발의 AWS 로그인 세션이 만료되면 `aws login --profile vidsearch`로 갱신한다. 배포 환경은 `AWS_PROFILE`을 설정하지 않고 실행 역할을 사용한다. 자격 증명을 이미지나 저장소에 복사하지 않는다. 필요한 미디어 권한은 해당 버킷 객체의 `s3:PutObject`, `s3:GetObject`, `s3:DeleteObject`다. 실제 검증 스크립트의 버킷 설정 조회에는 별도 조회 권한도 필요하다.

마이그레이션 `e7b91c2d4a60`은 videos에 nullable 열 세 개만 추가한다. 기존 원본은 이전 처리에서 이미 삭제되어 복원할 수 없으므로 새 업로드부터 S3에 보관한다. 남아 있는 기존 썸네일은 다음 명령으로 확인·복사한다.

```bash
backend/.venv/bin/python -m deploy.s3_migrate_thumbnails
backend/.venv/bin/python -m deploy.s3_migrate_thumbnails --apply
```

스크립트는 소유자가 있고 로컬 파일이 남아 있는 썸네일만 복사한다. 업로드 후 SHA-256을 비교하고 DB에 경로를 저장하며 로컬 파일은 보존한다. 이미 이관된 파일은 건너뛰고 파일 누락·소유자 없음 건수를 보고한다. 다시 실행할 수 있다. 결과는 Git에서 제외한 `backups/s3-thumbnail-*.json`에 저장한다.

## 검증과 한계

```bash
make test-backend-report
backend/.venv/bin/python -m deploy.s3_smoke
```

첫 명령은 외부 S3 호출 없이 백엔드 테스트와 HTML·JSON·로그를 생성한다. 두 번째 명령은 실제 설정된 RDS·S3와 FFmpeg를 사용한다. 기존 사용자 2명이 필요하며, 합성한 1초 영상으로 소유권·저장·조회·삭제를 확인한다. 전사 옵션을 끄므로 OpenAI를 호출하지 않는다. 테스트 세션과 영상 DB 변경은 외부 트랜잭션을 롤백하고 S3 테스트 객체도 삭제한다. 기존 DB 전체 행 수·해시를 전후 비교하며 결과는 `backups/s3-smoke.json`에 저장한다. DB 동시 쓰기가 없는 시점에 실행한다.

Dropbox·Drive 저장 흐름은 모의 공급자와 S3 클라이언트로 성공·실패를 검증한다. 실제 공급자 OAuth·영상 다운로드와 Whisper·GPT 호출은 이 S3 검증 범위에 포함하지 않는다.

`TASK_QUEUE=background`에서는 API 재시작 시 작업이 유실될 수 있고 자동 재시도가 없다. 이를 보완한 후속 구현은 [SQS 단계](sqs-worker.md)의 작업 영속화·재시도·중복 처리 방지를 사용한다. S3와 DB는 단일 트랜잭션이 아니므로 업로드 직후 DB 쓰기가 실패하면 고아 객체가 남거나, S3 삭제 직후 DB 실패로 자산 없는 레코드가 남을 수 있다. 분산 트랜잭션을 보장하지 않는다. 현재 API·웹·Worker 실행 환경은 EC2 배포 문서를 따른다.

## 실제 실행 기록

2026-11-17 확인:

- CloudFormation `vidsearch-media`: `CREATE_COMPLETE`
- RDS 전체 백업 `backups/rds-before-s3-20261117T045719Z.dump`, 111,914바이트, pg_restore 목록 검사 통과
- 관리자 계정으로 `e7b91c2d4a60` 적용 후 Alembic 버전 외 기존 10개 테이블의 전체 데이터 해시 일치
- 백엔드 54개 테스트 통과, 각 테스트 설명을 포함한 HTML·JSON·실행 로그 생성
- 실제 S3·RDS·FFmpeg 검증 23개 항목 통과: 업로드·분석, 원본 SHA-256, 비공개 설정, GET·HEAD 서명 URL, 무서명 403, 타 사용자 조회·삭제 404, 삭제 후 객체 없음 등
- 실제 검증의 DB 쓰기는 모두 롤백하고 테스트 객체를 정리한 뒤 DB 전체 데이터 해시 일치 확인
- 기존 썸네일 3개를 복사하고 SHA-256 일치 확인, 로컬 사본 유지. 소유자가 없는 썸네일 3개는 이관·재할당하지 않음
- `.env`에 S3 설정만 추가하고 기존 DB·OAuth·OpenAI 설정 유지. 이전 설정은 `backups/local-env-before-s3-20261117T050941Z`에 0600 권한으로 보관
- S3 설정 적용 후 백엔드 54개 테스트 재실행 통과. 개발 서버는 다음 실행부터 새 설정을 사용함
- 최종 대조에서 원래 DB 10개 데이터 테이블과 일치 확인. 의도적으로 추가한 저장 경로 열과 videos.updated_at, 별도 확인한 Alembic 버전은 비교에서 제외함
- 최종 버킷 객체는 썸네일 3개, 총 172,114바이트이며 로컬 파일 해시와 일치. 임시 테스트 객체 없음, RDS TLS 연결 확인
- OpenAI 호출 없음

검증 파일은 `backups/s3-schema-verification.json`, `backups/s3-smoke.json`, `backups/s3-final-verification.json`, `reports/backend/index.html`이다. 백업과 설정 파일은 인증 정보를 포함할 수 있어 Git에서 제외한다.
