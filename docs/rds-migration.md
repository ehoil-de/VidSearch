# RDS PostgreSQL 이전

## 구성과 계정 확인

2026-11-17 실제 `vidsearch` 프로필 조회 결과 서울은 조직 SCP로 RDS·VPC 조회가 차단됐고, 사용자가 시드니(`ap-southeast-2`) 진행을 선택했다. CLI 기본 리전 설정은 바꾸지 않고 모든 이전 명령에서 리전을 명시한다.

| 항목 | 설정 |
|------|------|
| CloudFormation 스택 | `vidsearch-rds` |
| RDS 식별자 | `vidsearch-demo` |
| 엔진 | PostgreSQL 18.6 |
| 인스턴스 | `db.t4g.micro`, Single-AZ |
| 저장소 | 암호화 gp3 20GiB |
| 자동 백업 보관 | 1일 |
| 연결 | 초기 이전은 PC 공인 IPv4 한 개(`/32`), 현재는 비공개 RDS와 EC2 앱 보안 그룹만 5432 허용, TLS 및 호스트 이름 검증 |
| 관리자 | `vidsearch_admin`, 복원·스키마 관리 전용 |
| 애플리케이션 | `vidsearch_app`, 테이블 DML 권한만 부여 |

초기 이전은 공인 엔드포인트에 제한된 PC가 연결하는 구성으로 수행했다. 이후 [EC2 배포](ec2-deployment.md)에서 서버의 TLS 연결을 확인한 뒤 RDS를 비공개로 전환하고 PC 직접 접속 규칙을 제거했다. 현재 DB는 앱 보안 그룹에서만 접근한다. 전체 인터넷 허용 규칙은 만들지 않는다.

AWS 공식 시드니 가격표의 2026-11-13 게시 가격은 인스턴스 시간당 USD 0.025, gp3 GB당 월 USD 0.138이다. 초기 공인 IPv4 구성을 포함한 월 730시간 기본 예상은 약 USD 24.66이었다. 현재 비공개 DB의 인스턴스·20GiB 저장소 기본 예상은 약 USD 21.01이며 세금·추가 백업·트래픽·CPU 크레딧 등의 사용료는 별도다. 무료 크레딧 적용 결과는 계정 상태에 따라 다르다.

## 원본과 백업

원본은 기존 `vidsearch_psql` 컨테이너의 PostgreSQL 18.3이다. 기존 컨테이너가 중지되어 있어 이전 준비 시 시작했다. Alembic head는 `d0f7a2c8b4e1`, 확장은 `pg_trgm`, `pgcrypto`, `plpgsql`이다.

원본 초기 행 수:

| 테이블 | 행 수 |
|--------|------:|
| alembic_version | 1 |
| auth_sessions | 4 |
| clip_libraries | 2 |
| clip_library_items | 13 |
| clips | 0 |
| cloud_tokens | 4 |
| folders | 2 |
| segments | 982 |
| summaries | 6 |
| users | 2 |
| videos | 9 |

`pg_dump --format=custom --no-owner --no-acl` 백업과 `pg_restore --list` 검사를 수행한다. `backups/`는 Git과 Docker 빌드 컨텍스트에서 제외하며, 환경변수·인증 토큰이 포함될 수 있는 백업과 생성 매개변수는 0600 권한으로 저장한다. 백업은 외부에 공개하지 않는다.

원본에 2026-11-08부터 `transcribing` 상태인 영상 1건이 남아 있다. 이전 시 이 상태를 임의로 성공·실패로 변경하지 않는다. 실제 분석 작업의 재실행 여부는 별도로 확인한다.

## 파일과 절차

- `deploy/rds-template.json`: RDS·서브넷 그룹·방화벽·TLS 필수 파라미터를 생성하는 CloudFormation 템플릿
- `deploy/rds_migrate.py`: 빈 대상 검사, 단일 트랜잭션 복원, 테이블별 행 수·전체 행 JSON의 SHA-256 비교, 앱 계정 생성, 환경변수 백업 및 원자적 전환
- `backend/db/connection.py`: `DATABASE_SSL_CA`가 지정되면 CA와 호스트 이름을 검증하는 공통 SSLContext 생성
- `.env.rds`: 로컬 앱 접속 정보, Git 제외
- `backups/rds-admin.env`: 관리자 접속 정보, Git 제외

예시 명령은 저장소 루트에서 실행한다. `pg_restore`는 로컬 Docker의 PostgreSQL 18 클라이언트를 사용하며 비밀번호는 명령 인자가 아닌 환경변수로 전달한다.

```bash
backend/.venv/bin/python deploy/rds_migrate.py inspect --target-env backups/rds-admin.env
backend/.venv/bin/python deploy/rds_migrate.py restore --target-env backups/rds-admin.env --archive backups/FINAL_BACKUP.dump
backend/.venv/bin/python deploy/rds_migrate.py verify --target-env backups/rds-admin.env
backend/.venv/bin/python deploy/rds_migrate.py create-app-user --target-env backups/rds-admin.env --app-env .env.rds
backend/.venv/bin/python deploy/rds_migrate.py activate --target-env .env.rds
```

`restore`는 대상 public 스키마에 테이블이 하나라도 있으면 중단하며, 기존 테이블을 삭제하거나 덮어쓰지 않는다. `verify`는 테이블 목록·행 수·정렬된 전체 행 해시가 모두 같아야 통과한다. `activate`는 다시 검증한 뒤 기존 `.env`를 백업하고 `DATABASE_URL`, `DATABASE_SSL_CA`만 원자적으로 바꾼다. 다른 OAuth·OpenAI 설정과 원본 DB는 유지한다.

CA 번들은 AWS 공식 `https://truststore.pki.rds.amazonaws.com/ap-southeast-2/ap-southeast-2-bundle.pem`을 사용한다. 로컬 CA 경로를 컨테이너에 그대로 전달하면 동작하지 않으므로 컨테이너 배포 시에는 읽기 전용 마운트와 컨테이너 내부 경로를 지정한다.

앱 사용자에게 스키마 변경 권한을 주지 않는다. 향후 Alembic 스키마 변경은 관리자 환경변수를 사용해 실행하고 앱 실행에는 관리자 비밀번호를 사용하지 않는다. 일반 PostgreSQL 도구는 `postgresql://`, SQLAlchemy 앱은 `postgresql+asyncpg://` 연결 형식을 사용한다.

## 재시작·복구·정리

- 연결 전환 후 API·Worker 프로세스는 다시 시작해야 한다. 이번 작업의 원본 점검 시 로컬 8000·5173 포트에는 서버가 없었다.
- 문제가 있으면 API·Worker를 중지하고 `backups/local-env-before-rds-*`의 원래 환경변수를 복구한 다음 로컬 DB로 다시 실행한다. 이후 S3 등 스키마가 추가된 코드라면 복구 대상 DB도 현재 코드의 Alembic revision에 맞춰야 한다. RDS에서 새 데이터를 쓰기 시작한 뒤의 롤백은 그 변경분 처리까지 검토해야 한다.
- 공인 IP가 바뀌면 CloudFormation의 `ClientCidr`를 새 `/32`로 갱신해야 한다. 접속 오류를 해결하려고 전체 IP에 포트를 개방하지 않는다.
- DB 이전 시에는 기존 썸네일을 로컬 `backend/uploads/images`에 유지했다. 이후 적용한 [S3 저장 단계](s3-storage.md)에서 소유자가 있는 썸네일만 복사한다.
- RDS를 중지해도 저장소 비용은 남으며 7일 뒤 재시작될 수 있다. 장기 미사용 시 백업 확보 후 스택 삭제를 검토한다. 템플릿은 DB 삭제·교체 시 스냅샷을 남기므로 스냅샷 비용도 별도로 확인한다.

## 실행 결과

2026-11-17 이전 완료:

- CloudFormation `vidsearch-rds`: `CREATE_COMPLETE`
- RDS PostgreSQL 18.6 접속, 저장소 암호화 및 TLS 연결 확인
- 대상이 비어 있음을 확인한 후 `backups/vidsearch-final-20261117T042656Z.dump`를 단일 트랜잭션으로 복원
- 관리자 및 앱 전용 계정 모두 원본 11개 테이블의 행 수·전체 데이터 해시 일치
- `.env`의 DB 연결을 `vidsearch_app`으로 전환하고 `DATABASE_SSL_CA` 설정
- 전환 전 원본 환경변수: `backups/local-env-before-rds-20261117T043124Z` (0600)
- 실제 RDS + asyncpg + SQLAlchemy + FastAPI에서 두 사용자 세션·목록·타 사용자 ID 차단·검색·클립 라이브러리 조회 및 폴더 생성 검증
- 실제 API 쓰기 검증은 외부 트랜잭션과 savepoint 안에서 수행한 뒤 전부 롤백
- API 검증 후 원본과 11개 테이블의 전체 데이터 해시를 다시 비교해 일치 확인
- RDS 관리자 연결로 `alembic current` 실행: `d0f7a2c8b4e1 (head)`
- 이전 안전성 4개와 TLS 3개를 포함한 백엔드 37개 테스트 통과
- 기존 로컬 DB와 썸네일은 유지, API·Worker 프로세스는 자동 시작하지 않음

비공개 검증 결과는 `backups/rds-admin-verification.json`, `backups/rds-app-verification.json`, `backups/rds-verification.json`, `backups/rds-after-smoke-verification.json`, `backups/rds-api-smoke.json`에 저장했다. 이 파일에는 원본 데이터 내용 대신 테이블별 행 수·해시 또는 검증 항목을 기록한다.

초기 이전 직후에는 로컬 API·Worker가 RDS에 직접 연결했다. 현재는 RDS를 비공개로 전환했으므로 [EC2 시연](ec2-deployment.md)을 위해 `make aws-tunnel`을 사용한다. PC의 `make dev`로 비공개 DB에 직접 접속할 수는 없다. 기존 `make demo-up`은 여전히 별도 `.env.demo`와 데모 PostgreSQL을 사용하므로 혼동하지 않는다. Google·Dropbox·OpenAI 설정은 유지했으며 실제 OAuth 승인과 외부 분석 호출은 DB 이전 검증에 포함하지 않는다.
