import os
from sqlalchemy.ext.asyncio import create_async_engine, async_sessionmaker, AsyncSession
from sqlalchemy.orm import DeclarativeBase
from dotenv import load_dotenv
from backend.db.connection import database_connect_args

load_dotenv()

# .env에서 비동기 PostgreSQL 연결 문자열을 읽는다.
DATABASE_URL = os.getenv("DATABASE_URL", "postgresql+asyncpg://ehoil@localhost/vidsearch_db")

# SQLAlchemy async 엔진과 세션 팩토리를 전역으로 재사용한다.
engine = create_async_engine(DATABASE_URL, echo=False, connect_args=database_connect_args())
AsyncSessionLocal = async_sessionmaker(engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


# FastAPI dependency로 사용되는 공용 DB 세션 팩토리다.
async def get_db() -> AsyncSession:
    async with AsyncSessionLocal() as session:
        yield session
