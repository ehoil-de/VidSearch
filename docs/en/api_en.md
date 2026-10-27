# API Reference

## Overview

- **Base URL**: `http://localhost:8000`
- **Response Format**: JSON
- **Authentication**: Google login with the `vidsearch_session` HttpOnly cookie; data APIs require login
- **File Upload**: `multipart/form-data`
- **CORS**: `http://localhost:5173`
- **Cloud Integration**: Dropbox / Google Drive OAuth supported

Videos, folders, clips, clip libraries, search, and cloud tokens are scoped to the current user. Foreign resource IDs return `404`; assigning a foreign folder returns `400`. Filtering a list or search by a foreign folder returns an empty list. Login, login callback, session lookup (`/auth/me`), and logout remain callable without an authenticated session. Unauthenticated `/auth/me` returns `{"user": null}`.

`GET` and `HEAD /images/{filename}` require login and a matching thumbnail on a video owned by the current user. Missing or foreign images return `404`; unauthenticated requests return `401`.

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

#### `GET /videos/{video_id}`

Returns one analyzed video detail payload. The clip library detail view uses this endpoint to open the original video and highlight the transcript range for a selected clip library item.

#### `DELETE /videos/{video_id}`

Deletes stored video information and related database records.

In the API analysis flow, temporary metadata/audio/transcript artifacts are cleaned up after analysis completes. Deleting a video mainly removes database records and the retained thumbnail asset.

- DB rows in `videos`, `segments`, `summaries`, `clip_library_items`, and legacy `clips`
- `backend/uploads/images/<id>.jpg`

---

### Dropbox Integration

#### `GET /auth/dropbox/connect`

Requires VidSearch login and redirects to Dropbox with random state bound to the current user in a provider-specific HttpOnly cookie with a 10-minute lifetime.

#### `GET /auth/dropbox/callback`

Validates state, the cookie, and the current user before exchanging the code and storing tokens for that user. Success clears the state cookie; invalid state redirects to `?dropbox=error` without exchanging tokens.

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

Requires VidSearch login and redirects to Google with random state bound to the current user in a provider-specific HttpOnly cookie with a 10-minute lifetime.

#### `GET /auth/google-drive/callback`

Validates state, the cookie, and the current user before exchanging the code and storing tokens for that user. Success clears the state cookie; invalid state redirects to `?google_drive=error` without exchanging tokens.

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

Folders are VidSearch-internal virtual library folders, not Dropbox or Google Drive folders. Videos and clip libraries are assigned with `folder_id`. Deleting a folder does not delete videos or clip libraries; they move to `Unfiled`.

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

Deletes a folder. Child folders are deleted with it, and videos/clip libraries in those folders become unfiled.

#### `PATCH /videos/{video_id}/folder`

Moves a video to another folder. Send `folder_id: null` to move it to `Unfiled`.

```json
{
  "folder_id": "folder-id"
}
```

#### `PATCH /clip-libraries/{library_id}/folder`

Moves a clip library to another folder. Send `folder_id: null` to move it to `Unfiled`.

```json
{
  "folder_id": "folder-id"
}
```

---

### Clip Libraries

The current frontend flow does not require saving individual clips first. Users select timestamp ranges from video transcripts or search results, collect them in the clip tray, and save them as one clip library. A clip library references original video IDs and timestamp ranges instead of creating new video files.

#### `GET /clip-libraries`

Returns clip libraries, newest first.

Supports `folder_id` query filtering. Use `folder_id=unfiled` to return clip libraries without a folder.

#### `POST /clip-libraries`

Creates a clip library from selected timestamp ranges. If `use_ai` is `true`, the server uses selected transcripts, surrounding context, and source video summaries/keywords to generate description, selection reason, and keywords. If `title` is provided, the AI flow preserves it.

```json
{
  "title": "Presentation highlights",
  "description": "",
  "use_ai": true,
  "folder_id": "folder-id",
  "items": [
    {
      "video_id": "video-id-1",
      "start_time": 10.5,
      "end_time": 18.2,
      "transcript_text": "Transcript text for the selected range"
    }
  ]
}
```

#### `PATCH /clip-libraries/{library_id}`

Updates title, description, selection reason, and keywords.

```json
{
  "title": "Updated title",
  "description": "Updated description",
  "selection_reason": "Updated selection reason",
  "keywords": ["updated", "keywords"]
}
```

#### `DELETE /clip-libraries/{library_id}/items/{item_id}`

Removes one item from a clip library. A library must keep at least one item.

#### `PATCH /clip-libraries/{library_id}/items/order`

Reorders clip library items.

```json
{
  "item_ids": ["item-id-2", "item-id-1", "item-id-3"]
}
```

#### `DELETE /clip-libraries/{library_id}`

Deletes a clip library. Original videos are not deleted.

#### legacy `clips` APIs

`POST /clips`, `GET /clips`, `GET /videos/{video_id}/clips`, `DELETE /clips/{clip_id}`, and `POST /clips/generate` still exist in code, but the current frontend does not use them as the primary flow.

---

## Error Codes

| Status Code | Description |
|-------------|-------------|
| `400` | Bad request |
| `401` | VidSearch session or Dropbox/Google Drive auth missing or expired |
| `404` | Resource not found |
| `500` | Internal server error |
| `502` | Dropbox/Google Drive upstream failure |
| `503` | Dropbox/Google Drive app configuration missing |
