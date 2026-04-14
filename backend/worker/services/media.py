from __future__ import annotations
import json
import subprocess
from pathlib import Path
from typing import Any


# ==========================================
# 함수명: probe_video
# 인자:
# - video_path: 분석할 원본 비디오 파일 경로
# - include_raw: ffprobe 원본 JSON payload 포함 여부
# 반환값: 정규화된 비디오 메타데이터 dict
# 작동 방식:
# - ffprobe를 실행해 포맷/스트림 정보를 JSON으로 읽습니다.
# - 비디오 스트림과 오디오 스트림을 분리해서 필요한 필드만 추출합니다.
# - 이후 저장이나 출력에 쓰기 쉬운 형태의 dict로 반환합니다.
# 작성자: 정태인
# 작성일: 2026-04-02
# ==========================================
def probe_video(video_path: str | Path, *, include_raw: bool = False) -> dict[str, Any]:
    # 입력 경로를 절대경로로 바꾸고 존재 여부를 먼저 확인합니다.
    source = Path(video_path).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Video file not found: {source}")

    # ffprobe로 비디오의 포맷 정보와 각 스트림 정보를 JSON으로 가져옵니다.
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

    # 여러 스트림 중 첫 번째 비디오/오디오 스트림만 사용합니다.
    video_stream = next(
        (stream for stream in payload.get("streams", []) if stream.get("codec_type") == "video"),
        {},
    )
    audio_stream = next(
        (stream for stream in payload.get("streams", []) if stream.get("codec_type") == "audio"),
        {},
    )
    format_info = payload.get("format", {})

    # ffprobe 결과에서 현재 프로젝트에 필요한 필드만 골라 정규화합니다.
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
        # 디버깅이나 상세 확인이 필요할 때는 원본 payload도 함께 포함합니다.
        metadata["raw"] = payload

    return metadata


# ==========================================
# 함수명: extract_audio
# 인자:
# - video_path: 오디오를 추출할 원본 비디오 파일 경로
# - output_dir: 추출된 wav 파일을 저장할 폴더 경로
# - sample_rate: 출력 오디오 샘플링 레이트
# 반환값: 생성된 wav 파일 경로(Path)
# 작동 방식:
# - ffmpeg를 사용해 비디오에서 오디오 스트림만 분리합니다.
# - 전사용으로 적합한 mono 16-bit PCM wav 파일을 생성합니다.
# 작성자: 정태인
# 작성일: 2026-04-02
# ==========================================
def extract_audio(
    video_path: str | Path,
    output_dir: str | Path,
    *,
    sample_rate: int = 16000,
) -> Path:
    # 입력 비디오 경로를 정규화하고 존재 여부를 확인합니다.
    source = Path(video_path).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Video file not found: {source}")

    # 출력 폴더가 없으면 생성하고, 입력 파일명 기준으로 wav 이름을 만듭니다.
    target_dir = Path(output_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    output_path = target_dir / f"{source.stem}.wav"

    # ffmpeg로 비디오 스트림은 제외하고 오디오만 mono wav로 변환합니다.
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


# ==========================================
# 함수명: _to_int
# 인자:
# - value: 정수로 바꿀 후보 값
# 반환값: int 또는 None
# 작동 방식:
# - 비어 있는 값은 None으로 처리합니다.
# - 값이 있으면 int로 변환합니다.
# 작성자: 정태인
# 작성일: 2026-04-02
# ==========================================
def _to_int(value: Any) -> int | None:
    if value in (None, ""):
        return None
    return int(value)


# ==========================================
# 함수명: _to_float
# 인자:
# - value: 실수로 바꿀 후보 값
# 반환값: float 또는 None
# 작동 방식:
# - 비어 있는 값은 None으로 처리합니다.
# - 값이 있으면 float로 변환합니다.
# 작성자: 정태인
# 작성일: 2026-04-02
# ==========================================
def _to_float(value: Any) -> float | None:
    if value in (None, ""):
        return None
    return float(value)


# ==========================================
# 함수명: _parse_fraction
# 인자:
# - value: "30000/1001" 같은 분수 문자열 또는 숫자 값
# 반환값: float 또는 None
# 작동 방식:
# - ffprobe가 주는 frame rate 값을 실수형 fps로 변환합니다.
# - 값이 비어 있거나 분모가 0이면 None을 반환합니다.
# 작성자: 정태인
# 작성일: 2026-04-02
# ==========================================
def _parse_fraction(value: Any) -> float | None:
    if value in (None, "", "0/0"):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    numerator, denominator = str(value).split("/", maxsplit=1)
    if denominator == "0":
        return None
    return round(float(numerator) / float(denominator), 3)
