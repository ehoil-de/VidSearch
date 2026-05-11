# Week 07 — LLM 분석 파이프라인 구현

## 작업 내용

- `backend/worker/services/analysis.py` 구현 — GPT-4.1-mini 기반 요약/키워드/MVK 생성
- `summaries` 테이블에 `mvk TEXT[]` 컬럼 추가 및 Alembic 마이그레이션
- 업로드 모달에 분석 언어 선택 분리
- 영상 상세 모달에 AI 분석 섹션 추가
- 영상 카드에 MVK 뱃지 + AI 요약 팝오버 추가
- 문서 전면 업데이트

---

## 세부 내용

### LLM 분석 파이프라인 (`analysis.py`)

전사 완료 직후 GPT-4.1-mini로 분석을 수행한다.  
출력은 세 가지다.

- `summary`: 영상 전체 내용을 최대 5문장으로 요약
- `keywords`: 핵심 정보를 담은 최대 10개 키워드
- `mvk` (Most Valuable Keywords): keywords 중 가장 중요한 3개

JSON 모드(`response_format: json_object`)로 응답을 강제해 파싱 실패를 방지한다.

전사 언어와 분석 언어를 분리한 이유가 있다.  
예를 들어 영어 영상을 전사하고 요약은 한국어로 받고 싶은 경우가 있다.  
`analysis_language` 파라미터를 별도로 두어 이 케이스를 지원하도록 했다.  
시스템 프롬프트에서 출력 언어를 명시하고 이 규칙이 힌트보다 우선하도록 강제했다.

### MVK 설계 결정

처음에는 keywords만 반환하려고 했지만, 라이브러리 카드가 작아서 10개 키워드를 전부 표시하기엔 무리가 있었다.  
카드 UI에서는 MVK 3개만 뱃지로 표시하고, 상세 모달에서는 전체 keywords를 보여주는 방식으로 계층을 나눴다.  
LLM에게 직접 "keywords에서 3개 골라서 mvk로 반환하라"고 요구해 별도 후처리 없이 구성했다.

### 요약 팝오버

라이브러리 카드에서 요약 아이콘에 hover하면 팝오버로 AI 요약이 표시된다.  
카드 클릭 없이도 영상 내용을 빠르게 확인할 수 있어 라이브러리 탐색에 유용하다.  
hover delay를 150ms로 두어 마우스가 팝오버 위로 이동할 때 닫히지 않도록 처리했다.

### 문서 업데이트

이번 주까지 구현된 내용이 문서에 반영되지 않은 상태였다.  
README, pipeline.md, api.md, architecture.md 전체를 현재 구현 기준으로 맞췄다.  
특히 architecture.md에 LLM 요약과 오디오 청킹이 "미구현"으로 남아 있었는데 이를 정정했다.

---

## 다음 주 계획

- Dropbox 클라우드 연동 (OAuth + 파일 브라우저 + 분석 킥오프)
- Vimeo 클라우드 연동
