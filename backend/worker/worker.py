from __future__ import annotations
import argparse
import json
from pathlib import Path
from backend.worker.services.media import extract_audio, probe_video
from backend.worker.services.transcription import transcribe_audio


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Extract video metadata and audio for a local media asset."
    )
    parser.add_argument(
        "video_path",
        nargs="?",
        default="backend/uploads/sample_vid.mp4",
        help="Path to the source video file.",
    )
    parser.add_argument(
        "--audio-output-dir",
        default="backend/uploads/audio",
        help="Directory where the extracted audio file will be written.",
    )
    parser.add_argument(
        "--transcript-output-dir",
        default="backend/uploads/transcripts",
        help="Directory where the transcript text file will be written.",
    )
    parser.add_argument(
        "--include-raw",
        action="store_true",
        help="Include the full ffprobe payload in the output JSON.",
    )
    parser.add_argument(
        "--transcribe",
        action="store_true",
        help="Transcribe the extracted audio with the OpenAI API.",
    )
    parser.add_argument(
        "--transcription-model",
        default="gpt-4o-mini-transcribe",
        help="OpenAI transcription model to use when --transcribe is set.",
    )
    args = parser.parse_args()

    video_path = Path(args.video_path).expanduser().resolve()
    audio_output_dir = Path(args.audio_output_dir).expanduser().resolve()
    transcript_output_dir = Path(args.transcript_output_dir).expanduser().resolve()

    metadata = probe_video(video_path, include_raw=args.include_raw)
    audio_path = extract_audio(video_path, audio_output_dir)
    transcription = None
    transcript_path = None
    if args.transcribe:
        transcription = transcribe_audio(
            audio_path,
            model=args.transcription_model,
        )
        transcript_output_dir.mkdir(parents=True, exist_ok=True)
        transcript_path = transcript_output_dir / f"{video_path.stem}.txt"
        transcript_path.write_text(transcription["text"], encoding="utf-8")

    result = {
        "video_path": str(video_path),
        "audio_path": str(audio_path),
        "transcript_path": str(transcript_path) if transcript_path else None,
        "metadata": metadata,
        "transcription": transcription,
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
