"""fnOS 开放 API（后端 API）：查询管理员授权给应用的目录。

统一入口 = Unix Socket `/var/run/trim_open_gateway_apiscope.socket` 上的
`POST /api/v1/trimapp`（官方文档「调用方式」）；token 来自进程 env
`TRIM_API_TOKEN`（系统在启动应用脚本时注入）。非 fnOS 环境（本机开发、
socket 不存在、无 token）优雅降级为空列表。5 秒 TTL 缓存——授权后在
设置页/应用内完成，浏览器点「刷新授权状态」走 refresh=True 强制重查。
"""

import http.client
import json
import os
import socket
import time

DEFAULT_SOCKET = "/var/run/trim_open_gateway_apiscope.socket"
_TIMEOUT = 5.0


class FnosApi:
    """trim.file.sharedAccess 的后端查询端。只读，不缓存失败结果为空以外的东西。"""

    def __init__(self, app_name: str, socket_path: str | None = None, ttl: float = 5.0):
        self.app_name = app_name
        self.socket_path = socket_path or DEFAULT_SOCKET
        self.ttl = ttl
        # (时间戳, 查询是否可用, 路径列表)
        self._cache: tuple[float, bool, list[str]] = (0.0, False, [])

    def _query(self, refresh: bool) -> tuple[bool, list[str]]:
        """返回 (查询是否可用, 授权路径)。不可用 = 没通到 fnOS，调用方须降级。

        区分两种「空」很重要：授权确实为空（ok=True, []）vs 查不到（ok=False）。
        0.3.3 真机事故就出在把两者混为一谈——撤销后的旧快照被当成授权塞回树里。
        """
        now = time.monotonic()
        ts, ok, paths = self._cache
        if not refresh and now - ts < self.ttl:
            return ok, paths
        resp = self._post("trim.file.getSharedAccessibleFolders", {})
        if isinstance(resp, dict) and resp.get("code") == 0:
            data = resp.get("data") or {}
            paths, ok = [str(p) for p in data.get("paths") or []], True
        elif isinstance(resp, dict):
            # 通到了 fnOS 但被拒（如非管理员）：结论是当前没有可用授权
            paths, ok = [], True
        else:
            paths, ok = [], False
        self._cache = (now, ok, paths)
        return ok, paths

    def shared_folders(self, refresh: bool = False) -> list[str]:
        """管理员授权给本应用的目录列表；调用不可用时返回 []。"""
        return self._query(refresh)[1]

    def shared_folders_or_none(self, refresh: bool = False) -> list[str] | None:
        """同上，但查询不可用时返回 None——让调用方能把「空」和「查不到」分开处理。"""
        ok, paths = self._query(refresh)
        return paths if ok else None

    def del_shared_folder(self, path: str) -> tuple[bool, str]:
        """取消一个目录的应用共享授权（仅管理员）。返回 (成功?, 提示)。

        设置页与开放 API 是同一份授权存储：删除后即从实时查询结果里消失，
        无需重启（进程 env 里的 TRIM_DATA_ACCESSIBLE_PATHS 是启动快照，
        不会跟着变，所以它不能当授权源——见 Browser._bounds）。
        """
        resp = self._post("trim.file.delSharedAccessibleFolder", {"path": path})
        if not isinstance(resp, dict):
            return False, "fnOS 授权服务不可用（本机开发或系统版本过低）"
        if resp.get("code") != 0:
            return False, str(resp.get("msg") or "取消授权失败")
        data = resp.get("data") or {}
        if not data.get("suc"):
            return False, "fnOS 未确认删除结果"
        self._cache = (0.0, False, [])  # 失效缓存，下次查询重取
        return True, "已取消授权"

    # ── 内部 ─────────────────────────────────────────────────────
    def _post(self, req: str, data: dict) -> dict | None:
        token = os.environ.get("TRIM_API_TOKEN")
        if not token or not os.path.exists(self.socket_path):
            return None
        body = json.dumps({
            "reqId": f"fs-{time.time_ns()}",
            "req": req,
            "appName": self.app_name,
            "data": data,
        })
        try:
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
                sock.settimeout(_TIMEOUT)
                sock.connect(self.socket_path)
                conn = http.client.HTTPConnection("localhost")
                conn.sock = sock  # 让 http.client 走既有 UDS（含 chunked 解析）
                conn.request(
                    "POST",
                    "/api/v1/trimapp",
                    body=body,
                    headers={
                        "Content-Type": "application/json",
                        "Authorization": f"Bearer {token}",
                    },
                )
                resp = conn.getresponse()
                payload = json.loads(resp.read().decode("utf-8"))
                conn.close()
                return payload if isinstance(payload, dict) else None
        except Exception:
            return None  # 网络/协议任何异常都按"不可用"降级，不影响服务面
