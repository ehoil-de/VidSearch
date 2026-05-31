# Pipeline

## TL;DR

- Current flow: local upload, Dropbox path, or Google Drive file -> `ffprobe` metadata -> `ffmpeg` thumbnail/audio -> chunk split -> parallel Whisper transcription -> GPT-4.1-mini analysis -> PostgreSQL persistence.
- Main implementation lives in `backend/worker/services/media.py`, `backend/worker/services/transcription.py`, `backend/worker/services/analysis.py`, and `backend/worker/worker.py`.

## Current Flow

### 1. Metadata Extraction

`ffprobe` reads structured video format/stream information.
Normalized metadata includes duration, codec, dimensions, frame rate, and audio presence.
In the API analysis flow, the metadata JSON file is cleaned up after the result is persisted to the database.

### 2. Thumbnail Extraction

`ffmpeg` extracts a single JPG frame at the 5-second mark.
If the video is shorter than 5 seconds, the offset falls back near the start.
The result is written to `backend/uploads/images/<id>.jpg` and served from `/images/<id>.jpg`.

### 3. Audio Extraction

`ffmpeg` produces transcription-ready audio with selectable format.

| Format | Settings | Notes |
|--------|----------|-------|
| MP3 | 32kbps mono 16kHz | default, compact, suitable for longer files |
| WAV | PCM s16le mono 16kHz | lossless, larger files |

### 4. Chunk Splitting

Long audio is split before transcription.

- MP3 uses an 80-minute chunk target
- WAV uses a 9-minute chunk target
- 30 seconds of overlap are added between chunks
- if only one chunk is needed, the original extracted audio is reused

Chunk files are created under `backend/uploads/audio/<id>/` during analysis and cleaned up after API analysis completes.

### 5. Parallel Whisper Transcription

Each chunk is sent to OpenAI Whisper (`whisper-1`).
Up to 4 chunks are processed concurrently.

Overlap merge strategy:

1. look back 30 seconds from the previous chunk end
2. find the last segment that ends with sentence punctuation
3. cut the previous chunk at that boundary
4. keep current chunk segments only after the cutoff

The worker produces merged text and segment JSON outputs:

- `backend/uploads/transcripts/txt/<id>/merged.txt`
- `backend/uploads/transcripts/segments/<id>/merged.segments.json`

If there are multiple chunks, per-chunk transcript files may also be created. In the API analysis flow, transcript files are persisted to the database and then cleaned up.

### 6. LLM Analysis

After transcription, GPT-4.1-mini generates:

- `summary`
- `keywords`
- `mvk`

The output language can differ from the transcription language via `analysis_language`.

### 7. Persistence

The system stores structured results in:

- `videos`
- `segments`
- `summaries`
- `folders`
- `clip_libraries`
- `clip_library_items`
- `cloud_tokens`

### 8. Search

The frontend calls `/search?q=...` after analysis is complete.

Current search targets:

- `videos.filename`
- `segments.text`
- `summaries.keywords`
- `summaries.mvk`

Current search behavior:

- PostgreSQL `ILIKE` keyword matching
- limited to `completed` videos
- grouped by video
- returns `matched_segments`, `matched_keywords`, and `match_types`
- uses `pg_trgm` plus helper indexes to improve current query performance

## Inputs and Outputs

Inputs:

- local video file upload
- Dropbox file path via `/dropbox/analyze`
- Google Drive file ID via `/google-drive/analyze`

File outputs:

- `backend/uploads/images/<id>.jpg`: retained thumbnail served from `/images/<id>.jpg`
- `backend/uploads/metadata/<id>.json`: temporary metadata file cleaned after API analysis
- `backend/uploads/audio/<id>.mp3` or `.wav`: temporary extracted audio cleaned after API analysis
- `backend/uploads/audio/<id>/`: temporary chunk audio directory cleaned after API analysis
- `backend/uploads/transcripts/txt/<id>/merged.txt`: temporary transcript text cleaned after API analysis
- `backend/uploads/transcripts/segments/<id>/merged.segments.json`: temporary timestamp segments cleaned after API analysis

Database outputs:

- `videos`, `segments`, `summaries`, `folders`, `clip_libraries`, `clip_library_items`, `cloud_tokens`

## Requirements

- `ffprobe`
- `ffmpeg`
- `OPENAI_API_KEY`

## Failure Points

- missing or invalid video input
- video with no audio track
- `ffprobe` / `ffmpeg` failure
- missing `OPENAI_API_KEY`
- empty transcription result

## Planned Next Steps

- semantic search with pgvector
- better ranking and highlighting
- harden Dropbox/Google Drive permissions and error handling
- clip share links and video segment export
