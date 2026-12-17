from __future__ import annotations
import argparse
import asyncio
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import Awaitable, Callable
from backend.worker.services.media import extract_audio, probe_video, extract_thumbnail, split_audio
from backend.worker.services.transcription import transcribe_audio
from backend.worker.services.analysis import analyze_transcript

# 전사 품질을 높이기 위해, 현재 샘플 영상 주제와 관련된 고유명사/용어를 기본 힌트로 둔다.(추후 기능 추가 예정)
DEFAULT_TRANSCRIPTION_PROMPT = ""

_OVERLAP_SEC = 30.0
_SENTENCE_ENDINGS = frozenset('.!?。！？…')


def _find_sentence_cutoff(segments: list[dict], overlap_start: float) -> float:
    """overlap_start 이후 세그먼트 중 마지막으로 문장 부호로 끝나는 지점을 반환한다.
    완전한 문장이 없으면 overlap_start를 반환한다."""
    overlap_segs = [s for s in segments if s["start"] >= overlap_start]
    for seg in reversed(overlap_segs):
        text = seg["text"].strip()
        if text and text[-1] in _SENTENCE_ENDINGS:
            return seg["end"]
    return overlap_start


async def _transcribe_chunked(
    chunks: list[tuple],
    *,
    model: str,
    language: str,
    prompt: str,
) -> dict:
    loop = asyncio.get_event_loop()
    sem = asyncio.Semaphore(4)

    async def _one(chunk_path, chunk_start: float, index: int) -> dict:
        async with sem:
            result = await loop.run_in_executor(
                None,
                lambda: transcribe_audio(chunk_path, model=model, language=language, prompt=prompt),
            )
        segments = [
            {**seg, "start": seg["start"] + chunk_start, "end": seg["end"] + chunk_start}
            for seg in result["segments"]
        ]
        return {
            "index": index,
            "segments": segments,
            "last_end": segments[-1]["end"] if segments else chunk_start,
        }

    results = await asyncio.gather(*[
        _one(path, start, i) for i, (path, start) in enumerate(chunks)
    ])
    results.sort(key=lambda r: r["index"])

    merged: list[dict] = []
    prev_last_end = 0.0

    for i, r in enumerate(results):
        if i == 0:
            merged.extend(r["segments"])
            prev_last_end = r["last_end"]
            continue

        # overlap 구간에서 이전 청크의 마지막 완전한 문장 끝 지점을 찾는다.
        overlap_start = prev_last_end - _OVERLAP_SEC
        cutoff = _find_sentence_cutoff(merged, overlap_start)

        # 이전 청크에서 cutoff 이후 세그먼트(끊긴 문장 포함)를 제거한다.
        merged = [s for s in merged if s["end"] <= cutoff]

        # 현재 청크는 cutoff 이후부터 채택한다.
        valid = [s for s in r["segments"] if s["start"] >= cutoff]
        merged.extend(valid)
        prev_last_end = valid[-1]["end"] if valid else prev_last_end

    full_text = " ".join(s["text"].strip() for s in merged if s.get("text"))

    return {
        "model": model,
        "language": language,
        "prompt": prompt,
        "text": full_text,
        "segments": merged,
        "chunks": [{"index": r["index"], "segments": r["segments"]} for r in results],
    }


def work_root() -> Path:
    """임시 작업 폴더의 루트. WORK_DIR 환경변수로 바꿀 수 있다(기본 /tmp/vidsearch/work)."""
    return Path(os.getenv("WORK_DIR", "").strip() or Path(tempfile.gettempdir()) / "vidsearch" / "work")


def work_dir_for(name: str) -> Path:
    """영상 하나를 처리하는 동안 쓰는 임시 작업 폴더 경로."""
    return work_root() / name


def remove_work_dir(path: str | Path) -> None:
    """임시 작업 폴더를 지운다. 저장 계층에 보관한 결과에는 영향을 주지 않는다."""
    shutil.rmtree(path, ignore_errors=True)


# ==========================================
# 함수명: analyze_video
# 인자:
# - video_path: 분석할 원본 비디오 파일 경로
# - audio_output_dir: 추출된 오디오 파일을 저장할 폴더
# - metadata_output_dir: 추출된 메타데이터 JSON을 저장할 폴더
# - transcript_output_dir: 전사 결과 파일을 저장할 폴더
# - transcribe: 전사 수행 여부
# - transcription_model: 사용할 OpenAI 전사 모델명
# - language: 입력 오디오 언어 힌트
# - prompt: 고유명사/도메인 용어 인식을 돕기 위한 힌트 문장
# - include_raw: ffprobe 원본 JSON payload 포함 여부
# 반환값: 메타데이터, 전사 결과, 저장 경로를 담은 dict
# 작동 방식:
# - ffprobe로 메타데이터를 추출하고 ffmpeg로 오디오를 생성한다.
# - 옵션이 켜져 있으면 OpenAI 전사를 수행하고 txt/json 파일로 저장한다.
# - blocking I/O는 run_in_executor로 감싸 이벤트 루프를 블로킹하지 않는다.
# - 최종 결과를 dict로 반환한다.
# 작성자: 정태인
# 수정일: 2026-04-21
# ==========================================
async def analyze_video(
    video_path: str | Path,
    *,
    work_dir: str | Path | None = None,
    audio_output_dir: str | Path | None = None,
    metadata_output_dir: str | Path | None = None,
    transcript_output_dir: str | Path | None = None,
    thumbnail_output_dir: str | Path | None = None,
    transcribe: bool = True,
    transcription_model: str = "whisper-1",
    language: str = "en",
    analysis_language: str = "en",
    prompt: str = DEFAULT_TRANSCRIPTION_PROMPT,
    audio_format: str = "mp3",
    include_raw: bool = False,
    stage_callback: Callable[[str], Awaitable[None]] | None = None,
) -> dict:
    video_path = Path(video_path).expanduser().resolve()
    # 처리 중 생기는 파일은 임시 작업 폴더에 둔다. 보관할 결과는 호출한 쪽이 저장 계층(backend.storage)으로 옮긴다.
    work_dir = Path(work_dir) if work_dir else work_dir_for(video_path.stem)
    audio_output_dir = Path(audio_output_dir or work_dir / "audio").expanduser().resolve()
    metadata_output_dir = Path(metadata_output_dir or work_dir / "metadata").expanduser().resolve()
    transcript_output_dir = Path(transcript_output_dir or work_dir / "transcripts").expanduser().resolve()
    thumbnail_output_dir = Path(thumbnail_output_dir or work_dir / "images").expanduser().resolve()

    loop = asyncio.get_event_loop()

    # 1) 비디오 메타데이터를 추출한다.
    metadata = await loop.run_in_executor(None, lambda: probe_video(video_path, include_raw=include_raw))
    # 메타데이터를 JSON 파일로 저장한다.
    metadata_output_dir.mkdir(parents=True, exist_ok=True)
    metadata_path = metadata_output_dir / f"{video_path.stem}.json"
    metadata_path.write_text(json.dumps(metadata, indent=2, ensure_ascii=False), encoding="utf-8")

    # 2) 썸네일 이미지를 추출한다.
    thumbnail_path = await loop.run_in_executor(None, lambda: extract_thumbnail(video_path, thumbnail_output_dir))

    # 3) 전사용 오디오를 추출한다.
    audio_path = await loop.run_in_executor(None, lambda: extract_audio(video_path, audio_output_dir, audio_format=audio_format))

    transcription = None
    transcript_path = None
    transcript_segments_path = None

    if transcribe:
        if stage_callback is not None:
            await stage_callback("transcribing")

        # 4) 오디오를 청크로 분할하고 병렬 전사한다. 분할 불필요 시 원본 그대로 사용한다.
        stem = video_path.stem
        duration_sec = metadata.get("duration_seconds") or 0.0

        # 청크 오디오는 audio_output_dir/{stem}/ 하위에 저장한다.
        chunks = await loop.run_in_executor(
            None,
            lambda: split_audio(audio_path, audio_output_dir / stem, duration_sec, audio_format=audio_format),
        )

        transcription = await _transcribe_chunked(
            chunks,
            model=transcription_model,
            language=language,
            prompt=prompt,
        )

        # 전사 결과는 txt/{stem}/, segments/{stem}/ 하위에 저장한다.
        txt_dir = transcript_output_dir / "txt" / stem
        segments_dir = transcript_output_dir / "segments" / stem
        txt_dir.mkdir(parents=True, exist_ok=True)
        segments_dir.mkdir(parents=True, exist_ok=True)

        transcript_path = txt_dir / "merged.txt"
        transcript_segments_path = segments_dir / "merged.segments.json"

        transcript_text = "\n".join(
            segment["text"].strip()
            for segment in transcription["segments"]
            if segment.get("text")
        )
        if not transcript_text:
            transcript_text = transcription["text"]

        transcript_path.write_text(transcript_text, encoding="utf-8")
        transcript_segments_path.write_text(
            json.dumps(transcription["segments"], indent=2, ensure_ascii=False),
            encoding="utf-8",
        )

        # 청크가 여러 개인 경우 청크별 결과도 저장한다.
        if len(transcription["chunks"]) > 1:
            for chunk in transcription["chunks"]:
                i = chunk["index"]
                chunk_txt = "\n".join(
                    s["text"].strip() for s in chunk["segments"] if s.get("text")
                )
                (txt_dir / f"chunk_{i:02d}.txt").write_text(chunk_txt, encoding="utf-8")
                (segments_dir / f"chunk_{i:02d}.segments.json").write_text(
                    json.dumps(chunk["segments"], indent=2, ensure_ascii=False),
                    encoding="utf-8",
                )

    # LLM 분석: 전사 완료 시 요약과 키워드를 추출한다.
    analysis = None
    if transcription:
        analysis = await loop.run_in_executor(
            None,
            lambda: analyze_transcript(transcription["text"], language=analysis_language, hint=prompt),
        )

    # 이후 DB 저장이나 API 연결의 편의성을 위해 결과를 하나의 JSON 구조로 묶는다.
    return {
        "video_path": str(video_path),
        "audio_path": str(audio_path),
        "metadata_path": str(metadata_path),
        "thumbnail_path": str(thumbnail_path),
        "transcript_path": str(transcript_path) if transcript_path else None,
        "transcript_segments_path": str(transcript_segments_path) if transcript_segments_path else None,
        "metadata": metadata,
        "transcription": transcription,
        "analysis": analysis,
    }


# ==========================================
# 함수명: main
# 인자: 없음
# 반환값: 없음
# 작동 방식:
# - CLI 인자를 읽어 입력 영상 경로와 출력 폴더를 결정한다.
# - analyze_video()를 asyncio.run()으로 실행하는 CLI 래퍼다.
# - 최종 결과를 JSON 형태로 stdout에 출력한다.
# 작성자: 정태인
# 수정일: 2026-04-21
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
    # 결과 파일을 모아 둘 작업 폴더를 지정한다. 생략하면 WORK_DIR(기본 /tmp/vidsearch/work)/<영상 이름>을 쓴다.
    parser.add_argument(
        "--work-dir",
        default=None,
        help="Directory for all generated files. Defaults to $WORK_DIR/<video name>.",
    )
    # 추출된 wav 오디오를 저장할 폴더를 지정한다.
    parser.add_argument(
        "--audio-output-dir",
        default=None,
        help="Directory where the extracted audio file will be written. Defaults to <work-dir>/audio.",
    )
    # 추출된 메타데이터 JSON을 저장할 폴더를 지정한다.
    parser.add_argument(
        "--metadata-output-dir",
        default=None,
        help="Directory where the extracted metadata JSON file will be written. Defaults to <work-dir>/metadata.",
    )
    # 전사 결과 txt/json 파일을 저장할 폴더를 지정한다.
    parser.add_argument(
        "--transcript-output-dir",
        default=None,
        help="Directory where the transcript text file will be written. Defaults to <work-dir>/transcripts.",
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

    result = asyncio.run(analyze_video(
        args.video_path,
        work_dir=args.work_dir,
        audio_output_dir=args.audio_output_dir,
        metadata_output_dir=args.metadata_output_dir,
        transcript_output_dir=args.transcript_output_dir,
        transcribe=args.transcribe,
        transcription_model=args.transcription_model,
        language=args.language,
        prompt=args.prompt,
        include_raw=args.include_raw,
    ))
    print(json.dumps(result, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
