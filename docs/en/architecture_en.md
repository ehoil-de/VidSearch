# Architecture

## TL;DR

- The current system is a working end-to-end MVP, not just a local worker prototype.
- Local upload and Dropbox analysis both feed the same async media pipeline.
- The flow is: upload/select -> metadata/thumbnail/audio extraction -> chunked Whisper transcription -> GPT analysis -> PostgreSQL persistence -> frontend search and browsing.
- Clip save/share and additional cloud providers are the next major steps.

## Current State

Implemented components:

- `backend/api/main.py` — upload, status polling, listing, search, delete, image serving
- `backend/api/dropbox.py` — Dropbox OAuth, file listing, Dropbox analysis start
- `backend/worker/worker.py` — async pipeline and CLI entry point
- `backend/worker/services/media.py` — metadata extraction, audio extraction/chunking, thumbnail extraction
- `backend/worker/services/transcription.py` — Whisper transcription
- `backend/worker/services/analysis.py` — GPT-4.1-mini summary / keyword / MVK generation
- `frontend/` — upload, Dropbox browser, progress, library, search, detail modal

Not implemented yet:

- clip save/share workflows
- Vimeo / Google Drive integration

## Target Architecture

The system has five parts:

1. API
2. Storage
3. Worker
4. Database
5. Frontend

Roles:

- API accepts uploads or source references and responds quickly
- Storage keeps original media references; current Dropbox flow downloads temporarily only for analysis
- Worker runs slow media-analysis tasks
- Database stores structured outputs and processing state
- Frontend exposes search, timestamp navigation, and later clip workflows

## Processing Flow

1. A user uploads a video or selects a Dropbox file.
2. The API creates a `videos` row and starts background analysis.
3. The worker extracts metadata, thumbnail, and audio.
4. The worker transcribes audio and generates summary/keywords/MVK.
5. The system stores structured outputs in PostgreSQL.
6. The frontend uses them for search, browsing, and detail views.

## Database Design

PostgreSQL + SQLAlchemy async + Alembic are used.

### Main tables

**videos**

| Column | Type | Description |
|--------|------|-------------|
| id | UUID PK | Unique identifier |
| filename | TEXT | Original filename |
| filesize | BIGINT | File size in bytes |
| status | TEXT | uploading / extracting / transcribing / completed / error |
| error | TEXT | Error message |
| language | TEXT | Transcription language |
| prompt | TEXT | Transcription hint |
| full_text | TEXT | Full transcript |
| thumbnail_url | TEXT | Thumbnail path |
| source_path | TEXT | Local or temp source path reference |
| source_url | TEXT | Cloud source path / URL |
| source_cloud | TEXT | Cloud provider such as `dropbox` |
| duration | FLOAT | Duration in seconds |
| codec | TEXT | Video codec |
| width | INT | Width |
| height | INT | Height |
| has_audio | BOOL | Whether an audio track exists |
| created_at | TIMESTAMP | Created time |
| updated_at | TIMESTAMP | Updated time |

**segments**

| Column | Type | Description |
|--------|------|-------------|
| id | UUID PK | Unique identifier |
| video_id | UUID FK | References `videos.id` |
| index | INT | Segment order |
| start_time | FLOAT | Start time in seconds |
| end_time | FLOAT | End time in seconds |
| text | TEXT | Transcript text |
| keyword | TEXT[] nullable | Reserved for per-segment keyword expansion, currently unused |

**summaries**

| Column | Type | Description |
|--------|------|-------------|
| id | UUID PK | Unique identifier |
| video_id | UUID FK | References `videos.id` |
| summary | TEXT | LLM summary |
| keywords | TEXT[] | LLM keywords |
| mvk | TEXT[] | Most valuable keywords |
| created_at | TIMESTAMP | Created time |

**clips**

| Column | Type | Description |
|--------|------|-------------|
| id | UUID PK | Unique identifier |
| video_id | UUID FK | References `videos.id` |
| start_time | FLOAT | Clip start time |
| end_time | FLOAT | Clip end time |
| created_at | TIMESTAMP | Created time |

**cloud_tokens**

| Column | Type | Description |
|--------|------|-------------|
| id | UUID PK | Unique identifier |
| provider | TEXT | Cloud provider, currently `dropbox` |
| user_id | UUID nullable | Reserved for multi-user expansion |
| access_token | TEXT | Access token |
| refresh_token | TEXT | Refresh token |
| account_id | TEXT | Dropbox account ID |
| account_name | TEXT | Dropbox display name |
| created_at | TIMESTAMP | Created time |
| updated_at | TIMESTAMP | Updated time |

## Search Direction

Current search matches against:

- `videos.filename`
- `segments.text`
- `summaries.keywords`
- `summaries.mvk`

The search is still PostgreSQL `ILIKE`-based, but `pg_trgm` and helper indexes are now applied to improve the current keyword search path.
Results are grouped by video and return matched segments, matched keywords, and match types.

## Design Principles

- Keep long-running media processing outside the request path
- Keep asset identity separate from storage implementation

## Next Steps

- semantic search with pgvector
- clip save/share APIs and UI
- API-level tests
- more cloud providers such as Vimeo and Google Drive
