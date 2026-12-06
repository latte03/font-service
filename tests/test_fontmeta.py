"""解析层：真字体进，FontMeta 出。"""

import pytest

from font_service.errors import InvalidFont
from font_service.fontmeta import parse_font, slugify


def test_parse_basic(font_bytes):
    meta = parse_font(font_bytes(family="Test Sans", weight=400))
    assert meta.family == "Test Sans"
    assert meta.weight == 400
    assert meta.italic is False
    assert meta.format == "ttf"


def test_parse_bold_italic(font_bytes):
    meta = parse_font(font_bytes(family="Test Sans", weight=700, italic=True))
    assert meta.weight == 700
    assert meta.italic is True


def test_parse_woff2(font_bytes):
    meta = parse_font(font_bytes(flavor="woff2"))
    assert meta.format == "woff2"
    assert meta.family == "Test Sans"


def test_invalid_rejected():
    with pytest.raises(InvalidFont):
        parse_font(b"this is not a font at all, really")
    with pytest.raises(InvalidFont):
        parse_font(b"")


def test_slugify():
    assert slugify("Source Han Sans SC") == "source-han-sans-sc"
    assert slugify("思源黑体") == "思源黑体"
    assert slugify("  ") == "unknown"


def _font_with(weight_class: int, style: str, mac_bold: bool = False) -> bytes:
    """构造 usWeightClass 与 styleName 可**不一致**的字体（真实坏数据形状）。"""
    import io

    from fontTools.fontBuilder import FontBuilder
    from fontTools.pens.ttGlyphPen import TTGlyphPen

    fb = FontBuilder(1000, isTTF=True)
    fb.setupGlyphOrder([".notdef", "space"])
    fb.setupCharacterMap({0x20: "space"})
    pen = TTGlyphPen(None)
    pen.moveTo((100, 0))
    pen.lineTo((100, 700))
    pen.lineTo((500, 700))
    pen.closePath()
    fb.setupGlyf({".notdef": pen.glyph(), "space": TTGlyphPen(None).glyph()})
    fb.setupHorizontalMetrics({".notdef": (600, 0), "space": (500, 0)})
    fb.setupHorizontalHeader(ascent=800, descent=-200)
    fb.setupNameTable({"familyName": "Comic Mono", "styleName": style})
    fb.setupOS2(usWeightClass=weight_class, fsSelection=0x40)
    fb.setupPost()
    if mac_bold:
        fb.font["head"].macStyle |= 0x01
    buf = io.BytesIO()
    fb.font.save(buf)
    return buf.getvalue()


def test_bold_detected_when_usweightclass_lies():
    """真机事故回归：ComicMono-Bold.ttf 的 usWeightClass 写成 400，
    但 name ID2/macStyle 标着 Bold。只信 usWeightClass 会把 Bold 与 Regular
    解析成同一字面 → 入库互相覆盖（字体库只剩一个 face）。"""
    regular = parse_font(_font_with(400, "Normal"))
    bold_by_name = parse_font(_font_with(400, "Bold"))           # 靠 name 关键词
    bold_by_macstyle = parse_font(_font_with(400, "Regular", mac_bold=True))
    assert regular.weight == 400
    assert bold_by_name.weight == 700
    assert bold_by_macstyle.weight == 700
    # 关键：两者不再撞同一个 face 主键
    assert regular.weight != bold_by_name.weight


def test_weight_keywords_longest_first():
    """extrabold 必须先于 bold 命中，否则会错算成 700。"""
    assert parse_font(_font_with(400, "ExtraBold")).weight == 800
    assert parse_font(_font_with(400, "SemiBold")).weight == 600
    assert parse_font(_font_with(400, "Light")).weight == 300
    assert parse_font(_font_with(400, "Black")).weight == 900


def test_explicit_usweightclass_wins():
    """usWeightClass 非 400 时直接采信，不被 name 关键词覆盖。"""
    meta = parse_font(_font_with(600, "Regular"))
    assert meta.weight == 600
