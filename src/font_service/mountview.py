"""挂载视图：share/fonts/families/<slug>/<face>.<ext> → 相对符号链接指向 blob。

派生数据，全量重建即可。Windows 无符号链接权限时退化复制（开发兜底）。
"""

import os
import shutil
import sys
from pathlib import Path

from .blobstore import BlobStore
from .catalog import Family


def rebuild_view(view_dir: Path, families: list[Family], blobs: BlobStore) -> None:
    fam_root = view_dir / "families"
    if fam_root.exists():
        shutil.rmtree(fam_root)
    for fam in families:
        fam_dir = fam_root / fam.slug
        fam_dir.mkdir(parents=True, exist_ok=True)
        for face in fam.faces:
            src = blobs.path(face.blob_sha)
            if not src.exists():
                continue  # broken 字面不入视图
            dst = fam_dir / f"{face.ident()}.{face.format}"
            _link_or_copy(src, dst)


def _link_or_copy(src: Path, dst: Path) -> None:
    rel = os.path.relpath(src, dst.parent)
    try:
        os.symlink(rel, dst, target_is_directory=False)
    except OSError:
        # 同卷且文件数不大：硬链接优先（零拷贝），不行再复制
        try:
            if not sys.platform.startswith("win") or hasattr(os, "link"):
                os.link(src, dst)
            else:
                shutil.copy2(src, dst)
        except OSError:
            shutil.copy2(src, dst)
