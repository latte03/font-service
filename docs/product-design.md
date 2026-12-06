# 飞牛字体服务（font-service）· 产品设计文档

版本 v0.14 · 2026-11-14 · 状态：M2 已实现并装机迭代中（0.3.0 待装机：网关接入 + 应用内授权 + Dock 新 UI）

---

## 1. 一句话定位

NAS 上的集中字体仓库：字体上传一次、全局去重存储，各应用经环境变量
`FONT_SERVICE_URL` 或目录挂载引用同一份字体，从而把字体从各应用的包/镜像中剔除。

## 2. 背景与问题

- 字体文件天然**体积大、重复率高**：CJK 字体单字重 OTF 约 15–25 MB，一个家族
  （多字重）轻松上百 MB；思源黑体/宋体这类常用家族几乎是笔记、渲染类服务的标配。
- 现状是每个服务各自捆绑：Docker 镜像里塞一份、fpk 包里塞一份，同一份字体在
  NAS 上存在多份，白白消耗存储，也让包/镜像持续膨胀。
- 字体还带来打包维护负担：上游升级要跟着打包侧走。

## 3. 目标与非目标

### 目标

1. **单一存储**：同一字体文件（按内容 SHA-256 判同）在 NAS 上只存一份。
2. **减小打包体积**：消费端把捆绑字体剔除后仍能正常渲染；节省量可实测度量。
3. **环境变量契约**：消费端只需拿到 `FONT_SERVICE_URL` 一个环境变量即可完成接入。
4. **三种接入姿势全覆盖**：浏览器渲染（CSS API）、服务端渲染（文件 API）、
   本机渲染（目录挂载），不改代码或改一行。
5. **以 fpk 原生应用形态发布**：进应用中心，可启停、可升级、`@appdata` 数据保留。

### 非目标

- 不做字体编辑/设计工具，不做字形级别的可视化编辑。
- 不做在线字体商店、不做字体源抓取。
- 不内置「全量开源字体大包」；按需上传，不做推荐库/一键导入。
- 不设 license 合规要求（产品决定：不标记、不审核，字体来源由上传者自行负责）。
- 不解决 PC/移动端本机的字体分发（那是客户端侧的事，M3 只做管理入口）。

## 4. 核心概念

| 概念 | 定义 |
| --- | --- |
| 字体家族（family） | 一个可引用的排版家族，如 `Noto Sans SC`；有唯一 slug（`noto-sans-sc`） |
| 字面（face） | 家族下的一组「字重 × 斜体 × 格式」，如 `700-normal.woff2` |
| blob | 内容寻址的原始文件，路径 `blobs/<aa>/<sha256>`，全局去重的最小单位 |
| 挂载视图 | 面向 fontconfig 的目录树 `share/fonts/families/<slug>/<face>.<ext>` |
| 消费端 | 任何拿到 `FONT_SERVICE_URL` 或挂载了 share/fonts 的应用（fpk / Docker / 浏览器页面） |
| 用途登记 | 消费端向服务上报自身标识（P1），用于用量统计与「谁还在用这个字体」 |

## 5. 消费端接入契约（核心）

### 5.1 环境变量

| 变量 | 必填 | 语义 |
| --- | --- | --- |
| `FONT_SERVICE_URL` | 是 | 服务根地址，如 `http://127.0.0.1:9480`；消费端拼出 `/css`、`/file`、`/api/v1/*` |
| `FONT_SERVICE_TOKEN` | 否 | 写操作（上传/删除/改元数据）鉴权；读与 CSS 不需要 |
| `FONT_SERVICE_DIR` | 否 | 挂载模式路径，指向 `share/fonts`（供 fontconfig 类应用直接指向） |

约定：

- **同宿主 fpk 消费端**用 `http://127.0.0.1:<port>`；
- **Docker 消费端**容器内 127.0.0.1 不通宿主，必须用宿主地址
  （`http://<NAS 局域网 IP>:<port>` 或 compose 里 `extra_hosts: host-gateway` + 宿主地址）；
- **浏览器页面**（内网）直接 `<link href="${FONT_SERVICE_URL}/css?family=...">`；
  CSS 内的字体 URL 走根相对路径 + `base` 前缀参数，跟随承载 CSS 的域——
  外网穿透场景由消费端回源代理承载，见 §5.6。

### 5.2 服务发现

fnOS 没有跨应用服务发现机制，采用三层兜底：

1. **默认端口约定**：默认 `9480`（避开 3000/3001/8080 等高冲突口；安装时 `checkport` 校验）。
2. **service-url 文件**：font-service 启动时把最终地址写到
   `$TRIM_PKGVAR/service-url`（即 `@appdata/font-service/service-url`）；
   消费端 bootstrap.sh 尽力读取，读不到（包用户隔离）就落到第 3 层。
3. **消费端可覆盖**：消费端向导提供 `font_service_url` 字段（默认
   `http://127.0.0.1:9480`），落进消费端自己的 env。

### 5.3 接入模式矩阵

| 消费端形态 | 接入方式 | 改造成本 | 适用 |
| --- | --- | --- | --- |
| 浏览器端 Web UI | `<link rel=stylesheet href="$FONT_SERVICE_URL/css?family=...">` | 一行 | 页面内文字渲染 |
| 服务端 PDF/图片渲染 | 启动时 `GET /api/v1/fonts` → 按需 `GET /file/...` 下载到本地缓存并注册 | 低 | reportlab / canvas / puppeteer 类 |
| fontconfig 类应用 | 把 `FONT_SERVICE_DIR`（或直接 `share/fonts`）挂到容器的 `/usr/share/fonts/extra:ro`，或 `FONTCONFIG_FILE` 指向追加路径 | 近零 | LibreOffice 类、代码渲染、matplotlib |
| 需要精确字节的库 | `GET /file/raw/<sha256>` | 低 | 按哈希缓存、校验一致性 |

### 5.4 fpk 消费端改造清单

在 `../fpk/apps/<consumer>/` 侧：

1. `app.sh` 剔除清单加上字体目录/文件（payload 里不再带字体）；
2. 依赖口径二选一：
   - **软依赖（推荐）**：不声明 `install_dep_apps`；bootstrap 里探测
     `FONT_SERVICE_URL`（service-url 文件 → 默认端口），探测失败则
     向 `TRIM_TEMP_LOGFILE` 写警告并继续（字体回退系统默认，不崩）；
   - **强依赖**：`install_dep_apps` 声明 font-service 保证安装顺序——注意
     [实测口径] 带 `install_dep_apps` 的包会被判「含依赖变更」，PC 侧
     `trim-cli app install-fpk` 拒装，只能走应用中心 UI 上传升级。
3. `runtime.sh` 统一 `export FONT_SERVICE_URL=...`（env 单一来源）；
4. 用途登记：启动后向 `POST /api/v1/consumers` 报一次 `{name, kind}`（P1 起生效，失败静默）。

### 5.5 Docker 消费端改造清单

```yaml
environment:
  FONT_SERVICE_URL: http://<NAS 局域网 IP>:9480   # 不能写 127.0.0.1
# 挂载模式（可选，fontconfig 类应用）：
volumes:
  - /vol1/@appdata/font-service/share/fonts:/usr/share/fonts/extra:ro
```

镜像侧把捆绑字体删掉；fontconfig 挂载首次生效建议 `fc-cache -f`。

### 5.6 外网穿透场景（应用可及、字体服务不可及）

应用被隧道穿透到外网、而 font-service 没有穿透时，分两种结局：

**不受影响**——渲染发生在 NAS 上：

- 文件 API（服务端渲染）：消费端进程仍在 NAS，走 `127.0.0.1:9480` 取字体；
- 目录挂载（fontconfig）：字体文件就在 NAS 本地。

**会失败**——渲染发生在访客浏览器（CSS API）：访客浏览器拿到的
`FONT_SERVICE_URL` 是 LAN 地址，外网不可达；页面若经 https 隧道，明文
http 字体还会被浏览器按混合内容拦截。

**推荐解法（契约的一部分）：消费端回源代理 + CSS base 前缀**

CSS API 支持 `base` 参数：`/css?family=...&base=/fontsrv` 会让 CSS 内的字体
URL 变成 `url(/fontsrv/file/...)`，跟随承载 CSS 的域与路径。被穿透的消费端
在自己 origin 下加一个**只透传读面**的反代 location：

```nginx
# 只透传读面（css/css2/file/subset）；api/ 管理面绝不透传，管理走 LAN 直连
location ~ ^/fontsrv/(css2?|file|subset)(/|$) {
    limit_except GET HEAD { deny all; }
    rewrite ^/fontsrv/(.*)$ /$1 break;
    proxy_pass http://127.0.0.1:9480;    # 上游写死，绝不取自请求参数
}
```

页面引用：`<link rel="stylesheet" href="/fontsrv/css?family=...&base=/fontsrv">`。
浏览器全程只访问消费端自己的域，隧道只透传消费端一个服务：

- 无混合内容问题（同域同协议）；
- 字体响应仍带 immutable 缓存头，访客首次加载后命中浏览器缓存，隧道流量是一次性的；
- 子集化（P1）可进一步压缩外网流量。

**反代安全要点**（透传面 = 外网攻击面）：

- 暴露面收敛：只透传读路径；上传/删除/stats/manifest 管理面留在 LAN；
- 上游地址写死在配置里——一旦从请求参数/头部取上游就是 SSRF/开放代理；
- 方法限 GET/HEAD，堵死借道写操作；
- 服务端路由参数严格白名单（face 形如 `400-normal`、raw 只收 hex sha256），
  异常路径 404，无路径穿越面；
- 字体本就是公开读内容，与应用对外可见的页面一致，无新增信息泄露；
  token 不经隧道下发（写操作不走代理）。

**备选**：

1. 给 font-service 单独开一条隧道——零改动，但多占一个出口；
2. 接受外网访客回退系统字体（消费端 `font-family` 栈兜底，内网用户不受影响）。

## 6. 功能需求

| 级别 | 功能 | 说明 |
| --- | --- | --- |
| P0 | 上传与管理 | Web UI 上传（多文件）→ 自动解析家族/字重/斜体（fontTools 读 name/OS2 表）；改标签；删除（引用计数归零才真删 blob） |
| P0 | 全局去重 | SHA-256 内容寻址；重复上传只加元数据引用，不占新空间 |
| P0 | CSS API | Google Fonts 风格 `/css` `/css2?family=...&display=swap`，`immutable` 缓存头；内含字体 URL 用根相对路径（§5.6） |
| P0 | 文件下发 | `/file/{slug}/{face}`（自动选最优格式）与 `/file/raw/{sha256}`，ETag=内容哈希 |
| P0 | 目录挂载视图 | `share/fonts/families/<slug>/<face>.<ext>`，相对符号链接指向 blobs（同卷生效；跨卷启动对账退化为硬链接/复制） |
| P0 | 环境变量契约 | §5 全套 + 契约文档定稿（本文档 §5 即契约正文） |
| P0 | token 门槛交互 | 打开页面即弹出验证（可「只读浏览」跳过为只读模式）；写操作 401 自动重弹；详情页可删除家族；`GET /api/v1/auth/check` 供门槛校验 |
| P0 | 字体管理（M2a+M2c，已实现） | 浏览 NAS 目录（浏览根白名单内，realpath 防逃逸）→ FontFace API 临时预览 → 显式「发布」复制入库进服务面；管理面全部端点 token；源文件只读；压缩包（M2b）顺延 |
| P1 | 用途登记与统计 | 消费端心跳；`GET /api/v1/stats` 报去重节省、命中、消费端清单 |
| P1 | 写鉴权 | 安装时生成 token 落 `$TRIM_PKGETC`，UI 可查看/轮换 |
| P1 | 子集化 | `GET /subset/{slug}/{face}?text=...` → woff2 子集（pyftsubset），按 (blob 哈希, 参数) 缓存；异步队列防 N150 卡顿 |
| P1 | 预览 | 家族详情页用真实字体渲染示例文案（CSS 即可，无需位图） |
| P2 | 可变字体支持 | 识别 fvar；`varLib.instancer` 按需实例化导出静态字面 |
| P2 | 目录监听导入 | 指定共享目录投字体文件自动入库（SMB 拖文件即上传） |
| P3 | PC 客户端入口 | nas-client 增加字体管理页（远程上传/删除） |

## 7. 技术架构

### 7.1 选型

| 项 | 决定 | 理由 |
| --- | --- | --- |
| 语言/框架 | Python + FastAPI + uvicorn | fontTools/pyftsubset 是字体事实标准库；fnOS 应用中心自带 Python 运行时（`install_dep_apps` 声明，`/var/apps/<runtime>/target/bin` 手动加 PATH） |
| 元数据 | SQLite 单文件 `fonts.db` | 免外部服务；WAL 模式；启动对账 blob↔元数据一致性 |
| 服务形态 | 单进程 + 子集化线程池 | N150 四核足够；子集化走异步队列，请求不阻塞 |
| 备选与否决 | Go 单二进制（否） | 打包最简但字体子集/元数据生态远弱于 fontTools，得不偿失 |

### 7.2 存储布局

```
$TRIM_PKGVAR/                  (@appdata/font-service/)
├── fonts.db                   SQLite 元数据
├── blobs/<aa>/<sha256>        内容寻址原始文件
├── subsets/<face>/<params>/   生成的 woff2 子集缓存
├── share/fonts/               挂载视图（families/<slug>/<face>.<ext> → 相对符号链接）
└── service-url                对外公布的服务地址（§5.2）
$TRIM_PKGETC/                  (@appconf/font-service/)
└── token                      写操作鉴权 token（安装时生成）
```

### 7.3 数据模型（SQLite）

```sql
family(id, slug UNIQUE, name, name_localized, tags, created_at)
face(id, family_id FK, weight, italic, format, blob_sha FK, size, original_name)
blob(sha256 PK, size, mime, ref_count, first_seen)
subset_cache(id, face_id FK, params_hash, path, created_at)
consumer(id, name UNIQUE, kind, first_seen, last_seen)
```

### 7.4 性能口径（N150 / 16GB）

- 文件下发为纯静态流 + sendfile，内存缓存 ETag/尺寸表，单请求开销可忽略；
- 子集化单文件秒级，异步队列 + 结果缓存，重复请求直接命中；
- 全库元数据常驻内存（< 千级 face），列表 API 毫秒级。

## 8. API 设计

| 方法/路径 | 说明 | 鉴权 |
| --- | --- | --- |
| `GET /api/v1/fonts` | 家族列表（含 face 摘要） | 开放 |
| `GET /api/v1/fonts/{slug}` | 家族详情 | 开放 |
| `POST /api/v1/fonts` | multipart 上传（可多文件），返回解析结果 | token |
| `PATCH /api/v1/fonts/{slug}` | 改元数据（标签/本地化名） | token |
| `DELETE /api/v1/fonts/{slug}` | 删除家族（face 引用计数归零才删 blob） | token |
| `GET /api/v1/fonts/{slug}/subset?text=...` | 生成/取回子集（P1） | 开放 |
| `GET /api/v1/manifest` | 全量机读目录（消费端缓存同步用） | 开放 |
| `GET /api/v1/stats` | 去重节省、命中、消费端清单（P1） | 开放 |
| `POST /api/v1/consumers` | 用途登记（name/kind） | 开放 |
| `GET /css?family=F:w@400;700&display=swap&base=/fontsrv` | Google Fonts 兼容 CSS（`/css2` 同义；字体 URL 根相对，`base` 指定前缀以支持消费端回源代理） | 开放 |
| `GET /file/{slug}/{face}` | 字面文件，如 `400-normal`；`?format=ttf` 覆盖 | 开放 |
| `GET /file/raw/{sha256}` | 原始字节 | 开放 |
| `GET /api/v1/auth/check` | 写操作 token 校验（UI 开场门槛） | token（无效 401） |
| `GET /api/v1/browse?path=` | 管理面目录浏览：dirs/fonts（含 `published` 徽标）/others；缺省 = 第一个浏览根 | token |
| `GET /api/v1/browse/meta?path=` | 字体元数据探测（family/weight/italic/format），不入库 | token |
| `GET /api/v1/browse/file?path=` | 字体字节（FontFace 预览用；`no-store`，不带 ACAO——管理面同源） | token |
| `POST /api/v1/browse/publish` | `{paths:[...]}` → 复制入库（add_fonts 原子语义）→ 进服务面 | token |
| `GET /healthz` | 健康检查（端口对账数据源） | 开放 |

约定：文件响应一律 `Cache-Control: public, max-age=31536000, immutable` +
ETag（内容哈希）；文件与 CSS 响应带 `Access-Control-Allow-Origin: *`
（@font-face 是 CORS 请求，应用页与字体不同端口/域时缺它必加载失败）；
路由参数白名单校验（face `^\d{3}-(normal|italic)$`、raw 只收 hex sha256）；
**管理面 `/api/v1/browse/*` 反其道：全部 token、`no-store`、不带 ACAO、
路径白名单校验（realpath 防逃逸）+ 扩展名白名单 + 单文件 64MB / 单批 200 个上限**；
错误统一 `{code, message}` JSON；写失败经 `TRIM_TEMP_LOGFILE`
给出用户可见原因（fpk 口径）。

## 9. 管理端 UI

单页 Web 应用（服务自身静态托管），页面：

1. **字体库**：家族卡片列表（预览示例文案、体积、标签筛选）；
2. **上传**：拖拽多文件 → 解析预览 → 确认入库（重复文件标「已去重」）；
3. **家族详情**：face 清单、每个字面的预览与直链（复制 `$FONT_SERVICE_URL/...`）、
   CSS 片段生成器（复制给消费端）；
4. **统计**（P1）：去重节省空间、消费端清单、子集命中。

风格定为**字体样本册（type specimen）**：预览区用库里真实字体大号排版（字号滑杆 +
可编辑样本文案），暖纸/墨色双主题，品牌蓝只做点睛；仍是无构建、无框架、无 CDN 的
vanilla 三件套。实现红线：CSS 动画只用 transform 不用 opacity（截图管线/webview 会
把 opacity 动画的合成层重置回初始帧，表现为内容半透明定格）。

## 10. 安全

- **读开放、写鉴权**：LAN 内读/CSS/文件开放；上传/删除/改元数据持 token
  （安装时生成、UI 可轮换）。
- **挂载只读**：消费端一律 `:ro` 挂载；服务对 share/fonts 有写权限，消费端没有。
- **不碰 root**：全程包用户身份运行（fpk `privilege.run-as` 默认 `package`）。

## 11. fpk 打包方案（对照 ../fpk/ 管线）

按 `fpk/skill` 的「接入新项目」骨架走，落 `apps/font-service/`：

| 项 | 内容 |
| --- | --- |
| 载荷 | `PAYLOAD_MODE=src`：上游 = font-service 仓库本身（已 git init，本地路径 clone 到 `vendor/font-service`），自研无上游对账 |
| 依赖 | `install_dep_apps` 声明 Python 运行时（具体 runtime app 名 M0 时对应用中心现行目录确认）；bootstrap 里 `export PATH=/var/apps/<runtime>/target/bin:$PATH` |
| bootstrap.sh | 建 venv（`PIP_CACHE_DIR=$TRIM_PKGVAR/pip-cache`，HOME 指到 `$TRIM_PKGVAR`）、装 fontTools/fastapi/uvicorn/brotli、初始化 db、生成 token、写 service-url |
| 端口 | 包内固定 9480（桌面入口 `ui/config` 与 manifest `service_port` 钉死同值，四方对账）；要改须过 `app.sh PORT` + `runtime.sh` + `ui/config` 三处重新出包 |
| cmd/* | 九个生命周期脚本照样板；启动顺序：venv 校验 → db 对账（孤儿 blob 清理）→ share/fonts 视图重建 → uvicorn |
| wizard | tips-only：安装页提示接入契约与 token 位置；无配置字段（`FR_WIZARD_MAP` 结构保留） |
| icon.py | `draw_master()`，走 `lib/make-icons.py` 导出校验 |
| 构建 | `lib/build-app.sh font-service --check` → `--offline --no-sync` → 正式出包同步 |

数据安全：字体 blob 全在 `$TRIM_PKGVAR`（`@appdata`），升级保留 [实测口径]；
卸载才清。UI 上对「卸载将删除全部字体」做确认文案。

## 12. 里程碑与验收

### M0 技术验证（半天～一天，不打包）

在 NAS 上以裸进程跑通 spike：

- 上传 → 解析（家族/字重/斜体）→ 列表 → `/css` 返回合法 @font-face；
- 同一文件传两次，`blobs/` 只有一份；
- `share/fonts` 挂进一个 Docker 容器 `fc-list` 可见；
- 产出：**体积度量基线**（盘点现有消费端包/镜像内捆绑字体的体积）。

### M1 MVP（可用）

- fpk 化并进应用中心；管理 UI（§9 前三项）；去重、CSS API、文件下发；
- §5 契约定稿；**首个消费端完成剔除迁移**，记录前后包/镜像体积差；
- 验收：消费端卸载 font-service 后可启动不崩（软依赖降级）；升级 font-service
  后 `@appdata` 字体仍在；端口对账、`--check` 告警清零（fpk 交付自检全套）。

> **M1 实测结论（2026-11-14）**：0.1.8 已装机，升级链路全绿（@appdata 保留、服务自启、
> HEAD/304、token 轮换进设置页）。首个消费端评估：**siyuan 剔除迁移负 ROI，挂起**——
> 包内字体共 16 MB（霞鹜文楷 14M + Noto-COLRv1 1.9M + JetBrainsMono 92K），且
> `workspace/conf/appearance` 由内核首启从包内再提取，剔除需动上游引导逻辑，
> 编辑器缺字/emoji 失效回归风险大于 16 MB 收益。首个真实消费端留给下一个带字体的
> 服务（接入配方见 `.agents/skills/font-service/references/consumers.md`）。

### M2 · 字体管理（M2a+M2c 已实现 0.2.0，M2b 顺延）

定位升级为**双职能**：字体服务（对外提供，已有）+ **字体管理**（NAS 本地字体盘点/预览，
新增）。管理面的字体**不进服务库**、不对外提供；显式「发布」操作才把文件复制进 blobs
并入库，进入服务面。UI 上以「已入库 / 未入库」徽标分区呈现。

范围与切分：

| 阶段 | 内容 | 状态 |
| --- | --- | --- |
| M2a 目录浏览 + 预览 | 浏览 NAS 路径（多层级目录树）；字体文件用 **FontFace API** 前端临时注册预览（不走 CSS API——那是对外服务面）；服务端受控读取 | ✅ 0.2.0 |
| M2b 压缩包 | zip/tar 内存解包预览（不解压落盘）；7z 视便携依赖可行性再定 | 顺延 |
| M2c 发布 | 选中字体 → 走现有 `add_fonts` 入库（去重/覆盖语义不变）→ 进入服务面 | ✅ 0.2.0 |

安全红线（管理面是新攻击面，比服务面严，代码在 `browser.py` 单点执行）：

- 全程写操作 token 保护——浏览目录、读取字体字节都要 token（任意路径读文件 = 信息泄露面）；
- **可浏览范围 = 已授权目录**（0.2.6 起）：系统 ACL 是权威边界，授权集合
  （应用共享授权 ∪ 设置页授权）直接充当浏览根，授权哪个目录就能浏览哪个——
  旧「浏览根白名单」降级为无授权信息时（本机开发/老系统）的兜底；
  realpath 防符号链接逃逸不变；
- 只读承诺：管理面不改名、不移动、不删除 NAS 上的任何文件；
- 扩展名白名单（ttf/otf/woff/woff2）+ 单文件 64 MB 上限 + 单批发布 200 个上限；
- fnOS 平台约束（0.2.0 真机实测钉死）：`config/resource` 的 `data-share.shares`
  声明的是应用**自有**共享导出目录（装在 `share/` 下），**不是**外部目录授权；
  真正的边界是**用户授权目录**——应用设置页「授权目录」把 `/vol1` 等授予应用
  （进程拿到 `TRIM_DATA_ACCESSIBLE_PATHS`，系统给 app 用户发 ACL）。
  代码上：白名单与授权目录取交集（`Settings.accessible_paths`），未授权 →
  `403 access_denied` 并指引去设置页授权；无系统授权信息（本机开发）则不做二次收紧。

UI 承载结论（2026-11-14 用户拍板改向）：**前端走构建链——React 19 + Vite +
beUI（shadcn 注册表，动画组件 vendor 进仓库）+ Tailwind 4 + Motion**；源码在
`frontend/`，构建产物落 `src/font_service/web/static/` 随 git 提交——fpk 打包走
git 载荷，NAS 侧零 node 依赖，依旧无 CDN。「无构建」旧口径作废；动画红线保留：
CSS keyframe 动画只用 transform 不用 opacity（截图管线伪影根因不变），
Motion 的 JS 驱动动画结算后落 inline style，可用，保持 ≤300ms。

原有 M2 项顺延至 M2 后或并入：子集化（异步 + 缓存）、用途登记与 `stats`、可变字体实例化。

### M3 可选

- nas-client 增加字体管理入口；目录监听导入；跨设备场景再评估。

## 13. 风险与开放问题

| # | 问题 | 当前口径 |
| --- | --- | --- |
| 1 | fnOS 无跨应用服务发现 | 三层兜底（§5.2）；若包用户读不到 service-url，靠默认端口约定。是否够用待 M1 实测 |
| 2 | Docker 消费端 127.0.0.1 不通宿主 | 契约强制宿主地址；文档显著标注（§5.1） |
| 3 | 子集化阻塞服务 | 异步队列 + 缓存；M2 落地前子集接口不开放 |
| 4 | blob 与元数据漂移（崩溃/半写） | 启动对账：孤儿 blob 回收、缺失 blob 标记 face 为 broken 并在 UI 提示 |
| 5 | share/fonts 符号链接跨卷失效 | 同卷（`/vol1`）为前提；跨卷启动对账退化为硬链接/复制 |
| 6 | 消费端剔除后字体缺字回退 | 消费端保留系统字体兜底；CSS `font-family` 栈由消费端自定 |
| 7 | fnOS 升级对 fpk 布局的影响 | 沿用 fpk 管线既有口径；无额外假设 |

## 14. 附录

### A. 潜在消费端盘点（M0 落实）

- fpk：`siyuan`（思源笔记，PAYLOAD_MODE=image——镜像内字体剔除需配合上游）；
- Docker：Trilium 类笔记、渲染/预览类服务；
- 待盘点：逐个查 `docker image ls` 与现有包的字体目录占用，产出度量基线。

### B. 参考口径来源

- fpk 打包管线与 TRIM_* 环境变量：`../fpk/` README 与 `fnos-fpk-packaging` skill
  （platform.md / pitfalls.md / new-app.md）；
- 「文档口径」与「实测口径」不一致处以 skill 实测记录为准。

### C. 变更记录

| 版本 | 日期 | 说明 |
| --- | --- | --- |
| v0.1 | 2026-11-14 | 初稿：定位、接入契约、API、架构、里程碑 |
| v0.2 | 2026-11-14 | 定案：默认端口 9480；移除 license 合规要求与推荐库一键导入 |
| v0.3 | 2026-11-14 | 定案：外网穿透场景——CSS 字体 URL 改根相对路径 + 消费端回源代理写进契约（§5.6） |
| v0.4 | 2026-11-14 | 修正 §5.6：反代只透传读面、上游写死防 SSRF、方法限 GET/HEAD；CSS API 增 `base` 前缀参数；补 @font-face 跨域 CORS 要求 |
| v0.5 | 2026-11-14 | M1 打包落地：§11 按实际实现改写（载荷=本仓库 clone、端口包内固定 9480、wizard tips-only）；包 0.1.5 已同步 NAS 待装机 |
| v0.6 | 2026-11-14 | 真机验证通过（healthz/上传/CSS/文件/挂载视图/去重）；§9 UI 定稿样本册风格；文件路由补 HEAD；token 轮换进应用设置页（wizard_token） |
| v0.7 | 2026-11-14 | 0.1.8 升级链路全绿（@appdata 保留/自启/HEAD/304）；M1 消费端评估：siyuan 剔除迁移负 ROI 挂起（§12 实测结论） |
| v0.8 | 2026-11-14 | 定方向：双职能（字体服务 + 字体管理）；§6 增 token 门槛交互（已实现）；§12 M2 重写为字体管理迭代（安全红线/预览方案/发布操作/UI 放宽为多文件 ES modules） |
| v0.9 | 2026-11-14 | M2a+M2c 实现（0.2.0）：§6 增字体管理行、§8 增 browse 四端点 + 管理面约定、§12 标注状态；**UI 承载用户拍板改向构建链（React 19 + Vite + beUI + Tailwind 4）**，产物随 git 提交、NAS 零 node 依赖；M2b 压缩包顺延 |
| v0.10 | 2026-11-14 | 0.2.0 装机实测：浏览 /vol1 500（app 用户无 ACL）——修正红线口径（§12）：授权边界 = 用户授权目录（TRIM_DATA_ACCESSIBLE_PATHS）而非 data-share；代码加白名单∩授权目录交集 + PermissionError→403 access_denied 带指引（0.2.1） |
| v0.11 | 2026-11-14 | 安装向导增「浏览根（字体管理）」字段（wizard_browse_roots，bootstrap 统一 fr_write_env 落盘）；UI browse 403 access_denied 渲染分步授权引导卡片；应用内一步授权留待接 fnOS 开放 API（pickSharedFile 授权跳转） |
| v0.12 | 2026-11-14 | **应用内授权落地**：接 fnOS 开放 API——`fnosapi.py` 走 apiscope Unix Socket 查 `trim.file.getSharedAccessibleFolders`（TRIM_API_TOKEN，5s TTL，不可用降级为空）；可读边界 = env 授权目录 ∪ 应用共享授权目录（授权即时生效免重启）；前端 `@trimjs/web-app`：宿主 iframe 直调 `pickSharedFile`、独立浏览器走 `openAppAuth` 授权跳转 + `auth-callback.html` 回调（state 校验 + postMessage）；`GET/POST /api/v1/browse/auth[/refresh]`；fpk `micro_app=true` + `api-scope: trim.file.sharedAccess`（要求 fnOS ≥1.2.0401 / 应用中心 ≥1.34.0） |
| v0.13 | 2026-11-14 | 真机两轮修正：① SDK 环境探测是异步的，同步分流抢跑误进宿主直调（Host bridge 报错）→ 先 `ready()` 再分流，直调失败自动退授权跳转；② 独立浏览器下 SDK 把系统授权页拼成本应用 origin（必 404）→ 桌面 iframe 打开时经 `ancestorOrigins` 记录系统页 origin 独立跳转用；③ **授权集合取代白名单当浏览根**（实测授权了 /vol3 而白名单默认 /vol1 挡住自己）——授权哪浏览哪，白名单仅无授权信息时兜底 |
| v0.14 | 2026-11-14 | **UI/接入大迭代（0.3.0）**：① 统一网关迁移——桌面主入口 `font-service.Gateway`（iframe + app.sock，系统域内打开），端口入口隐藏保留（消费端契约不变），后端双监听（TCP 9480 + UDS）、路由/静态在 `/app/{appname}` 镜像、manifest `micro_app=true` + `os_min_version=1.1.3100`；② 应用内授权接通（fnOS 开放 API：`pickSharedFile` / `getSharedAccessibleFolders`，授权集合即时生效）；③ 布局改版——底部 beUI Dock 导航 + 顶栏状态条 + 内容全宽，字体管理 = beUI FileTree（授权目录树）+ ProjectFolder 目录卡（previews 扇形预览、懒取子层）+ 字体 specimen 卡片墙 + 预览抽屉；弹窗统一 MorphingModal(center)；滚动体系单条化（壳 h-screen 不滚）；设置页/安装向导浏览根字段保留为无授权信息时的兜底 |
