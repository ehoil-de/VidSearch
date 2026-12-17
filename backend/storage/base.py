from abc import ABC, abstractmethod
from pathlib import Path, PurePosixPath


class MediaStorageError(RuntimeError):
    pass


class MediaObjectNotFound(MediaStorageError):
    pass


def validate_key(key: str) -> str:
    """객체 키가 저장소 루트 밖을 가리키지 못하도록 상대 경로만 허용한다."""
    path = PurePosixPath(key)
    if not key or key.startswith("/") or "\\" in key or ".." in path.parts:
        raise MediaStorageError("허용되지 않는 저장소 경로입니다.")
    return key


class Storage(ABC):
    """파생 데이터(썸네일·메타데이터·전사)와 원본을 다루는 공통 저장소 인터페이스.

    모든 메서드는 blocking I/O이므로 async 코드에서는 asyncio.to_thread로 호출한다.
    """

    @abstractmethod
    def put(self, key: str, path: Path, content_type: str = "application/octet-stream") -> None:
        """로컬 파일을 key 위치에 저장한다."""

    @abstractmethod
    def get(self, key: str, path: Path) -> None:
        """key 객체를 로컬 path로 내려받는다. 없으면 MediaObjectNotFound."""

    @abstractmethod
    def delete(self, keys: list[str]) -> None:
        """지정한 객체만 삭제한다. 없는 객체는 무시한다."""

    @abstractmethod
    def delete_prefix(self, prefix: str) -> None:
        """prefix('/'로 끝나야 함) 아래 객체를 모두 삭제한다."""

    @abstractmethod
    def exists(self, key: str) -> bool:
        """key 객체가 있는지 확인한다."""

    @abstractmethod
    def url(self, key: str, method: str = "GET", expires: int = 60) -> str | None:
        """브라우저가 직접 접근할 URL. 직접 URL이 없으면 None(API가 파일을 직접 응답)."""
