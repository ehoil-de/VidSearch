from __future__ import annotations
import json
import subprocess
from pathlib import Path
from typing import Any


def probe_video(video_path: str | Path, *, include_raw: bool = False) -> dict[str, Any]:
    source = Path(video_path).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Video file not found: {source}")

    command = [
        "ffprobe",
        "-v",
        "error",
        "-print_format",
        "json",
        "-show_format",
        "-show_streams",
        str(source),
    ]

    result = subprocess.run(command, capture_output=True, text=True, check=True)
    payload = json.loads(result.stdout)

    video_stream = next(
        (stream for stream in payload.get("streams", []) if stream.get("codec_type") == "video"),
        {},
    )
    audio_stream = next(
        (stream for stream in payload.get("streams", []) if stream.get("codec_type") == "audio"),
        {},
    )
    format_info = payload.get("format", {})

    metadata = {
        "source_path": str(source),
        "filename": source.name,
        "container_format": format_info.get("format_name"),
        "duration_seconds": _to_float(format_info.get("duration")),
        "size_bytes": _to_int(format_info.get("size")),
        "bit_rate": _to_int(format_info.get("bit_rate")),
        "video_codec": video_stream.get("codec_name"),
        "width": video_stream.get("width"),
        "height": video_stream.get("height"),
        "frame_rate": _parse_fraction(video_stream.get("avg_frame_rate")),
        "audio_codec": audio_stream.get("codec_name"),
        "audio_sample_rate": _to_int(audio_stream.get("sample_rate")),
        "audio_channels": audio_stream.get("channels"),
        "has_audio": bool(audio_stream),
    }
    if include_raw:
        metadata["raw"] = payload

    return metadata


def extract_audio(
    video_path: str | Path,
    output_dir: str | Path,
    *,
    sample_rate: int = 16000,
) -> Path:
    source = Path(video_path).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Video file not found: {source}")

    target_dir = Path(output_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    output_path = target_dir / f"{source.stem}.wav"

    command = [
        "ffmpeg",
        "-y",
        "-i",
        str(source),
        "-vn",
        "-acodec",
        "pcm_s16le",
        "-ar",
        str(sample_rate),
        "-ac",
        "1",
        str(output_path),
    ]

    subprocess.run(command, capture_output=True, text=True, check=True)
    return output_path


def _to_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    return int(value)


def _to_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    return float(value)


def _parse_fraction(value: Any) -> float | None:
    if value in (None, "", "0/0"):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    numerator, denominator = str(value).split("/", maxsplit=1)
    if denominator == "0":
        return None
    return round(float(numerator) / float(denominator), 3)
