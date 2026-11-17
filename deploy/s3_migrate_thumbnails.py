import argparse
import asyncio
import hashlib
import json
import os
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select

from backend.db.database import AsyncSessionLocal, engine
from backend.db.models import Video
from backend.worker.services.storage import s3_client, storage_enabled, store_thumbnail


async def migrate(apply: bool):
    if apply and not storage_enabled():
        raise RuntimeError("MEDIA_STORAGE=s3 is required for --apply")
    images = Path(__file__).resolve().parent.parent / "backend" / "uploads" / "images"
    report = {"checked_at": datetime.now(UTC).isoformat(), "applied": apply, "migrated": 0, "eligible": 0, "missing": 0, "ownerless": 0, "already_stored": 0}
    try:
        async with AsyncSessionLocal() as db:
            videos = (await db.execute(select(Video).where(Video.thumbnail_url.is_not(None)))).scalars().all()
            for video in videos:
                if video.thumbnail_object_key:
                    report["already_stored"] += 1
                    continue
                if video.user_id is None:
                    report["ownerless"] += 1
                    continue
                path = images / Path(video.thumbnail_url).name
                if not path.is_file():
                    report["missing"] += 1
                    continue
                report["eligible"] += 1
                if not apply:
                    continue
                await store_thumbnail(video, path)
                bucket, key = video.storage_bucket, video.thumbnail_object_key

                def verify():
                    result = s3_client().get_object(Bucket=bucket, Key=key)
                    try:
                        remote_digest = hashlib.sha256(result["Body"].read()).digest()
                    finally:
                        result["Body"].close()
                    if remote_digest != hashlib.sha256(path.read_bytes()).digest():
                        raise RuntimeError("Uploaded thumbnail checksum does not match")

                await asyncio.to_thread(verify)
                await db.commit()
                report["migrated"] += 1
    finally:
        await engine.dispose()
    directory = Path("backups")
    directory.mkdir(exist_ok=True)
    name = "s3-thumbnail-migration.json" if apply else "s3-thumbnail-preview.json"
    with os.fdopen(os.open(directory / name, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "w") as output:
        json.dump(report, output, ensure_ascii=False, indent=2)
    print(json.dumps(report, ensure_ascii=False))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Copy existing owned thumbnails to S3; local files are preserved")
    parser.add_argument("--apply", action="store_true")
    args = parser.parse_args()
    asyncio.run(migrate(args.apply))
