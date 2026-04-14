# Week 05 — 개발환경 세팅 + 기술 스택 확정 + FFmpeg 구현 및 테스트

## 작업 내용

- 개발 환경 세팅 (WSL, Python venv, Git)
- 기술 스택 최종 확정
- `backend/worker/services/media.py` 구현
- `backend/worker/worker.py` CLI 엔트리포인트 구현
- ffmpeg/ffprobe 동작 테스트

---

## 세부 내용

### 기술 스택 최종 확정

Next.js + TypeScript 풀스택 구조에서 아래 구조로 전환했다.

- Backend: Python + FastAPI + Worker
- Frontend: React + Vite + TypeScript

전환 이유는 2주차에 정리한 판단과 같다.
AI 파이프라인 연동 측면에서 Python 생태계가 더 적합하고, 내가 잘하는 것보다 서비스에 잘 맞는 기술을 선택하는 게 옳다고 판단했다.

### ffprobe 기반 메타데이터 추출 (`probe_video`)

ffprobe를 subprocess로 실행해 비디오의 포맷 및 스트림 정보를 JSON으로 수집한다.
현재는 프로토타입 단계이므로 가져올 수 있는 정보는 최대한 다 가져오는 방향으로 구현했다.

추출 필드:
- 컨테이너 포맷, 재생 시간, 파일 크기, 비트레이트
- 비디오 코덱, 해상도, 프레임레이트
- 오디오 코덱, 샘플레이트, 채널 수, 오디오 존재 여부

ffprobe가 frame rate를 `"30000/1001"` 같은 분수 문자열로 반환하기 때문에 `_parse_fraction` 헬퍼를 별도로 만들어 float fps로 변환했다.

### ffmpeg 기반 오디오 추출 (`extract_audio`)

ffmpeg를 subprocess로 실행해 비디오에서 오디오 스트림만 분리한다.
이후 Whisper 전사에서 재사용할 수 있도록 16kHz 모노 16-bit PCM wav 포맷으로 추출했다.

출력 경로는 `backend/uploads/audio/<video_stem>.wav`로 고정한다.

### CLI 엔트리포인트 (`worker.py`)

argparse로 CLI 옵션을 정의하고, `probe_video`와 `extract_audio`를 순서대로 실행한다.
최종 결과를 JSON으로 stdout에 출력해 이후 DB 저장이나 API 연결이 쉽도록 구성했다.

---

## 다음 주 계획

- OpenAI Whisper API 연동
- 전사 결과 파일 저장 구조 구현
- 기존 worker 파이프라인과 통합
