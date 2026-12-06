"""业务入口：上传分组、覆盖、删除 + gc、查询、reconcile。

只依赖 db/blobstore/fontmeta/errors，不认得 web。派生数据（挂载视图、CSS）
由 web 层在变更后触发重建。事实来源 = blobs + fonts.db。
"""

import datetime as dt
from dataclasses import dataclass

from .blobstore import BlobStore
from .db import Database
from .errors import NotFound
from .fontmeta import FORMAT_PREFERENCE, FontMeta, MIME, parse_font, slugify


def _now() -> str:
    return dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")


def face_ident(weight: int, italic: bool) -> str:
    return f"{weight:03d}-{'italic' if italic else 'normal'}"


@dataclass(frozen=True)
class Face:
    id: int
    weight: int
    italic: bool
    format: str
    blob_sha: str
    size: int
    original_name: str
    broken: bool

    def ident(self) -> str:
        return face_ident(self.weight, self.italic)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "face": self.ident(),
            "weight": self.weight,
            "italic": self.italic,
            "format": self.format,
            "size": self.size,
            "original_name": self.original_name,
            "broken": self.broken,
            "sha256": self.blob_sha,
        }


@dataclass(frozen=True)
class Family:
    id: int
    slug: str
    name: str
    name_localized: str | None
    tags: str
    faces: tuple[Face, ...]

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "slug": self.slug,
            "name": self.name,
            "name_localized": self.name_localized,
            "tags": self.tags,
            "total_size": sum(f.size for f in self.faces),
            "faces": [f.to_dict() for f in self.faces],
        }


def _face_from_row(row) -> Face:
    return Face(
        id=row["id"], weight=row["weight"], italic=bool(row["italic"]),
        format=row["format"], blob_sha=row["blob_sha"], size=row["size"],
        original_name=row["original_name"], broken=bool(row["broken"]),
    )


class Catalog:
    def __init__(self, db: Database, blobs: BlobStore):
        self.db = db
        self.blobs = blobs

    # ---------- 查询 ----------

    def list_families(self) -> list[Family]:
        fams = self.db.query("SELECT * FROM family ORDER BY name")
        faces = self.db.query("SELECT * FROM face ORDER BY weight, italic, format")
        by_family: dict[int, list[Face]] = {}
        for row in faces:
            by_family.setdefault(row["family_id"], []).append(_face_from_row(row))
        return [
            Family(id=r["id"], slug=r["slug"], name=r["name"],
                   name_localized=r["name_localized"], tags=r["tags"],
                   faces=tuple(by_family.get(r["id"], ())))
            for r in fams
        ]

    def family(self, slug: str) -> Family:
        for fam in self.list_families():
            if fam.slug == slug:
                return fam
        raise NotFound(f"字体家族不存在：{slug}")

    def find_by_name(self, name: str) -> Family | None:
        """按展示名/本地化名/slug 找家族（CSS API 的 family 参数入口）。"""
        needle = name.strip().lower()
        slug = slugify(name)
        for fam in self.list_families():
            if (fam.name.lower() == needle
                    or (fam.name_localized or "").lower() == needle
                    or fam.slug == slug):
                return fam
        return None

    # ---------- 变更 ----------

    def add_fonts(self, items: list[tuple[bytes, str]]) -> dict:
        """批量入库。任一文件解析失败则整批不入（先全量解析，再写）。"""
        parsed: list[tuple[bytes, str, FontMeta]] = []
        for data, filename in items:
            parsed.append((data, filename, parse_font(data)))

        stats = {"families_created": 0, "faces_added": 0,
                 "faces_replaced": 0, "blobs_deduped": 0}
        touched: set[str] = set()
        files: list[dict] = []

        with self.db.tx() as conn:
            for data, filename, meta in parsed:
                sha = self.blobs.put(data)
                existed = conn.execute(
                    "SELECT 1 FROM blob WHERE sha256=?", (sha,)).fetchone()
                if existed is None:
                    conn.execute(
                        "INSERT INTO blob (sha256, size, mime, ref_count, first_seen)"
                        " VALUES (?,?,?,0,?)", (sha, len(data), MIME[meta.format], _now()))
                else:
                    stats["blobs_deduped"] += 1

                slug = slugify(meta.family)
                fam = conn.execute(
                    "SELECT id FROM family WHERE slug=?", (slug,)).fetchone()
                if fam is None:
                    conn.execute(
                        "INSERT INTO family (slug, name, name_localized, tags, created_at)"
                        " VALUES (?,?,?,?,?)",
                        (slug, meta.family, meta.family_localized, "", _now()))
                    stats["families_created"] += 1
                family_id = (fam or conn.execute(
                    "SELECT id FROM family WHERE slug=?", (slug,)).fetchone())["id"]

                old = conn.execute(
                    "SELECT id, blob_sha FROM face"
                    " WHERE family_id=? AND weight=? AND italic=? AND format=?",
                    (family_id, meta.weight, int(meta.italic), meta.format)).fetchone()
                if old is None:
                    conn.execute(
                        "INSERT INTO face (family_id, weight, italic, format,"
                        " blob_sha, size, original_name) VALUES (?,?,?,?,?,?,?)",
                        (family_id, meta.weight, int(meta.italic), meta.format,
                         sha, len(data), filename or ""))
                    stats["faces_added"] += 1
                else:  # 同字面同格式重新上传 → 覆盖
                    conn.execute(
                        "UPDATE face SET blob_sha=?, size=?, original_name=?, broken=0"
                        " WHERE id=?", (sha, len(data), filename or "", old["id"]))
                    conn.execute(
                        "UPDATE blob SET ref_count=ref_count-1 WHERE sha256=?",
                        (old["blob_sha"],))
                    stats["faces_replaced"] += 1
                conn.execute(
                    "UPDATE blob SET ref_count=ref_count+1 WHERE sha256=?", (sha,))

                touched.add(slug)
                files.append({
                    "filename": filename,
                    "family": meta.family,
                    "slug": slug,
                    "weight": meta.weight,
                    "italic": meta.italic,
                    "format": meta.format,
                    "size": len(data),
                    "deduped": existed is not None,
                })

        return {
            "stats": stats,
            "files": files,
            "families": [self.family(s).to_dict() for s in sorted(touched)],
        }

    def update_family(self, slug: str, *, name_localized=None, tags=None) -> Family:
        self.family(slug)
        sets, params = [], []
        if name_localized is not None:
            sets.append("name_localized=?"); params.append(name_localized or None)
        if tags is not None:
            sets.append("tags=?"); params.append(tags)
        if sets:
            self.db.execute(f"UPDATE family SET {', '.join(sets)} WHERE slug=?",
                            (*params, slug))
        return self.family(slug)

    def delete_family(self, slug: str) -> None:
        fam = self.family(slug)
        with self.db.tx() as conn:
            for face in fam.faces:
                conn.execute(
                    "UPDATE blob SET ref_count=ref_count-1 WHERE sha256=?",
                    (face.blob_sha,))
            conn.execute("DELETE FROM family WHERE id=?", (fam.id,))
        self._gc()

    def _gc(self) -> int:
        """零引用 blob：删行 + 删文件。"""
        orphans = [r["sha256"] for r in
                   self.db.query("SELECT sha256 FROM blob WHERE ref_count<=0")]
        for sha in orphans:
            self.db.execute("DELETE FROM blob WHERE sha256=?", (sha,))
            self.blobs.delete(sha)
        return len(orphans)

    # ---------- 服务选择 ----------

    def blob_info(self, sha: str) -> tuple[str, int]:
        rows = self.db.query("SELECT mime, size FROM blob WHERE sha256=?", (sha,))
        if not rows:
            raise NotFound(f"blob 不存在：{sha[:12]}…")
        return rows[0]["mime"], rows[0]["size"]

    def pick_face(self, slug: str, weight: int, italic: bool,
                  fmt: str | None = None) -> tuple[Family, Face]:
        """选定字面；不给格式则按优选顺序（woff2 最优）。broken 不参与。"""
        fam = self.family(slug)
        faces = [f for f in fam.faces
                 if f.weight == weight and f.italic == italic and not f.broken]
        if fmt:
            faces = [f for f in faces if f.format == fmt]
        else:
            faces = [f for f in faces
                     if f.format == next(x for x in FORMAT_PREFERENCE
                                         if any(f2.format == x for f2 in faces))]
        if not faces:
            raise NotFound(f"字面不存在：{slug}/{face_ident(weight, italic)}")
        return fam, faces[0]

    # ---------- 一致性 ----------

    def reconcile(self) -> dict:
        """启动对账：blob 缺失标记 broken（复现则解除），零引用 blob 回收。"""
        broken = 0
        for row in self.db.query("SELECT id, blob_sha, broken FROM face"):
            missing = not self.blobs.exists(row["blob_sha"])
            if missing != bool(row["broken"]):
                self.db.execute("UPDATE face SET broken=? WHERE id=?",
                                (int(missing), row["id"]))
                broken += 1
        gc = self._gc()
        return {"faces_marked": broken, "blobs_gced": gc}
