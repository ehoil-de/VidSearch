# VidSearch

## 프로젝트 개요

영상 콘텐츠의 생산과 소비가 급격히 증가하면서, 영상 데이터를 효율적으로 관리하고 활용하는 것이 중요한 문제로 대두되고 있다.
특히 영상 편집자나 콘텐츠 제작자는 편집 작업 자체보다 푸티지 관리와 필요한 장면을 다시 찾는 과정에서 많은 시간을 소모한다.
기존 도구들(Adobe Premiere, Frame.io, Dropbox 등)은 강력한 편집이나 협업 기능을 제공하지만, 영상 내부 내용을 기반으로 특정 장면을 빠르게 탐색하는 기능은 충분하지 않다.

VidSearch는 이 문제를 해결하기 위해, 영상의 음성을 텍스트와 타임스탬프로 변환하고 이를 기반으로 검색과 클립 관리가 가능한 영상 라이브러리 시스템을 구현하는 것을 목표로 한다.

이 프로젝트는 로컬 비디오 처리와 음성 전사를 중심으로 만든 미디어 데이터 파이프라인이다.
원본 비디오 파일에서 메타데이터를 추출하고, 오디오를 추출한 뒤 Whisper로 전사해 검색 지향 처리에 활용할 수 있는 구조화된 결과를 만드는 흐름에 초점을 둔다.

현재 버전의 프로젝트는 다음에 집중한다.

- Python 기반 로컬 비디오 처리
- `ffprobe` 기반 메타데이터 추출
- `ffmpeg` 기반 오디오 추출
- OpenAI Whisper API 기반 음성 전사 및 구간별 타임스탬프 저장
- 현재 파이프라인 구간을 실행할 수 있는 작은 worker CLI
- 시작점 수준의 최소 FastAPI 앱
- 이후 UI 계층을 위한 최소 `React + Vite` 프론트엔드 스캐폴드
- 현재 파이프라인과 목표 아키텍처 문서화

**이 프로젝트는 현재 진행 중이다.**
**현재 구현에는 메타데이터 추출, 오디오 추출, Whisper 전사가 가능한 실행형 worker 파이프라인과 관련 문서가 포함되어 있다.**

---

## 기술 스택 선택 근거

초기 제안 단계에서는 백엔드를 Node.js + TypeScript로 계획했으나, AI 파이프라인 연동 과정에서 Python 기반으로 전환했다.
Python은 OpenAI SDK, Whisper, ffmpeg 연동 등 AI 처리 중심 백엔드에 더 적합한 생태계를 제공하며, FastAPI를 통해 비동기 API 서버도 충분히 구성할 수 있다.
프론트엔드는 React + Vite + TypeScript로 구성하여 백엔드와 언어를 분리하되, UI 레이어는 간결하게 유지한다.

---

## 내가 만든 것

- 로컬 비디오 파일을 읽는 worker 중심 파이프라인 구현
- `ffprobe`를 사용한 구조화된 비디오 메타데이터 추출
- `ffmpeg`를 사용한 `16 kHz` 모노 `wav` 오디오 추출
- OpenAI Whisper API를 사용한 음성 전사 및 구간별 타임스탬프 저장 (`.txt` + `.segments.json`)
- 현재 파이프라인을 실행하고 JSON 결과를 출력하는 CLI 엔트리포인트 추가
- 초기 API 시작점으로 최소 FastAPI 앱 추가
- 현재 파이프라인과 목표 아키텍처 문서화
- `docs/en` 아래 영문 문서 추가

---

## 파이프라인 흐름

> 로컬 비디오 파일
> -> `ffprobe` 메타데이터 추출
> -> `ffmpeg` 오디오 추출
> -> (옵션) Whisper 전사 → `.txt` + `.segments.json` 저장
> -> JSON 출력
> -> 이후 요약 / 검색 단계로 확장 예정

현재 실행 전략:

- 현재 worker는 한 번 실행할 때 로컬 비디오 파일 하나를 처리한다.
- 메타데이터는 실행할 때마다 소스 파일에서 직접 추출한다.
- 오디오 출력도 실행할 때마다 다시 생성한다.
- 전사는 `--transcribe` 옵션으로 선택적으로 실행하며, 결과를 파일로 저장한다.
- 요약, DB 저장 같은 이후 단계는 계획되어 있지만 아직 구현되지 않았다.

---

## 현재 시스템 설계

이 프로젝트는 전체 ingestion 및 retrieval 계층을 붙이기 전에, 먼저 작은 worker 중심 파이프라인을 만드는 방향으로 설계했다.

현재 설계 결정:

**Worker 우선 구현**

- 현재 실행 가능한 범위는 데이터베이스나 잡 오케스트레이션보다 미디어 처리에 집중한다.

**로컬 파일 입력**

- 현재 파이프라인은 `backend/uploads` 아래의 로컬 파일에서 시작한다.

**구조화된 메타데이터 추출**

- 비디오 메타데이터를 이후 저장에 활용할 수 있는 정규화된 JSON 형태로 수집한다.

**전사용 오디오 출력**

- 이후 speech-to-text 단계에서 재사용할 수 있도록 `16 kHz` 모노 `wav` 형태로 오디오를 추출한다.

**현재 상태와 목표 상태를 분리한 문서**

- 문서에서 이미 구현된 내용과 다음 단계 목표를 분리해 설명한다.

---

## 프로젝트 구조

- `backend/worker/worker.py`: 현재 미디어 파이프라인용 CLI 엔트리포인트
- `backend/worker/services/media.py`: 메타데이터 추출 및 오디오 변환 로직
- `backend/worker/services/transcription.py`: OpenAI Whisper 전사 로직
- `backend/api/main.py`: 최소 FastAPI 앱
- `backend/uploads/videos/`: 입력 비디오 파일 위치
- `backend/uploads/audio/`: 추출된 오디오 출력 위치
- `backend/uploads/metadata/`: 추출된 메타데이터 JSON 출력 위치
- `backend/uploads/transcripts/`: 전사 결과 출력 위치
- `backend/requirements.txt`: backend Python 의존성
- `frontend/`: 최소 `React + Vite` 프론트엔드 스캐폴드
- `docs/pipeline.md`: 현재 파이프라인 개요 (한국어)
- `docs/architecture.md`: 현재 상태와 목표 아키텍처 개요 (한국어)
- `docs/en/pipeline_en.md`: 파이프라인 개요 (영문)
- `docs/en/architecture_en.md`: 아키텍처 개요 (영문)

---

## 주요 학습 포인트

- 오래 걸리는 미디어 처리를 API 요청 경로와 분리해야 하는 이유
- 현재 구현 상태와 목표 아키텍처를 분리해 문서화해야 하는 이유
- 미디어 파이프라인 초기에 전사용 오디오 포맷을 맞춰두는 이유

---

## 한계

- 현재 파이프라인은 로컬 파일 입력만 지원한다.
- 데이터베이스 저장이 아직 없다.
- 잡 큐나 비동기 오케스트레이션이 아직 없다.
- LLM 요약 및 키워드 생성이 아직 구현되지 않았다.
- FastAPI 앱은 아직 최소 시작점 수준이다.
- 프론트엔드는 `React + Vite` 기반의 최소 스캐폴드만 두었고 현재 핵심 워크플로우에는 포함되지 않는다.

---

## 향후 개선 방향

- 구조화된 결과를 저장할 영속 저장소 추가
- 잡 상태 추적 및 비동기 실행 추가
- LLM 요약 및 키워드 생성 추가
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

worker는 아래 도구에 의존한다.

- `ffprobe`
- `ffmpeg`

두 바이너리 모두 `PATH`에서 실행 가능해야 한다.

### 3. worker 파이프라인 실행

```bash
python -m backend.worker.worker
```

이 명령은 다음을 수행한다.

- 기본값으로 `backend/uploads/videos/sample_vid.mp4`를 읽는다.
- 비디오 메타데이터를 추출하고 `backend/uploads/metadata/sample_vid.json`으로 저장한다.
- `backend/uploads/audio/sample_vid.wav`를 생성한다.
- 현재 결과를 JSON으로 출력한다.

### Makefile로 실행 (권장)

```bash
make run-sample_vid.mp4               # 메타데이터 + 오디오 추출
make transcribe-sample_vid.mp4        # + 전사 (기본 영어)
make transcribe-sample_vid.mp4 LANG=ko  # + 전사 (한국어)
make api                              # API 서버 실행
```

영상 파일은 `backend/uploads/videos/` 아래에 두면 된다.

### 직접 실행

다른 입력 파일도 직접 전달할 수 있다.

```bash
python -m backend.worker.worker backend/uploads/videos/video.mp4
python -m backend.worker.worker backend/uploads/videos/video.mp4 --transcribe
python -m backend.worker.worker backend/uploads/videos/video.mp4 --transcribe --language ko
```

현재 파이프라인은 구간별 타임스탬프를 저장하기 때문에 기본 전사 모델로 `whisper-1`을 사용한다.

전사 결과는 아래 경로에 저장된다.

- 전사 텍스트: `backend/uploads/transcripts/txt/<video_name>.txt`
- 구간별 타임스탬프: `backend/uploads/transcripts/segments/<video_name>.segments.json`

### 4. API 서버 실행

```bash
make api
```

현재 참고:

- API는 아직 최소 루트 엔드포인트만 제공한다.

### 5. 참고 사항

- 저장소에는 `frontend/` 아래 최소 `React + Vite` 프론트엔드 스캐폴드도 포함되어 있지만, 현재 핵심 파이프라인 흐름에는 포함되지 않는다.

---
