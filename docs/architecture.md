# Architecture

## TL;DR

- Current system is mostly a local worker pipeline, not a full end-to-end product yet
- The only implemented backend flow is local video processing with `ffprobe` and `ffmpeg`
- API ingestion, database storage, async jobs, transcription, and search are target architecture

## Current State

Today, VidSearch has two concrete backend pieces:

- A minimal FastAPI app in `backend/api/main.py`
- A worker CLI that reads a local video, extracts metadata and audio, and prints JSON

Implemented worker code:

- `backend/worker/services/media.py`
- `backend/worker/worker.py`

The current system does not yet have:

- Persistent database storage
- Asset records
- Analysis job orchestration
- Whisper transcription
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
- Storage keeps the original media asset
- Worker runs slow media analysis tasks
- Database stores structured outputs and processing state
- Frontend exposes search and navigation features

## Intended Processing Flow

The target end-to-end flow is:

1. A user uploads a video or registers a storage reference
2. The API stores the source and creates a work item
3. The worker extracts metadata and audio
4. The worker generates transcript, summary, and keywords
5. The system stores structured outputs
6. The frontend uses them for search and timestamp navigation

## Design Direction

Two architectural choices matter most:

- Keep long-running media processing out of the API path
- Separate asset identity from the underlying storage implementation

That keeps the system responsive and makes it easier to support local files first, then cloud storage later.

## Next Steps

The most likely near-term additions are:

- Database persistence
- Job state tracking
- Whisper integration
- End-to-end async processing
- LLM summary and keyword generation
