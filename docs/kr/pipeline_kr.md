# Pipeline

## TL;DR

- 현재 동작하는 흐름은 로컬 비디오 -> `ffprobe` 메타데이터 추출 -> `ffmpeg` 오디오 추출 -> JSON 출력입니다.
- 구현 코드는 `backend/worker/services/media.py`와 `backend/worker/worker.py`에 있습니다.
- 전사, 요약, DB 저장, 잡 오케스트레이션은 아직 계획 단계입니다.

## 현재 흐름

현재 파이프라인은 로컬 비디오 파일을 처리하는 작은 worker 중심 흐름만 구현되어 있습니다.

1. `backend/uploads/sample_vid.mp4` 같은 로컬 비디오를 읽습니다.
2. `ffprobe`로 메타데이터를 추출합니다.
3. `16 kHz` 모노 `wav` 오디오를 추출합니다.
4. 결과를 JSON으로 stdout에 출력합니다.

현재 구현 위치:

- `backend/worker/services/media.py`
- `backend/worker/worker.py`

## 입력과 출력

현재 입력:

- 로컬 비디오 파일 경로

현재 출력:

- 재생 시간, 코덱, 해상도, 오디오 존재 여부 등의 비디오 메타데이터
- `backend/uploads/audio` 아래에 저장되는 추출 오디오 파일
- worker CLI가 출력하는 JSON 결과

## 현재 단계

### 메타데이터 추출

worker가 `ffprobe`를 사용해 소스 비디오의 구조화된 메타데이터를 수집합니다.

### 오디오 추출

worker가 `ffmpeg`를 사용해 전사용으로 적합한 `16 kHz` 모노 `wav` 파일을 생성합니다.

## 계획된 단계

아래 단계들은 목표 파이프라인에 포함되지만 아직 구현되지 않았습니다.

- asset 등록
- 분석 잡 생성
- Whisper 전사
- transcript 정규화
- LLM 요약 및 키워드 생성
- 데이터베이스 저장
- 검색 및 탐색 기능

## 실패 지점

현재 구현 범위에서 예상되는 주요 실패 지점은 다음과 같습니다.

- 비디오 파일이 없거나 경로가 잘못된 경우
- 지원하지 않거나 손상된 미디어인 경우
- `ffprobe` 실행 실패
- `ffmpeg` 실행 실패
- 사용할 수 있는 오디오가 없는 비디오인 경우

## 요구사항

현재 worker는 시스템에 설치된 아래 바이너리에 의존합니다.

- `ffprobe`
- `ffmpeg`

둘 중 하나라도 `PATH`에 없으면 실행 시 실패합니다.
