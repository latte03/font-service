"""REST /api/v1/*：只做协议转换（HTTP ↔ dict），业务规则全在 Catalog。"""

from fastapi import APIRouter, Body, File, Request, UploadFile

from .common import bearer_token, get_state

router = APIRouter(prefix="/api/v1")


@router.get("/auth/check")
def auth_check(request: Request):
    """写操作 token 校验：UI 开场门槛用。有效 200，无效/缺失 401。"""
    get_state(request).auth.check(bearer_token(request))
    return {"valid": True}


def _families(state):
    return {"families": [f.to_dict() for f in state.catalog.list_families()]}


@router.get("/fonts")
def list_fonts(request: Request):
    return _families(get_state(request))


@router.get("/manifest")
def manifest(request: Request):
    """全量机读目录（消费端缓存同步）；与 fonts 同形。"""
    return _families(get_state(request))


@router.get("/fonts/{slug}")
def family_detail(slug: str, request: Request):
    return get_state(request).catalog.family(slug).to_dict()


@router.post("/fonts")
def upload_fonts(request: Request, files: list[UploadFile] = File(...)):
    state = get_state(request)
    state.auth.check(bearer_token(request))
    items = [(f.file.read(), f.filename) for f in files]
    result = state.catalog.add_fonts(items)
    state.refresh_view()
    return result


@router.patch("/fonts/{slug}")
def patch_family(slug: str, request: Request, body: dict = Body(...)):
    state = get_state(request)
    state.auth.check(bearer_token(request))
    fam = state.catalog.update_family(
        slug,
        name_localized=body.get("name_localized"),
        tags=body.get("tags"),
    )
    return fam.to_dict()


@router.delete("/fonts/{slug}")
def delete_family(slug: str, request: Request):
    state = get_state(request)
    state.auth.check(bearer_token(request))
    state.catalog.delete_family(slug)
    state.refresh_view()
    return {"deleted": slug}
