"""写操作 token：文件不存在则生成（0600），常量时间比较。"""

import hmac
import secrets
from pathlib import Path

from .errors import Unauthorized


class TokenAuth:
    def __init__(self, token_file: Path):
        self.token_file = token_file
        self._token: str | None = None

    def token(self) -> str:
        if self._token is None:
            if self.token_file.exists():
                self._token = self.token_file.read_text(encoding="utf-8").strip()
            else:
                self._token = secrets.token_urlsafe(32)
                self.token_file.parent.mkdir(parents=True, exist_ok=True)
                self.token_file.write_text(self._token, encoding="utf-8")
                try:
                    self.token_file.chmod(0o600)
                except OSError:
                    pass  # Windows 开发环境可能不支持
        return self._token

    def check(self, presented: str | None) -> None:
        if not presented or not hmac.compare_digest(presented, self.token()):
            raise Unauthorized("写操作需要 token（Authorization: Bearer <token>）")
