"""目录域逻辑：去重、分组、覆盖、gc、reconcile、优选格式。"""

import pytest

from font_service.errors import NotFound


@pytest.fixture
def catalog(svc):
    return svc.app.state.svc.catalog


def test_content_dedupe(catalog, font_bytes):
    data = font_bytes()
    r1 = catalog.add_fonts([(data, "a.ttf")])
    r2 = catalog.add_fonts([(data, "b.ttf")])
    assert r1["stats"]["blobs_deduped"] == 0
    assert r2["stats"]["blobs_deduped"] == 1
    fams = catalog.list_families()
    assert len(fams) == 1
    assert len(fams[0].faces) == 1  # 同字面重新上传 → 覆盖，不加面


def test_same_family_groups_faces(catalog, font_bytes):
    catalog.add_fonts([(font_bytes(weight=400), "r.ttf"),
                       (font_bytes(weight=700), "b.ttf")])
    fams = catalog.list_families()
    assert len(fams) == 1
    assert {(f.weight, f.italic) for f in fams[0].faces} == {
        (400, False), (700, False)}


def test_delete_gc(catalog, font_bytes):
    catalog.add_fonts([(font_bytes(), "a.ttf")])
    sha = catalog.list_families()[0].faces[0].blob_sha
    assert catalog.blobs.exists(sha)
    catalog.delete_family("test-sans")
    assert catalog.list_families() == []
    assert not catalog.blobs.exists(sha)  # 零引用 blob 从磁盘消失


def test_reconcile_marks_broken(catalog, font_bytes):
    catalog.add_fonts([(font_bytes(), "a.ttf")])
    face = catalog.list_families()[0].faces[0]
    catalog.blobs.delete(face.blob_sha)  # 模拟 blob 丢失
    report = catalog.reconcile()
    assert report["faces_marked"] == 1
    fam = catalog.family("test-sans")
    assert fam.faces[0].broken is True
    with pytest.raises(NotFound):
        catalog.pick_face("test-sans", 400, False)  # broken 不参与服务


def test_pick_prefers_woff2(catalog, font_bytes):
    catalog.add_fonts([(font_bytes(), "a.ttf"),
                       (font_bytes(flavor="woff2"), "a.woff2")])
    _, face = catalog.pick_face("test-sans", 400, False)
    assert face.format == "woff2"
    _, face = catalog.pick_face("test-sans", 400, False, fmt="ttf")
    assert face.format == "ttf"
    with pytest.raises(NotFound):
        catalog.pick_face("test-sans", 400, False, fmt="otf")


def test_find_by_name(catalog, font_bytes):
    catalog.add_fonts([(font_bytes(), "a.ttf")])
    assert catalog.find_by_name("Test Sans").slug == "test-sans"
    assert catalog.find_by_name("test sans").slug == "test-sans"
    assert catalog.find_by_name("Nope") is None
