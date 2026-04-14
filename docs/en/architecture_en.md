# Architecture

## TL;DR

- Current system is mostly a local worker pipeline, not a full end-to-end product yet
- The implemented backend flow covers local video processing with `ffprobe`, `ffmpeg`, and Whisper transcription
- API ingestion, database storage, async jobs, and search are target architecture

## Current State

VidSearch currently has two concrete backend pieces:

- A minimal FastAPI app in `backend/api/main.py`
- A worker CLI that reads a local video, extracts metadata and audio, and prints JSON

Implemented worker code:

- `backend/worker/services/media.py`
- `backend/worker/services/transcription.py`
- `backend/worker/worker.py`

The current system does not yet have:

- Persistent database storage
- Asset records
- Analysis job orchestration
- LLM summarization
- Search features

## Target Architecture

The intended system has five parts:

1. API
2. Storage
3. Worker
4. Database
5. Frontend

Their roles are:

- API accepts uploads or source references and returns quickly
- Storage keeps the original media asset. Rather than duplicating video files, the system stores a reference to the file's location in an existing cloud storage provider (Google Drive, Dropbox, etc.)
- Worker runs slow media analysis tasks
- Database stores structured outputs and processing state
- Frontend exposes search, timestamp navigation, and clip management features

## Intended Processing Flow

The target end-to-end flow is:

1. A user uploads a video or registers a cloud storage reference
2. The API registers the source location and creates a work item
3. The worker extracts metadata and audio
4. The worker generates transcript, summary, and keywords
5. The system stores structured outputs in the database
6. The frontend uses them for search, timestamp navigation, clip saving, and sharing

## Database Design Direction

PostgreSQL will be used. The main tables are:

- **users**: user accounts
- **videos**: video metadata and cloud storage location reference
- **subtitles**: subtitle segments with start time, end time, and text
- **clips**: timestamp-based references into source videos (no duplicate file storage)
- **summaries**: LLM-generated summaries and keywords

One video can have many subtitle segments and clips. Subtitle data is the core foundation for search and clip creation.

## Search and Clip Design Direction

Search works by matching user-supplied keywords or short phrases against stored subtitles, summaries, and keywords.
Results are linked to the timestamp of the matching subtitle segment, letting users jump directly to the relevant moment.
Users can save a selected time range as a clip. Clips store only the source video reference and start/end timestamps — no extra file is written.

## Design Direction

Two architectural choices matter most:

- Keep long-running media processing out of the API path
- Separate asset identity from the underlying storage implementation

That keeps the system responsive and makes it easier to support local files first, then cloud storage later.

## Next Steps

The most likely near-term additions are:

- PostgreSQL database persistence
- Job state tracking
- End-to-end async processing
- LLM summary and keyword generation
- Keyword-based search
- Clip saving and sharing
- Cloud storage integration
