"""文件下发：/file/{slug}/{face} 与 /file/raw/{sha256}。

契约口径（设计 §8）：immutable 缓存 + 内容哈希 ETag + ACAO:*；
路由参数白名单——异常路径一律 404，不给路径穿越面（§5.6 安全要点）。
"""

import re

from fastapi import APIRouter, Request, Response
from starlette.responses import FileResponse

from ..errors import NotFound
from ..fontmeta import MIME
from .common import get_state

router = APIRouter()

_FACE_RE = re.compile(r"^(\d{3,4})-(normal|italic)$")
_SHA_RE = re.compile(r"^[0-9a-f]{64}$")
_IMMUTABLE = "public, max-age=31536000, immutable"


@router.api_route("/file/raw/{sha}", methods=["GET", "HEAD"])
def raw_file(sha: str, request: Request):
    if not _SHA_RE.match(sha):
        raise NotFound("raw 只接受 64 位十六进制 sha256")
    catalog = get_state(request).catalog
    mime, size = catalog.blob_info(sha)
    return _serve(request, catalog.blobs.path(sha), sha, mime, size)


@router.api_route("/file/{slug}/{face}", methods=["GET", "HEAD"])
def face_file(slug: str, face: str, request: Request, format: str | None = None):
    m = _FACE_RE.match(face)
    if m is None:
        raise NotFound("face 形如 400-normal 或 700-italic")
    if format is not None and format not in MIME:
        raise NotFound(f"未知格式：{format}")
    catalog = get_state(request).catalog
    _, fi = catalog.pick_face(slug, int(m.group(1)), m.group(2) == "italic", format)
    return _serve(request, catalog.blobs.path(fi.blob_sha), fi.blob_sha,
                  MIME[fi.format], fi.size)


def _serve(request: Request, path, sha: str, mime: str, size: int) -> Response:
    etag = f'"{sha}"'
    headers = {"Cache-Control": _IMMUTABLE, "ETag": etag,
               "Access-Control-Allow-Origin": "*"}
    inm = request.headers.get("if-none-match", "")
    if etag in [t.strip() for t in inm.split(",")]:
        return Response(status_code=304, headers=headers)
    if not path.exists():
        raise NotFound("blob 文件缺失（broken 字面）")
    return FileResponse(path, media_type=mime, headers=headers)
