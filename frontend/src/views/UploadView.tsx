/* 上传：拖拽 + 点选，多文件；结果展示家族/字面/去重统计。 */

import { useRef, useState } from "react";
import { Button } from "@/components/motion/button/base";
import { api } from "@/lib/api";
import { useToast } from "@/components/Toast";

type UploadStats = {
  families_created: number;
  faces_added: number;
  faces_replaced: number;
  blobs_deduped: number;
};

export function UploadView({ onUploaded }: { onUploaded?: () => void }) {
  const inputRef = useRef<HTMLInputElement>(null);
  const [over, setOver] = useState(false);
  const [count, setCount] = useState(0);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState("");
  const toast = useToast();

  const pick = (files: FileList | null) => {
    if (inputRef.current && files) inputRef.current.files = files;
    setCount(inputRef.current?.files?.length ?? 0);
  };

  const doUpload = async () => {
    const files = inputRef.current?.files;
    if (!files?.length) {
      toast({ title: "先选文件", status: "neutral" });
      return;
    }
    const fd = new FormData();
    for (const f of files) fd.append("files", f);
    setBusy(true);
    setResult("上传中…");
    try {
      const res = await api("api/v1/fonts", { method: "POST", body: fd });
      const s: UploadStats = res.stats;
      const text =
        `家族 +${s.families_created}，字面 +${s.faces_added}（覆盖 ${s.faces_replaced}），去重命中 ${s.blobs_deduped}`;
      setResult(text);
      toast({ title: "上传完成", description: text, status: "success" });
      if (inputRef.current) inputRef.current.value = "";
      setCount(0);
      onUploaded?.();
    } catch (e) {
      setResult(`失败：${(e as Error).message}`);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div>
      <h1 className="text-2xl font-bold tracking-tight">上传字体</h1>
      <p className="mt-1 text-sm text-muted-foreground">支持 ttf / otf / woff / woff2，多文件自动按家族聚合、内容哈希全局去重。</p>

      <div
        onClick={() => inputRef.current?.click()}
        onDragEnter={(e) => { e.preventDefault(); setOver(true); }}
        onDragOver={(e) => { e.preventDefault(); setOver(true); }}
        onDragLeave={(e) => { e.preventDefault(); setOver(false); }}
        onDrop={(e) => { e.preventDefault(); setOver(false); pick(e.dataTransfer.files); }}
        className={`mt-6 cursor-pointer rounded-2xl border-[1.5px] border-dashed p-11 text-center transition-colors ${
          over ? "border-primary bg-accent" : "bg-card hover:border-primary"
        }`}
      >
        <div className="font-serif text-5xl text-primary">字</div>
        <p className="mt-2.5">拖拽文件到这里，或点击选择</p>
        {count > 0 && <p className="mt-1 text-sm text-primary">已选 {count} 个文件</p>}
        <input
          ref={inputRef}
          type="file"
          multiple
          accept=".ttf,.otf,.woff,.woff2"
          className="hidden"
          onChange={() => setCount(inputRef.current?.files?.length ?? 0)}
        />
      </div>

      <div className="mt-4 flex items-center gap-3">
        <Button variant="primary" disabled={busy} onClick={doUpload}>
          {busy ? "上传中…" : "开始上传"}
        </Button>
        {result && <span className="text-sm text-muted-foreground">{result}</span>}
      </div>
    </div>
  );
}
