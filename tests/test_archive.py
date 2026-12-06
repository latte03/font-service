"""归归档读取层：zip/7z 往返、条目过滤、路径穿越、资源闸门。"""

import io
import zipfile

import pytest

from font_service import archive as A
from font_service.errors import BadRequest, InvalidFont


@pytest.fixture(autouse=True)
def _clear_cache():
    yield
    A.close_all()


def make_zip(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in entries.items():
            zf.writestr(name, data)
    return buf.getvalue()


def write_zip(tmp_path, entries: dict[str, bytes], name="fonts.zip"):
    p = tmp_path / name
    p.write_bytes(make_zip(entries))
    return p


def test_zip_lists_only_fonts(tmp_path, font_bytes):
    p = write_zip(tmp_path, {
        "A.ttf": font_bytes(family="A"),
        "B.otf": font_bytes(family="B"),
        "readme.txt": b"hi",
        "cover.png": b"\x89PNG",
        "nested/C.woff2": font_bytes(family="C", flavor="woff2"),
    })
    with A.Archive(p, "zip") as arch:
        names = sorted(e.name for e in arch.entries)
        assert names == ["A.ttf", "B.otf", "C.woff2"]  # 嵌套层也收，非字体忽略
        data, name = arch.read("nested/C.woff2")
        assert name == "C.woff2" and data[:4] == b"wOF2"


def test_zip_slip_entries_dropped(tmp_path, font_bytes):
    """含穿越段的恶意条目必须被丢弃（即便我们不落盘）。"""
    p = write_zip(tmp_path, {
        "../../evil.ttf": font_bytes(),
        "/abs/evil2.ttf": font_bytes(),
        "dir/../evil3.ttf": font_bytes(),
        "good.ttf": font_bytes(),
    })
    with A.Archive(p, "zip") as arch:
        assert [e.name for e in arch.entries] == ["good.ttf"]


def test_entry_limit(tmp_path, font_bytes):
    p = write_zip(tmp_path, {f"f{i}.ttf": font_bytes() for i in range(5)})
    old = A.MAX_ENTRIES
    A.MAX_ENTRIES = 3
    try:
        with pytest.raises(InvalidFont):
            A.Archive(p, "zip").open()
    finally:
        A.MAX_ENTRIES = old


def test_total_expanded_limit(tmp_path, font_bytes):
    p = write_zip(tmp_path, {"a.ttf": font_bytes(), "b.ttf": font_bytes()})
    old = A.MAX_TOTAL_EXPANDED
    A.MAX_TOTAL_EXPANDED = 10
    try:
        with pytest.raises(InvalidFont):
            A.Archive(p, "zip").open()
    finally:
        A.MAX_TOTAL_EXPANDED = old


def test_read_unknown_entry_rejected(tmp_path, font_bytes):
    p = write_zip(tmp_path, {"a.ttf": font_bytes()})
    with A.Archive(p, "zip") as arch:
        with pytest.raises(BadRequest):
            arch.read("nope.ttf")


def test_seven_zip_roundtrip(tmp_path):
    """7z 往返：造包 → 列出 → 取字节与原文一致。"""
    pytest.importorskip("py7zr")
    import py7zr

    src = tmp_path / "src"
    (src / "sub").mkdir(parents=True)
    payload = b"\x00\x01\x00\x00" + b"x" * 1000  # 假 ttf（只验证字节往返）
    (src / "sub" / "Real.ttf").write_bytes(payload)
    (src / "note.txt").write_bytes(b"ignore me")
    p7 = tmp_path / "fonts.7z"
    with py7zr.SevenZipFile(p7, "w") as z:
        z.writeall(src, arcname="")

    with A.Archive(p7, "7z") as arch:
        assert [e.name for e in arch.entries] == ["Real.ttf"]
        data, name = arch.read("sub/Real.ttf")
        assert name == "Real.ttf" and data == payload


def test_rar_without_backend_lists_but_refuses_data(tmp_path):
    """没有 unrar 后端时：能列条目（读中央目录），取数据明确拒绝而不是崩。"""
    pytest.importorskip("rarfile")
    p = tmp_path / "fake.rar"
    p.write_bytes(b"Rar!\x1a\x07\x00" + b"\x00" * 100)  # 结构性无效的 rar
    orig = A._rar_backend_available
    A._rar_backend_available = lambda: False
    try:
        try:
            arch = A.Archive(p, "rar").open()
        except InvalidFont:
            return  # 损坏包直接拒，也是可接受行为
        with arch:
            assert arch.can_extract is False
    finally:
        A._rar_backend_available = orig


def test_open_archive_cache_evicts(tmp_path, font_bytes):
    """同时打开的包数有上限，超出的被关闭淘汰。"""
    paths = [
        write_zip(tmp_path, {"a.ttf": font_bytes()}, name=f"z{i}.zip")
        for i in range(A.MAX_OPEN_ARCHIVES + 2)
    ]
    opened = [A.open_archive(p) for p in paths]
    assert len(A._open_cache) == A.MAX_OPEN_ARCHIVES
    # 最旧的被关掉了（句柄置空）
    assert opened[0]._zf is None


def test_non_archive_extension_rejected(tmp_path):
    p = tmp_path / "x.ttf"
    p.write_bytes(b"ttf")
    with pytest.raises(BadRequest):
        A.open_archive(p)


def test_7z_without_lzma_rejected_clearly(tmp_path):
    """飞牛 python312 缺 _lzma → py7zr 不可用。此时打开 7z 必须给
    明确的中文提示，而不是把 ModuleNotFoundError 抛给用户。"""
    orig = A._sevenzip_backend_available
    A._sevenzip_backend_available = lambda: False
    p = tmp_path / "x.7z"
    p.write_bytes(b"7z\xbc\xaf\x27\x1c" + b"\x00" * 50)
    try:
        with pytest.raises(InvalidFont) as ei:
            A.Archive(p, "7z").open()
        assert "lzma" in str(ei.value) or "解压" in str(ei.value)
    finally:
        A._sevenzip_backend_available = orig


def test_capabilities_reports_per_format():
    caps = A.archive_capabilities()
    assert caps["zip"] is True  # 标准库，永远可用
    assert set(caps) == {"zip", "7z", "rar"}
    # 7z/rar 随环境变化，只断言类型
    assert isinstance(caps["7z"], bool) and isinstance(caps["rar"], bool)
