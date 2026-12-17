PYTHON = backend/.venv/bin/python
WORKER = $(PYTHON) -m backend.worker.worker
VIDEOS = backend/uploads/videos

LANGUAGE ?= en
DEMO_ENV_FILE ?= .env.demo
DEMO_COMPOSE = DEMO_ENV_FILE=$(DEMO_ENV_FILE) docker compose --env-file $(DEMO_ENV_FILE) -f compose.demo.yml

# ── 개발 서버 ──────────────────────────────────────────
dev:  ## 백엔드 + 프론트엔드 동시 실행
	$(MAKE) -j2 api frontend

api:  ## FastAPI 서버 실행 (port 8000)
	backend/.venv/bin/uvicorn backend.api.main:app --reload

frontend:  ## Vite 개발 서버 실행 (port 5173)
	cd frontend && npm run dev

# ── Docker Compose 전체 실행 ───────────────────────────
up:  ## DB·MinIO·API·웹 전체 컨테이너 실행 (http://localhost:5173)
	docker compose up -d --build

down:  ## 전체 컨테이너 중지 (데이터 볼륨은 유지)
	docker compose down

logs:  ## 컨테이너 로그 확인
	docker compose logs -f api web minio

# ── 의존성 설치 ────────────────────────────────────────
install: install-backend install-frontend  ## 전체 의존성 설치

install-backend:  ## Python 패키지 설치
	cd backend && python -m venv .venv && .venv/bin/pip install -r requirements.txt

install-frontend:  ## Node 패키지 설치
	cd frontend && npm install

# ── Worker CLI ─────────────────────────────────────────
run-%:  ## 메타데이터 + 오디오 추출  예: make run-sample_vid.mp4
	$(WORKER) $(VIDEOS)/$*

transcribe-%:  ## 전사 포함 실행  예: make transcribe-sample_vid.mp4 LANGUAGE=ko
	$(WORKER) $(VIDEOS)/$* --transcribe --language $(LANGUAGE)

# ── 검증 ───────────────────────────────────────────────
test: test-backend test-frontend  ## 백엔드 테스트 + 프런트 검증

test-backend:  ## backend unittest 실행
	backend/.venv/bin/python -m unittest discover -s backend/tests -v

test-backend-report:  ## backend 테스트 실행 및 HTML/JSON/로그 보고서 생성
	$(PYTHON) -m backend.test_report

queue-worker:  ## SQS 독립 분석 Worker 실행 (.env의 TASK_QUEUE=sqs 필요)
	$(PYTHON) -m backend.worker.consumer

aws-package:  ## EC2용 이미지·앱 설정 패키지 생성 (ec2 이미지 빌드 후)
	$(PYTHON) -m deploy.ec2_deploy package

aws-deploy:  ## 준비한 패키지를 비공개 S3와 SSM으로 EC2에 배포
	$(PYTHON) -m deploy.ec2_deploy deploy

aws-smoke:  ## EC2 웹·API·상시 Worker·RDS·S3·SQS 실제 검증
	$(PYTHON) -m deploy.ec2_deploy smoke

aws-tunnel:  ## localhost:5173으로 EC2 시연 접속 (Ctrl+C로 터널 종료)
	$(PYTHON) -m deploy.ec2_deploy tunnel

aws-db:  ## EC2 RDS 현황 조회 (pgvector·임베딩 상태 출력)
	$(PYTHON) -m deploy.ec2_deploy db_query

aws-status:  ## 시연 EC2 상태 확인
	$(PYTHON) -m deploy.ec2_deploy status

aws-stop:  ## 시연 EC2 중지 (RDS·EBS·S3는 유지)
	$(PYTHON) -m deploy.ec2_deploy stop

aws-start:  ## 시연 EC2 시작 (SSM 연결 준비 후 aws-tunnel 실행)
	$(PYTHON) -m deploy.ec2_deploy start

test-frontend:  ## frontend lint + build 실행
	cd frontend && npm run lint && npm run build

demo-config:  ## 데모 컨테이너 설정 검증
	$(DEMO_COMPOSE) config --quiet

demo-build:  ## 데모 API/프론트 이미지 빌드
	$(DEMO_COMPOSE) build api web

demo-up:  ## 별도 데모 DB 마이그레이션 후 컨테이너 실행
	$(DEMO_COMPOSE) up -d --build

demo-down:  ## 데모 컨테이너 중지 및 제거 (볼륨 유지)
	$(DEMO_COMPOSE) down

demo-logs:  ## 데모 API/프론트 로그 확인
	$(DEMO_COMPOSE) logs --tail=100 -f api web

# ── 도움말 ────────────────────────────────────────────
help:  ## 사용 가능한 명령어 출력
	@grep -E '^[a-zA-Z_%\-]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*##"}; {printf "  %-30s %s\n", $$1, $$2}'

.PHONY: dev api frontend up down logs install install-backend install-frontend test test-backend test-backend-report test-frontend queue-worker aws-package aws-deploy aws-smoke aws-tunnel aws-db aws-status aws-stop aws-start demo-config demo-build demo-up demo-down demo-logs help

