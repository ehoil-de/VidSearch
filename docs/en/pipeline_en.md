# Pipeline

## TL;DR

- Current working flow: local video -> `ffprobe` metadata -> `ffmpeg` audio extraction -> (optional) Whisper transcription -> JSON output
- Implemented code lives in `backend/worker/services/media.py`, `backend/worker/services/transcription.py`, and `backend/worker/worker.py`
- Summarization, database persistence, and job orchestration are planned, not implemented

## Current Flow

The current pipeline is a small worker-side slice that processes a local video file.

1. Read a local video from `backend/uploads/videos/sample_vid.mp4`
2. Extract metadata with `ffprobe`
3. Extract mono `wav` audio at `16 kHz`
4. If `--transcribe` is set, call the OpenAI Whisper API and save `.txt` and `.segments.json` output
5. Print the result as JSON to stdout

Current implementation:

- `backend/worker/services/media.py`
- `backend/worker/services/transcription.py`
- `backend/worker/worker.py`

## Inputs and Outputs

Current input:

- A local video file path

Current outputs:

- `backend/uploads/metadata/<video_name>.json`: video metadata including duration, codecs, dimensions, and audio presence
- `backend/uploads/audio/<video_name>.wav`: extracted audio file
- `backend/uploads/transcripts/txt/<video_name>.txt`: transcript text (when `--transcribe` is set)
- `backend/uploads/transcripts/segments/<video_name>.segments.json`: per-segment timestamps (when `--transcribe` is set)
- JSON result printed by the worker CLI (includes all paths and content above)

## Current Stages

### Metadata Extraction

The worker uses `ffprobe` to collect structured metadata from the source video.

### Audio Extraction

The worker uses `ffmpeg` to extract transcription-friendly audio as mono `wav` at `16 kHz`.

### Whisper Transcription

When `--transcribe` is set, the worker calls the OpenAI Whisper API (`whisper-1`) and saves the result under `backend/uploads/transcripts/` in two files:

- `txt/<video_name>.txt`: human-readable transcript text
- `segments/<video_name>.segments.json`: per-segment start/end timestamps with text

## Audio Extraction — Future Considerations

### Format Change (WAV → MP3)

Audio is currently extracted as uncompressed WAV (PCM).
WAV is lossless but produces large files, which can hit the OpenAI API 25MB file size limit for longer videos.

Switching to MP3 would reduce file size to roughly 1/10 at the same 16kHz mono settings.
Since Whisper is used for speech recognition, the lossy compression of MP3 has no meaningful impact on transcription accuracy.
The current sample video does not trigger this limit, so the change is deferred until long-video support becomes a priority.

### Long Video Splitting

Videos that produce audio files exceeding 25MB will need to be split into chunks, transcribed separately, and merged.
Splitting at arbitrary byte boundaries risks cutting mid-sentence, degrading transcription quality at the boundaries.
The planned approach is to use ffmpeg's `silencedetect` filter to identify natural pause points and split there.

---

## Planned Stages

These stages are part of the intended pipeline but are not implemented yet.

- **Cloud integration and asset registration**: Users register videos from existing cloud storage providers (Google Drive, Dropbox, etc.) without duplicating the files. The system stores a reference to the source location.
- **Analysis job creation**: A work item is queued asynchronously for each registered asset.
- **LLM summary and keyword generation**: OpenAI API summarizes the full video content and generates keywords for search use.
- **Database persistence**: Metadata, subtitles, summaries, and keywords are stored in PostgreSQL.
- **Search**: Users search stored subtitles, summaries, and keywords by keyword or phrase to find relevant segments.
- **Clip saving and sharing**: Users save a selected timestamp range as a clip and share it via link.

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
