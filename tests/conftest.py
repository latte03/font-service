"""测试夹具：现场生成真字体（fontTools FontBuilder），服务用 tmp_path 隔离。"""

import io

import pytest
from fastapi.testclient import TestClient

from font_service.auth import TokenAuth
from font_service.config import Settings
from font_service.web.app import create_app


def build_font(family="Test Sans", weight=400, italic=False, flavor=None) -> bytes:
    """最小可用字体：family/weight/italic 可控，可选转 woff/woff2。"""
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
    fb.setupNameTable({
        "familyName": family,
        "styleName": ("Italic " if italic else "") + ("Bold" if weight >= 600 else "Regular"),
    })
    fb.setupOS2(usWeightClass=weight, fsSelection=0x01 if italic else 0x40)
    fb.setupPost()
    buf = io.BytesIO()
    fb.font.save(buf)
    data = buf.getvalue()
    if flavor:
        fb.font.flavor = flavor
        buf = io.BytesIO()
        fb.font.save(buf)
        data = buf.getvalue()
    return data


@pytest.fixture
def font_bytes():
    return build_font


@pytest.fixture
def svc(tmp_path):
    settings = Settings(
        data_dir=tmp_path / "data",
        token_file=tmp_path / "etc" / "token",
        url_file=tmp_path / "url" / "service-url",
        port=9480,
        log_level="WARNING",
        browse_roots=(tmp_path / "vol1",),
    )
    client = TestClient(create_app(settings))
    client.settings = settings
    client.token = TokenAuth(settings.token_file).token()
    client.font_bytes = build_font
    client.vol1 = tmp_path / "vol1"  # 假 NAS 浏览根
    client.vol1.mkdir(parents=True, exist_ok=True)
    return client


def upload(client, *fonts):
    """fonts: [(filename, bytes), ...] → POST /api/v1/fonts。"""
    files = [("files", (name, data, "application/octet-stream"))
             for name, data in fonts]
    return client.post("/api/v1/fonts", files=files,
                       headers={"Authorization": f"Bearer {client.token}"})
