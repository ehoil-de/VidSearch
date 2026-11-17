"""컨테이너 내부에서 API와 실제 DB 연결을 함께 확인한다."""

import asyncio
from urllib.request import urlopen

from sqlalchemy import text

from backend.db.database import engine


async def check_database():
    try:
        async with engine.connect() as connection:
            await connection.execute(text("SELECT 1"))
    finally:
        await engine.dispose()


if __name__ == "__main__":
    with urlopen("http://127.0.0.1:8000/health", timeout=3) as response:
        if response.status != 200:
            raise RuntimeError("API 상태 확인 실패")
    asyncio.run(check_database())
