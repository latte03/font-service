"""create_app：装配、启动对账、service-url、静态 UI。"""

import logging
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles

from .. import __version__
from ..auth import TokenAuth
from ..blobstore import BlobStore
from ..browser import Browser
from ..catalog import Catalog
from ..config import Settings
from ..db import Database
from ..errors import FontServiceError
from ..fnosapi import FnosApi
from ..mountview import rebuild_view
from . import routes_api, routes_browse, routes_css, routes_files
from .common import AppState

log = logging.getLogger(__name__)

_STATIC_DIR = Path(__file__).parent / "static"


def create_app(settings: Settings) -> FastAPI:
    db = Database(settings.db_path)
    blobs = BlobStore(settings.blobs_dir)
    catalog = Catalog(db, blobs)
    auth = TokenAuth(settings.token_file)
    fnos = FnosApi(settings.app_name)
    browser = Browser(settings.browse_roots, blobs, settings.accessible_paths,
                      fnos.shared_folders_or_none)
    state = AppState(settings=settings, catalog=catalog, auth=auth,
                     browser=browser, fnos=fnos)

    reconcile = catalog.reconcile()
    if reconcile["faces_marked"] or reconcile["blobs_gced"]:
        log.warning("启动对账：%s", reconcile)
    rebuild_view(settings.view_dir, catalog.list_families(), blobs)

    auth.token()  # 确保已生成
    settings.url_file.parent.mkdir(parents=True, exist_ok=True)
    settings.url_file.write_text(f"http://127.0.0.1:{settings.port}\n",
                                 encoding="utf-8")

    app = FastAPI(title="font-service", version=__version__,
                  docs_url=None, redoc_url=None, openapi_url=None)
    app.state.svc = state

    @app.exception_handler(FontServiceError)
    def on_error(request: Request, exc: FontServiceError):
        return JSONResponse({"code": exc.code, "message": exc.message},
                            status_code=exc.status)

    def health_payload():
        fams = catalog.list_families()
        return {"status": "ok", "version": __version__,
                "families": len(fams), "faces": sum(len(f.faces) for f in fams)}

    @app.get("/healthz")
    def healthz():
        return health_payload()

    routers = (routes_api.router, routes_browse.router,
               routes_css.router, routes_files.router)
    for r in routers:
        app.include_router(r)

    # 统一网关镜像：系统域 /app/{appname}/* 经 app.sock 转发进来，路径不剥前缀，
    # 同一 app 实例同时服务端口面（消费端契约）与网关面（桌面 UI + 应用内授权同源）
    gw = f"/app/{settings.app_name}"
    for r in routers:
        app.include_router(r, prefix=gw)

    @app.get(gw + "/healthz")
    def healthz_gw():
        return health_payload()

    # 网关入口 url 不带尾斜杠（桌面加载 /app/font-service 原样转发）：
    # Mount 不匹配无斜杠形态，显式 307 到带斜杠的 UI
    app.get(gw, include_in_schema=False)(
        lambda: RedirectResponse(gw + "/", status_code=307)
    )

    app.mount(gw, StaticFiles(directory=_STATIC_DIR, html=True), name="ui-gw")
    app.mount("/", StaticFiles(directory=_STATIC_DIR, html=True), name="ui")
    return app
