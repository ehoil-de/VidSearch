from __future__ import annotations
import argparse
import json
from pathlib import Path
from backend.worker.services.media import extract_audio, probe_video
from backend.worker.services.transcription import transcribe_audio

# 전사 품질을 높이기 위해, 현재 샘플 영상 주제와 관련된 고유명사/용어를 기본 힌트로 둔다.(추후 기능 추가 예정)
DEFAULT_TRANSCRIPTION_PROMPT = (
    "Startup interview about Airbnb's early history. Terms and names may include "
    "Brian Chesky, Joe Gebbia, Rhode Island School of Design, RISD, San Francisco, "
    "AirBed & Breakfast, Airbnb, South by Southwest, SXSW, Democratic National "
    "Convention, DNC, Denver, Obama, McCain, Obama O's, Cap'n McCain's, Paul "
    "Graham, P.G., Y Combinator, founders, marketplace, chicken-and-egg problem, "
    "seed money, and entrepreneurship."
)


# ==========================================
# 함수명: main
# 인자: 없음
# 반환값: 없음
# 작동 방식:
# - CLI 인자를 읽어 입력 영상 경로와 출력 폴더를 결정한다.
# - ffprobe로 메타데이터를 추출하고 ffmpeg로 오디오를 생성한다.
# - 옵션이 켜져 있으면 OpenAI 전사를 수행하고 txt/json 파일로 저장한다.
# - 최종 결과를 JSON 형태로 stdout에 출력한다.
# 작성자: 정태인
# 수정일: 2026-04-11
# ==========================================
def main() -> None:
    # argparse를 사용해 worker 실행 옵션을 정의한다.
    parser = argparse.ArgumentParser(
        description="Extract video metadata and audio for a local media asset."
    )
    # 처리할 원본 비디오 경로를 받는다. 값을 생략하면 샘플 영상을 기본으로 사용한다.
    parser.add_argument(
        "video_path",
        nargs="?",
        default="backend/uploads/videos/sample_vid.mp4",
        help="Path to the source video file.",
    )
    # 추출된 wav 오디오를 저장할 폴더를 지정한다.
    parser.add_argument(
        "--audio-output-dir",
        default="backend/uploads/audio",
        help="Directory where the extracted audio file will be written.",
    )
    # 추출된 메타데이터 JSON을 저장할 폴더를 지정한다.
    parser.add_argument(
        "--metadata-output-dir",
        default="backend/uploads/metadata",
        help="Directory where the extracted metadata JSON file will be written.",
    )
    # 전사 결과 txt/json 파일을 저장할 폴더를 지정한다.
    parser.add_argument(
        "--transcript-output-dir",
        default="backend/uploads/transcripts",
        help="Directory where the transcript text file will be written.",
    )
    # ffprobe의 원본 JSON payload까지 결과에 포함할지 여부를 정한다.
    parser.add_argument(
        "--include-raw",
        action="store_true",
        help="Include the full ffprobe payload in the output JSON.",
    )
    # 추출한 오디오를 전사할지 여부를 정한다.
    parser.add_argument(
        "--transcribe",
        action="store_true",
        help="Transcribe the extracted audio with the OpenAI API.",
    )
    # 전사 시 사용할 AI 모델 이름을 지정한다.
    parser.add_argument(
        "--transcription-model",
        default="whisper-1",
        help="OpenAI transcription model to use when --transcribe is set.",
    )
    # 입력 오디오의 언어 힌트를 지정한다.
    parser.add_argument(
        "--language",
        default="en",
        help="Input audio language hint for transcription, such as en or ko.",
    )
    # 고유명사나 도메인 용어 인식을 돕기 위한 전사 힌트 문장을 지정한다.
    parser.add_argument(
        "--prompt",
        default=DEFAULT_TRANSCRIPTION_PROMPT,
        help="Prompt hint for transcription domain terms and names.",
    )
    args = parser.parse_args()

    # 사용자가 입력한 경로를 절대경로로 정규화한다.
    video_path = Path(args.video_path).expanduser().resolve()
    audio_output_dir = Path(args.audio_output_dir).expanduser().resolve()
    metadata_output_dir = Path(args.metadata_output_dir).expanduser().resolve()
    transcript_output_dir = Path(args.transcript_output_dir).expanduser().resolve()

    # 1) 비디오 메타데이터를 추출한다.
    metadata = probe_video(video_path, include_raw=args.include_raw)
    # 메타데이터를 JSON 파일로 저장한다.
    metadata_output_dir.mkdir(parents=True, exist_ok=True)
    metadata_path = metadata_output_dir / f"{video_path.stem}.json"
    metadata_path.write_text(
        json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8"
    )
    # 2) 전사용 wav 오디오를 추출한다.
    audio_path = extract_audio(video_path, audio_output_dir)
    transcription = None
    transcript_path = None
    transcript_segments_path = None
    if args.transcribe:
        # 3) 필요할 때만 전사를 수행한다.
        transcription = transcribe_audio(
            audio_path,
            model=args.transcription_model,
            language=args.language,
            prompt=args.prompt,
        )
        # 전사 텍스트와 구간 JSON을 분리 저장하기 위해 하위 폴더를 각각 생성한다.
        txt_dir = transcript_output_dir / "txt"
        segments_dir = transcript_output_dir / "segments"
        txt_dir.mkdir(parents=True, exist_ok=True)
        segments_dir.mkdir(parents=True, exist_ok=True)
        transcript_path = txt_dir / f"{video_path.stem}.txt"
        transcript_segments_path = segments_dir / f"{video_path.stem}.segments.json"
        # segment 단위로 줄바꿈한 txt 파일을 생성한다.
        transcript_text = "\n".join(
            segment["text"].strip()
            for segment in transcription["segments"]
            if segment.get("text")
        )
        if not transcript_text:
            # segment가 비어 있으면 전체 전사 텍스트를 그대로 저장한다.
            transcript_text = transcription["text"]
        transcript_path.write_text(transcript_text, encoding="utf-8")
        # 구간별 타임스탬프와 텍스트는 별도 JSON 파일로 저장한다.
        transcript_segments_path.write_text(
            json.dumps(transcription["segments"], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

    # 이후 DB 저장이나 API 연결의 편의성을 위해 결과를 하나의 JSON 구조로 묶는다.
    result = {
        "video_path": str(video_path),
        "audio_path": str(audio_path),
        "metadata_path": str(metadata_path),
        "transcript_path": str(transcript_path) if transcript_path else None,
        "transcript_segments_path": (
            str(transcript_segments_path) if transcript_segments_path else None
        ),
        "metadata": metadata,
        "transcription": transcription,
    }
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
