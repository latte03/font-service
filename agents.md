# font-service · 开发约定

NAS 集中字体仓库：字体上传一次、SHA-256 全局去重，消费端经 `FONT_SERVICE_URL`
或目录挂载引用同一份字体。产品设计（契约的正文）在
[docs/product-design.md](docs/product-design.md)，**契约改动必须同步设计文档并加变更记录**。

## 开发原则（改代码前先读）

1. **模块化，单一事实来源**：事实只有两处——`blobs/`（字节）和 `fonts.db`（元数据）。
   挂载视图 `share/fonts/` 与 CSS 是**派生数据**，必须可随时重建（`reconcile()` +
   `rebuild_view()`），任何模块不得把它们当输入来源。
2. **低耦合高内聚，按层分家**：
   - `web/` 只做协议转换（HTTP ↔ dict），**不写业务规则**；
   - `catalog.py` 是唯一的业务入口（增删查、去重计数、gc），web 与测试都走它；
   - `catalog` 不 import 任何 web/fastapi 模块——依赖方向永远是 web → 领域，反向禁止。
3. **优雅而不过度设计**：
   - 一个概念一个模块，模块内聚于单一职责；不为 P1/P2（子集化、统计）
     提前建抽象，落地的那天再建；
   - 标准库优先（sqlite3、hashlib、secrets、hmac），框架只用 FastAPI/uvicorn/fontTools；
   - 前端**构建链（2026-11-14 用户拍板）**：React 19 + Vite + beUI（shadcn 注册表，
     组件源码 vendor 进 `frontend/src/components/motion/`）+ Tailwind 4 + Motion；
     源码在 `frontend/`，`npm run build` 产物落 `src/font_service/web/static/`
     **随 git 提交**——fpk 打包走 git 载荷，NAS 零 node 依赖，依旧无 CDN；
     node_modules 不进仓库；
   - 布局形态（v0.14 定稿）：底部 **beUI Dock** 导航（3 视图）+ 顶栏品牌/状态条 +
     内容全宽；字体管理 = beUI FileTree（授权目录树，懒展开）+ ProjectFolder 目录卡
     （previews 扇形，懒取子层）+ 字体 specimen 卡片墙 + 右侧预览抽屉；
     弹窗统一 **MorphingModal（placement=center）**；壳 `h-screen` 页面级不滚
     （唯一滚动条在主内容区），dock 纯浮动不给内容让位；
   - 动画口径：UI 动效 ≤300ms；**CSS keyframe 动画只用 transform 不用 opacity**
     （截图管线/webview 会把 opacity 动画合成层重置回初始帧）；Motion 的 JS 驱动
     动画结算后落 inline style，可用；beUI 弹层（modal）在此 webview 有退出动画
     不结算的案例——关闭后延时强制卸载兜底（AuthGate 已实现，新弹层照抄）；
   - 拒绝的诱惑：ORM、迁移框架、消息队列、pydantic response model、通用插件机制。
4. **契约即安全边界**（设计文档 §5.6/§8/§10 的口径，代码必须执行）：
   - 路由参数白名单校验：face `^\d{3,4}-(normal|italic)$`、raw 只收 hex sha256；
   - 写操作一律过 `TokenAuth`（hmac.compare_digest）；读、CSS、文件开放；
   - 文件响应带 immutable 缓存 + 内容哈希 ETag + `ACAO: *`；CSS 带 `ACAO: *`；
   - blob 落盘先写 `.tmp` 再 rename，半写不留脏数据。

## 目录结构

| 路径 | 职责 |
| --- | --- |
| `src/font_service/config.py` | 环境变量 → `Settings`（数据目录、token、端口、浏览根白名单） |
| `src/font_service/db.py` | SQLite 单连接 + 串行锁，WAL，schema 初始化 |
| `src/font_service/blobstore.py` | SHA-256 内容寻址存储（去重的物理层） |
| `src/font_service/fontmeta.py` | fontTools 解析：家族/本地化名/字重/斜体/格式、slug |
| `src/font_service/catalog.py` | 业务入口：上传分组、覆盖、删除+gc、查询、reconcile |
| `src/font_service/browser.py` | 管理面（M2）：浏览根白名单/realpath 防逃逸/目录扫描/发布取数，路径安全单点 |
| `src/font_service/mountview.py` | 挂载视图重建（相对符号链接，无权限时退化复制） |
| `src/font_service/auth.py` | 写操作 token（生成/校验） |
| `src/font_service/web/common.py` | `AppState`（组件装配点）+ FastAPI 依赖 |
| `src/font_service/web/routes_*.py` | 四张面：REST `/api/v1`、管理面 `/api/v1/browse`、CSS `/css`、文件 `/file` |
| `src/font_service/web/app.py` | `create_app`：装配、reconcile、service-url、静态 UI |
| `src/font_service/web/static/` | **构建产物**（勿手改）——`frontend/` npm run build 输出，随 git 提交 |
| `frontend/` | 管理 UI 源码（React+Vite+beUI+Tailwind4，无 CDN） |
| `tests/` | pytest：用 fontTools FontBuilder 现场生成真字体 |

## 命令（Windows 开发机）

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
.venv/Scripts/python -m pytest -q                     # 全量测试
.venv/Scripts/python -m font_service                  # 本地起服务（默认 9480）
curl -s http://127.0.0.1:9480/healthz                 # 健康检查
cd frontend && npm install && npm run build           # UI 改动后重建（产物进 static/）
```

环境变量：`FONT_SERVICE_DATA_DIR`（默认 `./data`）、`FONT_SERVICE_PORT`（默认 9480）、
`FONT_SERVICE_ETC_DIR`、`FONT_SERVICE_URL_FILE`、`FONT_SERVICE_LOG_LEVEL`、
`FONT_SERVICE_BROWSE_ROOTS`（管理面浏览根白名单，pathsep 分隔，默认 `/vol1`）。

## 平台差异

- **Windows 开发机**：符号链接可能无权限——`mountview` 已退化复制，属预期；
  路径一律 `pathlib`，shell 脚本保持 ASCII（PS 5.1 陷阱）。
- **NAS（目标环境）**：数据目录 = `$TRIM_PKGVAR`（`@appdata`），token = `$TRIM_PKGETC`；
  fpk 打包（`apps/font-service/`、PORT_RE 对账、icon.py）走 `../fpk/` 管线，见设计文档 §11。

## 交付自检

- [ ] `pytest -q` 全绿；
- [ ] UI 有改动：`cd frontend && npm run build` 产物已提交（static/ 与 frontend/ 同步）；
- [ ] 新增/修改的接口与设计文档 §8 一致（路径、鉴权列、缓存头、CORS）；
- [ ] 管理面新端点：token + 路径白名单 + 扩展名白名单三件套齐全（browser.py 单点）；
- [ ] 同一文件重复上传仍是单个 blob（去重不回退）；
- [ ] 删除家族后零引用 blob 从磁盘消失（gc 不回退）；
- [ ] 发布不改源文件（只读承诺）；
- [ ] UI 改动手工过一遍四页（列表/上传/详情/字体管理：导航+预览+发布）。
