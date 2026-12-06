/* 应用外壳：底部 Dock 导航（beUI Dock，fnOS 桌面同形态）+ 顶栏品牌/状态条。
   内容全宽铺开；字体管理视图内部自带「树 | 卡片墙」双栏。
   字体管理全程 token：未解锁点 dock 项直接弹验证，不切换。 */

import { useEffect, useState, useSyncExternalStore } from "react";
import { FolderTree, LayoutGrid, Upload } from "lucide-react";
import { Dock, DockItem } from "@/components/motion/dock";
import { AuthGate } from "@/components/AuthGate";
import { BrandMark } from "@/components/BrandMark";
import { ToastHost } from "@/components/Toast";
import { auth } from "@/lib/api";
import { isGateway } from "@/lib/env";
import { BrowseView } from "@/views/BrowseView";
import { FontsView } from "@/views/FontsView";
import { UploadView } from "@/views/UploadView";

type View = "fonts" | "upload" | "browse";

const NAV: { id: View; label: string; icon: typeof LayoutGrid }[] = [
  { id: "fonts", label: "字体库", icon: LayoutGrid },
  { id: "upload", label: "上传", icon: Upload },
  { id: "browse", label: "字体管理", icon: FolderTree },
];

export default function App() {
  const [view, setView] = useState<View>("fonts");
  const [health, setHealth] = useState<{ ok: boolean; text: string }>({
    ok: false,
    text: "连接中…",
  });
  const unlocked =
    useSyncExternalStore(auth.subscribe, () => (auth.unlocked ? "1" : "0")) === "1";

  useEffect(() => {
    auth.boot();
    fetch("healthz")
      .then((r) => r.json())
      .then((h) =>
        setHealth({ ok: true, text: `v${h.version} · ${h.families} 家族` }),
      )
      .catch(() => setHealth({ ok: false, text: "服务无响应" }));
    // 记录宿主（fnOS 系统页）origin：桌面 iframe 打开时浏览器经 ancestorOrigins 暴露它；
    // 独立浏览器的应用内授权跳转要靠它拼系统授权页地址（SDK 默认回退本 origin，端口不同会 404）
    try {
      if (window.parent !== window) {
        const ao = (window.location as unknown as { ancestorOrigins?: DOMStringList })
          .ancestorOrigins;
        const host = ao?.[0];
        if (host) localStorage.setItem("font_service_host_origin", String(host));
      }
    } catch {
      /* 跨域访问被拒时忽略——授权跳转退化为提示 */
    }
  }, []);

  const goto = (v: View) => {
    // 安全红线：字体管理（浏览 NAS 路径）全程 token
    if (v === "browse" && !auth.unlocked) {
      auth.open();
      return;
    }
    setView(v);
  };

  /* 网关面 = 飞牛桌面 iframe（外圈已有系统标题栏），见 lib/env.ts */
  const inGateway = isGateway;

  /* 解锁态 + 健康灯：header 与浮动 chip 两处共用同一份 */
  const statusButtons = (
    <>
      <button
        className="text-muted-foreground hover:text-primary"
        onClick={() => {
          if (!auth.unlocked) auth.open();
        }}
        title={
          auth.unlocked
            ? "轮换 token 请用应用中心设置页，保存后此处重新验证"
            : "点击验证写操作 token"
        }
      >
        {unlocked ? "写操作已解锁" : "只读模式"}
      </button>
      <span className="flex items-center gap-1.5 text-muted-foreground">
        <span
          className={`h-2 w-2 flex-none rounded-full ${
            health.ok ? "bg-success" : "bg-destructive"
          }`}
        />
        {health.text}
      </span>
    </>
  );

  return (
    <ToastHost>
      <div className="flex h-screen flex-col overflow-hidden">
        {/* 网关面（飞牛桌面 iframe）已有系统标题栏「飞牛字体服务」——我们的 header 冗余且
            白占 44px 竖向空间，故隐藏；解锁态/健康灯不能随之消失，改为右上角浮动 chip。
            端口直连（消费端/本地调试）没有系统标题栏，保留完整 header。 */}
        {!inGateway && (
          <header className="flex flex-none items-center gap-3 border-b bg-background/80 px-6 py-2.5">
            <BrandMark className="h-7 w-7" />
            <div className="text-sm font-bold leading-tight">
              字体服务
              <small className="ml-1.5 text-[10px] font-normal tracking-wide text-muted-foreground">
                font-service
              </small>
            </div>
            <div className="ml-auto flex items-center gap-3 text-xs">
              {statusButtons}
            </div>
          </header>
        )}

        {/* 主滚动区：页面级只此一条滚动条；dock 浮在内容上方（内容穿过 dock 底部）。
            字体管理自带「树 | 卡片墙」双栏 + 悬浮毛玻璃工具条，滚动由视图内部管理
            （工具条要浮在滚动内容之上），所以外层不滚也不加 padding，满宽通栏；
            其余视图保持居中阅读宽度。 */}
        <main
          className={
            view === "browse"
              ? "min-h-0 flex-1 overflow-hidden"
              : `scroll-slim mx-auto w-full max-w-[1440px] flex-1 overflow-x-hidden overflow-y-auto px-6 pb-4 ${
                  inGateway ? "pt-12" : "pt-6"
                }`
          }
        >
          {view === "fonts" && <FontsView />}
          {view === "upload" && <UploadView onUploaded={() => setView("fonts")} />}
          {view === "browse" && <BrowseView />}
        </main>

        {/* 网关面：状态 chip 浮在右上角，不占布局高度 */}
        {inGateway && (
          <div className="pointer-events-none fixed right-4 top-2 z-40 flex items-center gap-2 rounded-full border bg-card/85 px-3 py-1 text-[11px] shadow-sm backdrop-blur">
            <div className="pointer-events-auto flex items-center gap-2">{statusButtons}</div>
          </div>
        )}

        {/* 底部 Dock 导航（beUI）：内容全宽铺开的代价是导航沉底。
            外层全宽但透明，必须 pointer-events-none 放行下方元素（如侧栏底部按钮），
            交互只留给 Dock 本体 */}
        <div className="pointer-events-none fixed inset-x-0 bottom-4 z-50 flex justify-center">
          <Dock size={58} className="pointer-events-auto shadow-xl">
            {NAV.map((n) => {
              const Icon = n.icon;
              return (
                <DockItem
                  key={n.id}
                  active={view === n.id}
                  onClick={() => goto(n.id)}
                  aria-label={`${n.label}（当前视图）`}
                >
                  <span className="flex flex-col items-center gap-1">
                    <Icon className="h-5 w-5" />
                    <span className="text-[10px] leading-none">{n.label}</span>
                  </span>
                </DockItem>
              );
            })}
          </Dock>
        </div>
      </div>
      <AuthGate />
    </ToastHost>
  );
}
