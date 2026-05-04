from __future__ import annotations
import json
import math
import subprocess
from pathlib import Path
from typing import Any


# ==========================================
# 함수명: probe_video
# 인자:
# - video_path: 분석할 원본 비디오 파일 경로
# - include_raw: ffprobe 원본 JSON payload 포함 여부
# 반환값: 정규화된 비디오 메타데이터 정보
# 작동 방식:
# - ffprobe를 실행해 포맷/스트림 정보를 JSON으로 읽는다.
# - 비디오 스트림과 오디오 스트림을 분리해서 필요한 필드만 추출한다.
# - 이후 저장이나 출력에 쓰기 쉬운 형태의 dict로 반환한다.
# 작성자: 정태인
# 작성일: 2026-04-02
# ==========================================
def probe_video(video_path: str | Path, *, include_raw: bool = False) -> dict[str, Any]:
    # 입력 경로를 절대경로로 바꾸고 존재 여부를 먼저 확인한다.
    source = Path(video_path).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Video file not found: {source}")

    # ffprobe로 비디오의 포맷 정보와 각 스트림 정보를 JSON으로 가져온다.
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

    # 여러 스트림 중 첫 번째 비디오/오디오 스트림만 사용한다.
    video_stream = next(
        (stream for stream in payload.get("streams", []) if stream.get("codec_type") == "video"),
        {},
    )
    audio_stream = next(
        (stream for stream in payload.get("streams", []) if stream.get("codec_type") == "audio"),
        {},
    )
    format_info = payload.get("format", {})

    # ffprobe 결과에서 현재 프로젝트에 필요한 필드만 골라 정규화한다.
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
        # 디버깅이나 상세 확인이 필요할 때는 원본 payload도 함께 포함한다.
        metadata["raw"] = payload

    return metadata


# ==========================================
# 함수명: extract_audio
# 인자:
# - video_path: 오디오를 추출할 원본 비디오 파일 경로
# - output_dir: 추출된 mp3 파일을 저장할 폴더 경로
# - sample_rate: 출력 오디오 샘플링 레이트
# 반환값: 생성된 mp3 파일 경로(Path)
# 작동 방식:
# - ffmpeg를 사용해 비디오에서 오디오 스트림만 분리한다.
# - 전사용으로 적합한 mono 32kbps mp3 파일을 생성한다.
# - WAV 대비 약 1/8 크기로 Whisper API 25MB 제한 여유를 크게 확보한다.
# 작성자: 정태인
# 작성일: 2026-04-02
# 수정일: 2026-04-30
# ==========================================
def extract_audio(
    video_path: str | Path,
    output_dir: str | Path,
    *,
    sample_rate: int = 16000,
    audio_format: str = "mp3",
) -> Path:
    # 입력 비디오 경로를 정규화하고 존재 여부를 확인한다.
    source = Path(video_path).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Video file not found: {source}")

    target_dir = Path(output_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    output_path = target_dir / f"{source.stem}.{audio_format}"

    if audio_format == "mp3":
        # mono 32kbps mp3 — Whisper 25MB 제한 기준 약 87분/20MB
        codec_args = ["-acodec", "libmp3lame", "-b:a", "32k"]
    else:
        # mono 16-bit PCM wav — 무손실, 약 10분/20MB
        codec_args = ["-acodec", "pcm_s16le"]

    command = [
        "ffmpeg", "-y",
        "-i", str(source),
        "-vn",
        *codec_args,
        "-ar", str(sample_rate),
        "-ac", "1",
        str(output_path),
    ]

    subprocess.run(command, capture_output=True, text=True, check=True)
    return output_path


# ==========================================
# 함수명: split_audio
# 인자:
# - audio_path: 분할할 오디오 파일 경로
# - output_dir: 청크 파일을 저장할 폴더
# - duration_sec: 오디오 전체 길이 (초)
# - audio_format: mp3 또는 wav
# - overlap_sec: 청크 간 overlap 길이 (초, 기본 30초)
# 반환값: (청크 파일 경로, 원본 오디오 기준 시작 시간) 튜플 리스트
# 작동 방식:
# - mp3는 80분, wav는 9분 단위 기준으로 청크 수를 계산한다.
# - 분할이 필요 없으면 원본 파일을 그대로 반환한다.
# - 각 청크 끝에 overlap_sec를 더해 경계 품질을 보완한다.
# - 마지막 청크는 overlap 없이 원본 끝까지 포함한다.
# 작성자: 정태인
# 작성일: 2026-04-30
# ==========================================
def split_audio(
    audio_path: str | Path,
    output_dir: str | Path,
    duration_sec: float,
    *,
    audio_format: str = "mp3",
    overlap_sec: float = 30.0,
) -> list[tuple[Path, float]]:
    limit_sec = 80 * 60.0 if audio_format == "mp3" else 9 * 60.0
    n_chunks = math.ceil(duration_sec / limit_sec)
    source = Path(audio_path).expanduser().resolve()

    if n_chunks <= 1:
        return [(source, 0.0)]

    target_dir = Path(output_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)

    chunk_size = duration_sec / n_chunks
    chunks: list[tuple[Path, float]] = []

    for i in range(n_chunks):
        start = i * chunk_size
        end = min(start + chunk_size + overlap_sec, duration_sec)
        chunk_path = target_dir / f"{source.stem}_chunk{i:02d}.{audio_format}"
        subprocess.run(
            ["ffmpeg", "-y", "-ss", str(start), "-t", str(end - start), "-i", str(source), "-c", "copy", str(chunk_path)],
            capture_output=True, text=True, check=True,
        )
        chunks.append((chunk_path, start))

    return chunks


# ==========================================
# 함수명: extract_thumbnail
# 인자:
# - video_path: 썸네일을 추출할 원본 비디오 파일 경로
# - output_dir: 추출된 이미지를 저장할 폴더 경로
# - offset_seconds: 썸네일을 추출할 시점 (기본 5초)
# 반환값: 생성된 jpg 파일 경로(Path)
# 작동 방식:
# - ffmpeg로 지정 시점의 프레임 1장을 jpg로 저장한다.
# - 영상 길이가 offset_seconds보다 짧으면 0초 시점을 사용한다.
# 작성자: 정태인
# 작성일: 2026-04-21
# ==========================================
def extract_thumbnail(
    video_path: str | Path,
    output_dir: str | Path,
    *,
    offset_seconds: int = 5,
) -> Path:
    source = Path(video_path).expanduser().resolve()
    if not source.exists():
        raise FileNotFoundError(f"Video file not found: {source}")

    target_dir = Path(output_dir).expanduser().resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    output_path = target_dir / f"{source.stem}.jpg"

    # 영상 길이를 확인해 offset이 초과하면 0초로 대체한다.
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=noprint_wrappers=1:nokey=1", str(source)],
        capture_output=True, text=True,
    )
    try:
        duration = float(probe.stdout.strip())
        offset = min(offset_seconds, max(0, int(duration) - 1))
    except ValueError:
        offset = 0

    command = [
        "ffmpeg", "-y",
        "-ss", str(offset),
        "-i", str(source),
        "-vframes", "1",
        "-q:v", "2",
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
# - 비어 있는 값은 None으로 처리한다.
# - 값이 있으면 int로 변환한다.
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
# - 비어 있는 값은 None으로 처리한다.
# - 값이 있으면 float로 변환한다.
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
# - ffprobe가 주는 frame rate 값을 실수형 fps로 변환한다.
# - 값이 비어 있거나 분모가 0이면 None을 반환한다.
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
