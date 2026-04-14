# VidSearch

## Project Overview

As video content production and consumption grows rapidly, managing and retrieving video data efficiently has become a significant problem.
Video editors and content creators in particular spend more time managing footage and finding specific scenes than on editing itself.
Existing tools such as Adobe Premiere, Frame.io, and Dropbox offer strong editing and collaboration features, but lack sufficient support for searching video content by what is actually said or shown inside the video.

VidSearch addresses this by converting speech in video files into timestamped text, then building search and clip management on top of that structured data.

This project is a media data pipeline built around local video processing and speech transcription.
It focuses on how a raw video file can be inspected, have its audio extracted and transcribed with Whisper, and be shaped into structured results for search-oriented processing.

The current version of the project emphasizes:

- local video processing with Python
- metadata extraction with `ffprobe`
- audio extraction with `ffmpeg`
- speech transcription with the OpenAI Whisper API, including per-segment timestamps
- a small worker CLI that runs the current pipeline slice
- a minimal FastAPI app as the starting API layer
- a minimal `React + Vite` frontend scaffold for the future UI layer
- documentation of the current pipeline and target architecture

**This project is currently in progress.**
**The current implementation includes a runnable worker pipeline for metadata extraction, audio extraction, and Whisper transcription, plus supporting documentation.**

---

## Technology Stack Decisions

The initial proposal planned a Node.js + TypeScript backend, but the backend was switched to Python + FastAPI during development.
Python provides a better ecosystem for AI-oriented pipelines — including the OpenAI SDK, Whisper, and ffmpeg integrations — and FastAPI covers the async API server needs.
The frontend remains React + Vite + TypeScript, kept intentionally minimal while the backend pipeline is the primary focus.

---

## What Is Built

- Worker-side pipeline that reads a local video file
- Structured video metadata extraction with `ffprobe`
- Mono `wav` audio extraction at `16 kHz` with `ffmpeg`
- Speech transcription with OpenAI Whisper API, saving `.txt` and `.segments.json` output
- CLI entry point to run the current pipeline and print JSON output
- Minimal FastAPI app as the initial API starting point
- Documentation of the current pipeline and the target architecture
- English documentation versions under `docs/en`

---

## Pipeline Flow

> local video file
> -> probe metadata with `ffprobe`
> -> extract audio with `ffmpeg`
> -> (optional) Whisper transcription → `.txt` + `.segments.json`
> -> JSON output
> -> planned summarization / search stages

Current refresh strategy:

- the current worker processes one local video file per run
- metadata is extracted directly from the source file on each run
- audio output is regenerated on each run
- transcription runs on demand via `--transcribe` and writes output files
- later stages such as summarization and persistence are planned but not implemented

---

## Current System Design

The project is designed around a small worker-first pipeline before adding full ingestion and retrieval layers.

Current design decisions:

**Worker-first implementation**

- The current executable slice is focused on media processing before database or job orchestration is added

**Local-file input**

- The current pipeline starts from a local file under `backend/uploads`

**Structured metadata extraction**

- Video metadata is collected in a normalized JSON shape for later persistence

**Transcription-friendly audio output**

- Audio is extracted as mono `wav` at `16 kHz` so it can be reused in later speech-to-text stages

**Documented current state vs. target state**

- The docs separate what is already implemented from what is planned next

---

## Project Structure

- `backend/worker/worker.py`: CLI entry point for the current media pipeline
- `backend/worker/services/media.py`: media probing and audio extraction logic
- `backend/worker/services/transcription.py`: OpenAI Whisper transcription logic
- `backend/api/main.py`: minimal FastAPI app
- `backend/uploads/videos/`: input video files
- `backend/uploads/audio/`: extracted audio output
- `backend/uploads/metadata/`: extracted metadata JSON output
- `backend/uploads/transcripts/`: transcription output
- `backend/requirements.txt`: backend Python dependencies
- `frontend/`: minimal `React + Vite` frontend scaffold
- `docs/pipeline.md`: current pipeline overview (Korean)
- `docs/architecture.md`: current and target architecture overview (Korean)
- `docs/en/pipeline_en.md`: pipeline overview (English)
- `docs/en/architecture_en.md`: architecture overview (English)

---

## Key Learnings

- Why media-processing work should be separated from the API request path
- Why current implementation status and target architecture should be documented separately
- Why transcription-ready audio formatting matters early in a media pipeline

---

## Limitations

- The current pipeline only supports local file input
- There is no database persistence yet
- There is no job queue or asynchronous orchestration yet
- LLM summarization and keyword generation are not implemented yet
- The FastAPI app is currently only a minimal starting point
- The frontend is intentionally minimal, built with `React + Vite`, and is not part of the current core workflow

---

## Future Improvements

- Add persistent storage for structured outputs
- Add job-state tracking and asynchronous execution
- Add LLM summary and keyword generation
- Support cloud-backed media sources instead of local-only input
- Expand the `React + Vite` frontend after the backend pipeline is more complete
- Keep the frontend minimal until the backend pipeline is more complete

---

## How To Run

### 1. Install backend dependencies

```bash
pip install -r backend/requirements.txt
```

### 2. Make sure system tools are installed

The worker depends on:

- `ffprobe`
- `ffmpeg`

Both binaries must be available in `PATH`.

### 3. Run the worker pipeline

```bash
python -m backend.worker.worker
```

This will:

- read `backend/uploads/videos/sample_vid.mp4` by default
- extract video metadata and save it to `backend/uploads/metadata/sample_vid.json`
- generate `backend/uploads/audio/sample_vid.wav`
- print the current result as JSON

### Using Makefile (recommended)

```bash
make run-sample_vid.mp4                    # metadata + audio extraction
make transcribe-sample_vid.mp4             # + transcription (English)
make transcribe-sample_vid.mp4 LANG=ko     # + transcription (Korean)
make api                                   # run API server
```

Place video files under `backend/uploads/videos/` and pass the filename after `run-` or `transcribe-`.

### Running directly

```bash
python -m backend.worker.worker backend/uploads/videos/video.mp4
python -m backend.worker.worker backend/uploads/videos/video.mp4 --transcribe
python -m backend.worker.worker backend/uploads/videos/video.mp4 --transcribe --language ko
```

The default transcription model is `whisper-1` because the current pipeline saves segment timestamps.

Transcription output is written to:

- transcript text: `backend/uploads/transcripts/txt/<video_name>.txt`
- segment timestamps: `backend/uploads/transcripts/segments/<video_name>.segments.json`

### 4. Run the API server

```bash
make api
```

Current note:

- the API currently exposes only a minimal root endpoint

- Optional: the repository also includes a minimal `React + Vite` frontend scaffold under `frontend/`, but it is not part of the current core pipeline flow

---

---
