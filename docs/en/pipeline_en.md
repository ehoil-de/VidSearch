# Pipeline

## TL;DR

- Current working flow: local video -> `ffprobe` metadata -> `ffmpeg` audio extraction -> JSON output
- Implemented code lives in `backend/worker/services/media.py` and `backend/worker/worker.py`
- Transcription, summarization, database persistence, and job orchestration are planned, not implemented

## Current Flow

The current pipeline is a small worker-side slice that processes a local video file.

1. Read a local video from `backend/uploads/sample_vid.mp4`
2. Extract metadata with `ffprobe`
3. Extract mono `wav` audio at `16 kHz`
4. Print the result as JSON to stdout

Current implementation:

- `backend/worker/services/media.py`
- `backend/worker/worker.py`

## Inputs and Outputs

Current input:

- A local video file path

Current outputs:

- Video metadata such as duration, codecs, dimensions, and audio presence
- Extracted audio file under `backend/uploads/audio`
- JSON result printed by the worker CLI

## Current Stages

### Metadata Extraction

The worker uses `ffprobe` to collect structured metadata from the source video.

### Audio Extraction

The worker uses `ffmpeg` to extract transcription-friendly audio as mono `wav` at `16 kHz`.

## Planned Stages

These stages are part of the intended pipeline but are not implemented yet.

- Asset registration
- Analysis job creation
- Whisper transcription
- Transcript normalization
- LLM summary and keyword generation
- Database persistence
- Search and retrieval features

## Failure Points

Likely failures in the current slice:

- Missing or invalid video file
- Unsupported or corrupted media
- `ffprobe` execution failure
- `ffmpeg` execution failure
- Video with no usable audio

## Requirements

The current worker depends on system-installed tools:

- `ffprobe`
- `ffmpeg`

If either binary is missing from `PATH`, the worker will fail at runtime.
