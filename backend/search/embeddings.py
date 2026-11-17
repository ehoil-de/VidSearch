import math
import os
import time
from collections import OrderedDict
from dataclasses import dataclass

from openai import AsyncOpenAI, OpenAIError

DIMENSIONS = 1536
MAX_TEXT_BYTES = 4000
BATCH_SIZE = 32
_cache = OrderedDict()
_pause_until = 0.0


class EmbeddingError(RuntimeError):
    pass


@dataclass
class EmbeddingBatch:
    vectors: list[list[float]]
    tokens: int


def enabled():
    return os.getenv("SEARCH_MODE", "keyword").strip().lower() == "hybrid"


def model_name():
    return os.getenv("EMBEDDING_MODEL", "text-embedding-3-small").strip() or "text-embedding-3-small"


def provider_ready():
    return time.monotonic() >= _pause_until


def split_text(text):
    remaining = text.strip()
    result = []
    while remaining:
        chunk = remaining.encode("utf-8")[:MAX_TEXT_BYTES].decode("utf-8", errors="ignore")
        result.append(chunk.strip())
        remaining = remaining[len(chunk):].strip()
    return result


async def embed_texts(texts):
    global _pause_until
    if not texts or len(texts) > BATCH_SIZE or any(not text.strip() or len(text.encode("utf-8")) > MAX_TEXT_BYTES for text in texts):
        raise EmbeddingError("임베딩 입력 크기가 올바르지 않습니다.")
    if not provider_ready() or not os.getenv("OPENAI_API_KEY"):
        raise EmbeddingError("의미 검색 API를 사용할 수 없습니다.")
    try:
        async with AsyncOpenAI(api_key=os.environ["OPENAI_API_KEY"], timeout=20, max_retries=0) as client:
            response = await client.embeddings.create(model=model_name(), dimensions=DIMENSIONS, input=texts, encoding_format="float")
        rows = sorted(response.data, key=lambda row: row.index)
        if [row.index for row in rows] != list(range(len(texts))):
            raise ValueError("embedding response indices")
        vectors = []
        for row in rows:
            vector = list(row.embedding)
            if len(vector) != DIMENSIONS or not all(math.isfinite(value) for value in vector) or sum(value * value for value in vector) <= 0:
                raise ValueError("invalid embedding vector")
            vectors.append(vector)
        return EmbeddingBatch(vectors, response.usage.total_tokens)
    except (OpenAIError, ValueError, TypeError, AttributeError) as exc:
        _pause_until = time.monotonic() + 60
        raise EmbeddingError("의미 검색 API 응답을 처리하지 못했습니다.") from exc


async def query_vector(user_id, query):
    key = (str(user_id), model_name(), query)
    cached = _cache.get(key)
    if cached and cached[0] > time.monotonic():
        _cache.move_to_end(key)
        return cached[1]
    result = await embed_texts([query])
    _cache[key] = (time.monotonic() + 300, result.vectors[0])
    _cache.move_to_end(key)
    while len(_cache) > 128:
        _cache.popitem(last=False)
    return result.vectors[0]
