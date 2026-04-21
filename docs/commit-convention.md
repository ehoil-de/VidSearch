# Commit Convention

## 형식

```
<type>: <subject>
```

- 영어 소문자
- 현재형 동사로 시작 (`add`, `fix`, `update` 등)
- 마침표 없음
- 제목 50자 이내

## 타입

| 타입 | 설명 | 예시 |
|------|------|------|
| `feat` | 새로운 기능 추가 | `feat: add video upload modal` |
| `fix` | 버그 수정 | `fix: resolve thumbnail path issue` |
| `docs` | 문서 추가 및 수정 | `docs: update api.md with source_path field` |
| `refactor` | 기능 변경 없이 코드 구조 개선 | `refactor: extract analyze logic to worker` |
| `chore` | 빌드, 의존성, 설정 변경 | `chore: update requirements.txt` |
| `test` | 테스트 추가 및 수정 | `test: add worker pipeline unit tests` |
| `style` | UI/CSS 변경 (기능 영향 없음) | `style: adjust sidebar layout for responsive` |

## 예시

```
feat: add language and prompt input before upload
fix: prevent sidebar from expanding on processing state change
docs: add DELETE /videos/{video_id} to api.md
refactor: replace video_store dict with postgresql
chore: add alembic migration config
test: add transcription service mock tests
style: update logo gradient and header search bar size
```
