# EC2 포트폴리오 시연 배포

## 구성

시드니의 기존 RDS·S3·SQS를 재사용하고 EC2 한 대에서 Nginx·FastAPI·독립 SQS Worker를 실행한다. 사용자별 데이터와 API 응답 구조는 유지한다. 웹 포트는 EC2의 `127.0.0.1:5173`에만 연결하며, EC2 보안 그룹은 외부 인바운드 포트를 허용하지 않는다. SSH 키와 도메인 없이 SSM 터널로 접속한다.

| 항목 | 값 |
|------|------|
| 리전·가용 영역 | `ap-southeast-2`, `ap-southeast-2a` |
| CloudFormation 스택 | `vidsearch-app` |
| EC2 | `i-xxxxxxxxxxxxxxxxx`, `t3.small`, 2 vCPU·2GiB |
| OS | Amazon Linux 2023, x86_64 |
| 루트 디스크 | 암호화 gp3 16GiB, 인스턴스 삭제 시 함께 삭제 |
| CPU 크레딧 | standard, unlimited 추가 CPU 과금 사용 안 함 |
| 앱 보안 그룹 | `sg-0b1f638070a86a179`, 인바운드 없음 |
| 메타데이터 | IMDSv2 필수, 컨테이너용 hop limit 2 |
| Compose | `v5.7.1`, 공식 릴리스 SHA-256 검증 |
| 웹 주소 | SSM 터널이 열린 PC의 `http://localhost:5173` |

외부 평가자가 바로 접속하는 공개 URL은 제공하지 않는다. 기존 OAuth의 기본 콜백 `localhost:5173/api/auth/...`와 쿠키 설정을 그대로 사용한다. 실제 Google·Dropbox 계정 승인과 공급자의 API 활성화는 브라우저에서 별도로 확인한다.

## 접속과 중지

AWS `vidsearch` 프로필로 로그인한 상태에서 저장소 루트에서 실행한다.

```bash
make aws-status
make aws-tunnel
```

터널이 열리면 브라우저에서 `http://localhost:5173`을 연다. 이때 로컬 Vite 서버가 같은 포트를 사용 중이면 먼저 종료한다. `make dev`와 로컬 Worker를 따로 실행할 필요가 없다. 터널 터미널의 Ctrl+C는 접속만 종료하며 EC2와 Worker는 계속 실행된다.

시연을 마친 뒤 서버를 중지하고, 다음 시연 때 다시 시작할 수 있다.

```bash
make aws-stop
make aws-start
```

시작 후 OS·SSM·컨테이너가 준비될 때까지 기다린 다음 `make aws-tunnel`을 실행한다. systemd와 Compose의 재시작 정책으로 앱을 시작하도록 구성했다. EC2 중지는 RDS·S3·EBS를 삭제하지 않는다. Worker 중지 중 접수된 SQS 작업은 서버가 다시 실행된 뒤 처리한다.

Session Manager 플러그인은 공식 AWS 패키지를 `.tools/session-manager-plugin/` 아래에 설치했으며 Git과 Docker 이미지에서 제외한다. 배포 도구가 해당 실행 파일을 PATH에 추가한다. 다른 PC에서는 AWS CLI·플러그인과 프로필 로그인이 필요하다.

## 배포와 자격 증명

`compose.aws.yml`은 로컬 PostgreSQL과 마이그레이션 컨테이너 없이 기존 RDS를 사용한다. API와 Worker는 같은 백엔드 이미지와 앱 전용 DB 계정을 사용한다. 공개 `/health`는 프로세스 생존 확인용으로 유지하고, API 컨테이너의 healthcheck는 실제 DB `SELECT 1`도 수행한다.

`deploy/ec2-template.json`은 EC2·실행 역할·SSM 권한·DB 접근 규칙을 생성한다. 실행 역할은 해당 S3의 사용자 미디어와 배포 파일 읽기, 해당 SQS 작업 큐 처리에 필요한 권한을 갖는다. 존재하지 않는 객체의 HEAD 응답을 404로 구분하기 위해 `s3:ListBucket`도 이 버킷에만 허용한다. 로컬 `.aws` 파일이나 장기 AWS 키를 서버에 복사하지 않는다.

`deploy/aws_runtime.py`가 앱에 필요한 설정만 추린다. `AWS_PROFILE`, AWS 키·세션 토큰과 DB 관리자 비밀번호는 제외하고, DB 계정이 `vidsearch_app`인지 검사한다. 앱 DB 연결은 공식 CA로 인증서와 호스트 이름을 검증한다.

배포 패키지는 기존 비공개 S3의 `deployments/{release}/`에 SSE-S3 암호화로 저장한다. 앱 OAuth·OpenAI·DB 설정을 포함하므로 일반 공유 파일로 취급하지 않는다. 서버는 실행 역할로 내려받아 체크섬을 검사하고, 런타임 환경 파일은 root의 0600 권한으로 보관한다. 환경 파일은 이미지에 들어가지 않는다. 운영 환경의 별도 Secret Manager 구성은 이 포트폴리오 배포에 포함하지 않았다.

코드 변경을 반영할 때는 먼저 이미지를 빌드하고 새 패키지를 배포한다.

```bash
docker build --platform linux/amd64 -f backend/Dockerfile -t vidsearch-backend:ec2 .
docker build --platform linux/amd64 -f frontend/Dockerfile -t vidsearch-web:ec2 .
make aws-package
make aws-deploy
make aws-smoke
```

패키지와 실행 결과는 Git에서 제외한 `backups/ec2/`에 보관한다. `install-on-host.sh`는 `/opt/vidsearch/current`를 해당 릴리스로 연결하고 `vidsearch.service`를 시작한다. 배포 당시 작업 중인 코드를 포함하며 자동으로 Git 커밋을 만들지 않는다.

## 네트워크와 RDS

EC2는 SSM·S3·외부 API 접근을 위해 공인 IPv4를 사용한다. 외부 웹·SSH 접속은 열지 않는다. RDS는 서버 접근 확인 후 비공개로 전환하고 기존 PC의 직접 접속 규칙을 제거한다. DB 5432는 앱 보안 그룹에서만 허용한다.

RDS를 비공개로 바꾸면 PC의 기존 `.env`를 이용한 직접 DB 접속은 불가능하다. 이 환경의 시연은 `make aws-tunnel`로 AWS의 API를 사용한다. DB 점검·마이그레이션은 SSM으로 서버 내부에서 실행하며, 앱 계정에 관리자 권한을 추가하지 않는다. 기존 개발용 PostgreSQL과 이전 환경변수 백업은 유지한다.

## 비용과 정리

2026-11-17 AWS Pricing API에서 조회한 시드니 Linux On-Demand 단가는 t3.small 시간당 USD 0.0264, gp3 GB당 월 USD 0.096, 사용 중 공인 IPv4 시간당 USD 0.005다. 730시간과 디스크 16GiB 기준 신규 서버 기본 예상은 월 약 USD 24.46이다. 기존 RDS와 S3·SQS 사용량, 세금·추가 전송량은 별도이며 실제 결제 금액은 계정 크레딧 적용 결과에 따라 달라진다.

EC2를 중지하면 인스턴스 실행 요금과 자동 할당 공인 IPv4 사용은 중단되지만, EBS·RDS·S3 비용은 남는다. 스택 삭제는 서버 디스크도 삭제한다. RDS·S3·SQS는 별도 스택이므로 자동으로 지워지지 않는다. 비공개 배포 패키지 정리도 별도 작업이다.

공식 근거: [SSM 포트 포워딩](https://docs.aws.amazon.com/systems-manager/latest/userguide/session-manager-working-with-sessions-start.html), [IMDS 옵션](https://docs.aws.amazon.com/AWSEC2/latest/UserGuide/configuring-instance-metadata-options.html), [RDS 보안 그룹](https://docs.aws.amazon.com/AmazonRDS/latest/UserGuide/Overview.RDSSecurityGroups.html), [S3 HEAD와 없는 객체의 권한별 응답](https://docs.aws.amazon.com/AmazonS3/latest/API/API_HeadObject.html), [EC2 요금](https://aws.amazon.com/ec2/pricing/on-demand/), [EBS 요금](https://aws.amazon.com/ebs/pricing/).

## 실제 실행 기록

2026-11-17 완료:

- EC2 스택 생성 후 역할 정책 갱신 `UPDATE_COMPLETE`, 인스턴스 ID 유지
- 릴리스 `20261117t070426z-a4f66c9e`, 압축 이미지 302,291,310바이트, 비공개 S3 전송과 서버 체크섬 검사 완료
- API·웹 컨테이너 healthy, 상시 Worker running, `vidsearch.service` active 확인
- RDS 변경 계획에서 DB·보안 그룹 모두 교체 없음 확인 후 적용, `PubliclyAccessible=false`, DB 5432 접근 원본은 앱 보안 그룹 하나만 유지
- EC2 인바운드 없음, IMDSv2 필수·hop limit 2, 암호화 16GiB EBS, CPU 크레딧 standard 확인
- 백엔드 74개 테스트 통과: 기존 70개와 런타임 설정 보안 검증 4개, 실패·건너뛰기 없음
- EC2 실제 검증 25개 항목 통과: 실행 역할 인증, DB TLS·앱 계정, Nginx·API, 업로드, 상시 Worker 처리, S3 원본·썸네일, 서명 URL GET·HEAD, 무서명 403, 타 사용자 404, 삭제 후 객체 없음 확인
- 합성 사용자·영상·작업을 정리하고 기존 DB 12개 테이블의 전체 행 수·해시 일치 확인
- SQS·DLQ 대기/처리 중/지연 메시지 0건, 기존 사용자 미디어 3개·172,114바이트 유지 확인
- 로컬 SSM 터널에서 화면·정적 파일·API·인증 차단·Google 로그인 이동·localhost 콜백 주소 6개 확인
- OpenAI 호출 없음. 실제 외부 계정 승인, Dropbox·Drive 다운로드, AI 전사 품질, 장기 부하·EC2 전체 재부팅은 별도 검증 대상

테스트 보고서는 `reports/backend/index.html`, EC2 결과는 `backups/ec2/smoke-report.json`, 로컬 접속 결과는 `backups/ec2/client-check.json`, 인프라 최종 상태는 `backups/ec2/final-verification.json`에 보관한다. SSM 터널은 세션 종료·유휴 만료 시 `make aws-tunnel`로 다시 연결한다.
