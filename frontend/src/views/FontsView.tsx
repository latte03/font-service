/* 字体库：样本卡片墙 + 家族详情（真实字体大预览 / 字号滑杆 / 字面表 / CSS 生成 / 删除）。 */

import { useCallback, useEffect, useState } from "react";
import { Button } from "@/components/motion/button/base";
import { Input } from "@/components/motion/input";
import { Select, SelectContent, SelectItem, SelectTrigger, SelectValue } from "@/components/motion/select";
import { api, fmtSize } from "@/lib/api";
import { copyText } from "@/lib/clipboard";
import { useToast } from "@/components/Toast";
import { ConfirmDialog } from "@/components/ConfirmDialog";

type Face = { face: string; format: string; size: number; sha256: string; broken?: boolean };
type Family = {
  slug: string;
  name: string;
  name_localized?: string | null;
  faces: Face[];
  total_size: number;
};

const SAMPLE = "飞牛字体服务 The Quick Brown Fox 0123456789";
const GLYPHS =
  "ABCDEFGHIJKLMNOPQRSTUVWXYZ abcdefghijklmnopqrstuvwxyz 0123456789 ，。？！「」『』永和国——…";

export function FontsView({ onDeleted }: { onDeleted?: () => void }) {
  const [families, setFamilies] = useState<Family[]>([]);
  const [detail, setDetail] = useState<Family | null>(null);
  const [error, setError] = useState("");
  const toast = useToast();

  const load = useCallback(async () => {
    try {
      const data = await api("api/v1/fonts");
      setFamilies(data.families);
      setError("");
    } catch (e) {
      setError((e as Error).message);
    }
  }, []);

  useEffect(() => {
    load();
  }, [load]);

  // 真实字体渲染：每家族注入一次 CSS API 样式表
  useEffect(() => {
    const links = families.map((f) => {
      const link = document.createElement("link");
      link.rel = "stylesheet";
      link.href = `css?family=${encodeURIComponent(f.name)}&display=swap`;
      document.head.appendChild(link);
      return link;
    });
    return () => links.forEach((l) => l.remove());
  }, [families]);

  if (detail) {
    return <FamilyDetail family={detail} onBack={() => { setDetail(null); load(); }}
      onDeleted={() => { setDetail(null); load(); onDeleted?.(); toast({ title: "已删除", status: "success" }); }} />;
  }

  return (
    <div>
      <div className="flex items-baseline gap-3">
        <h1 className="text-2xl font-bold tracking-tight">字体库</h1>
        <span className="text-sm text-muted-foreground">
          {families.length
            ? `${families.length} 个家族 · ${families.reduce((s, f) => s + f.faces.length, 0)} 个字面`
            : ""}
        </span>
      </div>
      {error && <p className="mt-3 text-sm text-destructive">出错：{error}</p>}
      {families.length === 0 && !error ? (
        <div className="py-24 text-center">
          <div className="font-serif text-7xl text-border-strong">字</div>
          <p className="mt-3 text-muted-foreground">字体库还是空的——去「上传」添加第一批字体。</p>
        </div>
      ) : (
        <div className="mt-6 grid grid-cols-[repeat(auto-fill,minmax(300px,1fr))] gap-4">
          {families.map((f) => {
            const css = `'${f.name.replace(/['\\]/g, "")}'`;
            return (
              <div
                key={f.slug}
                onClick={() => openDetail(f.slug, setDetail, setError)}
                className="cursor-pointer rounded-2xl border bg-card p-5 transition-transform duration-150 hover:-translate-y-0.5 hover:border-primary active:scale-[0.98]"
              >
                <div
                  className="h-[2.5em] overflow-hidden border-b pb-2.5 text-[42px] leading-[1.25]"
                  style={{ fontFamily: css, maskImage: "linear-gradient(#000 65%, transparent)", WebkitMaskImage: "linear-gradient(#000 65%, transparent)" }}
                >
                  {f.name_localized || f.name} 永Aa9
                </div>
                <div className="mt-2.5 truncate text-xs text-muted-foreground" style={{ fontFamily: css }}>
                  {GLYPHS.slice(0, 52)}
                </div>
                <div className="mt-2 font-semibold">{f.name_localized || f.name}</div>
                <div className="text-xs text-muted-foreground">
                  {f.name} · {f.faces.length} 字面 · {fmtSize(f.total_size)}
                </div>
              </div>
            );
          })}
        </div>
      )}
    </div>
  );
}

async function openDetail(
  slug: string,
  setDetail: (f: Family | null) => void,
  setError: (s: string) => void,
) {
  try {
    setDetail(await api(`api/v1/fonts/${encodeURIComponent(slug)}`));
  } catch (e) {
    setError((e as Error).message);
  }
}

function FamilyDetail({
  family,
  onBack,
  onDeleted,
}: {
  family: Family;
  onBack: () => void;
  onDeleted: () => void;
}) {
  const css = `'${family.name.replace(/['\\]/g, "")}'`;
  const [size, setSize] = useState(40);
  const [weights, setWeights] = useState("");
  const [base, setBase] = useState("");
  const [display, setDisplay] = useState("swap");
  const [confirming, setConfirming] = useState(false);
  const toast = useToast();

  const cssSnippet = (() => {
    let spec = encodeURIComponent(family.name);
    const w = weights.split(/[,\s]+/).filter(Boolean).join(";");
    if (w) spec += encodeURIComponent(`:wght@${w}`);
    const baseQ = base ? `&base=${encodeURIComponent(base)}` : "";
    return `<link rel="stylesheet" href="${location.protocol}//${location.hostname}:9480/css?family=${spec}${baseQ}&display=${display}">`;
  })();

  const doDelete = async () => {
    try {
      await api(`api/v1/fonts/${encodeURIComponent(family.slug)}`, { method: "DELETE" });
      onDeleted();
    } catch (e) {
      toast({ title: `删除失败：${(e as Error).message}`, status: "error" });
    }
  };

  return (
    <div>
      <div className="flex items-center gap-3.5">
        <Button variant="ghost" onClick={onBack}>← 返回</Button>
        <h1 className="text-2xl font-bold tracking-tight">{family.name_localized || family.name}</h1>
        <Button variant="ghost" className="ml-auto text-destructive hover:bg-destructive hover:text-destructive-foreground" onClick={() => setConfirming(true)}>
          删除此家族
        </Button>
      </div>
      <ConfirmDialog
        open={confirming}
        title={`删除家族「${family.name_localized || family.name}」？`}
        description="删除后该家族不再对外提供；字体文件在引用计数归零后从磁盘回收。NAS 上已授权的源文件不受影响。"
        confirmText="删除"
        danger
        onConfirm={doDelete}
        onClose={() => setConfirming(false)}
      />
      <p className="mt-1 text-sm text-muted-foreground">
        {family.name} · {family.faces.length} 个字面 · 共 {fmtSize(family.total_size)}
        <span className="ml-2 font-mono text-xs">{family.slug}</span>
      </p>

      <div className="mt-5 rounded-2xl border bg-card p-5">
        <div className="flex items-center gap-3.5">
          <span className="rounded-full bg-muted px-3 py-1 font-mono text-xs text-muted-foreground">样本预览</span>
          <label className="ml-auto flex items-center gap-2.5 text-xs text-muted-foreground">
            字号
            <input
              type="range" min={12} max={120} value={size}
              onChange={(e) => setSize(+e.target.value)}
              className="w-40 accent-[var(--primary)]"
            />
          </label>
        </div>
        <div
          contentEditable
          suppressContentEditableWarning
          className="mt-2.5 mb-2.5 min-h-[1.3em] outline-none"
          style={{ fontFamily: css, fontSize: size, lineHeight: 1.3, overflowWrap: "anywhere" }}
        >
          {SAMPLE}
        </div>
        <pre className="overflow-hidden border-t border-dashed pt-2.5 text-sm text-muted-foreground" style={{ fontFamily: css }}>
          {GLYPHS}
        </pre>
      </div>

      <div className="mt-4 rounded-2xl border bg-card p-5">
        <h2 className="text-sm font-semibold">字面 ({family.faces.length})</h2>
        <table className="mt-2.5 w-full">
          <thead>
            <tr className="border-b text-left text-xs uppercase tracking-wide text-muted-foreground">
              <th className="py-2 pr-2.5 font-medium">face</th>
              <th className="py-2 pr-2.5 font-medium">格式</th>
              <th className="py-2 pr-2.5 font-medium">大小</th>
              <th className="py-2 font-medium" colSpan={2}>文件</th>
            </tr>
          </thead>
          <tbody>
            {family.faces.map((f) => (
              <tr key={f.face} className="border-b last:border-0">
                <td className="py-2 pr-2.5 font-mono font-semibold">{f.face}</td>
                <td className="py-2 pr-2.5">{f.format}</td>
                <td className="py-2 pr-2.5">{fmtSize(f.size)}</td>
                <td className="py-2 pr-2.5">
                  <a className="text-primary hover:underline" href={`file/${family.slug}/${f.face}`} target="_blank" rel="noopener">下载</a>
                </td>
                <td className="py-2">
                  <button
                    className="text-sm text-muted-foreground hover:text-primary"
                    onClick={async () => {
                      const ok = await copyText(
                        `${location.protocol}//${location.hostname}:9480/file/${family.slug}/${f.face}`,
                      );
                      toast(
                        ok
                          ? { title: "已复制直链", status: "success" }
                          : { title: "复制失败，请手动选中链接", status: "error" },
                      );
                    }}
                  >
                    复制直链
                  </button>
                </td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <div className="mt-4 rounded-2xl border bg-card p-5">
        <h2 className="text-sm font-semibold">CSS 片段</h2>
        <div className="mt-3 flex flex-wrap items-center gap-3.5">
          <label className="flex items-center gap-2 text-xs text-muted-foreground">
            字重
            <Input value={weights} onChange={(v) => setWeights(v)} placeholder="400;700" className="w-28" />
          </label>
          <label className="flex items-center gap-2 text-xs text-muted-foreground">
            base 前缀
            <Input value={base} onChange={(v) => setBase(v)} placeholder="/fontsrv" className="w-32" />
          </label>
          <label className="flex items-center gap-2 text-xs text-muted-foreground">
            display
            <Select value={display} onValueChange={setDisplay}>
              <SelectTrigger className="w-28">{<SelectValue />}</SelectTrigger>
              <SelectContent>
                {["auto", "swap", "block", "fallback", "optional"].map((v) => (
                  <SelectItem key={v} value={v}>{v}</SelectItem>
                ))}
              </SelectContent>
            </Select>
          </label>
          <Button
            variant="secondary"
            size="sm"
            onClick={async () => {
              const ok = await copyText(cssSnippet);
              toast(
                ok
                  ? { title: "CSS 片段已复制", status: "success" }
                  : { title: "复制失败，请手动选中代码", status: "error" },
              );
            }}
          >
            复制
          </Button>
        </div>
        <pre className="mt-3 rounded-xl border bg-muted/50 p-3.5 text-xs leading-relaxed break-all whitespace-pre-wrap text-muted-foreground">
          {cssSnippet}
        </pre>
      </div>
    </div>
  );
}
