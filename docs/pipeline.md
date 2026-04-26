# Pipeline

## TL;DR

- 현재 동작하는 흐름은 로컬 비디오 -> `ffprobe` 메타데이터 추출 -> `ffmpeg` 오디오/썸네일 추출 -> (옵션) Whisper 전사 -> PostgreSQL 저장이다.
- 구현 코드는 `backend/worker/services/media.py`, `backend/worker/services/transcription.py`, `backend/worker/worker.py`에 있다.
- 요약, 잡 오케스트레이션은 아직 계획 단계이다. DB 저장은 구현 완료.

## 현재 흐름

현재 파이프라인은 로컬 비디오 파일을 처리하는 작은 worker 중심 흐름으로 구현되어 있다.

1. `backend/uploads/videos/sample_vid.mp4` 같은 로컬 비디오를 읽는다.
2. `ffprobe`로 메타데이터를 추출한다.
3. `ffmpeg`로 썸네일 이미지를 추출한다 (5초 시점 jpg, `backend/uploads/images/`에 저장).
4. `16 kHz` 모노 `wav` 오디오를 추출한다.
5. `--transcribe` 옵션이 켜진 경우, OpenAI Whisper API로 전사하고 결과를 `.txt`와 `.segments.json`으로 저장한다.
6. API 경유 시 전사 결과와 메타데이터를 PostgreSQL에 저장한다. CLI 실행 시에는 JSON을 stdout에 출력한다.

현재 구현 위치:

- `backend/worker/services/media.py`
- `backend/worker/services/transcription.py`
- `backend/worker/worker.py`

## 입력과 출력

현재 입력:

- 로컬 비디오 파일 경로

현재 출력:

- `backend/uploads/metadata/<video_name>.json`: 재생 시간, 코덱, 해상도, 오디오 존재 여부 등의 비디오 메타데이터
- `backend/uploads/audio/<video_name>.wav`: 추출된 오디오 파일
- `backend/uploads/images/<video_name>.jpg`: 추출된 썸네일 이미지 (5초 시점)
- `backend/uploads/transcripts/txt/<video_name>.txt`: 전사 텍스트 (`--transcribe` 옵션 사용 시)
- `backend/uploads/transcripts/segments/<video_name>.segments.json`: 구간별 타임스탬프 (`--transcribe` 옵션 사용 시)
- worker CLI가 출력하는 JSON 결과 (위 경로들과 내용을 모두 포함)

## 현재 단계

### 메타데이터 추출

worker가 `ffprobe`를 사용해 소스 비디오의 구조화된 메타데이터를 수집한다.

### 오디오 추출

worker가 `ffmpeg`를 사용해 전사용으로 적합한 `16 kHz` 모노 `wav` 파일을 생성한다.

### Whisper 전사

`--transcribe` 옵션 사용 시, worker가 OpenAI Whisper API(`whisper-1`)를 호출해 오디오를 전사한다.
결과는 두 가지 형태로 `backend/uploads/transcripts/` 아래 하위 폴더에 분리 저장된다.

- `txt/<video_name>.txt`: 사람이 읽기 쉬운 텍스트
- `segments/<video_name>.segments.json`: 구간별 시작/종료 타임스탬프와 텍스트

API 경유 시에는 위 파일과 함께, 전사 결과를 PostgreSQL의 `videos.full_text` 및 `segments` 테이블에도 저장한다.

## 오디오 추출 관련 추후 고려사항

### 포맷 변경 (WAV → MP3)

현재는 WAV(무압축 PCM)로 추출하고 있다.
WAV는 무손실이지만 파일 크기가 크기 때문에, 영상이 길어지면 OpenAI API의 25MB 파일 크기 제한에 걸릴 수 있다.

MP3로 바꾸면 같은 16kHz mono 기준으로 약 1/10 크기로 줄어든다.
Whisper는 음성 인식 목적이라 MP3 손실 압축이 전사 정확도에 실질적인 영향을 주지 않는다.
단, 현재 샘플 영상 수준에서는 문제가 없어 당장 변경하지 않고 추후 긴 영상 지원 시점에 함께 고려한다.

### 긴 영상 분할 처리

25MB 제한을 초과하는 긴 영상은 오디오를 청크 단위로 분할해 전사한 뒤 결과를 합치는 방식이 필요하다.
단순히 파일 크기로 자르면 문장 중간에서 잘려 경계 부분의 전사 품질이 떨어질 수 있다.
ffmpeg의 `silencedetect` 필터로 무음 구간을 감지해 자연스러운 경계에서 분할하는 방식을 도입할 예정이다.

---

## 계획된 단계

아래 단계들은 목표 파이프라인에 포함되지만 아직 구현되지 않았다.

- **클라우드 연동 및 asset 등록**: 사용자가 Dropbox, Vimeo 등 기존 클라우드 저장소의 영상을 직접 등록. 영상 파일을 중복 저장하지 않고 위치 정보(`source_cloud`, `source_url`)를 참조하는 방식으로 관리. 지원 순서: Dropbox (1차) → Vimeo (2차) → Google Drive (3차).
- **분석 잡 생성**: 등록된 asset에 대한 처리 작업을 비동기로 큐에 추가.
- **LLM 요약 및 키워드 생성**: OpenAI API를 활용해 영상 전체 내용을 요약하고 검색에 활용할 키워드를 생성.
- **25MB 초과 오디오 분할 처리**: 긴 영상의 오디오를 무음 구간 기준으로 분할해 청크 단위로 전사한 뒤 타임스탬프 오프셋을 보정해 결합.
- **검색 기능**: 저장된 자막, 요약, 키워드를 대상으로 키워드 또는 문장 입력으로 관련 구간을 탐색.
- **클립 저장 및 공유**: 검색 결과에서 원하는 timestamp 구간을 클립으로 저장하고 링크 기반으로 공유.

## 실패 지점

현재 구현 범위에서 예상되는 주요 실패 지점은 다음과 같다.

- 비디오 파일이 없거나 경로가 잘못된 경우
- 지원하지 않거나 손상된 미디어인 경우
- `ffprobe` 실행 실패
- `ffmpeg` 실행 실패
- 사용할 수 있는 오디오가 없는 비디오인 경우

## 요구사항

현재 worker는 시스템에 설치된 아래 바이너리에 의존한다.

- `ffprobe`
- `ffmpeg`

둘 중 하나라도 `PATH`에 없으면 실행 시 실패한다.
