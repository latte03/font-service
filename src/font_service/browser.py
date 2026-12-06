"""NAS 字体管理面：目录浏览、字体探测、发布取数。

管理面与对外服务面隔离（设计文档 §12 安全红线）：
- 对源文件**只读**——不改名、不移动、不删除；「发布」只复制字节入库；
- 路径必须落在浏览根白名单内，`realpath` 解析——符号链接跳出根即拒绝；
- 白名单之上再受 fnOS **用户授权目录**（TRIM_DATA_ACCESSIBLE_PATHS）收紧：
  未授权的目录即使进了白名单也拒绝（应用设置页授权后放开）；
- 扩展名白名单 + 单文件大小上限 + 发布单批数量上限。
"""

import hashlib
from pathlib import Path
from typing import Callable

from .blobstore import BlobStore
from .errors import AccessDenied, InvalidFont, NotFound, OutsideRoot
from .fontmeta import FontMeta, parse_font

FONT_EXTS = {".ttf", ".otf", ".woff", ".woff2"}
MAX_FONT_BYTES = 64 * 1024 * 1024
MAX_ARCHIVE_BYTES = 256 * 1024 * 1024  # 压缩包本身上限（包内条目另有闸门）
MAX_PUBLISH_BATCH = 200
_SHA_CHUNK = 1 << 20

# 非字体文件的类别（前端按类别给卡片纸片配色与图标）：
#   archive = 压缩包（字体常以 zip/7z 合集形式存放，是这里最值得区分的一类）
#   image / doc / code = 常见伴生文件
#   other = 其余
_OTHER_KINDS = {
    ".zip": "archive", ".rar": "archive", ".7z": "archive", ".tar": "archive",
    ".gz": "archive", ".tgz": "archive", ".bz2": "archive", ".xz": "archive",
    ".zst": "archive", ".cab": "archive", ".iso": "archive",
    ".png": "image", ".jpg": "image", ".jpeg": "image", ".gif": "image",
    ".webp": "image", ".svg": "image", ".bmp": "image", ".tif": "image",
    ".tiff": "image", ".heic": "image",
    ".pdf": "doc", ".txt": "doc", ".md": "doc", ".doc": "doc", ".docx": "doc",
    ".xls": "doc", ".xlsx": "doc", ".ppt": "doc", ".pptx": "doc",
    ".rtf": "doc", ".epub": "doc",
    ".css": "code", ".js": "code", ".json": "code", ".html": "code",
    ".htm": "code", ".xml": "code", ".yml": "code", ".yaml": "code",
    ".py": "code", ".sh": "code",
}


def _other_kind(suffix: str) -> str:
    return _OTHER_KINDS.get(suffix, "other")

_DENY_HINT = "可在字体管理页点「在应用内选择授权目录」完成授权"


class Browser:
    """只读文件面：可浏览范围 = 已授权目录（系统 ACL 才是权威边界）。

    授权权威源 = fnOS 应用共享授权（开放 API 实时查；应用内授权与设置页授权
    是同一份存储，撤销/新增都即时反映）。`TRIM_DATA_ACCESSIBLE_PATHS` 只是
    **进程启动时的快照**，运行期撤销授权不会更新它——把它当权威源会让已撤销的
    目录一直留在树里（0.3.3 真机事故）。因此授权可用时只信实时查询；
    env 快照仅在实时查询不可用（本机开发/老系统/API 降级）时兜底；
    两者皆空时回退向导浏览根白名单。
    published 徽标用内容寻址判定（已入库=同 sha blob）。
    """

    def __init__(self, roots, blobs: BlobStore, accessible=(),
                 grants_provider: Callable[[], list[str]] | None = None):
        self.roots = [Path(r).resolve() for r in roots]  # 兜底白名单（无授权信息时用）
        self.blobs = blobs
        self.env_accessible = [Path(p).resolve() for p in accessible]  # 启动快照，仅降级用
        self.grants_provider = grants_provider
        self._sha_memo: dict[tuple, str] = {}

    # ── 路径安全（唯一咽喉点，路由层不做校验）─────────────────────
    def _live_grants(self) -> list[str] | None:
        """实时授权查询；无查询器或查询不可用（None/异常）时返回 None，调用方据此降级。"""
        if not self.grants_provider:
            return None
        try:
            live = self.grants_provider()
        except Exception:
            return None
        return None if live is None else list(live)

    def _bounds(self) -> list[Path]:
        """授权边界（已解析、去重）。

        实时查询可用 → 只认它（撤销即时生效）。实时查询不可用（None：无查询器或
        抛异常）→ 退 env 启动快照兜底。空列表是有效结果（确实没有授权），
        此时也不该用 env 把已撤销的目录塞回来。
        """
        live = self._live_grants()
        raw: list[Path] = (
            [Path(p) for p in live] if live is not None else list(self.env_accessible)
        )
        seen: set[Path] = set()
        uniq: list[Path] = []
        for p in raw:
            r = p.resolve()
            if r not in seen:
                seen.add(r)
                uniq.append(r)
        return uniq

    def _roots(self) -> list[Path]:
        """有效浏览根：有授权 → 授权集合；无 → 白名单兜底。"""
        bounds = self._bounds()
        return bounds if bounds else self.roots

    def env_only_paths(self) -> list[str]:
        """仅存在于 env 快照、实时授权里没有的路径（前端标注「需重启生效」用）。"""
        live = self._live_grants()
        if live is None:
            return []
        live_resolved = {Path(p).resolve() for p in live}
        return [str(p) for p in self.env_accessible if p.resolve() not in live_resolved]

    def grants_available(self) -> bool:
        """实时授权查询是否可用（不可用时前端不该说「去设置页移除」）。"""
        return self._live_grants() is not None

    def _resolve(self, raw: str | None) -> Path:
        roots = self._roots()
        if not raw:
            if not roots:
                raise OutsideRoot("未配置可浏览范围")
            return self._check(roots[0], roots)
        p = Path(raw)
        if not p.is_absolute():
            raise OutsideRoot("只接受绝对路径")
        try:
            resolved = p.resolve(strict=True)
        except PermissionError:
            raise AccessDenied(f"无权读取该路径（{_DENY_HINT}）")
        except OSError:
            raise NotFound("路径不存在")
        return self._check(resolved, roots)

    def _check(self, resolved: Path, roots: list[Path]) -> Path:
        for root in roots:
            if resolved == root or root in resolved.parents:
                return resolved
        raise OutsideRoot(
            f"路径不在已授权的可浏览范围内：{'、'.join(str(r) for r in roots)}")

    # ── 浏览 ─────────────────────────────────────────────────────
    def list_dir(self, raw: str | None) -> dict:
        roots = self._roots()
        d = self._resolve(raw)
        if not d.is_dir():
            raise NotFound("不是目录")
        dirs, fonts, others = [], [], []
        try:
            entries = sorted(d.iterdir(), key=lambda e: e.name.lower())
        except PermissionError:
            raise AccessDenied(f"无权读取该目录（{_DENY_HINT}）")
        for entry in entries:
            if entry.name.startswith("."):
                continue
            if entry.is_dir():
                dirs.append({"name": entry.name})
            elif entry.is_file():
                if entry.suffix.lower() not in FONT_EXTS:
                    # 非字体文件也要给前端名字/大小/类别（压缩包、图片、文档…）
                    # 才能按内容类型区分卡片纸片配色与图标
                    st = entry.stat()
                    suffix = entry.suffix.lower()
                    others.append({
                        "name": entry.name,
                        "size": st.st_size,
                        "mtime": int(st.st_mtime),
                        "kind": _other_kind(suffix),
                        # 可解压打开的格式（前端据此决定卡片是否可点进包内）
                        "archive": suffix in (".zip", ".7z", ".rar"),
                    })
                    continue
                st = entry.stat()
                fonts.append({
                    "name": entry.name,
                    "size": st.st_size,
                    "mtime": int(st.st_mtime),
                    "published": self.blobs.exists(self._sha(entry, st)),
                })
        parent = d.parent if self._in(roots, d.parent) else None
        return {
            "path": str(d),
            "parent": str(parent) if parent else None,
            "roots": [str(r) for r in roots],
            "dirs": dirs,
            "fonts": fonts,
            "others": others,
            "others_count": len(others),  # 兼容旧前端：只要数量
        }

    # ── 探测（不入库）/ 文件路径 ─────────────────────────────────
    def read_path(self, raw: str) -> Path:
        p = self._resolve(raw)
        if not p.is_file():
            raise NotFound("不是文件")
        if p.suffix.lower() not in FONT_EXTS:
            raise OutsideRoot("扩展名不在白名单（ttf/otf/woff/woff2）")
        if p.stat().st_size > MAX_FONT_BYTES:
            raise InvalidFont(f"文件超过单文件上限 {MAX_FONT_BYTES // 1048576} MB")
        return p

    def read_archive(self, raw: str) -> Path:
        """压缩包路径校验：必须在授权根内、是文件、扩展名受支持、体积有上限。

        压缩包本身也卡 64MB——包内条目另有上限，但包体过大时连打开都慢。
        """
        from .archive import archive_kind

        p = self._resolve(raw)
        if not p.is_file():
            raise NotFound("不是文件")
        if archive_kind(p.name) is None:
            raise OutsideRoot("不是支持的压缩包（zip/7z/rar）")
        if p.stat().st_size > MAX_ARCHIVE_BYTES:
            raise InvalidFont(
                f"压缩包超过上限 {MAX_ARCHIVE_BYTES // 1048576} MB，请先拆分")
        return p

    def probe(self, raw: str) -> dict:
        """读一个字体文件的元数据给前端预览用；只读解析，绝不入库。"""
        p = self.read_path(raw)
        meta: FontMeta = parse_font(self._read(p))
        return {
            "path": str(p),
            "size": p.stat().st_size,
            "family": meta.family,
            "family_localized": meta.family_localized,
            "weight": meta.weight,
            "italic": meta.italic,
            "format": meta.format,
        }

    # ── 发布取数：校验后的 (bytes, filename)，交给 Catalog.add_fonts ─
    def load_fonts(self, raw_paths: list[str]) -> list[tuple[bytes, str]]:
        paths = list(dict.fromkeys(raw_paths))  # 去重保序
        if not paths:
            raise InvalidFont("没有选择任何文件")
        if len(paths) > MAX_PUBLISH_BATCH:
            raise InvalidFont(f"单批最多发布 {MAX_PUBLISH_BATCH} 个文件")
        items = []
        for raw in paths:
            p = self.read_path(raw)
            items.append((self._read(p), p.name))
        return items

    # ── 内部 ─────────────────────────────────────────────────────
    def roots_display(self) -> list[str]:
        return [str(r) for r in self._roots()]

    @staticmethod
    def _in(bounds: list[Path], p: Path) -> bool:
        return any(p == b or b in p.parents for b in bounds)

    def _read(self, p: Path) -> bytes:
        try:
            return p.read_bytes()
        except PermissionError:
            raise AccessDenied(f"无权读取该文件（{_DENY_HINT}）")

    def _sha(self, path: Path, st) -> str:
        key = (str(path), st.st_size, st.st_mtime_ns)
        sha = self._sha_memo.get(key)
        if sha is None:
            h = hashlib.sha256()
            with path.open("rb") as f:
                for chunk in iter(lambda: f.read(_SHA_CHUNK), b""):
                    h.update(chunk)
            sha = h.hexdigest()
            self._sha_memo[key] = sha
        return sha
