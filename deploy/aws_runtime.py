"""배포에 필요한 앱 설정만 추려 로컬 인증 파일과 관리자 자격 증명을 제외한다."""

from pathlib import Path

from dotenv import dotenv_values, set_key
from sqlalchemy.engine import make_url

APP_KEYS = (
    "DATABASE_URL", "OPENAI_API_KEY", "GOOGLE_AUTH_CLIENT_ID", "GOOGLE_AUTH_CLIENT_SECRET", "GOOGLE_AUTH_REDIRECT_URI",
    "GOOGLE_DRIVE_CLIENT_ID", "GOOGLE_DRIVE_CLIENT_SECRET", "GOOGLE_REDIRECT_URI", "Dropbox_App_Key", "Dropbox_App_Secret",
    "DROPBOX_REDIRECT_URI", "FRONTEND_URL", "AWS_REGION", "MEDIA_STORAGE", "S3_BUCKET", "TASK_QUEUE", "SQS_QUEUE_URL",
    "SEARCH_MODE",
)


def runtime_values(values, release):
    url = make_url(values["DATABASE_URL"])
    if url.username != "vidsearch_app":
        raise ValueError("EC2 앱에는 vidsearch_app 전용 DB 계정을 사용해야 합니다.")
    if values.get("MEDIA_STORAGE") != "s3" or values.get("TASK_QUEUE") != "sqs":
        raise ValueError("EC2 배포에는 S3·SQS 설정이 필요합니다.")
    if values.get("AWS_REGION") != "ap-southeast-2":
        raise ValueError("현재 배포는 시드니 리전을 사용합니다.")
    if values.get("FRONTEND_URL") != "http://localhost:5173":
        raise ValueError("SSM 시연 주소는 http://localhost:5173이어야 합니다.")
    result = {key: values[key] for key in APP_KEYS if values.get(key) is not None}
    result.update(DATABASE_SSL_CA="/run/certs/rds-ca.pem", BACKEND_IMAGE=f"vidsearch-backend:{release}", WEB_IMAGE=f"vidsearch-web:{release}")
    return result


def write_runtime(source: Path, output: Path, release: str):
    values = dotenv_values(source)
    filtered = runtime_values(values, release)
    output.touch(mode=0o600, exist_ok=False)
    for key, value in filtered.items():
        set_key(output, key, value)
    return Path(values["DATABASE_SSL_CA"]).resolve(strict=True)
