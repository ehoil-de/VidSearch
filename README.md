# VidSearch

## 프로젝트 개요

이 프로젝트는 로컬 비디오 처리를 중심으로 만든 입문용 미디어 데이터 파이프라인입니다.
원본 비디오 파일에서 메타데이터를 추출하고, 이후 검색 지향 처리에 활용할 수 있는 형태로 오디오를 준비하는 흐름에 초점을 두고 있습니다.

현재 버전의 프로젝트는 다음에 집중합니다.

- Python 기반 로컬 비디오 처리
- `ffprobe` 기반 메타데이터 추출
- `ffmpeg` 기반 오디오 추출
- 현재 파이프라인 구간을 실행할 수 있는 작은 worker CLI
- 시작점 수준의 최소 FastAPI 앱
- 이후 UI 계층을 위한 최소 `React + Vite` 프론트엔드 스캐폴드
- 현재 파이프라인과 목표 아키텍처 문서화

**이 프로젝트는 현재 진행 중입니다.**
**현재 구현에는 메타데이터 및 오디오 추출이 가능한 실행형 worker 파이프라인과 관련 문서가 포함되어 있습니다.**

---

## 내가 만든 것

- 로컬 비디오 파일을 읽는 worker 중심 파이프라인 구현
- `ffprobe`를 사용한 구조화된 비디오 메타데이터 추출
- `ffmpeg`를 사용한 `16 kHz` 모노 `wav` 오디오 추출
- 현재 파이프라인을 실행하고 JSON 결과를 출력하는 CLI 엔트리포인트 추가
- 초기 API 시작점으로 최소 FastAPI 앱 추가
- 현재 파이프라인과 목표 아키텍처 문서화
- `docs/kr` 아래 한국어 문서 추가

---

## 파이프라인 흐름

> 로컬 비디오 파일
> -> `ffprobe` 메타데이터 추출
> -> `ffmpeg` 오디오 추출
> -> JSON 출력
> -> 이후 전사 / 요약 / 검색 단계로 확장 예정

현재 실행 전략:

- 현재 worker는 한 번 실행할 때 로컬 비디오 파일 하나를 처리합니다.
- 메타데이터는 실행할 때마다 소스 파일에서 직접 추출합니다.
- 오디오 출력도 실행할 때마다 다시 생성합니다.
- 전사, 요약, 저장 같은 이후 단계는 계획되어 있지만 아직 구현되지 않았습니다.

---

## 현재 시스템 설계

이 프로젝트는 전체 ingestion 및 retrieval 계층을 붙이기 전에, 먼저 작은 worker 중심 파이프라인을 만드는 방향으로 설계했습니다.

현재 설계 결정:

**Worker 우선 구현**

- 현재 실행 가능한 범위는 데이터베이스나 잡 오케스트레이션보다 미디어 처리에 집중합니다.

**로컬 파일 입력**

- 현재 파이프라인은 `backend/uploads` 아래의 로컬 파일에서 시작합니다.

**구조화된 메타데이터 추출**

- 비디오 메타데이터를 이후 저장에 활용할 수 있는 정규화된 JSON 형태로 수집합니다.

**전사용 오디오 출력**

- 이후 speech-to-text 단계에서 재사용할 수 있도록 `16 kHz` 모노 `wav` 형태로 오디오를 추출합니다.

**현재 상태와 목표 상태를 분리한 문서**

- 문서에서 이미 구현된 내용과 다음 단계 목표를 분리해 설명합니다.

---

## 프로젝트 구조

- `backend/worker/worker.py`: 현재 미디어 파이프라인용 CLI 엔트리포인트
- `backend/worker/services/media.py`: 메타데이터 추출 및 오디오 변환 로직
- `backend/api/main.py`: 최소 FastAPI 앱
- `backend/uploads/`: 샘플 입력 비디오 및 추출 오디오 출력 위치
- `backend/requirements.txt`: backend Python 의존성
- `frontend/`: 최소 `React + Vite` 프론트엔드 스캐폴드
- `docs/pipeline.md`: 현재 파이프라인 개요
- `docs/architecture.md`: 현재 상태와 목표 아키텍처 개요
- `docs/kr/pipeline_kr.md`: 한국어 파이프라인 문서
- `docs/kr/architecture_kr.md`: 한국어 아키텍처 문서

---

## 주요 학습 포인트

- 오래 걸리는 미디어 처리를 API 요청 경로와 분리해야 하는 이유
- 현재 구현 상태와 목표 아키텍처를 분리해 문서화해야 하는 이유
- 미디어 파이프라인 초기에 전사용 오디오 포맷을 맞춰두는 이유

---

## 한계

- 현재 파이프라인은 로컬 파일 입력만 지원합니다.
- 데이터베이스 저장이 아직 없습니다.
- 잡 큐나 비동기 오케스트레이션이 아직 없습니다.
- Whisper 전사가 아직 구현되지 않았습니다.
- LLM 요약 및 키워드 생성이 아직 구현되지 않았습니다.
- FastAPI 앱은 아직 최소 시작점 수준입니다.
- 프론트엔드는 `React + Vite` 기반의 최소 스캐폴드만 두었고 현재 핵심 워크플로우에는 포함되지 않습니다.

---

## 향후 개선 방향

- 구조화된 결과를 저장할 영속 저장소 추가
- 잡 상태 추적 및 비동기 실행 추가
- Whisper 전사 연동
- 요약 및 키워드 생성 추가
- 로컬 파일 외에 클라우드 기반 미디어 소스 지원
- backend 파이프라인이 더 정리되면 `React + Vite` 프론트엔드 확장
- backend 파이프라인이 더 정리될 때까지 프론트엔드는 최소 수준으로 유지

---

## 실행 방법

### 1. backend 의존성 설치

```bash
pip install -r backend/requirements.txt
```

### 2. 시스템 도구 설치 확인

worker는 아래 도구에 의존합니다.

- `ffprobe`
- `ffmpeg`

두 바이너리 모두 `PATH`에서 실행 가능해야 합니다.

### 3. worker 파이프라인 실행

```bash
python -m backend.worker.worker
```

이 명령은 다음을 수행합니다.

- 기본값으로 `backend/uploads/sample_vid.mp4`를 읽습니다.
- 비디오 메타데이터를 추출합니다.
- `backend/uploads/audio/sample_vid.wav`를 생성합니다.
- 현재 결과를 JSON으로 출력합니다.

다른 입력 파일도 직접 전달할 수 있습니다.

```bash
python -m backend.worker.worker /path/to/video.mp4
```

OpenAI API로 전사까지 실행하려면 다음 옵션을 사용합니다.

```bash
python -m backend.worker.worker --transcribe
```

이 경우 아래 파일도 저장됩니다.

- 전사 텍스트: `backend/uploads/transcripts/<video_name>.txt`
- 구간별 타임스탬프: `backend/uploads/transcripts/<video_name>.segments.json`

현재 파이프라인은 구간별 타임스탬프를 저장하기 때문에 기본 전사 모델로 `whisper-1`을 사용합니다.

전사 언어 기본값은 `--language en`이고, `VidSearch`, `ffmpeg`, `ffprobe`, `Whisper`, `OpenAI API` 같은 기술 용어를 포함한 기본 prompt를 사용합니다.

필요하면 직접 바꿀 수 있습니다.

```bash
python -m backend.worker.worker --transcribe --language ko --prompt "VidSearch, ffmpeg, ffprobe, Whisper API, OpenAI API"
```

### 4. API 서버 실행

```bash
uvicorn backend.api.main:app --reload
```

현재 참고:

- API는 아직 최소 루트 엔드포인트만 제공합니다.

### 5. 참고 사항

- 저장소에는 `frontend/` 아래 최소 `React + Vite` 프론트엔드 스캐폴드도 포함되어 있지만, 현재 핵심 파이프라인 흐름에는 포함되지 않습니다.

---
