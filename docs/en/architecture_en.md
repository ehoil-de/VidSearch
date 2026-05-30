# Architecture

## TL;DR

- The current system is a working end-to-end MVP, not just a local worker prototype.
- Local upload, Dropbox analysis, and Google Drive analysis all feed the same async media pipeline.
- The flow is: upload/select -> metadata/thumbnail/audio extraction -> chunked Whisper transcription -> GPT analysis -> PostgreSQL persistence -> frontend search and browsing.
- Backend search, Dropbox/Google Drive integration, VidSearch-internal folders, clip saving, and clip library metadata generation are implemented.

## Current State

Implemented components:

- `backend/api/main.py` — upload, status polling, listing, search, delete, image serving
- `backend/api/dropbox.py` — Dropbox OAuth, file listing, Dropbox analysis start
- `backend/api/google_drive.py` — Google Drive OAuth, file listing, Google Drive analysis start
- `backend/worker/worker.py` — async pipeline and CLI entry point
- `backend/worker/services/media.py` — metadata extraction, audio extraction/chunking, thumbnail extraction
- `backend/worker/services/transcription.py` — Whisper transcription
- `backend/worker/services/analysis.py` — GPT-4.1-mini summary / keyword / MVK generation
- `frontend/` — upload, Dropbox/Google Drive browsers, progress, library, search, detail modal

Not implemented yet:

- Vimeo integration
- clip share links and actual video segment export

## Target Architecture

The system has five parts:

1. API
2. Storage
3. Worker
4. Database
5. Frontend

Roles:

- API accepts uploads or source references and responds quickly
- Storage keeps original media references; current Dropbox and Google Drive flows download temporarily only for analysis
- Worker runs slow media-analysis tasks
- Database stores structured outputs and processing state
- Frontend exposes search, timestamp navigation, clip saving, and clip library metadata workflows

## Processing Flow

1. A user uploads a video or selects a Dropbox/Google Drive file.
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
| folder_id | UUID FK nullable | VidSearch internal folder reference |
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
| source_cloud | TEXT | Cloud provider such as `dropbox` or `google_drive` |
| duration | FLOAT | Duration in seconds |
| codec | TEXT | Video codec |
| width | INT | Width |
| height | INT | Height |
| has_audio | BOOL | Whether an audio track exists |
| created_at | TIMESTAMP | Created time |
| updated_at | TIMESTAMP | Updated time |

**folders**

| Column | Type | Description |
|--------|------|-------------|
| id | UUID PK | Unique identifier |
| name | TEXT | Folder name |
| parent_id | UUID FK nullable | Parent folder reference |
| sort_order | INT | Sort order |
| created_at | TIMESTAMP | Created time |
| updated_at | TIMESTAMP | Updated time |

Folders are VidSearch-internal virtual folders, not Dropbox or Google Drive folders. Deleting a folder leaves videos and clips intact and moves them to `folder_id = NULL`.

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
| folder_id | UUID FK nullable | VidSearch internal folder reference |
| start_time | FLOAT | Clip start time |
| end_time | FLOAT | Clip end time |
| transcript_text | TEXT | Transcript text covered by the clip range |
| title | TEXT | Clip library display title |
| description | TEXT | Manual or AI-generated description |
| keywords | TEXT[] | Clip library keywords |
| generation_source | TEXT | `manual` or `ai` |
| generated_at | TIMESTAMP | Library metadata generation time |
| created_at | TIMESTAMP | Created time |

`POST /clips/generate` builds library metadata from the saved clips for one video and stores it on the first clip in that set.

**cloud_tokens**

| Column | Type | Description |
|--------|------|-------------|
| id | UUID PK | Unique identifier |
| provider | TEXT | Cloud provider, currently `dropbox` or `google_drive` |
| user_id | UUID nullable | Reserved for multi-user expansion |
| access_token | TEXT | Access token |
| refresh_token | TEXT | Refresh token |
| account_id | TEXT | Cloud account ID |
| account_name | TEXT | Cloud display name |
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
Listing and search endpoints support `folder_id` filtering, and `folder_id IS NULL` items are treated as `Unfiled`.

## Design Principles

- Keep long-running media processing outside the request path
- Keep asset identity separate from storage implementation

## Next Steps

- semantic search with pgvector
- clip share links and video segment export
- API-level tests
- stabilize cloud integrations and reduce OAuth scope where possible
