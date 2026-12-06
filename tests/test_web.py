"""HTTP 行为：鉴权、CSS、文件下发（ETag/304/CORS）、删除、视图、契约细节。"""

from tests.conftest import upload


def test_healthz(svc):
    r = svc.get("/healthz")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["families"] == 0 and body["faces"] == 0


def test_auth_check(svc):
    r = svc.get("/api/v1/auth/check",
                headers={"Authorization": f"Bearer {svc.token}"})
    assert r.status_code == 200 and r.json() == {"valid": True}
    assert svc.get("/api/v1/auth/check").status_code == 401
    r = svc.get("/api/v1/auth/check", headers={"Authorization": "Bearer wrong"})
    assert r.status_code == 401


def test_upload_requires_token(svc, font_bytes):
    r = svc.post("/api/v1/fonts", files={"files": ("a.ttf", font_bytes(), "font/ttf")})
    assert r.status_code == 401
    assert r.json()["code"] == "unauthorized"


def test_upload_and_list(svc, font_bytes):
    r = upload(svc, ("a.ttf", font_bytes(weight=400)),
               ("b.ttf", font_bytes(weight=700)))
    assert r.status_code == 200
    assert r.json()["stats"]["faces_added"] == 2
    r = svc.get("/api/v1/fonts")
    fams = r.json()["families"]
    assert len(fams) == 1 and len(fams[0]["faces"]) == 2
    # 家族详情与 manifest 同形
    assert svc.get("/api/v1/fonts/test-sans").status_code == 200
    assert svc.get("/api/v1/manifest").json() == r.json()


def test_upload_invalid_font_422(svc):
    r = upload(svc, ("junk.ttf", b"definitely not a font"))
    assert r.status_code == 422
    assert r.json()["code"] == "invalid_font"


def test_css(svc, font_bytes):
    upload(svc, ("a.ttf", font_bytes(weight=400)),
           ("b.ttf", font_bytes(weight=700)))
    r = svc.get("/css?family=Test+Sans")
    assert r.status_code == 200
    assert "@font-face" in r.text
    assert "url('/file/test-sans/400-normal')" in r.text
    assert r.headers["access-control-allow-origin"] == "*"

    # 轴过滤 + base 前缀 + display
    r = svc.get("/css?family=Test+Sans:wght@700&display=block&base=/fontsrv")
    assert "url('/fontsrv/file/test-sans/700-normal')" in r.text
    assert "font-display: block" in r.text
    assert "font-weight: 700" in r.text
    assert "400" not in [ln for ln in r.text.splitlines()
                         if "font-weight" in ln][0]

    # 本地化名与大小写不敏感
    assert svc.get("/css?family=test%20sans").status_code == 200

    # 未知家族 → 404
    assert svc.get("/css?family=Nope").status_code == 404


def test_file_serving(svc, font_bytes):
    data = font_bytes()
    upload(svc, ("a.ttf", data))
    r = svc.get("/file/test-sans/400-normal")
    assert r.status_code == 200
    assert r.content == data
    assert "immutable" in r.headers["cache-control"]
    assert r.headers["access-control-allow-origin"] == "*"
    etag = r.headers["etag"]
    assert svc.get("/file/test-sans/400-normal",
                   headers={"If-None-Match": etag}).status_code == 304

    # raw 端点按哈希精确取
    sha = etag.strip('"')
    raw = svc.get(f"/file/raw/{sha}")
    assert raw.status_code == 200 and raw.content == data

    # 白名单：异常 face / 坏 sha / 未知格式 → 404
    assert svc.get("/file/test-sans/not-a-face").status_code == 404
    assert svc.get("/file/raw/zzzz").status_code == 404
    assert svc.get("/file/test-sans/400-normal?format=exe").status_code == 404
    assert svc.get("/file/nope/400-normal").status_code == 404


def test_head_and_conditional_get(svc, font_bytes):
    """HEAD 显式可用（FastAPI 不自动加），ETag 取自响应后条件 GET 必须 304。"""
    upload(svc, ("a.ttf", font_bytes()))
    r = svc.head("/file/test-sans/400-normal")
    assert r.status_code == 200
    assert r.headers["etag"]
    r2 = svc.get("/file/test-sans/400-normal",
                 headers={"If-None-Match": r.headers["etag"]})
    assert r2.status_code == 304


def test_delete_via_api(svc, font_bytes):
    upload(svc, ("a.ttf", font_bytes()))
    sha = svc.get("/api/v1/fonts/test-sans").json()["faces"][0]["sha256"]
    r = svc.delete("/api/v1/fonts/test-sans",
                   headers={"Authorization": f"Bearer {svc.token}"})
    assert r.status_code == 200
    assert svc.get("/api/v1/fonts").json()["families"] == []
    assert svc.get(f"/file/raw/{sha}").status_code == 404  # blob 已 gc


def test_delete_requires_token(svc):
    assert svc.delete("/api/v1/fonts/test-sans").status_code == 401


def test_mount_view_built(svc, font_bytes):
    upload(svc, ("a.ttf", font_bytes()))
    view = (svc.settings.data_dir / "share" / "fonts" / "families"
            / "test-sans" / "400-normal.ttf")
    assert view.exists()  # Windows 无符号链接权限时是复制，同样存在


def test_service_url_written(svc):
    assert svc.settings.url_file.read_text(encoding="utf-8").strip() \
        == "http://127.0.0.1:9480"


def test_ui_served(svc):
    r = svc.get("/")
    assert r.status_code == 200
    assert "飞牛字体服务" in r.text


def test_gateway_prefix_served(svc, font_bytes):
    """统一网关镜像：/app/font-service/* 与根路径同形（桌面入口走网关）。"""
    upload(svc, ("a.ttf", font_bytes()))
    gw = "/app/font-service"
    assert svc.get(f"{gw}/healthz").json() == svc.get("/healthz").json()
    r = svc.get(f"{gw}/api/v1/fonts")
    assert r.status_code == 200
    assert [f["name"] for f in r.json()["families"]] == ["Test Sans"]
    assert "飞牛字体服务" in svc.get(f"{gw}/").text
    # 前缀下 CSS/文件同样可用
    assert svc.get(f"{gw}/css?family=Test+Sans").status_code == 200
    assert svc.get(f"{gw}/file/test-sans/400-normal").status_code == 200


def test_gateway_no_slash_redirects(svc):
    """桌面入口加载 /app/font-service（无尾斜杠）→ 307 到带斜杠 UI。"""
    r = svc.get("/app/font-service", follow_redirects=False)
    assert r.status_code == 307
    assert r.headers["location"].endswith("/app/font-service/")
    assert "飞牛字体服务" in svc.get("/app/font-service").text
