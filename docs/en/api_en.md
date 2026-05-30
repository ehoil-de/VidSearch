# API Reference

## Overview

- **Base URL**: `http://localhost:8000`
- **Response Format**: JSON
- **Authentication**: None (MVP)
- **File Upload**: `multipart/form-data`
- **CORS**: `http://localhost:5173`
- **Cloud Integration**: Dropbox / Google Drive OAuth supported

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
| `folder_id` | string | N | VidSearch folder where the analysis result should be stored |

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
  "folder_id": "folder-id",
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

Supports `folder_id` query filtering. Use `folder_id=unfiled` to return videos without a folder.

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

### Google Drive Integration

#### `GET /auth/google-drive/connect`

Redirects the user to the Google OAuth authorization page.

#### `GET /auth/google-drive/callback`

Exchanges the Google OAuth code for tokens, stores them in `cloud_tokens`, then redirects to the frontend.

#### `GET /auth/google-drive/status`

Returns the current Google Drive connection status.

#### `DELETE /auth/google-drive/disconnect`

Deletes the stored Google Drive token record.

#### `GET /google-drive/files`

Returns Google Drive folders and `video/*` files.

Query parameters:

| Parameter | Type | Description |
|-----------|------|-------------|
| `folder_id` | string | Google Drive folder ID. Root is `root` |
| `page_token` | string | Token for the next result page |

**Response** `200 OK`

```json
{
  "entries": [
    { "type": "folder", "name": "Projects", "id": "folder-id" },
    {
      "type": "file",
      "name": "sample.mp4",
      "id": "file-id",
      "size": 10485760,
      "mime_type": "video/mp4",
      "can_download": true
    }
  ],
  "next_page_token": null
}
```

#### `POST /google-drive/analyze`

Starts analysis from a Google Drive file ID.
The server downloads the file with `files.get` + `alt=media`, streams it to `/tmp/vidsearch`, then runs the normal worker pipeline.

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
- supports `folder_id` query filtering, including `folder_id=unfiled`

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

### Folders

Folders are VidSearch-internal virtual library folders, not Dropbox or Google Drive folders. Videos and clips are assigned with `folder_id`. Deleting a folder does not delete videos or clips; they move to `Unfiled`.

#### `GET /folders`

Returns folders.

#### `POST /folders`

Creates a folder.

```json
{
  "name": "Project A",
  "parent_id": null
}
```

#### `PATCH /folders/{folder_id}`

Updates a folder.

```json
{
  "name": "Project B",
  "parent_id": null,
  "sort_order": 0
}
```

#### `DELETE /folders/{folder_id}`

Deletes a folder. Child folders are deleted with it, and videos/clips in those folders become unfiled.

#### `PATCH /videos/{video_id}/folder`

Moves a video to another folder. Send `folder_id: null` to move it to `Unfiled`.

```json
{
  "folder_id": "folder-id"
}
```

#### `PATCH /clips/{clip_id}/folder`

Moves a clip to another folder. Send `folder_id: null` to move it to `Unfiled`.

```json
{
  "folder_id": "folder-id"
}
```

---

### Clips

#### `POST /clips`

Saves a timestamp range as a clip.

```json
{
  "video_id": "abc123",
  "folder_id": "folder-id",
  "start_time": 10.5,
  "end_time": 18.2
}
```

#### `GET /videos/{video_id}/clips`

Returns clips saved for a specific video.

#### `GET /clips`

Returns all saved clips, newest first.

Supports `folder_id` query filtering. Use `folder_id=unfiled` to return clips without a folder.

#### `GET /clips/{clip_id}`

Returns one saved clip.

#### `POST /clips/{clip_id}/generate`

Creates library metadata for a saved clip. If `use_ai` is `true`, the server analyzes the clip transcript and stores title, description, and keywords. If `false`, it stores the provided description.

```json
{
  "description": "Manual clip description",
  "use_ai": false
}
```

#### `POST /clips/generate`

Creates clip library metadata from the saved clips for a specific video. The current implementation combines saved clips for the video in timestamp order, stores the generated metadata on the first clip, and returns the updated clip list.

```json
{
  "video_id": "abc123",
  "folder_id": "folder-id",
  "description": "Manual clip description",
  "use_ai": false
}
```

#### `DELETE /clips/{clip_id}`

Deletes a saved clip.

---

## Error Codes

| Status Code | Description |
|-------------|-------------|
| `400` | Bad request |
| `401` | Dropbox/Google Drive auth missing or expired |
| `404` | Resource not found |
| `500` | Internal server error |
| `502` | Dropbox/Google Drive upstream failure |
| `503` | Dropbox/Google Drive app configuration missing |
