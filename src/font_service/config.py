"""环境变量 → Settings。NAS 上由 bootstrap.sh 注入 TRIM_PKGVAR 等映射。"""

import os
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    token_file: Path
    url_file: Path
    port: int
    log_level: str
    # 管理面浏览根白名单（设计文档 §12）：默认 /vol1，向导/env 可配
    browse_roots: tuple[Path, ...] = (Path("/vol1"),)
    # fnOS 用户授权目录（TRIM_DATA_ACCESSIBLE_PATHS，":" 分隔）：白名单只能在其授权
    # 范围内收紧；未注入（本机开发）时为空 = 不做二次限制
    accessible_paths: tuple[Path, ...] = ()
    # fnOS 开放 API 的 appName（TRIM_APPNAME 注入）
    app_name: str = "font-service"

    @property
    def blobs_dir(self) -> Path:
        return self.data_dir / "blobs"

    @property
    def view_dir(self) -> Path:
        return self.data_dir / "share" / "fonts"

    @property
    def db_path(self) -> Path:
        return self.data_dir / "fonts.db"


def load_settings(env: "os._Environ | dict[str, str]" = os.environ) -> Settings:
    data = Path(env.get("FONT_SERVICE_DATA_DIR", "data")).resolve()
    etc = env.get("FONT_SERVICE_ETC_DIR")
    roots = tuple(
        Path(part.strip()).resolve()
        for part in env.get("FONT_SERVICE_BROWSE_ROOTS", "/vol1").split(os.pathsep)
        if part.strip()
    ) or (Path("/vol1"),)
    accessible = tuple(
        Path(part.strip()).resolve()
        for part in env.get("TRIM_DATA_ACCESSIBLE_PATHS", "").split(":")
        if part.strip()
    )
    return Settings(
        data_dir=data,
        token_file=(Path(etc) / "token").resolve() if etc else data / "token",
        url_file=Path(
            env.get("FONT_SERVICE_URL_FILE", str(data / "service-url"))
        ).resolve(),
        port=int(env.get("FONT_SERVICE_PORT", "9480")),
        log_level=env.get("FONT_SERVICE_LOG_LEVEL", "INFO"),
        browse_roots=roots,
        accessible_paths=accessible,
        app_name=env.get("TRIM_APPNAME", "font-service"),
    )
