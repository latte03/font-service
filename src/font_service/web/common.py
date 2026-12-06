"""组件装配点与 FastAPI 依赖。web 各路由模块只从这里拿东西。"""

from dataclasses import dataclass

from starlette.requests import Request

from ..auth import TokenAuth
from ..browser import Browser
from ..catalog import Catalog
from ..config import Settings
from ..fnosapi import FnosApi
from ..mountview import rebuild_view


@dataclass
class AppState:
    """唯一装配点：web 层的一切依赖都从 request.app.state.svc 取。"""

    settings: Settings
    catalog: Catalog
    auth: TokenAuth
    browser: Browser
    fnos: FnosApi

    def refresh_view(self) -> None:
        rebuild_view(self.settings.view_dir,
                     self.catalog.list_families(), self.catalog.blobs)


def get_state(request: Request) -> AppState:
    return request.app.state.svc


def bearer_token(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    if auth.lower().startswith("bearer "):
        return auth[7:].strip()
    return request.headers.get("x-auth-token")
