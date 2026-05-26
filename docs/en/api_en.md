# API Reference

## Overview

- **Base URL**: `http://localhost:8000`
- **Response Format**: JSON
- **Authentication**: None (MVP)
- **File Upload**: `multipart/form-data`
- **CORS**: `http://localhost:5173`
- **Cloud Integration**: Dropbox OAuth supported

---

## Endpoints

### Video Analysis

#### `POST /videos/analyze`

Upload a video file and start an analysis job.  
The server stores the file temporarily, runs thumbnail extraction, audio extraction, Whisper transcription, and GPT analysis in the background, and immediately returns a `video_id`.  
Local uploads are streamed to `/tmp/vidsearch` in 1MB chunks.  
Once analysis is complete, the temporary uploaded video file is deleted.

**Request**

```
Content-Type: multipart/form-data
```

| Field | Type | Required | Description |
|-------|------|----------|-------------|
| `file` | File | Y | Video file (MP4, MOV, AVI, MKV, WebM) |
| `transcribe` | bool | N | Whether to transcribe, default `true` |
| `audio_format` | string | N | `mp3` or `wav` |
| `language` | string | N | Transcription language code |
| `analysis_language` | string | N | Summary/keyword output language code |
| `prompt` | string | N | Transcription hint |
| `note` | string | N | Stored note if transcription is disabled |

**Response** `200 OK`

```json
{
  "video_id": "abc123"
}
```

#### `GET /videos/{video_id}/status`

Returns the current status of an analysis job.

**Status Flow**

```
uploading → extracting → transcribing → completed
                                      ↘ error
```

**Response (completed)** `200 OK`

```json
{
  "status": "completed",
  "result": {
    "text": "Full transcript",
    "segments": [
      {
        "id": 0,
        "start": 0.0,
        "end": 3.5,
        "text": "Hello there"
      }
    ],
    "thumbnail_url": "/images/abc123.jpg",
    "summary": "This video is about ...",
    "keywords": ["keyword1", "keyword2"],
    "mvk": ["core1", "core2", "core3"],
    "metadata": {
      "duration": 120.5,
      "codec": "h264",
      "width": 1920,
      "height": 1080,
      "has_audio": true,
      "source_path": "/absolute/path/to/original/or/temp/file.mp4",
      "source_cloud": null
    }
  }
}
```

#### `GET /videos`

Returns analyzed videos with full grouped result payload.

#### `DELETE /videos/{video_id}`

Deletes stored video information and generated artifacts.

Current implementation removes:

- DB rows in `videos`, `segments`, `summaries`, `clips`
- `backend/uploads/images/<id>.jpg`
- `backend/uploads/metadata/<id>.json`
- `backend/uploads/audio/<id>.mp3` or `.wav`
- `backend/uploads/audio/<id>/`
- `backend/uploads/transcripts/txt/<id>/`
- `backend/uploads/transcripts/segments/<id>/`

---

### Dropbox Integration

#### `GET /auth/dropbox/connect`

Redirects the user to the Dropbox OAuth authorization page.

#### `GET /auth/dropbox/callback`

Exchanges the Dropbox OAuth code for tokens, stores them in `cloud_tokens`, then redirects to the frontend.

#### `GET /auth/dropbox/status`

Returns the current Dropbox connection status.

#### `DELETE /auth/dropbox/disconnect`

Deletes the stored Dropbox token record.

#### `GET /dropbox/files`

Returns Dropbox folders and supported video files.

#### `POST /dropbox/analyze`

Starts analysis from a Dropbox file path.
The server requests a temporary download link, streams it to `/tmp/vidsearch`, then runs the normal worker pipeline.

---

### Search

#### `GET /search`

Searches only `completed` videos.

Current search targets:

- `videos.filename`
- `segments.text`
- `summaries.keywords`
- `summaries.mvk`

Current search behavior:

- PostgreSQL `ILIKE` keyword matching
- grouped by video
- returns `result`, `match_types`, `matched_keywords`, `matched_segments`
- uses `pg_trgm` and helper indexes for better current performance

**Response** `200 OK`

```json
[
  {
    "video_id": "abc123",
    "filename": "sample.mp4",
    "file_size": 10485760,
    "status": "completed",
    "result": {
      "text": "Full transcript",
      "segments": [
        {
          "id": 0,
          "start": 0.0,
          "end": 3.5,
          "text": "Hello there"
        }
      ],
      "thumbnail_url": "/images/abc123.jpg",
      "summary": "This video is about ...",
      "keywords": ["keyword1", "keyword2"],
      "mvk": ["core1", "core2", "core3"],
      "metadata": {
        "duration": 120.5,
        "codec": "h264",
        "width": 1920,
        "height": 1080,
        "has_audio": true,
        "source_path": "/projects/sample.mp4",
        "source_cloud": "dropbox"
      }
    },
    "match_types": ["segment", "keyword"],
    "matched_keywords": ["keyword1"],
    "matched_segments": [
      {
        "id": 5,
        "start": 32.1,
        "end": 35.8,
        "text": "Sentence containing the keyword"
      }
    ]
  }
]
```

---

### Clips

#### `POST /clips`

Planned, not implemented.

#### `GET /clips/{clip_id}`

Planned, not implemented.

---

## Error Codes

| Status Code | Description |
|-------------|-------------|
| `400` | Bad request |
| `401` | Dropbox auth missing or expired |
| `404` | Resource not found |
| `500` | Internal server error |
| `502` | Dropbox upstream failure |
