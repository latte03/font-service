"""管理面 HTTP 行为：browse 全端点 token 门槛、路径白名单、发布流转与只读承诺。"""


def auth(client):
    return {"Authorization": f"Bearer {client.token}"}


def test_browse_requires_token(svc):
    p = str(svc.vol1 / "A.ttf")
    assert svc.get("/api/v1/browse").status_code == 401
    assert svc.get(f"/api/v1/browse?path={p}").status_code == 401
    assert svc.get(f"/api/v1/browse/meta?path={p}").status_code == 401
    assert svc.get(f"/api/v1/browse/file?path={p}").status_code == 401
    assert svc.post("/api/v1/browse/publish", json={"paths": []}).status_code == 401


def test_browse_list_and_escape(svc, font_bytes):
    (svc.vol1 / "sub").mkdir()
    (svc.vol1 / "A.ttf").write_bytes(font_bytes(family="Nas Font"))
    r = svc.get("/api/v1/browse", headers=auth(svc))  # 缺省 = 第一个根
    assert r.status_code == 200
    body = r.json()
    assert body["path"] == str(svc.vol1)
    assert [d["name"] for d in body["dirs"]] == ["sub"]
    assert body["fonts"][0]["name"] == "A.ttf"
    assert body["fonts"][0]["published"] is False

    # 逃逸拒绝：越界绝对路径 / 相对路径
    outside = svc.vol1.parent / "outside"
    outside.mkdir()
    r = svc.get(f"/api/v1/browse?path={outside}", headers=auth(svc))
    assert r.status_code == 403 and r.json()["code"] == "outside_root"
    assert svc.get("/api/v1/browse?path=sub", headers=auth(svc)).status_code == 403


def test_browse_meta_and_file(svc, font_bytes):
    f = svc.vol1 / "A.ttf"
    f.write_bytes(font_bytes(family="Nas Font", weight=700))
    r = svc.get(f"/api/v1/browse/meta?path={f}", headers=auth(svc))
    assert r.status_code == 200
    meta = r.json()
    assert meta["family"] == "Nas Font" and meta["weight"] == 700

    r = svc.get(f"/api/v1/browse/file?path={f}", headers=auth(svc))
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("font/ttf")
    assert "no-store" in r.headers["cache-control"]
    assert r.content == f.read_bytes()

    txt = svc.vol1 / "n.txt"
    txt.write_bytes(b"x")
    assert svc.get(f"/api/v1/browse/file?path={txt}",
                   headers=auth(svc)).status_code == 403


def test_publish_flow(svc, font_bytes):
    f = svc.vol1 / "A.ttf"
    data = font_bytes(family="Nas Font")
    f.write_bytes(data)

    r = svc.post("/api/v1/browse/publish",
                 json={"paths": [str(f)]}, headers=auth(svc))
    assert r.status_code == 200
    assert r.json()["stats"]["families_created"] == 1

    # 进入服务面
    fams = svc.get("/api/v1/fonts").json()["families"]
    assert [x["name"] for x in fams] == ["Nas Font"]

    # 只读承诺：源文件原样
    assert f.read_bytes() == data

    # published 徽标翻转（内容寻址判定）
    body = svc.get("/api/v1/browse", headers=auth(svc)).json()
    assert body["fonts"][0]["published"] is True

    # 重复发布 → 去重命中
    r = svc.post("/api/v1/browse/publish",
                 json={"paths": [str(f)]}, headers=auth(svc))
    assert r.json()["stats"]["blobs_deduped"] == 1
    assert r.json()["stats"]["families_created"] == 0


def test_publish_batch_atomic(svc, font_bytes):
    good = svc.vol1 / "G.ttf"
    good.write_bytes(font_bytes(family="Good"))
    bad = svc.vol1 / "B.ttf"
    bad.write_bytes(b"junk")
    r = svc.post("/api/v1/browse/publish",
                 json={"paths": [str(good), str(bad)]}, headers=auth(svc))
    assert r.status_code == 422  # 任一坏文件整批不入（add_fonts 原子语义）
    assert svc.get("/api/v1/fonts").json()["families"] == []
    assert good.exists() and bad.exists()  # 源文件不动


def test_publish_bad_body(svc):
    r = svc.post("/api/v1/browse/publish",
                 json={"paths": "nope"}, headers=auth(svc))
    assert r.status_code == 400 and r.json()["code"] == "bad_request"


def test_browse_auth_endpoints(svc):
    # 开发环境（无 socket/token）→ granted 空
    r = svc.get("/api/v1/browse/auth", headers=auth(svc))
    assert r.status_code == 200 and r.json()["granted"] == []
    assert svc.get("/api/v1/browse/auth").status_code == 401
    assert svc.post("/api/v1/browse/auth/refresh").status_code == 401
    # 注入 fnOS 授权（模拟应用内授权完成）
    svc.app.state.svc.fnos.shared_folders = lambda refresh=False: ["/vol1"]
    r = svc.post("/api/v1/browse/auth/refresh", headers=auth(svc))
    assert r.json()["granted"] == ["/vol1"]
    r = svc.get("/api/v1/browse/auth", headers=auth(svc))
    assert r.json()["granted"] == ["/vol1"]


def test_auth_refresh_shape_matches_auth_get(svc):
    """refresh 与 GET /auth 返回同形：前端 refreshAuth 直接消费 roots 字段，
    缺 roots 会让授权回调把它覆盖成 undefined 而白屏（0.3.1 真机事故）。"""
    svc.app.state.svc.fnos.shared_folders = lambda refresh=False: ["/vol1"]
    r = svc.post("/api/v1/browse/auth/refresh", headers=auth(svc))
    assert r.status_code == 200
    body = r.json()
    # 与 GET /auth 同键同型
    get_body = svc.get("/api/v1/browse/auth", headers=auth(svc)).json()
    assert set(body.keys()) == set(get_body.keys())
    assert isinstance(body["roots"], list) and body["roots"]
    assert isinstance(body["granted"], list)
    assert isinstance(body["env_accessible"], list)
    # 授权后 roots 收敛为授权集合（含假 NAS 浏览根；分隔符平台无关比较）
    norm = lambda s: s.replace("\\", "/")
    assert any(norm(str(svc.vol1)) in norm(p) for p in body["roots"])


def test_auth_revoke_success(svc):
    """取消授权：代调 fnOS 删除接口 → 返回同形状态 + 根集合即时收敛。"""
    granted = [str(svc.vol1)]
    calls = []

    def fake_del(path):
        calls.append(path)
        granted.clear()
        return True, "已取消授权"

    svc.app.state.svc.fnos.shared_folders = lambda refresh=False: list(granted)
    svc.app.state.svc.fnos.del_shared_folder = fake_del
    r = svc.post("/api/v1/browse/auth/revoke",
                 json={"path": str(svc.vol1)}, headers=auth(svc))
    assert r.status_code == 200
    body = r.json()
    assert calls == [str(svc.vol1)]
    assert isinstance(body["roots"], list) and isinstance(body["granted"], list)
    # 撤销后该目录不再出现在 roots（无 env 授权，回退白名单兜底）
    norm = lambda s: s.replace("\\", "/").rstrip("/")
    assert not any(norm(p) == norm(str(svc.vol1)) for p in body["granted"])
    assert "still_root" in body and "msg" in body


def test_auth_revoke_shrinks_roots_immediately(svc, tmp_path):
    """撤销后 roots 立即收缩——env 启动快照不参与（0.3.3 真机事故的回归测试）。

    授权目录用独立路径（不能等于白名单兜底根，否则回退后又看到它）。
    """
    granted_dir = tmp_path / "granted"
    granted_dir.mkdir()
    svc.app.state.svc.fnos.del_shared_folder = lambda path: (True, "已取消授权")
    svc.app.state.svc.fnos.shared_folders = lambda refresh=False: []
    svc.app.state.svc.fnos.shared_folders_or_none = lambda refresh=False: []
    svc.app.state.svc.browser.grants_provider = lambda: []
    # 进程启动快照仍含该目录（运行期撤销不会更新 env）
    svc.app.state.svc.browser.env_accessible = [granted_dir]
    r = svc.post("/api/v1/browse/auth/revoke",
                 json={"path": str(granted_dir)}, headers=auth(svc))
    assert r.status_code == 200
    body = r.json()
    norm = lambda s: s.replace("\\", "/").rstrip("/")
    # 已撤销的目录不得靠 env 快照复活
    assert not any(norm(p) == norm(str(granted_dir)) for p in body["roots"])
    assert body["still_root"] is False
    assert body["live"] is True
    # 且它被标为 env_only（前端可解释来源）
    assert str(granted_dir) in body["env_only"]


def test_auth_revoke_still_root_only_when_live_query_down(svc, tmp_path):
    """实时查询不可用（None）→ 降级用 env 快照，此时撤销后仍可能是根，前端提示重启。"""
    granted_dir = tmp_path / "granted"
    granted_dir.mkdir()
    svc.app.state.svc.fnos.del_shared_folder = lambda path: (True, "已取消授权")
    svc.app.state.svc.fnos.shared_folders_or_none = lambda refresh=False: None
    svc.app.state.svc.browser.grants_provider = lambda: None  # 查询不可用
    svc.app.state.svc.browser.env_accessible = [granted_dir]  # 快照兜底
    r = svc.post("/api/v1/browse/auth/revoke",
                 json={"path": str(granted_dir)}, headers=auth(svc))
    assert r.status_code == 200
    body = r.json()
    assert body["still_root"] is True
    assert body["live"] is False
    # 查询不可用时无法判定哪些是快照残留，env_only 保守为空（前端靠 live=false 提示）


def test_auth_revoke_failures(svc):
    """token 门槛 + 坏 body + fnOS 拒绝时的 400 提示。"""
    assert svc.post("/api/v1/browse/auth/revoke",
                    json={"path": "/vol1"}).status_code == 401
    svc.app.state.svc.fnos.del_shared_folder = lambda path: (False, "仅管理员可进行此操作")
    assert svc.post("/api/v1/browse/auth/revoke", json={},
                    headers=auth(svc)).status_code == 400
    assert svc.post("/api/v1/browse/auth/revoke", json={"path": ""},
                    headers=auth(svc)).status_code == 400
    r = svc.post("/api/v1/browse/auth/revoke", json={"path": "/vol1"},
                 headers=auth(svc))
    assert r.status_code == 400 and "管理员" in r.json()["message"]


def test_publish_after_grant(svc, font_bytes):
    """应用内授权完成后（grants 含根），发布立即可用。"""
    f = svc.vol1 / "A.ttf"
    f.write_bytes(font_bytes(family="Granted Font"))
    svc.app.state.svc.fnos.shared_folders = lambda refresh=False: [str(svc.vol1)]
    r = svc.post("/api/v1/browse/publish",
                 json={"paths": [str(f)]}, headers=auth(svc))
    assert r.status_code == 200
    assert r.json()["stats"]["families_created"] == 1
