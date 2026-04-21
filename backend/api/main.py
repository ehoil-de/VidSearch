import uuid
from pathlib import Path

from fastapi import FastAPI, HTTPException, UploadFile, File, BackgroundTasks
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from backend.worker.worker import analyze_video

app = FastAPI()

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:5173"],
    allow_methods=["*"],
    allow_headers=["*"],
)

IMAGES_DIR = Path(__file__).parent.parent / "uploads" / "images"
IMAGES_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/images", StaticFiles(directory=str(IMAGES_DIR)), name="images")

ALLOWED_EXTENSIONS = {".mp4", ".mov", ".avi", ".mkv", ".webm"}
UPLOAD_DIR = Path("/tmp/vidsearch")
UPLOAD_DIR.mkdir(exist_ok=True)

# video_id → {"status": ..., "result": ..., "error": ...}
video_store: dict = {}


# ==========================================
# 함수명: run_analyze
# 인자:
# - video_id: 작업을 식별하는 고유 ID
# - video_path: 업로드된 영상 파일 경로
# 반환값: 없음
# 작동 방식:
# - worker의 analyze_video()를 호출해 메타데이터 추출 및 전사를 수행한다.
# - 오디오가 없는 영상이면 즉시 에러 처리한다.
# - 전사 결과가 없으면 즉시 에러 처리한다.
# - 진행 상태를 video_store에 업데이트한다.
# - 완료 후 업로드된 영상 파일을 삭제한다.
# - 오류 발생 시 에러 메시지를 video_store에 저장한다.
# 작성자: 정태인
# 작성일: 2026-04-21
# ==========================================
async def run_analyze(video_id: str, video_path: Path):
    try:
        video_store[video_id]["status"] = "extracting"
        result = await analyze_video(video_path, transcribe=True)

        if not result["metadata"]["has_audio"]:
            raise ValueError("오디오 트랙이 없는 영상입니다.")

        if result["transcription"] is None:
            raise ValueError("전사 결과가 없습니다.")

        thumbnail_filename = Path(result["thumbnail_path"]).name
        video_store[video_id]["status"] = "completed"
        video_store[video_id]["result"] = {
            "text": result["transcription"]["text"],
            "segments": result["transcription"]["segments"],
            "thumbnail_url": f"/images/{thumbnail_filename}",
            "metadata": {
                "duration": result["metadata"]["duration_seconds"],
                "codec": result["metadata"]["video_codec"],
                "width": result["metadata"]["width"],
                "height": result["metadata"]["height"],
                "has_audio": result["metadata"]["has_audio"],
                "source_path": result["metadata"]["source_path"],
            },
        }

    except Exception as e:
        video_store[video_id]["status"] = "error"
        video_store[video_id]["error"] = str(e)

    finally:
        video_path.unlink(missing_ok=True)


# ==========================================
# 함수명: post_analyze_video
# 인자:
# - background_tasks: FastAPI 백그라운드 작업 관리자
# - file: 업로드된 영상 파일 (MP4, MOV, AVI, MKV, WebM)
# 반환값: {"video_id": str}
# 작동 방식:
# - 파일 확장자를 검증하고 지원하지 않는 형식이면 400을 반환한다.
# - 고유한 video_id를 생성하고 파일을 임시 저장한다.
# - run_analyze()를 백그라운드로 등록하고 즉시 video_id를 반환한다.
# 작성자: 정태인
# 작성일: 2026-04-21
# ==========================================
@app.post("/videos/analyze")
async def post_analyze_video(background_tasks: BackgroundTasks, file: UploadFile = File(...)):
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_EXTENSIONS:
        raise HTTPException(status_code=400, detail=f"지원하지 않는 파일 형식입니다: {ext}")

    video_id = uuid.uuid4().hex
    video_path = UPLOAD_DIR / f"{video_id}{ext}"

    content = await file.read()
    video_path.write_bytes(content)

    video_store[video_id] = {"status": "uploading"}
    background_tasks.add_task(run_analyze, video_id, video_path)

    return {"video_id": video_id}


# ==========================================
# 함수명: get_video_status
# 인자:
# - video_id: 조회할 영상의 고유 ID
# 반환값: 현재 처리 상태 및 결과 (완료 시 result 포함, 에러 시 error 포함)
# 작동 방식:
# - video_store에서 video_id를 조회하고 없으면 404를 반환한다.
# - 상태에 따라 다른 응답을 반환한다.
#   completed: 전사 결과와 메타데이터 포함
#   error: 에러 메시지 포함
#   그 외: 상태값만 반환 (uploading / extracting / transcribing)
# 작성자: 정태인
# 작성일: 2026-04-21
# ==========================================
@app.get("/videos/{video_id}/status")
def get_video_status(video_id: str):
    if video_id not in video_store:
        raise HTTPException(status_code=404, detail="video_id를 찾을 수 없습니다.")

    entry = video_store[video_id]
    status = entry["status"]

    if status == "completed":
        return {"status": "completed", "result": entry["result"]}
    if status == "error":
        return {"status": "error", "error": entry["error"]}
    return {"status": status}
