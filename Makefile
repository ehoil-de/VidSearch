PYTHON = backend/.venv/bin/python
WORKER = $(PYTHON) -m backend.worker.worker
VIDEOS = backend/uploads/videos

LANGUAGE ?= en

# ── 개발 서버 ──────────────────────────────────────────
dev:  ## 백엔드 + 프론트엔드 동시 실행
	$(MAKE) -j2 api frontend

api:  ## FastAPI 서버 실행 (port 8000)
	backend/.venv/bin/uvicorn backend.api.main:app --reload

frontend:  ## Vite 개발 서버 실행 (port 5173)
	cd frontend && npm run dev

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

test-frontend:  ## frontend lint + build 실행
	cd frontend && npm run lint && npm run build

# ── 도움말 ────────────────────────────────────────────
help:  ## 사용 가능한 명령어 출력
	@grep -E '^[a-zA-Z_%\-]+:.*##' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*##"}; {printf "  %-30s %s\n", $$1, $$2}'

.PHONY: dev api frontend install install-backend install-frontend test test-backend test-backend-report test-frontend help
