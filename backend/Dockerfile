FROM python:3.12-slim-bookworm

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends ffmpeg ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY backend/requirements.txt ./backend/requirements.txt
RUN pip install -r backend/requirements.txt

RUN useradd --create-home --uid 10001 app
COPY --chown=app:app backend ./backend
COPY --chown=app:app alembic.ini ./alembic.ini
RUN mkdir -p backend/uploads/images backend/uploads/audio backend/uploads/metadata backend/uploads/transcripts \
    && chown -R app:app backend/uploads

USER app

EXPOSE 8000

CMD ["uvicorn", "backend.api.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"]
