from __future__ import annotations
import os
from pathlib import Path
from typing import Any
from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()


def transcribe_audio(
    audio_path: str | Path,
    *,
    model: str = "whisper-1",
    language: str | None = "en",
    prompt: str | None = None,
    include_timestamps: bool = True,
) -> dict[str, Any]:
    source = Path(audio_path).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Audio file not found: {source}")
    if not source.is_file():
        raise ValueError(f"Audio path is not a file: {source}")

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set.")

    client = OpenAI(api_key=api_key)
    request_options: dict[str, Any] = {
        "model": model,
    }
    if language:
        request_options["language"] = language
    if prompt:
        request_options["prompt"] = prompt
    if include_timestamps:
        request_options["response_format"] = "verbose_json"
        request_options["timestamp_granularities"] = ["segment"]

    with source.open("rb") as audio_file:
        request_options["file"] = audio_file
        transcript = client.audio.transcriptions.create(
            **request_options,
        )

    segments = []
    for segment in getattr(transcript, "segments", []) or []:
        if hasattr(segment, "model_dump"):
            segments.append(segment.model_dump())
        else:
            segments.append(dict(segment))

    return {
        "model": model,
        "language": language,
        "prompt": prompt,
        "text": transcript.text,
        "segments": segments,
    }
