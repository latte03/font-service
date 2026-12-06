"""Google Fonts 风格 CSS API（契约：设计文档 §8）。

支持形态：
  family=Name                          → 该家族全部字面（每字面优选一种格式）
  family=Name:wght@400;700             → 指定字重
  family=Name:ital,wght@0,400;1,700    → 指定元组（并集口径，宽松解析）
  base=/fontsrv                        → CSS 内字体 URL 加前缀（消费端回源代理 §5.6）

CSS 内 URL 一律根相对，跟随承载 CSS 的域；短缓存（60s）。
"""

import re

from fastapi import APIRouter, Query, Request, Response

from ..errors import NotFound
from ..fontmeta import CSS_FORMAT_HINT, FORMAT_PREFERENCE
from .common import get_state

router = APIRouter()

_CSS_CACHE = "public, max-age=60"
_DISPLAY_VALUES = {"auto", "block", "swap", "fallback", "optional"}
_BASE_SAFE = re.compile(r"[^A-Za-z0-9_\-./]")
_PREF = {fmt: i for i, fmt in enumerate(FORMAT_PREFERENCE)}


@router.get("/css")
@router.get("/css2")
def css(request: Request,
        family: list[str] = Query(min_length=1),
        display: str = "swap",
        base: str = ""):
    catalog = get_state(request).catalog
    blocks = []
    for spec in family:
        name, _, axes = spec.partition(":")
        fam = catalog.find_by_name(name)
        if fam is None:
            raise NotFound(f"未知字体家族：{name}")
        weights, italics = _parse_axes(axes)
        for face in _select(fam, weights, italics):
            blocks.append(_face_block(fam, face, display, base))
    if not blocks:
        raise NotFound("没有匹配的字面")
    return Response(
        "\n".join(blocks) + "\n",
        media_type="text/css; charset=utf-8",
        headers={"Cache-Control": _CSS_CACHE, "Access-Control-Allow-Origin": "*"},
    )


def _parse_axes(axes: str) -> tuple[set[int] | None, set[bool] | None]:
    if not axes or "@" not in axes:
        return None, None  # 无轴 / 仅有轴名（可变字体请求）→ 不过滤
    keys, _, values = axes.partition("@")
    keys = [k.strip() for k in keys.split(",")]
    weights: set[int] = set()
    italics: set[bool] = set()
    for tup in values.split(";"):
        parts = [p.strip() for p in tup.split(",")]
        if len(parts) != len(keys):
            continue
        for key, part in zip(keys, parts):
            if key == "wght" and part.isdigit():
                weights.add(int(part))
            elif key == "ital" and part in ("0", "1"):
                italics.add(part == "1")
    return weights or None, italics or None


def _select(fam, weights, italics):
    faces = [f for f in fam.faces if not f.broken]
    if weights is not None:
        faces = [f for f in faces if f.weight in weights]
    if italics is not None:
        faces = [f for f in faces if f.italic in italics]
    best: dict[tuple[int, bool], object] = {}
    for f in faces:  # 同字面多格式只出优选一种
        key = (f.weight, f.italic)
        if key not in best or _PREF[f.format] < _PREF[best[key].format]:
            best[key] = f
    return [best[k] for k in sorted(best)]


def _face_block(fam, face, display: str, base: str) -> str:
    if display not in _DISPLAY_VALUES:
        display = "swap"
    base = _BASE_SAFE.sub("", base or "")
    name = fam.name.replace("\\", "").replace("'", "")
    return (
        "@font-face {\n"
        f"  font-family: '{name}';\n"
        f"  font-style: {'italic' if face.italic else 'normal'};\n"
        f"  font-weight: {face.weight};\n"
        f"  font-display: {display};\n"
        f"  src: url('{base}/file/{fam.slug}/{face.ident()}')"
        f" format('{CSS_FORMAT_HINT[face.format]}');\n"
        "}"
    )
