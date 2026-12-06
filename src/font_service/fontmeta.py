"""fontTools 解析字体元数据：家族/本地化名/字重/斜体/格式，slug 生成。

只读不改：解析失败抛 InvalidFont，绝不静默吞错。
"""

import re
from dataclasses import dataclass
from io import BytesIO

from fontTools.ttLib import TTFont

from .errors import InvalidFont

FORMAT_BY_MAGIC = {
    b"\x00\x01\x00\x00": "ttf",
    b"true": "ttf",
    b"ttcf": "ttf",  # collection：取第一个字体
    b"OTTO": "otf",
    b"wOFF": "woff",
    b"wOF2": "woff2",
}
MIME = {
    "ttf": "font/ttf",
    "otf": "font/otf",
    "woff": "font/woff",
    "woff2": "font/woff2",
}
# 下发时的优选顺序（小体积优先）
FORMAT_PREFERENCE = ["woff2", "woff", "otf", "ttf"]
CSS_FORMAT_HINT = {
    "ttf": "truetype",
    "otf": "opentype",
    "woff": "woff",
    "woff2": "woff2",
}

_ZH_LANG_IDS = (0x0804, 0x0404)  # 简体 / 繁体

# 字重兜底：usWeightClass 是首选，但大量真实字体的 Bold 仍写着 400
# （实测 ComicMono-Bold.ttf：usWeightClass=400，而 macStyle bit0 与 name ID2
# 都标着 Bold）。只信 usWeightClass 会把不同字重解析成同一字面 → 入库互相覆盖。
_SUBFAMILY_WEIGHTS = tuple(sorted((
    ("thin", 100), ("extralight", 200), ("ultralight", 200),
    ("light", 300), ("book", 400), ("normal", 400), ("regular", 400),
    ("medium", 500), ("semibold", 600), ("demibold", 600),
    ("bold", 700), ("extrabold", 800), ("ultrabold", 800),
    ("black", 900), ("heavy", 900), ("extrablack", 950), ("ultrablack", 950),
), key=lambda kv: -len(kv[0])))  # 长词优先：extrabold 必须先于 bold 命中


@dataclass(frozen=True)
class FontMeta:
    family: str
    family_localized: str | None
    weight: int
    italic: bool
    format: str


def slugify(name: str) -> str:
    slug = re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "-", name.strip().lower()).strip("-")
    return slug or "unknown"


def parse_font(data: bytes) -> FontMeta:
    if len(data) < 4:
        raise InvalidFont("文件太小，不是字体")
    fmt = FORMAT_BY_MAGIC.get(bytes(data[:4]))
    if fmt is None:
        raise InvalidFont(f"无法识别的字体格式（magic={bytes(data[:4])!r}）")
    font_number = 0 if data[:4] == b"ttcf" else None
    try:
        tt = TTFont(BytesIO(data), fontNumber=font_number, lazy=True)
        name = tt["name"]
        family = name.getDebugName(16) or name.getDebugName(1) or "Unknown"
        localized = _zh_name(name, 16) or _zh_name(name, 1)
        os2 = tt.get("OS/2")
        head = tt.get("head")
        mac_bold = bool(head.macStyle & 0x01) if head is not None else False
        weight = _resolve_weight(
            os2.usWeightClass if os2 is not None else None,
            mac_bold,
            name.getDebugName(2) or "",   # ID2 subfamily：Regular / Bold / Light…
            name.getDebugName(17) or "",  # ID17 typographic subfamily
        )
        if os2 is not None:
            italic = bool(os2.fsSelection & 0x01)
        else:
            italic = bool(head.macStyle & 0x02) if head is not None else False
        tt.close()
    except InvalidFont:
        raise
    except Exception as exc:
        raise InvalidFont(f"解析失败：{exc}") from exc
    return FontMeta(family=family, family_localized=localized,
                    weight=weight, italic=italic, format=fmt)


def _resolve_weight(us_weight: int | None, mac_bold: bool,
                    subfamily: str, typographic: str) -> int:
    """解析字重：usWeightClass 优先，但它常与 macStyle/name 不一致时以其为准。

    真实世界的坏数据：Bold 文件的 usWeightClass 写成 400。判定顺序——
    ① usWeightClass 明确非 400（可信，直接采用）；
    ② 否则看 macStyle bit0（Bold 位）与 name 的 subfamily/typographic 关键词；
    ③ 全都指向常规 → 400。
    这样 ComicMono + ComicMono-Bold 能解析成 400 / 700 两个不同字面。
    """
    if us_weight is not None and us_weight != 400:
        return us_weight
    if mac_bold:
        return 700
    for text in (subfamily, typographic):
        low = text.strip().lower()
        if not low:
            continue
        # 从最具体的关键词开始匹配（extrabold 要先于 bold）
        for kw, w in _SUBFAMILY_WEIGHTS:
            if kw in low:
                return w
    return us_weight if us_weight is not None else 400


def _zh_name(name_table, name_id: int) -> str | None:
    for rec in name_table.names:
        if rec.nameID == name_id and rec.platformID == 3 and rec.langID in _ZH_LANG_IDS:
            try:
                return rec.toUnicode()
            except Exception:
                continue
    return None
