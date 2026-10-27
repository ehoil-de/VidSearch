# VidSearch

## Project Overview

As video content production and consumption grows rapidly, managing and retrieving video data efficiently has become a significant problem.
Video editors and content creators in particular spend more time managing footage and finding specific scenes than on editing itself.
Existing tools such as Adobe Premiere, Frame.io, and Dropbox offer strong editing and collaboration features, but lack sufficient support for searching video content by what is actually said or shown inside the video.

VidSearch addresses this by converting speech in video files into timestamped text, then building search and clip management on top of that structured data.

This project is a media data pipeline built around local video processing and speech transcription.
It focuses on how a raw video file can be inspected, have its audio extracted and transcribed with Whisper, and be shaped into structured results for search-oriented processing.

The current version emphasizes:

- local video processing with Python
- Dropbox OAuth integration for cloud source connection and file browsing
- Google Drive OAuth integration for cloud source connection and file browsing
- metadata extraction with `ffprobe`
- audio extraction with `ffmpeg` with selectable MP3/WAV output
- thumbnail extraction with `ffmpeg`
- long-video chunking with 30-second overlap and parallel Whisper transcription
- OpenAI Whisper API transcription with per-segment timestamps
- GPT-4.1-mini analysis for summary, keywords, and MVK
- async worker pipeline plus CLI entry point
- FastAPI upload, polling, listing, search, and delete APIs
- PostgreSQL-backed search over filenames, segments, keywords, and MVK
- React + Vite frontend with upload, progress, library, search, Dropbox/Google Drive browsers, and detail modal

**This project is currently in progress.**

---

## What Is Built

- Worker-side pipeline for local video, Dropbox-backed video, and Google Drive-backed video analysis
- Structured video metadata extraction with `ffprobe`
- Mono `16 kHz` audio extraction with `ffmpeg` (`mp3` or `wav`)
- Thumbnail extraction at the 5-second mark
- Long-video chunk splitting with overlap-aware merge logic
- OpenAI Whisper transcription persisted as full text and timestamped DB segments
- GPT-4.1-mini summary, keywords, and MVK generation
- FastAPI endpoints for upload, Dropbox/Google Drive analysis, polling, listing, search, delete, and image serving
- VidSearch-internal virtual folders for organizing and moving videos/clip libraries
- clip selection tray plus clip library create/edit APIs
- Local upload streaming to `/tmp/vidsearch` in 1MB chunks
- cleanup of temporary metadata / audio / transcript artifacts after analysis, with thumbnails kept as service assets
- `pg_trgm` plus search/listing indexes for the current keyword search flow
- Backend `unittest` coverage for core helper logic
- `make dev`, `make install`, and `make test` workflow

---

## Pipeline Flow

> local upload, Dropbox path selection, or Google Drive file selection
> -> `ffprobe` metadata extraction
> -> `ffmpeg` thumbnail extraction
> -> `ffmpeg` audio extraction (`mp3` or `wav`)
> -> long-video chunk split with 30-second overlap
> -> parallel Whisper transcription
> -> GPT-4.1-mini summary / keyword / MVK analysis
> -> PostgreSQL persistence
> -> search API responses
> -> clip selection from transcript/search results
> -> clip library creation and editing

---

## Current System Design

**Worker pipeline**

- `analyze_video()` runs metadata extraction -> thumbnail extraction -> audio extraction -> chunk split -> transcription -> LLM analysis in sequence
- blocking media / API work is wrapped with `run_in_executor`
- up to 4 audio chunks are transcribed concurrently
- overlap segments are merged by finding the last complete sentence boundary

**API server**

- `POST /videos/analyze` stores the upload temporarily and returns `video_id` immediately
- local uploads are streamed to `/tmp/vidsearch` in 1MB chunks instead of being read fully into memory
- `POST /dropbox/analyze` downloads a temporary Dropbox link and runs the same worker pipeline
- `POST /google-drive/analyze` downloads the selected Google Drive file and runs the same worker pipeline
- `DELETE /videos/{video_id}` removes DB records and the retained thumbnail file
- temporary video/audio/metadata/transcript files are cleaned after API analysis; thumbnails are retained for the UI
- thumbnails are served from `/images/{filename}`
- selected transcript/search ranges can be collected in the clip tray and saved as a clip library manually or with AI

**Frontend**

- polls `/videos/{video_id}/status` every 2 seconds
- shows upload progress and recent completion state
- uses `/videos` when the search box is empty and `/search` when a query is present
- groups search results by video and shows matched segments plus keywords
- supports segment-based clip selection from the detail modal and search results
- supports clip library detail/edit views, item removal, item reordering, and jumping back to the original transcript range
- supports folder creation, folder filtering, and folder selection during upload/cloud analysis/clip library creation

---

## Project Structure

- `backend/worker/worker.py`: async pipeline and CLI entry point
- `backend/worker/services/media.py`: metadata, audio, chunking, thumbnail logic
- `backend/worker/services/transcription.py`: Whisper transcription logic
- `backend/worker/services/analysis.py`: GPT-4.1-mini summary / keyword / MVK logic
- `backend/api/main.py`: FastAPI app for upload, polling, listing, search, clip libraries, delete, and image serving
- `backend/api/dropbox.py`: Dropbox OAuth, browser, and Dropbox analysis API
- `backend/api/google_drive.py`: Google Drive OAuth, browser, and Google Drive analysis API
- `backend/db/models.py`: SQLAlchemy ORM models
- `backend/db/database.py`: async database engine and session setup
- `backend/alembic/`: Alembic migrations
- `backend/tests/`: backend `unittest` tests
- `frontend/`: React + Vite frontend
- `docs/en/`: English documentation

---

## Limitations

- Dropbox and Google Drive are implemented; Vimeo is deferred because Video File Access is gated by account permissions
- search is still PostgreSQL `ILIKE` keyword matching, not semantic search
- clip libraries reference original video timestamp ranges; share links and actual video segment export are not implemented yet
- legacy `clips` APIs and tables remain for compatibility/cleanup, but the current frontend flow uses `clip_libraries`
- Google login sessions scope videos, folders, clips, clip libraries, and cloud tokens to their owners; legacy rows with no owner are not reassigned automatically

---

## Future Improvements

- semantic search with pgvector
- improved keyword ranking and highlighting
- harden cloud provider permissions and reduce OAuth scope where possible
- clip share links and video segment export
- broader API-level automated tests

---

## How To Run

### 1. Install dependencies

```bash
make install
```

### 2. Make sure system tools are installed

The worker depends on:

- `ffprobe`
- `ffmpeg`

Both binaries must be available in `PATH`.

### 3. Configure environment variables

Create `.env` based on `.env.example`.

Set `GOOGLE_AUTH_CLIENT_ID` / `GOOGLE_AUTH_CLIENT_SECRET` for VidSearch login and `GOOGLE_DRIVE_CLIENT_ID` / `GOOGLE_DRIVE_CLIENT_SECRET` for Drive access. Register the respective callback URLs from `.env.example`. Start login and cloud connections through `localhost:5173`, where Vite proxies `/api` to the backend. Cloud callbacks validate provider-specific state and the current user.

### 4. Run database migrations

```bash
backend/.venv/bin/alembic upgrade head
```

### 5. Run development servers

```bash
make dev
```

### 6. Run tests and checks

```bash
make test
```

Detailed targets:

```bash
make test-backend
make test-frontend
```

Run `make test-backend-report` to execute backend tests and generate `reports/backend/index.html`, `results.json`, and `test-output.log`. The HTML includes result filters, search, error details, and print/PDF export. Failed runs also produce reports and return a nonzero exit code. Generated reports are ignored by Git and overwritten on each run. Pass rate is not code coverage. The ownership tests use SQLite and replace external calls; live PostgreSQL, OAuth, AI, and AWS integration require separate verification.

### 7. Run the worker directly

```bash
make run-sample_vid.mp4
make transcribe-sample_vid.mp4
make transcribe-sample_vid.mp4 LANGUAGE=ko
```

Direct CLI:

```bash
python -m backend.worker.worker backend/uploads/videos/video.mp4
python -m backend.worker.worker backend/uploads/videos/video.mp4 --transcribe
python -m backend.worker.worker backend/uploads/videos/video.mp4 --transcribe --language ko
```

Running the worker CLI directly may leave transcript files at:

- `backend/uploads/transcripts/txt/<video_id>/merged.txt`
- `backend/uploads/transcripts/segments/<video_id>/merged.segments.json`
