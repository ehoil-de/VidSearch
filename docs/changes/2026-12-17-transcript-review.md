# 전사 검수와 내보내기

- 날짜: 2026-12-17
- 브랜치: `feat/transcript-review` (`feat/minio-storage`에서 분기)

## 개요

Whisper·LLM이 만든 전사 결과를 **자동 라벨**로 보고, 사람이 **검수**(수정·승인·되돌리기)한 뒤 **내보내기**(SRT·VTT·JSON 데이터셋)까지 하는 흐름을 추가했다.

- 백로그의 "전사 결과 편집"과 "구간 내보내기"를 함께 처리했다.
- 라벨링 도메인의 "자동 라벨링 → 검수 → 데이터셋 export" 구조와 같은 형태로 만들었다.

## 변경 사항

| 커밋 | 내용 |
|------|------|
| `f7a43fb` feat | 마이그레이션 `h5c1d9e3f702`: `segments.review_status`·`reviewed_at` 추가, `segment_revisions` 테이블 신설 |
| `2f3c341` feat | `backend/api/review.py`: 수정·승인·되돌리기·이력 조회 API. 수정 시 `full_text`와 검색 문서 갱신. 영상 응답에 `review_status`·검수 집계 추가 |
| `6047cb4` feat | `GET /videos/{id}/export`: SRT·VTT 자막, `vidsearch.transcript.v1` JSON 데이터셋, `approved_only` 필터 |
| `f88cb51` feat | 프론트: 구간별 상태 배지, 수정·승인·되돌리기 버튼(`SegmentReviewRow`), 검수 진행률, 내보내기 버튼 |
| `efbac46` docs | `docs/api.md`, README, `docs/architecture.md`, 화면 캡처 |

## 설계 결정

### 1. 수정 이력: 이력 테이블

| 선택지 | 장점 | 단점 |
|--------|------|------|
| **`segment_revisions` 이력 테이블 (채택)** | 모든 변경의 이전·이후 값, 수정자, 시각을 남김. 되돌리기 가능. 라벨링 도구의 검수 이력과 같은 구조 | 테이블·API·테스트 증가 |
| `segments`에 컬럼만 추가 | 단순함 | 중간 수정 이력과 수정자를 알 수 없음 |

모델 원문은 따로 컬럼을 두지 않았다. 세그먼트의 **첫 이력의 `before_text`**가 곧 모델 원문이라 중복 저장이 필요 없다.

### 2. 동시 수정 충돌: `base_text` 낙관적 검사

편집을 시작할 때 본 텍스트를 함께 보내고, 서버의 현재 값과 다르면 `409`로 거부한다. 별도 버전 컬럼 없이 마지막 쓰기가 앞선 수정을 조용히 덮어쓰는 문제를 막는다. 서버 쪽에서는 `SELECT ... FOR UPDATE`로 같은 세그먼트를 잠근다.

### 3. 검색과의 정합성

텍스트를 고치면 같은 트랜잭션에서 `videos.full_text`를 다시 만들고, `SEARCH_MODE=hybrid`이면 검색 문서도 다시 동기화(`indexing.sync_video_documents`)한 뒤 임베딩 갱신을 예약한다. 검수 결과가 검색에 바로 반영된다.

### 4. 내보내기: 저장하지 않고 요청 시 생성

| 선택지 | 장점 | 단점 |
|--------|------|------|
| **요청 시 생성 (채택)** | 항상 최신 검수 결과, 오래된 사본이 남지 않음 | 요청마다 생성 (세그먼트 수가 적어 부담 없음) |
| `artifacts/`에 저장 | 같은 파일 재다운로드가 빠름 | 검수할 때마다 무효화 필요, 사본 불일치 위험 |

앞 챕터에서 "내보낸 파일을 `artifacts/`에 남긴다"고 제안했지만, 검수가 계속 바뀌는 데이터라 요청 시 생성이 맞다고 판단해 바꿨다.

### 5. JSON 데이터셋 형식

`schema: vidsearch.transcript.v1`로 버전을 명시했다. 구간마다 `text`(검수 결과)와 `model_text`(모델 원문)를 함께 담아, 모델 오류 분석이나 재학습 데이터로 쓸 수 있게 했다. 승인된 구간만 뽑는 `approved_only`를 지원한다.

### 6. 코드 위치

1,400줄인 `main.py`를 더 키우지 않으려고 `dropbox.py`처럼 별도 라우터(`backend/api/review.py`)로 분리했다.

## 검증

- `make test`: backend 127개 통과(이전 115 + 신규 12), frontend lint·type check·build 통과
- 마이그레이션: compose PostgreSQL에서 upgrade → downgrade → upgrade 확인
- 실제 스택(compose, MinIO, PostgreSQL)에서 API 실측:
  - 수정 → `edited`, 오래된 `base_text` → `409`, 승인 → `approved`, 이력 조회
  - SRT 응답 헤더·본문, 한글 파일명 `filename*` 확인
  - JSON `approved_only` 필터와 `model_text` 확인
  - 되돌리기 후 원문 복원, `full_text` 동기화 확인
- 브라우저 실측(헤드리스 Chromium): 구간 열기 → 수정 → 저장 → 승인 흐름이 콘솔 에러 없이 동작하고 배지·진행률(`검수 1/2` → `2/2`)이 즉시 갱신됨. 캡처는 `docs/images/transcript-review.png`
- 실측에 쓴 테스트 계정·영상·MinIO 객체는 삭제함

## 영향 범위

- **DB**: 새 마이그레이션 `h5c1d9e3f702`. 기존 세그먼트는 모두 `auto`로 시작한다. EC2 배포 시 migrate가 필요하다.
- **API**: 영상 응답의 `segments[]`에 `review_status`·`reviewed_at`, `result.review` 집계가 추가됐다. 기존 필드는 그대로다.
- **환경변수**: 변경 없음.

## 남은 작업 / 알려진 한계

- 검수자 역할(작업자와 검수자 분리)이나 영상 단위 "검수 완료" 상태는 없다. 지금은 영상 소유자가 직접 검수한다.
- 세그먼트 경계(시작·끝 시각) 수정과 구간 분할·병합은 지원하지 않는다. 텍스트만 검수한다.
- 이력 조회는 프론트 화면에 아직 노출하지 않았다(API만 있음).
- EC2 배포 후 실측은 미실행이다.
