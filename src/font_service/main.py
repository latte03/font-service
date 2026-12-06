"""入口：python -m font_service（或 font-service 命令）。

双监听：TCP 端口（消费端契约，FONT_SERVICE_URL 直连）+ Unix Socket
（FONT_SERVICE_GATEWAY_SOCKET，fnOS 统一网关 /app/{appname}/* 转发进来）。
socket 未注入时只起端口面（本机开发）。
"""

import asyncio
import logging
import os

import uvicorn

from .config import load_settings
from .web.app import create_app

log = logging.getLogger(__name__)


def main():
    settings = load_settings()
    logging.basicConfig(
        level=settings.log_level,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    app = create_app(settings)
    uds_path = os.environ.get("FONT_SERVICE_GATEWAY_SOCKET", "")

    async def serve():
        servers = [uvicorn.Server(uvicorn.Config(
            app, host="0.0.0.0", port=settings.port,
            log_level=settings.log_level.lower()))]
        if uds_path:
            servers.append(uvicorn.Server(uvicorn.Config(
                app, uds=uds_path, log_level="warning")))
            log.info("gateway socket: %s", uds_path)
        await asyncio.gather(*(s.serve() for s in servers))

    try:
        asyncio.run(serve())
    except KeyboardInterrupt:
        pass


if __name__ == "__main__":
    main()
