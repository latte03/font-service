"""SHA-256 内容寻址存储：同内容天然只存一份（去重的物理层）。"""

import hashlib
from pathlib import Path


class BlobStore:
    def __init__(self, root: Path):
        self.root = root
        root.mkdir(parents=True, exist_ok=True)

    def _path(self, sha: str) -> Path:
        return self.root / sha[:2] / sha

    def put(self, data: bytes) -> str:
        """落盘并返回内容哈希。已存在的内容零拷贝命中（去重）。"""
        sha = hashlib.sha256(data).hexdigest()
        dst = self._path(sha)
        if not dst.exists():  # 先写临时再改名：半写不留脏文件
            dst.parent.mkdir(parents=True, exist_ok=True)
            tmp = dst.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(dst)
        return sha

    def path(self, sha: str) -> Path:
        return self._path(sha)

    def exists(self, sha: str) -> bool:
        return self._path(sha).exists()

    def delete(self, sha: str) -> None:
        dst = self._path(sha)
        if dst.exists():
            dst.unlink()
