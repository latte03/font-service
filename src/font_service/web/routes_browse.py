"""管理面 /api/v1/browse：目录浏览、字体探测、文件读取、发布入库。

与对外服务面的根本区别（设计文档 §12）：
- 所有端点都要写操作 token——任意路径读取 = 信息泄露面；
- 响应不带 ACAO——管理 UI 同源 fetch，不走 @font-face 跨域；
- 只读不动源文件，发布 = 复制字节进 Catalog（去重/覆盖语义不变）。
路径白名单校验全在 Browser（领域层），这里只做协议转换与编排。
"""

from fastapi import APIRouter, Body, Request
from fastapi.responses import FileResponse

from .. import archive
from ..browser import MAX_PUBLISH_BATCH
from ..errors import BadRequest
from ..fontmeta import FORMAT_BY_MAGIC, MIME
from .common import bearer_token, get_state

router = APIRouter(prefix="/api/v1/browse")


@router.get("")
def browse_dir(request: Request, path: str | None = None):
    state = get_state(request)
    state.auth.check(bearer_token(request))
    return state.browser.list_dir(path)


@router.get("/meta")
def browse_meta(request: Request, path: str):
    state = get_state(request)
    state.auth.check(bearer_token(request))
    return state.browser.probe(path)


@router.get("/file")
def browse_file(request: Request, path: str):
    """字体字节给前端 FontFace API 预览；管理面不走 immutable 缓存。"""
    state = get_state(request)
    state.auth.check(bearer_token(request))
    p = state.browser.read_path(path)
    with p.open("rb") as f:
        fmt = FORMAT_BY_MAGIC.get(f.read(4))
    return FileResponse(
        p,
        media_type=MIME.get(fmt, "application/octet-stream"),
        filename=p.name,
        headers={"Cache-Control": "no-store"},
    )


def _auth_state(state) -> dict:
    """授权状态统一形状（GET /auth、POST /auth/refresh、POST /auth/revoke 共用）。

    granted       实时查询到的授权目录（唯一权威源；撤销即时生效）
    env_accessible 进程启动快照（TRIM_DATA_ACCESSIBLE_PATHS）——仅降级时的兜底源，
                   运行期撤销不会更新它，所以前端不该用它判断「还有授权」
    env_only      仅在快照里、实时授权已无的路径（需重启进程才从兜底源消失）
    live          实时查询是否可用（不可用时才轮到 env 兜底，前端提示要区分）
    roots         实际生效的浏览根
    """
    granted = state.fnos.shared_folders()
    return {
        "granted": granted,
        "env_accessible": [str(p) for p in state.settings.accessible_paths],
        "env_only": state.browser.env_only_paths(),
        "live": state.browser.grants_available(),
        "roots": state.browser.roots_display(),
    }


@router.get("/auth")
def browse_auth(request: Request):
    """管理面授权状态（前端引导卡片与授权管理用）。"""
    state = get_state(request)
    state.auth.check(bearer_token(request))
    return _auth_state(state)


@router.post("/auth/refresh")
def browse_auth_refresh(request: Request):
    """强制重查 fnOS 应用共享授权（应用内授权完成后前端调用）。

    与 GET /auth 同形——前端直接消费 roots 刷新浏览根，少一个字段都会让
    授权回调把它覆盖成 undefined 而白屏（0.3.1 真机事故）。
    """
    state = get_state(request)
    state.auth.check(bearer_token(request))
    state.fnos.shared_folders(refresh=True)  # 先刷缓存，再由 _auth_state 读最新
    return _auth_state(state)


@router.post("/auth/revoke")
def browse_auth_revoke(request: Request, body: dict = Body(...)):
    """取消一个目录的应用共享授权（仅管理员；fnOS 开放 API 代调）。

    授权存储与设置页是同一份：撤销后实时查询立刻不含该路径，roots 也随之收缩。
    """
    state = get_state(request)
    state.auth.check(bearer_token(request))
    path = body.get("path")
    if not isinstance(path, str) or not path:
        raise BadRequest("path 必须是非空字符串")
    ok, msg = state.fnos.del_shared_folder(path)
    if not ok:
        raise BadRequest(msg)
    result = _auth_state(state)
    norm = lambda s: s.replace("\\", "/").rstrip("/")
    result["still_root"] = any(norm(r) == norm(path) for r in result["roots"])
    result["msg"] = msg
    return result


@router.post("/publish")
def publish_fonts(request: Request, body: dict = Body(...)):
    state = get_state(request)
    state.auth.check(bearer_token(request))
    paths = body.get("paths")
    if not isinstance(paths, list) or not all(isinstance(p, str) for p in paths):
        raise BadRequest("paths 必须是路径字符串数组")
    items = state.browser.load_fonts(paths)
    result = state.catalog.add_fonts(items)
    state.refresh_view()
    return result


# ── 压缩包（M2b）：把包当字体来源，只读不写 NAS ────────────────────
@router.get("/archive")
def archive_list(request: Request, path: str):
    """列出压缩包内的字体条目（不解压、不落盘）。"""
    state = get_state(request)
    state.auth.check(bearer_token(request))
    p = state.browser.read_archive(path)  # 路径校验 + 类型校验都在 Browser
    arch = archive.open_archive(p)
    return {
        "path": str(p),
        "kind": arch.kind,
        "can_extract": arch.can_extract,
        "entries": [
            {"name": e.name, "path": e.path, "size": e.size}
            for e in arch.entries
        ],
    }


@router.get("/archive/meta")
def archive_meta(request: Request, path: str, entry: str):
    """探测包内单个字体的元数据（预览用）。"""
    state = get_state(request)
    state.auth.check(bearer_token(request))
    p = state.browser.read_archive(path)
    arch = archive.open_archive(p)
    data, name = arch.read(entry)
    from ..fontmeta import parse_font

    meta = parse_font(data)
    return {
        "name": name,
        "size": len(data),
        "family": meta.family,
        "family_localized": meta.family_localized,
        "weight": meta.weight,
        "italic": meta.italic,
        "format": meta.format,
    }


@router.post("/archive/publish")
def archive_publish(request: Request, body: dict = Body(...)):
    """把包内选中的字体发布进服务库（不落盘，直接内存取字节）。

    body: {"path": "<压缩包路径>", "entries": ["<包内路径>", ...]}
    """
    state = get_state(request)
    state.auth.check(bearer_token(request))
    path = body.get("path")
    entries = body.get("entries")
    if not isinstance(path, str) or not path:
        raise BadRequest("path 必须是非空字符串")
    if not isinstance(entries, list) or not entries or not all(
        isinstance(e, str) for e in entries
    ):
        raise BadRequest("entries 必须是非空的包内路径数组")
    if len(entries) > MAX_PUBLISH_BATCH:
        raise BadRequest(f"单批最多发布 {MAX_PUBLISH_BATCH} 个文件")
    p = state.browser.read_archive(path)
    arch = archive.open_archive(p)
    items = [arch.read(e) for e in entries]  # 任一失败即整批拒绝（与 add_fonts 语义一致）
    result = state.catalog.add_fonts(items)
    state.refresh_view()
    return result
