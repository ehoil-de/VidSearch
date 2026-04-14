PYTHON = backend/.venv/bin/python
WORKER = $(PYTHON) -m backend.worker.worker
VIDEOS = backend/uploads/videos

LANGUAGE ?= en

run-%:
	$(WORKER) $(VIDEOS)/$*

transcribe-%:
	$(WORKER) $(VIDEOS)/$* --transcribe --language $(LANGUAGE)

api:
	backend/.venv/bin/uvicorn backend.api.main:app --reload

 # make run-sample_vid.mp4                    메타데이터 + 오디오 추출
 # make transcribe-sample_vid.mp4             + 전사 (기본 영어)
 # make transcribe-sample_vid.mp4 LANGUAGE=ko + 전사 (한국어)
 # make api                                   FastAPI 서버 실행
