# Week 06 — Whisper 분석 구현 및 테스트 + 기존 환경과 통합

## 작업 내용

- `backend/worker/services/transcription.py` 구현
- OpenAI Whisper API 연동 및 테스트
- 전사 모델 변경 (GPT → Whisper)
- 전사 결과 저장 구조 구현 (txt + segments.json)
- `worker.py`에 전사 파이프라인 통합

---

## 세부 내용

### 초기 구현 및 모델 변경

처음에는 실험 목적으로 영상을 전사해 텍스트로 변환하는 것만 확인했다.
txt 파일 저장까지 성공했으나, 이 프로젝트의 핵심인 타임스탬프를 가져오려면 GPT 모델이 아니라 Whisper 모델을 사용해야 한다는 것을 확인했다.
이에 따라 모델을 `whisper-1`로 변경했다.

### 타임스탬프 단위 결정

Whisper는 타임스탬프를 문장(segment) 단위와 단어(word) 단위로 제공한다.

단어 단위가 더 세밀하지만 토큰 소모와 처리 시간이 더 크다.
이 프로젝트에서 타임스탬프는 검색 결과로 해당 구간을 찾아가기 위한 용도이고, 이후 LLM으로 2차 처리를 거칠 예정이기 때문에 문장 단위로도 충분하다고 판단했다.
따라서 segment 단위 타임스탬프를 선택했다.

### 저장 구조 결정

전사 결과를 두 가지 형태로 저장하기로 했다.

- `<video_name>.txt`: 사람이 읽기 쉬운 텍스트 형태
- `<video_name>.segments.json`: 구간별 타임스탬프와 텍스트가 포함된 JSON

segments.json은 많은 정보를 담고 있어 유용하지만 읽기 불편하고 LLM 토큰 소모도 크다.
단순히 텍스트만 필요한 경우에는 txt 파일을 사용하고, 타임스탬프가 필요한 경우에는 segments.json을 사용하는 방식으로 두 파일을 병행하기로 했다.

### worker.py 통합

`--transcribe` 옵션을 추가해 필요할 때만 전사를 수행하도록 구성했다.
기존 메타데이터 추출 및 오디오 추출 흐름에 전사 단계를 선택적으로 붙이는 구조로 통합했다.

---

## 현재 파이프라인 상태

로컬 비디오 → ffprobe 메타데이터 추출 → ffmpeg 오디오 추출 → Whisper 전사 → txt + segments.json 저장 → JSON 출력

---

## 다음 단계 계획

- PostgreSQL DB 연동
- FastAPI 엔드포인트 구현
- LLM 요약 및 키워드 생성 추가
