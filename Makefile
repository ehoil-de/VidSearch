PYTHON = backend/.venv/bin/python
WORKER = $(PYTHON) -m backend.worker.worker

VIDEO   ?= backend/uploads/sample_vid.mp4
LANG    ?= en

run:
	$(WORKER) $(VIDEO)

transcribe:
	$(WORKER) $(VIDEO) --transcribe --language $(LANG)

api:
	backend/.venv/bin/uvicorn backend.api.main:app --reload

 # make run     						 메타데이터 + 오디오 추출
 # make transcribe                       + 전사 (기본 영어)
 # make transcribe LANG=ko               + 전사 (한국어)
 # make transcribe VIDEO=path/to/vid.mp4 다른 파일 지정
 # make api                              FastAPI 서버 실행