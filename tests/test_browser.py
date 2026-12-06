"""Browser 域逻辑：白名单防逃逸、目录扫描、published 徽标、探测与发布取数。"""

import pytest

from font_service.blobstore import BlobStore
from font_service.browser import Browser, MAX_FONT_BYTES, MAX_PUBLISH_BATCH
from font_service.errors import AccessDenied, InvalidFont, NotFound, OutsideRoot


@pytest.fixture
def env(tmp_path):
    root = tmp_path / "vol1"
    root.mkdir()
    blobs = BlobStore(tmp_path / "data" / "blobs")
    return Browser([root], blobs), root, blobs


def test_relative_path_rejected(env):
    browser, _, _ = env
    with pytest.raises(OutsideRoot):
        browser.list_dir("sub")


def test_outside_root_rejected(env, tmp_path):
    browser, _, _ = env
    outside = tmp_path / "outside"
    outside.mkdir()
    with pytest.raises(OutsideRoot):
        browser.list_dir(str(outside))


def test_traversal_rejected(env):
    browser, root, _ = env
    with pytest.raises(OutsideRoot):
        browser.list_dir(str(root / ".." / ".."))


def test_symlink_escape_rejected(env, tmp_path):
    browser, root, _ = env
    secret = tmp_path / "secret"
    secret.mkdir()
    (secret / "x.ttf").write_bytes(b"\x00\x01\x00\x00")
    link = root / "leak"
    try:
        link.symlink_to(secret, target_is_directory=True)
    except OSError:
        pytest.skip("Windows 无符号链接权限（mountview 同款平台差异）")
    with pytest.raises(OutsideRoot):
        browser.list_dir(str(link))


def test_missing_path_404(env):
    browser, root, _ = env
    with pytest.raises(NotFound):
        browser.list_dir(str(root / "nope"))


def test_list_dir_separates_dirs_fonts_others(env, font_bytes):
    browser, root, _ = env
    (root / "sub").mkdir()
    (root / "A.ttf").write_bytes(font_bytes(family="Nas Font"))
    (root / "note.txt").write_bytes(b"x")
    (root / ".hidden.ttf").write_bytes(font_bytes())
    d = browser.list_dir(None)  # 缺省 = 第一个根
    assert d["path"] == str(root) and d["parent"] is None
    assert [x["name"] for x in d["dirs"]] == ["sub"]
    assert [x["name"] for x in d["fonts"]] == ["A.ttf"]  # 隐藏文件不列
    assert d["others_count"] == 1
    assert [x["name"] for x in d["others"]] == ["note.txt"]


def test_others_carry_kind_for_palette(env, font_bytes):
    """非字体文件带 kind（archive/image/doc/code/other）——前端据此给纸片配色。"""
    browser, root, _ = env
    (root / "fonts.zip").write_bytes(b"PK")
    (root / "cover.png").write_bytes(b"x")
    (root / "readme.md").write_bytes(b"x")
    (root / "style.css").write_bytes(b"x")
    (root / "thing.bin").write_bytes(b"x")
    (root / "A.ttf").write_bytes(font_bytes())
    kinds = {x["name"]: x["kind"] for x in browser.list_dir(None)["others"]}
    assert kinds == {
        "fonts.zip": "archive",
        "cover.png": "image",
        "readme.md": "doc",
        "style.css": "code",
        "thing.bin": "other",
    }
    # 字体不进 others
    assert "A.ttf" not in kinds


def test_published_badge(env, font_bytes):
    browser, root, blobs = env
    data = font_bytes(family="Nas Font")
    (root / "A.ttf").write_bytes(data)
    assert browser.list_dir(str(root))["fonts"][0]["published"] is False
    blobs.put(data)
    assert browser.list_dir(str(root))["fonts"][0]["published"] is True


def test_probe(env, font_bytes):
    browser, root, _ = env
    (root / "A.ttf").write_bytes(font_bytes(family="Nas Font", weight=700))
    meta = browser.probe(str(root / "A.ttf"))
    assert meta["family"] == "Nas Font"
    assert meta["weight"] == 700 and meta["format"] == "ttf"


def test_read_path_ext_whitelist(env):
    browser, root, _ = env
    (root / "note.txt").write_bytes(b"x")
    with pytest.raises(OutsideRoot):
        browser.read_path(str(root / "note.txt"))


def test_load_fonts_dedup_and_order(env, font_bytes):
    browser, root, _ = env
    a = root / "A.ttf"
    b = root / "B.ttf"
    a.write_bytes(font_bytes(family="One"))
    b.write_bytes(font_bytes(family="Two"))
    items = browser.load_fonts([str(a), str(b), str(a)])  # 重复路径去重保序
    assert [name for _, name in items] == ["A.ttf", "B.ttf"]


def test_load_fonts_empty_rejected(env):
    browser, _, _ = env
    with pytest.raises(InvalidFont):
        browser.load_fonts([])


def test_load_fonts_size_cap(env, monkeypatch):
    browser, root, _ = env
    monkeypatch.setattr("font_service.browser.MAX_FONT_BYTES", 4)
    big = root / "big.ttf"
    big.write_bytes(b"\x00\x01\x00\x00" + b"00")
    with pytest.raises(InvalidFont):
        browser.load_fonts([str(big)])


def test_load_fonts_batch_cap(env, font_bytes, monkeypatch):
    browser, root, _ = env
    monkeypatch.setattr("font_service.browser.MAX_PUBLISH_BATCH", 2)
    paths = []
    for i in range(3):
        p = root / f"f{i}.ttf"
        p.write_bytes(font_bytes(family=f"F{i}"))
        paths.append(str(p))
    with pytest.raises(InvalidFont):
        browser.load_fonts(paths)


def test_nested_root_navigation(tmp_path):
    vol1 = tmp_path / "vol1"
    deep = vol1 / "deep"
    deep.mkdir(parents=True)
    browser = Browser([vol1, deep], BlobStore(tmp_path / "blobs"))
    top = browser.list_dir(None)
    assert top["path"] == str(vol1) and top["parent"] is None
    sub = browser.list_dir(str(deep))
    assert sub["parent"] == str(vol1)  # 嵌套根内可向上导航


def test_accessible_empty_no_restriction(env):
    browser, root, _ = env  # accessible=()：本机开发无系统授权信息，不收紧
    assert browser.list_dir(str(root))["path"] == str(root)


def test_accessible_restriction(tmp_path, font_bytes):
    root = tmp_path / "vol1"
    sub = root / "sub"
    sub.mkdir(parents=True)
    (root / "A.ttf").write_bytes(font_bytes())
    (sub / "B.ttf").write_bytes(font_bytes(family="In Sub"))
    browser = Browser([root], BlobStore(tmp_path / "blobs"), accessible=[sub])
    # 授权集合取代白名单：未授权的根 → 范围外；授权的子目录 → 放行
    with pytest.raises(OutsideRoot):
        browser.list_dir(str(root))
    d = browser.list_dir(str(sub))
    assert [f["name"] for f in d["fonts"]] == ["B.ttf"]
    # 子目录的 parent 在授权范围外 → 不给上跳入口
    assert d["parent"] is None


def test_default_root_checks_accessible(tmp_path):
    root = tmp_path / "vol1"
    other = tmp_path / "other"
    root.mkdir()
    other.mkdir()
    browser = Browser([root], BlobStore(tmp_path / "blobs"), accessible=[other])
    # 有授权信息 → 授权集合取代白名单成为浏览根：缺省进 other，vol1 不可达
    d = browser.list_dir(None)
    assert d["path"] == str(other)
    with pytest.raises(OutsideRoot):
        browser.list_dir(str(root))


def test_permission_error_denied(env, monkeypatch):
    browser, root, _ = env
    import pathlib
    def deny(self):
        raise PermissionError(13, "Permission denied")
    monkeypatch.setattr(pathlib.Path, "iterdir", deny)
    with pytest.raises(AccessDenied):
        browser.list_dir(str(root))


def test_grants_provider_union(tmp_path, font_bytes):
    root = tmp_path / "vol1"
    sub = root / "sub"
    sub.mkdir(parents=True)
    (root / "A.ttf").write_bytes(font_bytes())
    browser = Browser([root], BlobStore(tmp_path / "blobs"),
                      grants_provider=lambda: [str(sub)])
    # 授权集合即浏览根（系统 ACL 是权威边界）：授权了 sub → 只能浏览 sub，
    # 白名单里的根反而不可达（应用内授权即时生效，免改配置）
    with pytest.raises(OutsideRoot):
        browser.list_dir(str(root))
    d = browser.list_dir(str(sub))
    assert d["parent"] is None  # 根不在边界内，不给上跳入口
    assert d["roots"] == [str(sub)]


def test_grants_provider_root(env):
    browser, root, _ = env
    browser.grants_provider = lambda: [str(root)]
    d = browser.list_dir(None)  # 缺省根过授权检查
    assert d["path"] == str(root)


def test_grants_provider_failure_degrades(env):
    """实时查询异常 → 降级到 env 启动快照（不把 500 抛给用户）。"""
    browser, root, _ = env
    browser.env_accessible = [root]  # 快照里有

    def broken():
        raise RuntimeError("socket down")

    browser.grants_provider = broken
    assert browser._bounds() == [root]  # 降级用快照
    assert browser.grants_available() is False


def test_revoked_grant_not_resurrected_by_env_snapshot(tmp_path):
    """0.3.3 真机事故：撤销授权后 env 启动快照仍含该路径，
    但实时查询是权威源——已撤销的目录绝不能靠快照复活。

    构造：白名单根 = allow；授权目录 = granted（撤销前）；现场实时查询为空。
    正确行为 = 授权边界为空、浏览根回退白名单 allow，granted 不出现。
    """
    allow, granted = tmp_path / "allow", tmp_path / "granted"
    allow.mkdir()
    granted.mkdir()
    browser = Browser([allow], BlobStore(tmp_path / "data" / "blobs"),
                      accessible=[granted])  # 启动快照里有 granted
    browser.grants_provider = lambda: []  # 实时查询：已被撤销

    assert browser._bounds() == []  # 不并 env 快照
    roots = browser.roots_display()
    assert str(granted) not in roots  # 撤销的目录没复活
    assert str(allow) in roots  # 退回白名单兜底
    assert browser.grants_available() is True


def test_env_only_paths_flags_stale_snapshot_entries(tmp_path):
    """env_only 只列实时授权里没有的快照路径（前端据此标注「重启后消失」）。"""
    root, extra = tmp_path / "vol1", tmp_path / "vol2"
    root.mkdir()
    extra.mkdir()
    browser = Browser([root], BlobStore(tmp_path / "data" / "blobs"),
                      accessible=[root, extra])
    browser.grants_provider = lambda: [str(root)]
    only = browser.env_only_paths()
    assert str(extra) in only and str(root) not in only


def test_grants_none_vs_empty(env):
    """None（查不到）→ 用快照兜底；[]（确实没授权）→ 授权为空，走白名单。"""
    browser, root, _ = env
    browser.env_accessible = [root]
    browser.grants_provider = lambda: None
    assert browser._bounds() == [root]
    assert browser.grants_available() is False

    browser.grants_provider = lambda: []
    assert browser._bounds() == []
    assert browser.grants_available() is True
