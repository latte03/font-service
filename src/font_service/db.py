"""SQLite 元数据：单连接 + 串行锁。写入频率极低，简单即正确；WAL 保读不阻塞。"""

import sqlite3
import threading
from contextlib import contextmanager
from pathlib import Path
from typing import Iterator

SCHEMA = """
CREATE TABLE IF NOT EXISTS family (
    id             INTEGER PRIMARY KEY,
    slug           TEXT UNIQUE NOT NULL,
    name           TEXT NOT NULL,
    name_localized TEXT,
    tags           TEXT NOT NULL DEFAULT '',
    created_at     TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS face (
    id            INTEGER PRIMARY KEY,
    family_id     INTEGER NOT NULL REFERENCES family(id) ON DELETE CASCADE,
    weight        INTEGER NOT NULL,
    italic        INTEGER NOT NULL,
    format        TEXT NOT NULL,
    blob_sha      TEXT NOT NULL,
    size          INTEGER NOT NULL,
    original_name TEXT NOT NULL,
    broken        INTEGER NOT NULL DEFAULT 0
);
CREATE UNIQUE INDEX IF NOT EXISTS face_identity
    ON face(family_id, weight, italic, format);
CREATE TABLE IF NOT EXISTS blob (
    sha256    TEXT PRIMARY KEY,
    size      INTEGER NOT NULL,
    mime      TEXT NOT NULL,
    ref_count INTEGER NOT NULL DEFAULT 0,
    first_seen TEXT NOT NULL
);
"""


def dicts(rows: list[sqlite3.Row]) -> list[dict]:
    return [dict(r) for r in rows]


class Database:
    def __init__(self, path: Path):
        path.parent.mkdir(parents=True, exist_ok=True)
        self._conn = sqlite3.connect(path, check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.execute("PRAGMA journal_mode=WAL")
        self._conn.execute("PRAGMA foreign_keys=ON")
        self._lock = threading.RLock()
        with self._lock:
            self._conn.executescript(SCHEMA)
            self._conn.commit()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        """多语句事务：异常回滚，正常提交。"""
        with self._lock:
            try:
                yield self._conn
                self._conn.commit()
            except BaseException:
                self._conn.rollback()
                raise

    def execute(self, sql: str, params: tuple = ()) -> sqlite3.Cursor:
        with self.tx() as conn:
            return conn.execute(sql, params)

    def query(self, sql: str, params: tuple = ()) -> list[sqlite3.Row]:
        with self._lock:
            return self._conn.execute(sql, params).fetchall()
