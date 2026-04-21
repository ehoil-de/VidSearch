# API Reference

## Overview

- **Base URL**: `http://localhost:8000`
- **Response Format**: JSON
- **Authentication**: None (MVP)
- **File Upload**: `multipart/form-data`

---

## Endpoints

### Video Analysis

#### `POST /videos/analyze`

Upload a video file and start an analysis job.  
The server receives the file, runs thumbnail extraction, audio extraction, and Whisper transcription in the background, and immediately returns a `video_id`.  
Once analysis is complete, the video file is deleted — only the transcription result and metadata are retained.

**Request**

```
Content-Type: multipart/form-data
```

| Field | Type | Description |
|-------|------|-------------|
| `file` | File | Video file (MP4, MOV, AVI, MKV, WebM) |

**Response** `200 OK`

```json
{
  "video_id": "abc123"
}
```

**Response (unsupported file format)** `400 Bad Request`

```json
{
  "detail": "Unsupported file format: .xxx"
}
```

---

#### `DELETE /videos/{video_id}`

Delete a stored video's transcription result, thumbnail, and metadata.

**Response** `200 OK`

```json
{
  "detail": "Deleted."
}
```

**Response (unknown ID)** `404 Not Found`

```json
{
  "detail": "video_id not found."
}
```

---

#### `GET /videos/{video_id}/status`

Returns the current status of an analysis job. The frontend polls this endpoint until the status is `completed` or `error`.

**Status Flow**

```
uploading → extracting → transcribing → completed
                                      ↘ error
```

**Response (in progress)** `200 OK`

```json
{
  "status": "extracting"
}
```

**Response (completed)** `200 OK`

```json
{
  "status": "completed",
  "result": {
    "text": "Full transcription text",
    "segments": [
      {
        "id": 0,
        "start": 0.0,
        "end": 3.5,
        "text": "Hello there"
      }
    ],
    "thumbnail_url": "/images/abc123.jpg",
    "metadata": {
      "duration": 120.5,
      "codec": "h264",
      "width": 1920,
      "height": 1080,
      "has_audio": true,
      "source_path": "/tmp/vidsearch/abc123.mp4"
    }
  }
}
```

**Response (error)** `200 OK`

```json
{
  "status": "error",
  "error": "Error message"
}
```

**Response (unknown ID)** `404 Not Found`

```json
{
  "detail": "video_id not found."
}
```

---

#### `GET /videos`

Returns a list of successfully analyzed videos.

> 🚧 Not yet implemented (planned)

**Response** `200 OK`

```json
[
  {
    "video_id": "abc123",
    "filename": "sample.mp4",
    "duration": 120.5,
    "created_at": "2026-04-17T12:00:00"
  }
]
```

---

### Search

#### `GET /search`

Searches transcribed segments for a keyword. Returns matching segments with their timestamps.

> 🚧 Not yet implemented (planned)

**Query Parameters**

| Parameter | Type | Description |
|-----------|------|-------------|
| `q` | string | Search keyword |

**Response** `200 OK`

```json
[
  {
    "video_id": "abc123",
    "filename": "sample.mp4",
    "segment": {
      "id": 5,
      "start": 32.1,
      "end": 35.8,
      "text": "Sentence containing the keyword"
    }
  }
]
```

---

### Clips

#### `POST /clips`

Save a timestamp range from a search result as a clip.

> 🚧 Not yet implemented (planned)

#### `GET /clips/{clip_id}`

Retrieve a saved clip.

> 🚧 Not yet implemented (planned)

---

## Error Codes

| Status Code | Description |
|-------------|-------------|
| `400` | Bad request (unsupported file format, etc.) |
| `404` | Resource not found |
| `500` | Internal server error (ffmpeg failure, Whisper API error, etc.) |
