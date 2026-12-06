"""统一错误：业务层抛 FontServiceError 子类，web 层统一转 JSON。"""


class FontServiceError(Exception):
    status = 500
    code = "internal"

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


class NotFound(FontServiceError):
    status = 404
    code = "not_found"


class InvalidFont(FontServiceError):
    status = 422
    code = "invalid_font"


class Unauthorized(FontServiceError):
    status = 401
    code = "unauthorized"


class BadRequest(FontServiceError):
    status = 400
    code = "bad_request"


class OutsideRoot(FontServiceError):
    """管理面专用：路径不在浏览根白名单内，或触发符号链接逃逸。"""

    status = 403
    code = "outside_root"


class AccessDenied(FontServiceError):
    """管理面专用：路径在白名单内，但 fnOS 未把该目录授权给应用用户。"""

    status = 403
    code = "access_denied"
