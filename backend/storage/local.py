import shutil
from pathlib import Path

from backend.storage.base import MediaObjectNotFound, MediaStorageError, Storage, validate_key


class LocalStorage(Storage):
    """root 디렉터리 아래에 객체 키를 상대 경로로 저장하는 로컬 파일 저장소."""

    def __init__(self, root: Path):
        self.root = Path(root).resolve()

    def path(self, key: str) -> Path:
        path = (self.root / validate_key(key)).resolve()
        if not path.is_relative_to(self.root):
            raise MediaStorageError("허용되지 않는 저장소 경로입니다.")
        return path

    def put(self, key: str, path: Path, content_type: str = "application/octet-stream") -> None:
        target = self.path(key)
        if Path(path).resolve() == target:
            return
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(path, target)

    def get(self, key: str, path: Path) -> None:
        source = self.path(key)
        if not source.is_file():
            raise MediaObjectNotFound("저장된 파일을 찾을 수 없습니다.")
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(source, path)

    def delete(self, keys: list[str]) -> None:
        for key in keys:
            self.path(key).unlink(missing_ok=True)

    def delete_prefix(self, prefix: str) -> None:
        if not prefix.endswith("/"):
            raise MediaStorageError("삭제할 경로는 '/'로 끝나야 합니다.")
        directory = self.path(prefix.rstrip("/"))
        if directory == self.root:
            raise MediaStorageError("저장소 전체는 삭제할 수 없습니다.")
        shutil.rmtree(directory, ignore_errors=True)

    def exists(self, key: str) -> bool:
        return self.path(key).is_file()

    def url(self, key: str, method: str = "GET", expires: int = 60) -> str | None:
        return None
