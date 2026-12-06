/* 字体管理（M2a+M2c）：浏览 NAS 已授权目录（系统 ACL 是权威边界）、FontFace 临时
   注册预览、勾选发布入库。交互形态：左侧授权目录树（懒展开）+ 右侧字体卡片墙
   （真实字体渲染）+ 右侧预览抽屉 + 底部发布操作条。
   管理面全部端点要 token；对源文件只读，「删除」发生在服务库（字体库详情页）。 */

import { useCallback, useEffect, useRef, useState, type ReactNode } from "react";
import {
  Archive,
  ChevronRight,
  File as FileIcon,
  FileCode,
  FileText,
  Folder as FolderIcon,
  FolderCog,
  Image as ImageIcon,
  LoaderCircle,
  PackagePlus,
  RefreshCw,
  ShieldCheck,
  ShieldOff,
  X,
} from "lucide-react";
import { FileTree, FileTreeFolder } from "@/components/motion/file-tree";
import { ProjectFolder } from "@/components/motion/project-folder";
import { AnimatedBadge } from "@/components/motion/animated-badge";
import { Button } from "@/components/motion/button/base";
import { Checkbox } from "@/components/motion/checkbox";
import { ConfirmDialog } from "@/components/ConfirmDialog";
import { MorphingModal } from "@/components/motion/morphing-modal";
import { api, ApiError, auth, fmtSize } from "@/lib/api";
import { pickSharedDir } from "@/lib/authPick";
import { copyText } from "@/lib/clipboard";
import { useToast } from "@/components/Toast";

type BrowseEntry = { name: string; size: number; mtime: number; published: boolean };
type OtherEntry = {
  name: string;
  size: number;
  mtime: number;
  kind: "archive" | "image" | "doc" | "code" | "other";
  /** 可解压打开的格式（zip/7z/rar）——服务端判定 */
  archive?: boolean;
};
type BrowseData = {
  path: string;
  parent: string | null;
  roots: string[];
  dirs: { name: string }[];
  fonts: BrowseEntry[];
  others: OtherEntry[];
  others_count: number;
};
type Probe = {
  family: string;
  family_localized?: string | null;
  weight: number;
  italic: boolean;
  format: string;
  size: number;
};

const SAMPLE = "飞牛字体服务 The Quick Brown Fox 0123456789 永和";

/* ── FontFace 卡片渲染缓存：同路径只取一次字节；并发 4；>8MB 不自动渲染（走预览抽屉）── */
const faceCache = new Map<string, Promise<string | null>>();
let faceActive = 0;
const faceWaiters: (() => void)[] = [];

async function faceSlot(): Promise<void> {
  if (faceActive < 4) {
    faceActive += 1;
    return;
  }
  await new Promise<void>((resolve) => faceWaiters.push(resolve));
  faceActive += 1;
}

function faceRelease(): void {
  faceActive -= 1;
  faceWaiters.shift()?.();
}

function loadFace(full: string, size: number): Promise<string | null> {
  let p = faceCache.get(full);
  if (!p) {
    p = (async () => {
      if (size > 8 * 1048576) return null;
      await faceSlot();
      try {
        const res = await fetch(`api/v1/browse/file?path=${encodeURIComponent(full)}`, {
          headers: { Authorization: `Bearer ${auth.token}` },
        });
        if (!res.ok) return null;
        const buf = await res.arrayBuffer();
        const fam = `bf-${full.replace(/[^a-zA-Z0-9\u4e00-\u9fff]/g, "")}`.slice(0, 80);
        const face = new FontFace(fam, buf);
        await face.load();
        document.fonts.add(face);
        return fam;
      } catch {
        return null;
      } finally {
        faceRelease();
      }
    })();
    faceCache.set(full, p);
  }
  return p;
}

const join = (dir: string, name: string) => `${dir.replace(/[\\/]+$/, "")}/${name}`;
const dirName = (p: string) => p.split(/[\\/]+/).filter(Boolean).pop() ?? p;

export function BrowseView() {
  const [path, setPath] = useState<string | null>(null);
  const [data, setData] = useState<BrowseData | null>(null);
  const [error, setError] = useState<ApiError | null>(null);
  const [selected, setSelected] = useState<Set<string>>(new Set());
  const [publishing, setPublishing] = useState(false);
  const [previewPath, setPreviewPath] = useState<string | null>(null);
  const [archivePath, setArchivePath] = useState<string | null>(null); // 打开的压缩包
  const [granted, setGranted] = useState<string[]>([]); // 实时授权（唯一权威源，可撤销）
  const [envOnly, setEnvOnly] = useState<string[]>([]); // 仅在启动快照里的路径（实时授权已无）
  const [live, setLive] = useState(true); // 实时授权查询是否可用
  const [roots, setRoots] = useState<string[] | null>(null); // 服务端有效浏览根（授权集合或兜底白名单）
  const [authBusy, setAuthBusy] = useState(false);
  const [manageOpen, setManageOpen] = useState(false); // 授权管理弹窗
  const [revoking, setRevoking] = useState<string | null>(null);
  // 目录树数据：路径 → 子目录全路径（懒加载）；expandedIds 交给 beUI FileTree 受控
  const [treeData, setTreeData] = useState<Record<string, string[]>>({});
  const [expandedIds, setExpandedIds] = useState<string[]>([]);
  // 目录卡元数据：路径 → 子目录/字体/其他文件条目（卡片 previews 与计数用）
  const [dirMeta, setDirMeta] = useState<
    Record<string, { dirs: string[]; fonts: string[]; others: OtherEntry[] }>
  >({});
  const toast = useToast();

  // 树节点子目录懒加载：path → 子目录全路径列表
  const loadChildren = useCallback(async (p: string): Promise<string[]> => {
    try {
      const d: BrowseData = await api(`api/v1/browse?path=${encodeURIComponent(p)}`);
      const dirs = d.dirs.map((x) => join(p, x.name));
      setTreeData((t) => ({ ...t, [p]: dirs }));
      return dirs;
    } catch {
      setTreeData((t) => ({ ...t, [p]: [] }));
      return [];
    }
  }, []);

  // 给定路径集合里尚未加载子目录的，全部补齐（授权根预加载 / 展开时调用）
  const ensureChildren = useCallback(
    async (paths: string[]) => {
      const pending = paths.filter((p) => treeData[p] === undefined);
      await Promise.all(pending.map((p) => loadChildren(p)));
    },
    [treeData, loadChildren],
  );

  const loadAuthStatus = useCallback(async (): Promise<string[]> => {
    try {
      const d = await api("api/v1/browse/auth");
      setGranted(Array.isArray(d.granted) ? d.granted : []);
      setEnvOnly(Array.isArray(d.env_only) ? d.env_only : []);
      setLive(d.live !== false);
      setRoots(d.roots);
      return d.roots;
    } catch {
      setGranted([]);
      setEnvOnly([]);
      setRoots([]);
      return [];
    }
  }, []);

  const refreshAuth = useCallback(
    async (): Promise<string[]> => {
      try {
        const d = await api("api/v1/browse/auth/refresh", { method: "POST" });
        // 形状防御：老版本后端 refresh 只回 granted 没有 roots（0.3.1 白屏 bug），
        // 缺字段时不覆盖本地状态，退回旧 roots
        if (!Array.isArray(d.roots)) return roots ?? [];
        setGranted(Array.isArray(d.granted) ? d.granted : []);
        setEnvOnly(Array.isArray(d.env_only) ? d.env_only : []);
        setLive(d.live !== false);
        setRoots(d.roots);
        return d.roots;
      } catch {
        return roots ?? [];
      }
    },
    [roots],
  );

  /* 取消一个应用共享授权（fnOS 开放 API 代调，仅管理员）。
     授权只有一份：撤销后实时查询立刻不含该路径，浏览根随之收缩、目录树即时消失。
     只有实时查询不可用（降级到启动快照）时才可能出现「撤销了但还在」。 */
  const revokeGrant = async (target: string) => {
    setRevoking(target);
    try {
      const d = await api("api/v1/browse/auth/revoke", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: target }),
      });
      const norm = (s: string) => s.replace(/\\/g, "/").replace(/\/+$/, "");
      setGranted(Array.isArray(d.granted) ? d.granted : []);
      setEnvOnly(Array.isArray(d.env_only) ? d.env_only : []);
      setLive(d.live !== false);
      setRoots(d.roots);
      if (d.still_root) {
        // 实时授权已撤销，但该路径仍在生效根里——只可能是进程 env 启动快照兜底着
        // （实时查询不可用时才发生），重启应用即可让它消失
        const viaSnapshot = (d.env_only ?? []).some(
          (p: string) => norm(p) === norm(target),
        );
        toast({
          title: "授权已取消，但目录仍在浏览范围",
          description: viaSnapshot
            ? "该路径来自应用启动时的授权快照（实时授权查询当前不可用）；重启本应用后即消失"
            : "实时授权查询当前不可用，无法确认撤销结果；请稍后点「刷新」重查",
          status: "neutral",
        });
      } else {
        toast({ title: `已取消授权：${target}`, status: "success" });
        setPath((cur) =>
          cur && (cur === target || cur.startsWith(target + "/")) ? (d.roots[0] ?? null) : cur,
        );
      }
    } catch (e) {
      toast({ title: `取消授权失败：${(e as Error).message}`, status: "error" });
    } finally {
      setRevoking(null);
    }
  };

  const load = useCallback(async (p: string | null) => {
    setError(null);
    try {
      const q = p ? `?path=${encodeURIComponent(p)}` : "";
      setData(await api(`api/v1/browse${q}`));
    } catch (e) {
      setData(null);
      setError(e instanceof ApiError ? e : new ApiError(0, "unknown", String(e)));
    }
  }, []);

  // 目录卡：懒取该目录的列表（子目录灌进树缓存，字体/其他条目计入 previews 与计数）
  const ensureMeta = useCallback(
    async (full: string) => {
      setDirMeta((m) =>
        m[full] ? m : { ...m, [full]: { dirs: [], fonts: [], others: [] } },
      );
      try {
        const d: BrowseData = await api(`api/v1/browse?path=${encodeURIComponent(full)}`);
        setTreeData((t) => ({ ...t, [full]: d.dirs.map((x) => join(full, x.name)) }));
        setDirMeta((m) => ({
          ...m,
          [full]: {
            dirs: d.dirs.map((x) => x.name),
            fonts: d.fonts.map((x) => x.name),
            others: d.others ?? [],
          },
        }));
      } catch {
        /* 卡片保持空态 */
      }
    },
    [],
  );

  useEffect(() => {
    if (!data) return;
    for (const d of data.dirs) {
      const full = join(data.path, d.name);
      if (!dirMeta[full]) void ensureMeta(full);
    }
  }, [data, dirMeta, ensureMeta]);

  // 首次：授权状态 → 预载各根子目录 → 默认进第一个授权目录并展开
  useEffect(() => {
    (async () => {
      const g = await loadAuthStatus();
      if (g.length) {
        await ensureChildren(g);
        setExpandedIds((cur) => (cur.length ? cur : [g[0]]));
        setPath((cur) => cur ?? g[0]);
      }
    })();
  }, [loadAuthStatus]);

  useEffect(() => {
    load(path);
  }, [path, load]);

  // 授权跳转回调页 postMessage 通知 + 授权操作后的刷新
  const afterAuthChange = useCallback(
    async (result?: { status?: string; error?: string }) => {
      if (result) {
        if (result.status === "success") toast({ title: "授权成功", status: "success" });
        else if (result.status === "cancel") toast({ title: "已取消授权", status: "neutral" });
        else if (result.status === "error")
          toast({ title: `授权失败：${result.error ?? "unknown"}`, status: "error" });
      }
      const g = (await refreshAuth()) ?? [];
      setPath((cur) => cur ?? g[0] ?? null);
    },
    [refreshAuth, toast],
  );

  useEffect(() => {
    const onMsg = (e: MessageEvent) => {
      if (e.origin !== window.location.origin) return;
      if (e.data?.type !== "font-service:auth-result") return;
      void afterAuthChange(e.data.result);
    };
    window.addEventListener("message", onMsg);
    return () => window.removeEventListener("message", onMsg);
  }, [afterAuthChange]);

  const nav = (p: string | null) => {
    setSelected(new Set());
    setPreviewPath(null);
    setPath(p);
  };

  const toggle = (p: string) => {
    setSelected((cur) => {
      const next = new Set(cur);
      if (next.has(p)) next.delete(p);
      else next.add(p);
      return next;
    });
  };

  const publish = async () => {
    if (!selected.size) return;
    setPublishing(true);
    try {
      const res = await api("api/v1/browse/publish", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paths: [...selected] }),
      });
      const s = res.stats;
      toast({
        title: "已发布到服务库",
        description: `家族 +${s.families_created}，字面 +${s.faces_added}（覆盖 ${s.faces_replaced}），去重命中 ${s.blobs_deduped}`,
        status: "success",
      });
      setSelected(new Set());
      load(path);
    } catch (e) {
      toast({ title: `发布失败：${(e as Error).message}`, status: "error" });
    } finally {
      setPublishing(false);
    }
  };

  const publishOne = async (full: string) => {
    setPublishing(true);
    try {
      const res = await api("api/v1/browse/publish", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ paths: [full] }),
      });
      const s = res.stats;
      toast({
        title: "已发布到服务库",
        description: `家族 +${s.families_created}，字面 +${s.faces_added}，去重命中 ${s.blobs_deduped}`,
        status: "success",
      });
      load(path);
    } catch (e) {
      toast({ title: `发布失败：${(e as Error).message}`, status: "error" });
    } finally {
      setPublishing(false);
    }
  };

  const pickAuth = async () => {
    setAuthBusy(true);
    try {
      const r = await pickSharedDir();
      if (r.ok) {
        toast({ title: "授权成功", status: "success" });
        await afterAuthChange();
      } else if (r.reason === "pending") {
        toast({ title: r.msg, status: "neutral" });
      } else if (r.reason !== "cancel") {
        toast({ title: r.msg, status: "error" });
      }
    } finally {
      setAuthBusy(false);
    }
  };

  // beUI FileTree 受控展开：新展开的节点补齐子目录数据
  const handleExpandedChange = (next: string[]) => {
    setExpandedIds(next);
    void ensureChildren(next);
  };

  // roots 只会是 null（未加载）/数组（服务端返回）；防御非数组防渲染崩溃
  if (roots !== null && Array.isArray(roots) && roots.length === 0) {
    // 尚无任何授权：引导卡片即主界面
    return (
      <div>
        <div className="flex items-baseline gap-3">
          <h1 className="text-2xl font-bold tracking-tight">字体管理</h1>
          <span className="text-sm text-muted-foreground">
            盘点 NAS 字体（只读）；「发布」才复制进服务库对外提供
          </span>
        </div>
        <div className="mt-4 max-w-xl rounded-2xl border border-warning/40 bg-warning/10 p-6">
          <h2 className="text-base font-semibold">还没有授权目录</h2>
          <p className="mt-1 text-sm leading-relaxed text-muted-foreground">
            选择你存放字体的目录授权给本应用（只读）。授权后即可在此预览并发布进服务库。
          </p>
          <div className="mt-4">
            <Button variant="primary" size="sm" disabled={authBusy} onClick={pickAuth}>
              {authBusy ? (
                <LoaderCircle className="h-4 w-4 animate-spin" />
              ) : (
                <ShieldCheck className="h-4 w-4" />
              )}
              选择授权目录
            </Button>
          </div>
          <p className="mt-3 text-xs text-muted-foreground">
            授权由管理员操作（fnOS 安全机制）；推荐从飞牛桌面图标打开本页。也可在
            应用中心 → 飞牛字体服务 → 设置 → 授权目录 中添加。
          </p>
        </div>
      </div>
    );
  }

  if (error) {
    return (
      <div>
        <h1 className="text-2xl font-bold tracking-tight">字体管理</h1>
        <p className="mt-4 text-sm text-destructive">出错：{error.message}</p>
        <Button variant="secondary" className="mt-3" onClick={() => load(path)}>
          重试
        </Button>
      </div>
    );
  }

  return (
    <div className="flex h-full min-h-0">
      {/* ── 左侧：授权目录树（beUI FileTree）——独立固定，不随右侧内容滚动 ── */}
      <aside className="hidden w-64 flex-none flex-col overflow-hidden border-r bg-card lg:flex">
        <div className="flex items-center justify-between border-b border-border/60 bg-background/85 px-4 py-2.5">
          <span className="text-xs font-semibold uppercase tracking-wide text-muted-foreground">
            授权目录
          </span>
          <span className="text-xs text-muted-foreground">{roots?.length ?? "-"}</span>
        </div>
        <div className="scroll-slim flex-1 overflow-y-auto px-2 py-2 text-sm">
          <FileTree
            value={path ?? null}
            onValueChange={(v) => nav(v)}
            expandedIds={expandedIds}
            onExpandedChange={handleExpandedChange}
            ariaLabel="授权目录树"
            indent={14}
          >
            {renderTreeNodes(roots ?? [], treeData)}
          </FileTree>
        </div>
        <div className="border-t p-3">
          <Button variant="secondary" size="sm" className="w-full" disabled={authBusy} onClick={pickAuth}>
            {authBusy ? (
              <LoaderCircle className="h-4 w-4 animate-spin" />
            ) : (
              <ShieldCheck className="h-4 w-4" />
            )}
            授权目录
          </Button>
          <Button
            variant="ghost"
            size="sm"
            className="mt-1.5 w-full text-muted-foreground"
            onClick={() => setManageOpen(true)}
            title="查看并取消已授权的目录"
          >
            <FolderCog className="h-4 w-4" />
            管理授权
          </Button>
        </div>
      </aside>

      {/* ── 右侧：唯一滚动容器（通栏），悬浮毛玻璃工具条是它内部 sticky 首元素 ──
          工具条 sticky top-0 浮在滚动内容之上，卡片从它下面穿过去；
          padding 只加在工具条内部与网格上，滚动条贴容器右缘。 */}
      <div className="scroll-slim min-w-0 flex-1 overflow-x-hidden overflow-y-auto">
        {/* 悬浮工具条：毛玻璃浮在滚动内容之上。bg 用 /85 + blur 让穿过它的卡片
            呈现柔和虚影（太低会显脏，太高会失去悬浮感），下缘一条淡出遮罩
            把卡片切除处抹平，避免硬边。 */}
        <div className="sticky top-0 z-20 border-b border-border/60 bg-background/85 backdrop-blur-xl">
          <div className="flex flex-wrap items-center gap-3 px-6 py-3">
            <h1 className="text-lg font-bold tracking-tight">字体管理</h1>
            <span className="hidden text-xs text-muted-foreground md:inline">
              盘点 NAS 字体（只读）；「发布」才复制进服务库对外提供
            </span>
            {/* 面包屑与标题同一行，省掉独占一行的高度 */}
            {data && <Crumb path={data.path} roots={data.roots} onNav={nav} />}
            <Button
              variant="ghost" size="sm" className="ml-auto"
              onClick={async () => {
                await refreshAuth();
                load(path);
              }}
              title="重新查询授权与目录"
            >
              <RefreshCw className="h-4 w-4" /> 刷新
            </Button>
          </div>
        </div>

        <div className="pb-2">
          {data &&
            data.dirs.length + data.fonts.length + (data.others?.length ?? 0) === 0 && (
              <div className="py-16 text-center">
                <div className="font-serif text-6xl text-border-strong">字</div>
                <p className="mt-3 text-sm text-muted-foreground">此目录没有字体文件</p>
              </div>
            )}
          {/* px-12 给目录卡 hover 扇形纸条的左右探出留空间（容器 overflow-x-hidden
              会在边线剪裁）；pt-6 给上探留头部空间 */}
          {data &&
            data.dirs.length + data.fonts.length + (data.others?.length ?? 0) > 0 && (
              <div className="grid grid-cols-[repeat(auto-fill,minmax(min(224px,100%),1fr))] gap-4 px-12 pt-6 pb-2 md:gap-6">
                {data.dirs.map((d) => {
                  const full = join(data.path, d.name);
                  return (
                    <DirCard
                      key={d.name}
                      name={d.name}
                      meta={dirMeta[full]}
                      onNav={() => nav(full)}
                    />
                  );
                })}
                {data.fonts.map((f) => {
                  const full = join(data.path, f.name);
                  return (
                    <FontCard
                      key={f.name}
                      full={full}
                      entry={f}
                      checked={selected.has(full)}
                      onToggle={() => toggle(full)}
                      onPreview={() => setPreviewPath(full)}
                    />
                  );
                })}
                {(data.others ?? []).map((o) => (
                  <OtherCard
                    key={o.name}
                    entry={o}
                    full={join(data.path, o.name)}
                    onOpenArchive={setArchivePath}
                  />
                ))}
              </div>
            )}
        </div>
      </div>

      <PreviewDrawer
        previewPath={previewPath}
        onClose={() => setPreviewPath(null)}
        onPublish={publishOne}
        publishing={publishing}
      />

      <ArchiveDrawer
        archivePath={archivePath}
        onClose={() => setArchivePath(null)}
        onPublished={() => {
          load(path);
          setArchivePath(null);
        }}
      />

      <GrantManager
        open={manageOpen}
        onClose={() => setManageOpen(false)}
        granted={granted}
        envOnly={envOnly}
        live={live}
        roots={roots ?? []}
        revoking={revoking}
        onRevoke={revokeGrant}
        onAdd={pickAuth}
        authBusy={authBusy}
      />

      {selected.size > 0 && (
        <div className="fixed inset-x-0 bottom-24 z-40 mx-auto flex w-fit items-center gap-3 rounded-full border bg-card px-5 py-2.5 shadow-lg">
          <span className="text-sm">已选 <b>{selected.size}</b> 个文件</span>
          <Button variant="ghost" size="sm" onClick={() => setSelected(new Set())}>清空</Button>
          <Button variant="primary" size="sm" disabled={publishing} onClick={publish}>
            {publishing ? (
              <LoaderCircle className="h-4 w-4 animate-spin" />
            ) : (
              <PackagePlus className="h-4 w-4" />
            )}
            发布到服务库
          </Button>
        </div>
      )}
    </div>
  );
}

/* ── 树组合：授权根 + 懒加载的子目录（beUI FileTree 声明式构建）── */
function renderTreeNodes(
  paths: string[],
  treeData: Record<string, string[]>,
): ReactNode {
  /* treeData 存的是子目录全路径（loadChildren 里已 join），这里不再二次拼接 */
  return paths.map((p) => (
    <FileTreeFolder key={p} value={p} name={dirName(p)}>
      {treeData[p]?.length ? renderTreeNodes(treeData[p], treeData) : null}
    </FileTreeFolder>
  ));
}

/* ── 内容类型 → 视觉（图标 / 纸片色 token / 中文标签）─────────────────
   目录卡 previews 与文件卡共用这套映射，保证同一类型处处同色。 */
type Kind = "dir" | "font" | OtherEntry["kind"];
const KIND_STYLE: Record<Kind, { tone: string; label: string; Icon: typeof FolderIcon }> = {
  dir: { tone: "--sheet-dir", label: "目录", Icon: FolderIcon },
  font: { tone: "--sheet-font", label: "字体", Icon: FileIcon },
  archive: { tone: "--sheet-archive", label: "压缩包", Icon: Archive },
  image: { tone: "--sheet-image", label: "图片", Icon: ImageIcon },
  doc: { tone: "--sheet-doc", label: "文档", Icon: FileText },
  code: { tone: "--sheet-code", label: "代码", Icon: FileCode },
  other: { tone: "--sheet-other", label: "文件", Icon: FileIcon },
};

/* ── 目录卡：previews = 前 5 个条目（子目录优先），count = 条目总数 ── */
function DirCard({
  name,
  meta,
  onNav,
}: {
  name: string;
  meta?: { dirs: string[]; fonts: string[]; others: OtherEntry[] };
  onNav: () => void;
}) {
  const entries: { name: string; kind: Kind }[] = meta
    ? [
        ...meta.dirs.map((n) => ({ name: n, kind: "dir" as Kind })),
        ...meta.fonts.map((n) => ({ name: n, kind: "font" as Kind })),
        ...(meta.others ?? []).map((o) => ({ name: o.name, kind: o.kind as Kind })),
      ]
    : [];
  const empty = meta !== undefined && entries.length === 0;
  const few = entries.length <= 3; // 数量少 → 纸条放大、字号加大
  /* 纸片按「内容类型」着色：目录蓝 / 字体青 / 压缩包紫 / 图片粉 / 文档琥珀 /
     代码绿 / 其他灰；同类型内按序号递进深浅。半透明会让相邻纸条文字互相穿透，
     所以整张纸面用不透明 color-mix。 */
  const shown = entries.slice(0, 5);
  const seen: Record<string, number> = {};
  const previews = shown.map((e, i) => {
    const style = KIND_STYLE[e.kind];
    const ordinal = (seen[e.kind] = (seen[e.kind] ?? -1) + 1);
    const Icon = style.Icon;
    return {
      id: `${e.name}-${i}`,
      content: (
        <span
          className={`flex h-full w-full flex-col px-2 pt-2 text-left ${
            few ? "text-sm" : "text-xs"
          } text-foreground/80`}
          style={{
            background: `color-mix(in oklab, var(${style.tone}) ${18 + ordinal * 10}%, var(--card))`,
          }}
        >
          <span className="flex w-full items-center gap-1.5">
            <Icon className="h-3.5 w-3.5 flex-none" style={{ color: `var(${style.tone})` }} />
            <span className="truncate">{e.name}</span>
          </span>
        </span>
      ),
    };
  });
  return (
    <ProjectFolder
      title={name}
      description={empty ? "空目录" : "点击进入"}
      previews={previews}
      count={meta ? entries.length : undefined}
      expanded={false} /* 受控压掉点击覆盖层；open 留给组件内部驱动 hover 扇形 */
      onClick={onNav}
      ariaLabel={`打开目录 ${name}`}
      labels={{ countOne: "{count} 项", countOther: "{count} 项" }}
      sheetClassName={few ? "h-48 w-32" : "h-40 w-24"}
      className="h-56 w-full text-sm md:h-64"
    />
  );
}

/* ── 授权管理：列出已授权目录，逐个可取消（应用共享授权能被本页撤销；
      设置页/env 授权的只能去应用中心移除，这里标注清楚来源） ── */
function GrantManager({
  open,
  onClose,
  granted,
  envOnly,
  live,
  roots,
  revoking,
  onRevoke,
  onAdd,
  authBusy,
}: {
  open: boolean;
  onClose: () => void;
  granted: string[];
  envOnly: string[];
  live: boolean;
  roots: string[];
  revoking: string | null;
  onRevoke: (path: string) => void;
  onAdd: () => void;
  authBusy: boolean;
}) {
  const [pending, setPending] = useState<string | null>(null);
  const norm = (s: string) => s.replace(/\\/g, "/").replace(/\/+$/, "");
  // 每条有效根标注来源：实时授权 / 启动快照兜底（实时查询不可用时）/ 向导浏览根
  const rows = roots.map((p) => {
    const n = norm(p);
    const isGranted = granted.some((g) => norm(g) === n);
    const isSnapshot = envOnly.some((g) => norm(g) === n);
    const source: "granted" | "snapshot" | "fallback" = isGranted
      ? "granted"
      : isSnapshot
        ? "snapshot"
        : "fallback";
    return { path: p, source, revocable: isGranted };
  });

  return (
    <>
      <MorphingModal
        viewId={open ? "grant-manager" : null}
        onClose={onClose}
        placement="center"
        ariaLabel="授权管理"
        labels={{ close: "关闭" }}
        className="w-[min(560px,calc(100vw-40px))] rounded-3xl bg-card p-6"
      >
        <div className="flex items-start gap-3">
          <div>
            <h2 className="text-lg font-semibold">授权管理</h2>
            <p className="mt-1 text-sm leading-relaxed text-muted-foreground">
              可浏览范围 = 这里列出的目录。取消授权后本应用立即失去该目录的读取权限。
            </p>
            {!live && (
              <p className="mt-2 rounded-lg bg-warning/10 px-2.5 py-1.5 text-xs text-muted-foreground">
                实时授权查询当前不可用，下列结果来自应用启动时的快照，可能与系统不一致。
              </p>
            )}
          </div>
          <button
            className="ml-auto flex-none text-muted-foreground hover:text-foreground"
            onClick={onClose}
            aria-label="关闭"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="scroll-slim mt-4 max-h-[46vh] space-y-2 overflow-y-auto pr-1">
          {rows.length === 0 && (
            <p className="py-6 text-center text-sm text-muted-foreground">还没有任何授权目录</p>
          )}
          {rows.map((r) => (
            <div
              key={r.path}
              className="flex items-center gap-3 rounded-xl border bg-background/40 px-3 py-2.5"
            >
              <FolderIcon className="h-4 w-4 flex-none text-primary" />
              <div className="min-w-0 flex-1">
                <p className="truncate font-mono text-xs" title={r.path}>
                  {r.path}
                </p>
                <div className="mt-1 flex flex-wrap items-center gap-1.5">
                  {r.source === "granted" && (
                    <AnimatedBadge size="sm" status="success">
                      已授权
                    </AnimatedBadge>
                  )}
                  {r.source === "snapshot" && (
                    <AnimatedBadge size="sm" status="info">
                      启动快照兜底（重启后消失）
                    </AnimatedBadge>
                  )}
                  {r.source === "fallback" && (
                    <AnimatedBadge size="sm" status="neutral">
                      向导浏览根（无授权信息时的兜底）
                    </AnimatedBadge>
                  )}
                </div>
              </div>
              {r.revocable ? (
                <Button
                  variant="ghost"
                  size="sm"
                  className="flex-none text-destructive hover:bg-destructive/10"
                  disabled={revoking === r.path}
                  onClick={() => setPending(r.path)}
                  title="取消这个目录的应用授权"
                >
                  {revoking === r.path ? (
                    <LoaderCircle className="h-4 w-4 animate-spin" />
                  ) : (
                    <ShieldOff className="h-4 w-4" />
                  )}
                  取消授权
                </Button>
              ) : (
                <span className="flex-none text-[11px] text-muted-foreground">
                  {r.source === "snapshot" ? "重启应用后移除" : "非授权项"}
                </span>
              )}
            </div>
          ))}
        </div>

        <div className="mt-4 flex items-center gap-2.5 border-t pt-4">
          <Button variant="secondary" size="sm" disabled={authBusy} onClick={onAdd}>
            {authBusy ? (
              <LoaderCircle className="h-4 w-4 animate-spin" />
            ) : (
              <ShieldCheck className="h-4 w-4" />
            )}
            添加授权目录
          </Button>
          <span className="ml-auto text-xs text-muted-foreground">授权由管理员操作</span>
        </div>
      </MorphingModal>

      <ConfirmDialog
        open={pending !== null}
        title="取消这个目录的授权？"
        description={`${pending ?? ""}\n\n取消后字体管理将无法再读取该目录，已发布进服务库的字体不受影响。`}
        confirmText="取消授权"
        danger
        onConfirm={() => pending !== null && onRevoke(pending)}
        onClose={() => setPending(null)}
      />
    </>
  );
}

/* ── 非字体文件卡（压缩包/图片/文档/代码…）──
   压缩包（zip/7z/rar）可点开看包内字体；其余类型只读展示。
   配色与图标按 kind 走 KIND_STYLE，和目录卡里的纸片同色系。 */
function OtherCard({
  entry,
  full,
  onOpenArchive,
}: {
  entry: OtherEntry;
  full: string;
  onOpenArchive: (path: string) => void;
}) {
  const style = KIND_STYLE[entry.kind] ?? KIND_STYLE.other;
  const Icon = style.Icon;
  const openable = entry.kind === "archive" && entry.archive;
  const body = (
    <>
      {/* 类型色带：当前卡片的主识别色 */}
      <span
        aria-hidden
        className="absolute inset-x-0 top-0 h-1 rounded-t-2xl"
        style={{ background: `var(${style.tone})` }}
      />
      <div className="flex flex-1 flex-col items-center justify-center gap-2">
        <Icon className="h-10 w-10" style={{ color: `var(${style.tone})` }} />
        <span
          className="rounded-full px-2 py-0.5 text-[11px] font-medium"
          style={{
            background: `color-mix(in oklab, var(${style.tone}) 18%, var(--card))`,
            color: `var(${style.tone})`,
          }}
        >
          {style.label}
        </span>
      </div>
      <div className="mt-2">
        <span className="line-clamp-2 text-sm font-medium" title={entry.name}>
          {entry.name}
        </span>
        <div className="mt-1 flex items-center gap-2 text-xs text-muted-foreground">
          {fmtSize(entry.size)}
          {openable && <span className="ml-auto text-[11px]">查看包内字体</span>}
        </div>
      </div>
    </>
  );
  // 可打开的压缩包做成按钮（整卡可点）；其余保持静态
  if (openable) {
    return (
      <button
        type="button"
        onClick={() => onOpenArchive(full)}
        aria-label={`打开压缩包 ${entry.name}`}
        title={`${style.label} · 点开查看包内字体`}
        className="relative flex h-full flex-col rounded-2xl border bg-card p-4 text-left transition-transform duration-150 hover:-translate-y-0.5 hover:border-primary active:scale-[0.98]"
      >
        {body}
      </button>
    );
  }
  return (
    <div
      className="relative flex h-full flex-col rounded-2xl border bg-card p-4 opacity-90"
      title={`${style.label} · 不参与字体发布`}
    >
      {body}
    </div>
  );
}

/* ── 面包屑：从授权根起算 ────────────────────────────────────── */
function Crumb({
  path,
  roots,
  onNav,
}: {
  path: string;
  roots: string[];
  onNav: (p: string) => void;
}) {
  const norm = (p: string) => p.replace(/[\\/]+$/, "");
  const root = roots.find((r) => {
    const n = norm(r);
    return path === n || path.startsWith(n + "/") || path.startsWith(n + "\\");
  });
  if (!root) return null;
  const base = norm(root);
  const sep = base.includes("\\") ? "\\" : "/";
  const rest = base === path ? [] : path.slice(base.length + 1).split(/[\\/]+/).filter(Boolean);
  const crumbs = [
    { seg: dirName(base) || base, path: base },
    ...rest.map((seg, i) => ({ seg, path: base + sep + rest.slice(0, i + 1).join(sep) })),
  ];
  return (
    <nav className="mt-2 flex flex-wrap items-center gap-1 text-xs text-muted-foreground">
      {crumbs.map((c, i) => {
        const isLast = i === crumbs.length - 1;
        return (
          <span key={c.path} className="flex items-center gap-1">
            {i > 0 && <ChevronRight className="h-3 w-3" />}
            {isLast ? (
              <span className="font-mono font-semibold text-foreground">{c.seg}</span>
            ) : (
              <button className="font-mono hover:text-primary" onClick={() => onNav(c.path)}>
                {c.seg}
              </button>
            )}
          </span>
        );
      })}
    </nav>
  );
}

/* ── 字体卡片：真实字体渲染家族名（懒加载，≤8MB）────────────── */
function FontCard({
  full,
  entry,
  checked,
  onToggle,
  onPreview,
}: {
  full: string;
  entry: BrowseEntry;
  checked: boolean;
  onToggle: () => void;
  onPreview: () => void;
}) {
  const [fam, setFam] = useState<string | null>(null);
  const [settled, setSettled] = useState(false);
  useEffect(() => {
    let alive = true;
    setFam(null);
    setSettled(false);
    void loadFace(full, entry.size).then((f) => {
      if (alive) {
        setFam(f);
        setSettled(true);
      }
    });
    return () => {
      alive = false;
    };
  }, [full, entry.size]);

  const displayName = entry.name.replace(/\.[^.]+$/, "");
  return (
    <div
      className={`relative rounded-2xl border bg-card p-4 transition-transform duration-150 hover:-translate-y-0.5 hover:border-primary active:scale-[0.98] ${
        checked ? "border-primary" : ""
      }`}
    >
      <div className="absolute right-3 top-3 z-10" onClick={(e) => e.stopPropagation()}>
        <Checkbox checked={checked} onCheckedChange={onToggle} aria-label={`选择 ${entry.name}`} />
      </div>
      <button className="block w-full text-left" onClick={onPreview} title="打开预览">
        <div
          className="h-[3em] overflow-hidden text-[26px] leading-[1.25] md:text-[30px]"
          style={{
            fontFamily: fam ? `'${fam}'` : undefined,
            maskImage: "linear-gradient(#000 72%, transparent)",
            WebkitMaskImage: "linear-gradient(#000 72%, transparent)",
          }}
        >
          {displayName} 永Aa9
        </div>
        <div className="mt-2 flex items-center gap-2 pr-6">
          <span className="truncate text-sm font-medium">{entry.name}</span>
        </div>
        <div className="mt-1 flex items-center gap-2">
          <AnimatedBadge
            size="sm"
            status={entry.published ? "success" : "neutral"}
            contentKey={String(entry.published)}
          >
            {entry.published ? "已入库" : "未入库"}
          </AnimatedBadge>
          <span className="text-xs text-muted-foreground">{fmtSize(entry.size)}</span>
          {!fam && !settled && <span className="ml-auto text-[10px] text-muted-foreground">渲染中…</span>}
        </div>
      </button>
    </div>
  );
}

/* ── 预览抽屉：右侧滑入（transform-only），meta + FontFace 大预览 + 单个发布 ── */
function PreviewDrawer({
  previewPath,
  onClose,
  onPublish,
  publishing,
}: {
  previewPath: string | null;
  onClose: () => void;
  onPublish: (full: string) => void;
  publishing: boolean;
}) {
  const [meta, setMeta] = useState<Probe | null>(null);
  const [loading, setLoading] = useState(false);
  const [size, setSize] = useState(40);
  const faceRef = useRef<FontFace | null>(null);
  const toast = useToast();

  useEffect(() => {
    if (!previewPath) {
      if (faceRef.current) {
        document.fonts.delete(faceRef.current);
        faceRef.current = null;
      }
      setMeta(null);
      return;
    }
    let alive = true;
    setLoading(true);
    (async () => {
      try {
        const probe: Probe = await api(
          `api/v1/browse/meta?path=${encodeURIComponent(previewPath)}`,
        );
        const res = await fetch(
          `api/v1/browse/file?path=${encodeURIComponent(previewPath)}`,
          { headers: { Authorization: `Bearer ${auth.token}` } },
        );
        if (!res.ok) throw new Error(`HTTP ${res.status}`);
        const buf = await res.arrayBuffer();
        const face = new FontFace("browse-preview", buf);
        await face.load();
        if (!alive) {
          document.fonts.delete(face);
          return;
        }
        if (faceRef.current) document.fonts.delete(faceRef.current);
        document.fonts.add(face);
        faceRef.current = face;
        setMeta(probe);
      } catch (e) {
        if (alive) {
          toast({ title: `预览失败：${(e as Error).message}`, status: "error" });
          onClose();
        }
      } finally {
        if (alive) setLoading(false);
      }
    })();
    return () => {
      alive = false;
    };
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [previewPath]);

  const open = previewPath !== null;
  return (
    <div className={`fixed inset-0 z-40 ${open ? "" : "pointer-events-none"}`} aria-hidden={!open}>
      <div
        className="absolute inset-0 transition-opacity duration-200"
        style={{ background: "rgba(10,12,16,.4)", opacity: open ? 1 : 0 }}
        onClick={onClose}
      />
      <aside
        className="absolute right-0 top-0 flex h-full w-[min(520px,100vw)] flex-col border-l bg-card shadow-2xl transition-transform duration-200"
        style={{
          transform: open ? "translateX(0)" : "translateX(102%)",
          transitionTimingFunction: "cubic-bezier(0.23, 1, 0.32, 1)",
        }}
      >
        <div className="flex flex-wrap items-center gap-3 border-b px-5 py-3">
          <h2 className="text-sm font-semibold">字体预览</h2>
          {loading && <LoaderCircle className="h-4 w-4 animate-spin text-primary" />}
          {meta && (
            <span className="flex flex-wrap gap-1.5 text-xs">
              <AnimatedBadge size="sm" status="info">
                {meta.family_localized || meta.family}
              </AnimatedBadge>
              <AnimatedBadge size="sm" status="neutral">
                w{meta.weight}
                {meta.italic ? " 斜体" : ""}
              </AnimatedBadge>
              <AnimatedBadge size="sm" status="neutral">
                {meta.format} · {fmtSize(meta.size)}
              </AnimatedBadge>
            </span>
          )}
          <button
            className="ml-auto text-muted-foreground hover:text-foreground"
            onClick={onClose}
            aria-label="关闭预览"
          >
            <X className="h-4 w-4" />
          </button>
        </div>
        <div className="flex-1 overflow-y-auto p-5">
          {meta ? (
            <>
              <label className="mb-2 flex items-center justify-end gap-2.5 text-xs text-muted-foreground">
                字号
                <input
                  type="range" min={12} max={120} value={size}
                  onChange={(e) => setSize(+e.target.value)}
                  className="w-44 accent-[var(--primary)]"
                />
              </label>
              <div
                contentEditable
                suppressContentEditableWarning
                className="min-h-[2em] outline-none"
                style={{
                  fontFamily: "'browse-preview'",
                  fontSize: size,
                  lineHeight: 1.35,
                  overflowWrap: "anywhere",
                }}
              >
                {SAMPLE}
              </div>
              <pre
                className="mt-4 overflow-hidden border-t border-dashed pt-3 text-sm text-muted-foreground"
                style={{ fontFamily: "'browse-preview'" }}
              >
                {meta.family_localized || meta.family} ABCDEFG 0123 ，。永
              </pre>
              <p className="mt-3 break-all font-mono text-xs text-muted-foreground">{previewPath}</p>
            </>
          ) : (
            <p className="text-sm text-muted-foreground">加载中…</p>
          )}
        </div>
        {meta && (
          <div className="flex items-center gap-2.5 border-t p-4">
            <Button
              variant="primary" size="sm" disabled={publishing}
              onClick={() => previewPath && onPublish(previewPath)}
            >
              {publishing ? (
                <LoaderCircle className="h-4 w-4 animate-spin" />
              ) : (
                <PackagePlus className="h-4 w-4" />
              )}
              发布到服务库
            </Button>
            <Button
              variant="secondary" size="sm"
              onClick={async () => {
                const ok = await copyText(previewPath ?? "");
                toast(
                  ok
                    ? { title: "路径已复制", status: "success" }
                    : { title: "复制失败，请手动选中路径", status: "error" },
                );
              }}
            >
              复制路径
            </Button>
            <span className="ml-auto text-xs text-muted-foreground">预览不改变服务库</span>
          </div>
        )}
      </aside>
    </div>
  );
}

/* ── 压缩包抽屉：列出包内字体，勾选后直接发布（不落盘，服务端内存取字节）──
   与字体预览抽屉同样的 transform-only 滑入；can_extract=false（rar 缺后端）
   时明确提示，不给勾选。 */
function ArchiveDrawer({
  archivePath,
  onClose,
  onPublished,
}: {
  archivePath: string | null;
  onClose: () => void;
  onPublished: () => void;
}) {
  const [data, setData] = useState<{
    kind: string;
    can_extract: boolean;
    entries: { name: string; path: string; size: number }[];
  } | null>(null);
  const [loading, setLoading] = useState(false);
  const [picked, setPicked] = useState<Set<string>>(new Set());
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const toast = useToast();

  useEffect(() => {
    setData(null);
    setPicked(new Set());
    setErr(null);
    if (!archivePath) return;
    let alive = true;
    setLoading(true);
    api(`api/v1/browse/archive?path=${encodeURIComponent(archivePath)}`)
      .then((d) => {
        if (alive) setData(d);
      })
      .catch((e) => {
        if (alive) setErr((e as Error).message);
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => {
      alive = false;
    };
  }, [archivePath]);

  const toggle = (p: string) =>
    setPicked((cur) => {
      const n = new Set(cur);
      n.has(p) ? n.delete(p) : n.add(p);
      return n;
    });

  const publish = async () => {
    if (!archivePath || picked.size === 0) return;
    setBusy(true);
    try {
      const r = await api("api/v1/browse/archive/publish", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ path: archivePath, entries: [...picked] }),
      });
      const s = r.stats;
      toast({
        title: `已发布 ${r.files.length} 个字体`,
        description: `新建家族 ${s.families_created} · 新增字面 ${s.faces_added} · 替换 ${s.faces_replaced}`,
        status: "success",
      });
      setPicked(new Set());
      onPublished();
    } catch (e) {
      toast({ title: `发布失败：${(e as Error).message}`, status: "error" });
    } finally {
      setBusy(false);
    }
  };

  const open = archivePath !== null;
  const name = archivePath?.split(/[\/]/).pop() ?? "";
  return (
    <div className={`fixed inset-0 z-40 ${open ? "" : "pointer-events-none"}`} aria-hidden={!open}>
      <div
        className="absolute inset-0 transition-opacity duration-200"
        style={{ background: "rgba(10,12,16,.4)", opacity: open ? 1 : 0 }}
        onClick={onClose}
      />
      <aside
        className="absolute right-0 top-0 flex h-full w-[min(560px,100vw)] flex-col border-l bg-card shadow-2xl transition-transform duration-200"
        style={{
          transform: open ? "translateX(0)" : "translateX(102%)",
          transitionTimingFunction: "cubic-bezier(0.23, 1, 0.32, 1)",
        }}
      >
        <div className="flex flex-wrap items-center gap-3 border-b px-5 py-3">
          <Archive className="h-4 w-4 text-sheet-archive" />
          <h2 className="text-sm font-semibold">压缩包内容</h2>
          {data && (
            <AnimatedBadge size="sm" status="neutral">
              {data.kind} · {data.entries.length} 个字体
            </AnimatedBadge>
          )}
          {loading && <LoaderCircle className="h-4 w-4 animate-spin text-primary" />}
          <button
            className="ml-auto text-muted-foreground hover:text-foreground"
            onClick={onClose}
            aria-label="关闭压缩包"
          >
            <X className="h-4 w-4" />
          </button>
        </div>

        <div className="min-h-0 flex-1 overflow-y-auto p-5">
          <p className="break-all font-mono text-xs text-muted-foreground">{archivePath}</p>
          {err && <p className="mt-4 text-sm text-destructive">出错：{err}</p>}
          {data && !data.can_extract && (
            <p className="mt-4 rounded-xl border border-warning/40 bg-warning/10 p-3 text-sm leading-relaxed text-muted-foreground">
              当前系统缺少读取 {data.kind} 所需的解压组件，只能看到包内文件清单。
              请先在飞牛「文件管理」中解压，再用「上传」发布。
            </p>
          )}
          {data && data.entries.length === 0 && (
            <p className="mt-6 text-center text-sm text-muted-foreground">包里没有字体文件</p>
          )}
          <div className="mt-4 space-y-1.5">
            {data?.entries.map((e) => (
              <label
                key={e.path}
                className={`flex cursor-pointer items-center gap-3 rounded-xl border px-3 py-2.5 ${
                  picked.has(e.path) ? "border-primary bg-accent/40" : ""
                } ${data.can_extract ? "" : "cursor-not-allowed opacity-60"}`}
              >
                <Checkbox
                  checked={picked.has(e.path)}
                  disabled={!data.can_extract}
                  onCheckedChange={() => toggle(e.path)}
                  aria-label={`选择 ${e.name}`}
                />
                <FileIcon className="h-4 w-4 flex-none text-sheet-font" />
                <span className="min-w-0 flex-1 truncate text-sm" title={e.name}>
                  {e.name}
                </span>
                <span className="flex-none text-xs text-muted-foreground">{fmtSize(e.size)}</span>
              </label>
            ))}
          </div>
        </div>

        <div className="flex items-center gap-2.5 border-t p-4">
          <Button
            variant="primary"
            size="sm"
            disabled={busy || picked.size === 0 || !data?.can_extract}
            onClick={publish}
          >
            {busy ? (
              <LoaderCircle className="h-4 w-4 animate-spin" />
            ) : (
              <PackagePlus className="h-4 w-4" />
            )}
            发布选中（{picked.size}）
          </Button>
          <Button
            variant="ghost"
            size="sm"
            onClick={() => setPicked(new Set(data?.entries.map((e) => e.path) ?? []))}
            disabled={!data?.can_extract}
          >
            全选
          </Button>
          <span className="ml-auto text-xs text-muted-foreground">
            直接从包内读取，不写入 NAS
          </span>
        </div>
        <span className="sr-only">{name}</span>
      </aside>
    </div>
  );
}
