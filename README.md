# font-service · 飞牛字体服务

NAS 上的集中字体仓库与管理服务：字体只存一份，各应用通过环境变量
`FONT_SERVICE_URL` 引用，不再在各自的包/镜像里重复捆绑字体。

- **状态**：服务端完成（77 测试通过、1 跳过）；提供 fnOS 原生 FPK 安装包。
  安装包与校验值见 [Releases](../../releases)，服务端口为 `9480`。
- **文档**：产品设计见 [docs/product-design.md](docs/product-design.md)，
  开发约定见 [agents.md](agents.md)。
- **许可证**：[Apache-2.0](LICENSE)。

## 文档导航

| 文档 | 内容 |
| --- | --- |
| [docs/product-design.md](docs/product-design.md) | 产品设计文档（定位、接入契约、API、架构、里程碑） |
| [agents.md](agents.md) | 开发约定（原则、目录结构、命令、自检清单） |

## 本地开发

```bash
python -m venv .venv
.venv/Scripts/python -m pip install -e ".[dev]"
.venv/Scripts/python -m pytest -q tests    # 77 passed, 1 skipped
.venv/Scripts/python -m font_service       # 默认 9480，管理 UI 在 /
```

## 构建 FPK

先运行 `cd frontend && npm ci && npm run build` 生成静态产物，再执行
`bash fpk/build.sh`。脚本只打包 `requirements.txt`、`src/` 和 `LICENSE`，
不会带入测试字体、日志、数据库或缓存；产物在 `dist/font-service-0.5.1-x86.fpk`。

## 一分钟概览

```
消费端 ──(env: FONT_SERVICE_URL=http://<host>:9480)──> font-service
   │                                                    │
   │ GET /css?family=Noto+Sans+SC:wght@400;700           │ blobs/（SHA-256 内容寻址，全局去重）
   │ GET /file/<slug>/<face>                             │ fonts.db（SQLite 元数据）
   │ bind-mount <share>/fonts → /usr/share/fonts/extra   │ share/fonts（挂载视图，fontconfig 直读）
```

三种接入姿势：CSS API（浏览器渲染）、文件 API（服务端 PDF/图片渲染）、
目录挂载（fontconfig 类应用，零代码改造）。
