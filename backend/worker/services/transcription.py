from __future__ import annotations
import os
from pathlib import Path
from typing import Any
from openai import OpenAI
from dotenv import load_dotenv

# 프로젝트 루트의 .env 파일에서 OPENAI_API_KEY를 읽어오기 위해 한 번 로드합니다.
load_dotenv()


# ==========================================
# 함수명: transcribe_audio
# 인자:
# - audio_path: 전사할 오디오 파일 경로
# - model: 사용할 OpenAI 전사 모델명
# - language: 입력 오디오 언어 힌트
# - prompt: 고유명사/도메인 용어를 보정하기 위한 힌트 문장
# - include_timestamps: segment 타임스탬프 포함 여부
# 반환값: 전사 텍스트와 segment 목록을 포함한 dict
# 작동 방식:
# - 오디오 파일과 API 키를 검증합니다.
# - OpenAI Audio Transcription API를 호출합니다.
# - 전체 텍스트와 segment 정보를 정리해 상위 레이어로 반환합니다.
# 작성자: 정태인
# 작성일: 2026-04-11
# ==========================================
def transcribe_audio(
    audio_path: str | Path,
    *,
    model: str = "whisper-1",
    language: str | None = "en",
    prompt: str | None = None,
    include_timestamps: bool = True,
) -> dict[str, Any]:
    # 입력 오디오 파일 경로를 정규화하고 파일 유효성을 확인합니다.
    source = Path(audio_path).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Audio file not found: {source}")
    if not source.is_file():
        raise ValueError(f"Audio path is not a file: {source}")

    api_key = os.getenv("OPENAI_API_KEY")
    if not api_key:
        raise RuntimeError("OPENAI_API_KEY is not set.")

    # OpenAI 클라이언트를 생성하고 요청 옵션을 단계적으로 구성합니다.
    client = OpenAI(api_key=api_key)
    request_options: dict[str, Any] = {
        "model": model,
    }
    if language:
        request_options["language"] = language
    if prompt:
        request_options["prompt"] = prompt
    if include_timestamps:
        # 현재 검색 프로젝트에서는 segment 단위 타임스탬프가 핵심이라 기본으로 포함합니다.
        request_options["response_format"] = "verbose_json"
        request_options["timestamp_granularities"] = ["segment"]

    # 오디오 파일을 바이너리로 열어 OpenAI 전사 API에 전달합니다.
    with source.open("rb") as audio_file:
        request_options["file"] = audio_file
        transcript = client.audio.transcriptions.create(
            **request_options,
        )

    # SDK 응답 객체를 일반 dict 리스트로 변환해 상위 코드에서 바로 저장할 수 있게 합니다.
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
