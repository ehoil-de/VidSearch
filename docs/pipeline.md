# Pipeline

## TL;DR

- 현재 동작하는 흐름은 로컬 비디오, Dropbox 경로, Google Drive 파일 → `ffprobe` 메타데이터 추출 → `ffmpeg` 오디오/썸네일 추출 → 청크 분할 → 병렬 Whisper 전사 → GPT-4.1-mini LLM 분석 → PostgreSQL 저장이다.
- 구현 코드는 `backend/worker/services/media.py`, `backend/worker/services/transcription.py`, `backend/worker/services/analysis.py`, `backend/worker/worker.py`에 있다.

## 현재 흐름

### 1. 메타데이터 추출

`ffprobe`로 비디오의 포맷/스트림 정보를 JSON으로 읽는다.  
재생 시간, 코덱, 해상도, FPS, 오디오 유무 등을 정규화해 반환한다. API 분석 흐름에서는 DB 저장 후 메타데이터 JSON 파일을 정리한다.

### 2. 썸네일 추출

`ffmpeg`로 5초 시점의 프레임 1장을 jpg로 추출한다.  
영상 길이가 5초 미만이면 0초로 대체한다.  
결과는 `backend/uploads/images/<id>.jpg`에 저장되며 `/images/<id>.jpg` 경로로 서빙된다.

### 3. 오디오 추출

`ffmpeg`로 전사용 오디오를 생성한다. 업로드 시 포맷을 선택할 수 있다.

| 포맷 | 설정 | 특징 |
|------|------|------|
| MP3 (기본) | 32kbps mono 16kHz | 약 87분/20MB. Whisper 25MB 제한에 넉넉 |
| WAV | PCM s16le mono 16kHz | 무손실, 약 10분/20MB |

### 4. 청크 분할

오디오 길이에 따라 청크로 분할한다.

- MP3: 80분 단위 기준으로 청크 수 계산
- WAV: 9분 단위 기준으로 청크 수 계산
- 분할이 필요 없으면(청크 수 1개) 원본 파일 그대로 사용
- 각 청크 끝에 **30초 overlap**을 추가해 경계 품질 보완
- 마지막 청크는 overlap 없이 원본 끝까지 포함

청크 파일은 분석 중 `backend/uploads/audio/<id>/` 하위에 `<id>_chunk00.mp3` 형태로 생성되고, API 분석 완료 후 정리된다.

### 5. 병렬 전사

청크별로 OpenAI Whisper API(`whisper-1`)를 호출한다.  
**최대 4개 동시** 처리(`asyncio.Semaphore(4)`).

overlap 구간 병합:
1. 이전 청크 끝부터 30초를 거슬러 올라가 마지막으로 문장 부호(`.!?。！？…`)로 끝나는 세그먼트를 찾는다.
2. 해당 지점(cutoff)까지만 이전 청크 결과를 채택한다.
3. 현재 청크는 cutoff 이후부터 채택한다.

Worker는 병합된 전사 텍스트와 세그먼트 JSON을 생성하고, API 서버는 이를 `videos.full_text`와 `segments` 테이블에 저장한다.
CLI 직접 실행 시에는 `backend/uploads/transcripts/` 아래 파일이 남을 수 있지만, API 분석 흐름에서는 DB 저장 후 전사 파일을 정리한다.

### 6. LLM 분석

전사 완료 후 GPT-4.1-mini로 분석을 수행한다.

| 출력 | 설명 |
|------|------|
| `summary` | 최대 5문장 요약 |
| `keywords` | 최대 10개 핵심 키워드 |
| `mvk` | keywords 중 가장 중요한 3개 (Most Valuable Keywords) |

업로드 시 **분석 언어**를 별도로 지정할 수 있어 전사 언어와 다른 언어로 요약/키워드를 생성할 수 있다.  
응답은 JSON 모드로 보장되며, `summaries` 테이블에 저장된다.

### 7. DB 저장

| 테이블 | 저장 내용 |
|--------|-----------|
| `videos` | 메타데이터, 상태, full_text, thumbnail_url |
| `segments` | 구간별 타임스탬프와 텍스트 |
| `summaries` | summary, keywords, mvk |
| `clip_libraries` | 여러 선택 구간을 묶은 클립 라이브러리 제목, 설명, 선정 이유, 키워드 |
| `clip_library_items` | 클립 라이브러리에 포함된 원본 영상 구간, 순서, 구간 전사 텍스트 |
| `cloud_tokens` | Dropbox/Google Drive OAuth 토큰 및 계정 정보 |

### 8. DB 기반 검색

분석이 완료된 후 프론트엔드는 `/search?q=...`를 호출해 PostgreSQL에서 직접 검색할 수 있다.

현재 검색 대상:
- `videos.filename`
- `segments.text`
- `summaries.keywords`
- `summaries.mvk`

현재 검색 방식:
- PostgreSQL `ILIKE` 기반 문자열 검색
- `completed` 상태 영상만 대상
- 결과는 영상별로 그룹핑
- 각 결과마다 `matched_segments`, `matched_keywords`, `match_types` 반환

---

## 입력과 출력

입력:
- 로컬 비디오 파일 (MP4, MOV, AVI, MKV, WebM)
- Dropbox 파일 경로 (`/dropbox/analyze` 경유)
- Google Drive 파일 ID (`/google-drive/analyze` 경유)

파일 출력:
- `backend/uploads/images/<id>.jpg`: 썸네일 이미지. 서비스에서 유지되며 `/images/<id>.jpg`로 서빙된다.
- `backend/uploads/metadata/<id>.json`: 분석 중 생성되는 비디오 메타데이터 파일. API 분석 완료 후 정리된다.
- `backend/uploads/audio/<id>.mp3` or `.wav`: 분석 중 생성되는 추출 오디오. API 분석 완료 후 정리된다.
- `backend/uploads/audio/<id>/`: 긴 영상 분석 중 생성되는 청크 오디오 파일. API 분석 완료 후 정리된다.
- `backend/uploads/transcripts/txt/<id>/merged.txt`: 분석 중 생성되는 전사 텍스트. API 분석 완료 후 정리된다.
- `backend/uploads/transcripts/segments/<id>/merged.segments.json`: 분석 중 생성되는 구간별 타임스탬프. API 분석 완료 후 정리된다.

DB 출력:
- `videos`, `segments`, `summaries`, `folders`, `clip_libraries`, `clip_library_items`, `cloud_tokens` 테이블

---

## 요구사항

- `ffprobe`, `ffmpeg` — `PATH`에 있어야 한다
- `OPENAI_API_KEY` — Whisper 전사 및 GPT LLM 분석에 사용

---

## 실패 지점

- 비디오 파일 없거나 경로 잘못된 경우
- 오디오 트랙이 없는 영상 (`has_audio = false`)
- ffprobe / ffmpeg 실행 실패
- `OPENAI_API_KEY` 미설정
- 전사 결과가 빈 텍스트인 경우

---

## 계획된 단계

- **클라우드 연동 안정화**: Dropbox/Google Drive 권한 범위와 오류 처리 개선
- **검색 고도화**: pgvector 의미 검색, 랭킹 개선, 하이라이팅
- **클립 고도화**: 공유 링크 발급, 실제 영상 구간 내보내기
