from __future__ import annotations
import os
from pathlib import Path
from openai import OpenAI
from dotenv import load_dotenv

load_dotenv()


def transcribe_audio(
    audio_path: str | Path,
    *,
    model: str = "gpt-4o-mini-transcribe",
) -> dict[str, str]:
    source = Path(audio_path).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Audio file not found: {source}")
    if not source.is_file():
        raise ValueError(f"Audio path is not a file: {source}")

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set.")

    client = OpenAI(api_key=api_key)
    with source.open("rb") as audio_file:
        transcript = client.audio.transcriptions.create(
            model=model,
            file=audio_file,
        )

    return {
        "model": model,
        "text": transcript.text,
    }
