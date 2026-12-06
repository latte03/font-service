"""压缩包读取：把 font zip/7z/rar 当作字体来源，**只读不写 NAS**。

设计约束（与 Browser 的「源文件只读」红线一致）：
- 不往 NAS 解压落盘：打开包只读中央目录，取某个条目时才把**那一个**解压进内存；
- 四道闸门防资源耗尽：单条目上限、条目数上限、解压总量上限、同时打开的包数上限；
- 条目路径一律取纯文件名（basename）——不解压到磁盘，zip slip 天然无处可逃，
  但仍要拒绝包含 `..` 段或绝对路径的恶意条目，避免它们混进候选列表；
- 格式支持分三档：zip（标准库）、7z（py7zr）、rar（rarfile；**取数据需外部
  unrar/bsdtar/7z**，NAS 默认没有 → 只列不取，能力探测后自动升级）。

单条目上限沿用 Browser.MAX_FONT_BYTES；`_MAX_ENTRIES` / `_MAX_TOTAL_EXPANDED`
是 zip bomb 的主要防线（声明大小与实际流式读取双重计数）。
"""

import io
import os
import shutil
import zipfile
from collections import OrderedDict
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator

from .browser import FONT_EXTS, MAX_FONT_BYTES
from .errors import BadRequest, InvalidFont

# 归档格式（按扩展名；.tar.* 系列统一归 tar）
ARCHIVE_EXTS = {
    ".zip": "zip",
    ".7z": "7z",
    ".rar": "rar",
}

MAX_ENTRIES = 2000
MAX_TOTAL_EXPANDED = 512 * 1024 * 1024  # 512 MB
MAX_OPEN_ARCHIVES = 3


def archive_kind(name: str) -> str | None:
    """扩展名 → 归档类型；非归档返回 None。"""
    return ARCHIVE_EXTS.get(Path(name).suffix.lower())


def _safe_entry_name(raw: str) -> str | None:
    """条目名 → 纯文件名；可疑条目直接丢弃（返回 None）。

    我们不落盘，所以没有传统 zip slip 的写穿风险；但以下条目仍要拒，
    否则它们会以「正常字体」的身份混进候选列表：
    - 含 `..` 段（穿越意图）
    - 以 `/` 或盘符开头的绝对路径
    - 隐藏文件（`.` 开头）
    """
    norm = raw.replace("\\", "/")
    if norm.startswith("/") or (len(norm) > 1 and norm[1] == ":"):
        return None  # 绝对路径（POSIX 或 Windows 盘符）
    parts = [p for p in norm.split("/") if p not in ("", ".")]
    if not parts or ".." in parts:
        return None
    name = parts[-1]
    if not name or name.startswith("."):
        return None
    return name


def _is_font(name: str) -> bool:
    return Path(name).suffix.lower() in FONT_EXTS


@dataclass(frozen=True)
class ArchiveEntry:
    """包内一个候选字体条目。"""
    name: str          # 展示用纯文件名
    path: str          # 包内原始路径（取数据时回查）
    size: int          # 声明解压后大小


class ArchiveError(InvalidFont):
    """归档解析/取数失败（沿用 InvalidFont 的 422 语义）。"""


class Archive:
    """一个已打开归档的只读句柄。用 open_archive() 构造并负责关闭。"""

    def __init__(self, path: Path, kind: str):
        self.path = path
        self.kind = kind
        self._zf: zipfile.ZipFile | None = None
        self._7z = None
        self._rf = None
        self.entries: list[ArchiveEntry] = []
        self._total_declared = 0

    # ── 打开与关闭 ───────────────────────────────────────────────
    def open(self) -> "Archive":
        try:
            if self.kind == "zip":
                self._open_zip()
            elif self.kind == "7z":
                self._open_7z()
            elif self.kind == "rar":
                self._open_rar()
            else:
                raise ArchiveError(f"不支持的归档格式：{self.kind}")
        except ArchiveError:
            self.close()
            raise
        except Exception as exc:  # 损坏包 / 加密包 / 不支持的算法
            self.close()
            raise ArchiveError(f"压缩包无法读取：{exc}") from exc
        return self

    def _open_zip(self) -> None:
        self._zf = zipfile.ZipFile(self.path)
        entries: list[ArchiveEntry] = []
        total = 0
        for info in self._zf.infolist():
            if info.is_dir():
                continue
            name = _safe_entry_name(info.filename)
            if name is None or not _is_font(name):
                continue
            entries.append(ArchiveEntry(name, info.filename, info.file_size))
            total += info.file_size
        self._finish_entries(entries, total)

    def _open_7z(self) -> None:
        if not _sevenzip_backend_available():
            # 没有 py7zr（飞牛 python312 缺 _lzma）→ 连条目都列不出来。
            # 明确告知「本机不支持」，而不是抛一堆底层 traceback 给用户。
            raise ArchiveError(
                "本机 Python 缺少 lzma 模块，无法读取 7z 包；"
                "请在飞牛「文件管理」中解压后用「上传」发布")
        import py7zr

        self._7z = py7zr.SevenZipFile(self.path, mode="r")
        entries: list[ArchiveEntry] = []
        total = 0
        for info in self._7z.list():
            if info.is_directory:
                continue
            name = _safe_entry_name(info.filename)
            if name is None or not _is_font(name):
                continue
            size = int(info.uncompressed or 0)
            entries.append(ArchiveEntry(name, info.filename, size))
            total += size
        self._finish_entries(entries, total)

    def _open_rar(self) -> None:
        import rarfile

        self._rf = rarfile.RarFile(self.path)
        entries: list[ArchiveEntry] = []
        total = 0
        for info in self._rf.infolist():
            if info.isdir():
                continue
            name = _safe_entry_name(info.filename)
            if name is None or not _is_font(name):
                continue
            size = int(info.file_size or 0)
            entries.append(ArchiveEntry(name, info.filename, size))
            total += size
        self._finish_entries(entries, total)

    def _finish_entries(self, entries: list[ArchiveEntry], total: int) -> None:
        if len(entries) > MAX_ENTRIES:
            raise ArchiveError(
                f"包内字体条目过多（{len(entries)} > {MAX_ENTRIES}），请先拆分")
        if total > MAX_TOTAL_EXPANDED:
            raise ArchiveError(
                f"包内字体解压总量过大（{total // 1048576}MB > "
                f"{MAX_TOTAL_EXPANDED // 1048576}MB），请先拆分")
        # 同名条目去重（多路径同文件名时保留第一个）
        seen: set[str] = set()
        uniq: list[ArchiveEntry] = []
        for e in entries:
            if e.name in seen:
                continue
            seen.add(e.name)
            uniq.append(e)
        self.entries = uniq
        self._total_declared = total

    def close(self) -> None:
        for attr in ("_zf", "_7z", "_rf"):
            obj = getattr(self, attr, None)
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass
                setattr(self, attr, None)

    def __enter__(self) -> "Archive":
        return self.open()

    def __exit__(self, *exc) -> None:
        self.close()

    # ── 能力 ─────────────────────────────────────────────────────
    @property
    def can_extract(self) -> bool:
        """能否真正取出条目数据。

        做成动态探测而不是按格式硬编码，因为运行环境能力差异很大：
        - zip：标准库，永远可用；
        - 7z：py7zr 需要 `_lzma`。**飞牛自带的 python312 是精简构建，没有
          编译 lzma**（实测 `ModuleNotFoundError: No module named '_lzma'`），
          所以 py7zr 在这里导入即失败 → 只能列条目不能取数据；
        - rar：rarfile 只是封装器，取数据需要外部 unrar/bsdtar/7z，
          NAS 默认一个都没有。

        哪天系统补了 lzma 或装了 unrar，这里自动变成 True，无需改代码。
        """
        if self.kind == "zip":
            return True
        if self.kind == "7z":
            return _sevenzip_backend_available()
        if self.kind == "rar":
            return _rar_backend_available()
        return False

    # ── 取单个条目字节 ───────────────────────────────────────────
    def read(self, entry_path: str) -> tuple[bytes, str]:
        """取出一个条目 → (bytes, 文件名)。超过单字体上限直接拒绝。"""
        entry = next((e for e in self.entries if e.path == entry_path), None)
        if entry is None:
            raise BadRequest("包内没有该条目")
        if entry.size > MAX_FONT_BYTES:
            raise InvalidFont(
                f"包内文件超过单文件上限 {MAX_FONT_BYTES // 1048576} MB：{entry.name}")
        if not self.can_extract:
            raise ArchiveError(
                f"{self.kind} 格式需要系统安装 unrar 才能读取内容；"
                "请先在文件管理中解压后上传")

        if self.kind == "zip":
            data = self._read_zip(entry_path)
        elif self.kind == "7z":
            data = self._read_7z(entry_path)
        else:
            data = self._read_rar(entry_path)

        if len(data) > MAX_FONT_BYTES:
            # 声明大小可能撒谎（zip bomb），以实际字节再卡一次
            raise InvalidFont(f"解压后超过单文件上限：{entry.name}")
        return data, entry.name

    def _read_zip(self, entry_path: str) -> bytes:
        assert self._zf is not None
        with self._zf.open(entry_path) as f:
            return _read_capped(f, MAX_FONT_BYTES)

    def _read_7z(self, entry_path: str) -> bytes:
        assert self._7z is not None
        # py7zr 的 extract 需要目标目录；用 SpooledTemporaryFile 语义的临时目录
        import tempfile

        with tempfile.TemporaryDirectory() as td:
            self._7z.extract(path=td, targets=[entry_path])
            target = Path(td) / entry_path
            if not target.is_file():
                # 某些 7z 条目名带前导路径，回退到按 basename 找
                matches = list(Path(td).rglob(Path(entry_path).name))
                if not matches:
                    raise ArchiveError(f"解压后找不到条目：{entry_path}")
                target = matches[0]
            with target.open("rb") as f:
                return _read_capped(f, MAX_FONT_BYTES)

    def _read_rar(self, entry_path: str) -> bytes:
        assert self._rf is not None
        with self._rf.open(entry_path) as f:
            return _read_capped(f, MAX_FONT_BYTES)


def _read_capped(stream, cap: int) -> bytes:
    """流式读取并卡上限（防声明大小撒谎的 zip bomb）。"""
    chunks: list[bytes] = []
    got = 0
    while True:
        chunk = stream.read(1 << 20)
        if not chunk:
            break
        got += len(chunk)
        if got > cap:
            raise InvalidFont(f"解压后超过单文件上限 {cap // 1048576} MB")
        chunks.append(chunk)
    return b"".join(chunks)


def _rar_backend_available() -> bool:
    """rarfile 依赖外部二进制；有任一可用才算能取数据。"""
    return any(shutil.which(t) for t in ("unrar", "unar", "bsdtar", "7z", "7zz"))


def _sevenzip_backend_available() -> bool:
    """py7zr 可用性：既要能 import，也要底层 lzma 真的存在。

    飞牛 python312 缺 `_lzma`，py7zr 在 import 阶段就会抛 ModuleNotFoundError，
    所以这里必须 try/except 而不能只检查包是否安装。
    """
    try:
        import py7zr  # noqa: F401
    except Exception:
        return False
    return True


def archive_capabilities() -> dict:
    """当前环境支持哪些格式取数据（前端/健康检查可读）。"""
    return {
        "zip": True,
        "7z": _sevenzip_backend_available(),
        "rar": _rar_backend_available(),
    }


# ── 打开句柄池：限制同时打开的包数，按最近使用淘汰 ────────────────
_open_cache: "OrderedDict[str, Archive]" = OrderedDict()


def open_archive(path: Path) -> Archive:
    """按路径复用已打开的句柄（限 MAX_OPEN_ARCHIVES 个，最旧淘汰）。"""
    key = str(path)
    hit = _open_cache.pop(key, None)
    if hit is not None:
        _open_cache[key] = hit  # 提到最新（LRU）
        return hit
    kind = archive_kind(path.name)
    if kind is None:
        raise BadRequest(f"不是支持的压缩包：{path.name}")
    while len(_open_cache) >= MAX_OPEN_ARCHIVES:
        _, victim = _open_cache.popitem(last=False)  # 淘汰最旧
        victim.close()
    arch = Archive(path, kind).open()
    _open_cache[key] = arch
    return arch


def close_all() -> None:
    """进程退出/测试清理用。"""
    for arch in _open_cache.values():
        arch.close()
    _open_cache.clear()
